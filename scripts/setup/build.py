"""Build an offline desktop installer around one already verified platform wheel."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_STORED

from branding import resources, apply_resources, png

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
PYTHON = "3.13.18"
BUILD = "20261215"
PLATFORMS = {
    "win32": ("win_amd64", "windows-x64.exe", "x86_64-pc-windows-msvc",
              "92289fa6f7d1a60d0f2d16518af4e18061a6a2f9408876ff8b74a7c7e87c212b"),
    "linux": ("linux_x86_64", "linux-x86_64.run", "x86_64-unknown-linux-gnu",
              "f047c0214cc4e037b2189b0d48be9e499bb51d8342fe981d4584b2e1414f9740"),
}
# These two Python wheels rely on license texts from their corresponding source releases.
NOTICES = {
    "langsmith": ("langchain-ai/langsmith-sdk/v0.14.7/LICENSE", "34e0b9842c7a31d34e53bc7eb224e81e07a34996106e029bbc72dea2d449f496"),
    "sqlite-vec": ("asg017/sqlite-vec/v0.1.9/LICENSE-MIT", "6ce72bbe12d975bd5286e5ab0a064c069693300c47bccbc57bec18485f1621ea"),
}


def download(path, url, expected):
    if not path.exists():
        with urlopen(url, timeout=180) as response, path.open("xb") as out:
            shutil.copyfileobj(response, out)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Unverified download: {path.name}")
    return path


def windows_runtime(stage, python):
    """Use the higher of the active MSVC redist and the private interpreter's CRT."""
    from ctypes import WinDLL, byref, c_uint, c_void_p, cast, create_string_buffer, POINTER, WinError

    def file_version(path):
        lib = WinDLL("version", use_last_error=True)
        data = create_string_buffer(lib.GetFileVersionInfoSizeW(str(path), None))
        ptr, length = c_void_p(), c_uint()
        if not lib.GetFileVersionInfoW(str(path), 0, len(data), data) or not lib.VerQueryValueW(
                data, "\\", byref(ptr), byref(length)):
            raise WinError()
        info = cast(ptr, POINTER(c_uint))
        return info[2] >> 16, info[2] & 65535, info[3] >> 16, info[3] & 65535

    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    vs = subprocess.check_output([vswhere, "-latest", "-products", "*", "-requires",
                                  "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                  "-property", "installationPath", "-utf8"], encoding="utf-8").strip()
    vc = Path(vs) / "VC"
    redist = (vc / "Auxiliary/Build/Microsoft.VCRedistVersion.default.txt").read_text().strip()
    compiler, = (vc / "Redist/MSVC" / redist / "x64").glob("Microsoft.VC*.CRT/vcruntime140.dll")
    private = stage / "python-crt.dll"
    with tarfile.open(python) as archive:
        private.write_bytes(archive.extractfile("python/vcruntime140.dll").read())
    return ".".join(map(str, max(file_version(compiler), file_version(private))))


def compile_program(cwd, output, files, flags, entries):
    subprocess.run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags", flags, "-o", output, *files],
                   env=dict(os.environ, CGO_ENABLED="0", GOARCH="amd64"), cwd=cwd, check=True)
    apply_resources(output, entries)


def build(wheel, work, output):
    if sys.version_info[:2] != (3, 13):
        raise ValueError("Use CPython 3.13 to resolve the installer dependencies")
    platform, suffix, triple, expected = PLATFORMS[sys.platform]
    if wheel.name != f"orchestrate_everything_with_agents-{VERSION}-py3-none-{platform}.whl":
        raise ValueError("Select the matching OEA wheel")
    if any(p.is_relative_to(ROOT) for p in (output, work)):
        raise ValueError("Build outside the source checkout")
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    archive = f"cpython-{PYTHON}+{BUILD}-{triple}-install_only.tar.gz"
    url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{BUILD}/{archive.replace('+', '%2B')}"
    python = download(work / archive, url, expected)
    wheels = work / "wheels"
    subprocess.run([sys.executable, "-B", "-m", "pip", "download", "--disable-pip-version-check", "--quiet",
                    "--only-binary=:all:", "-c", ROOT / "constraints.txt", "-d", wheels,
                    str(wheel) + "[web,mcp,workbench]"], check=True)
    if (wheels / wheel.name).read_bytes() != wheel.read_bytes():
        raise ValueError("Staged OEA wheel does not match the release")
    stage = work / "compile"
    stage.mkdir(exist_ok=True)
    shutil.copyfile(HERE / "main.go", stage / "main.go")
    shutil.copyfile(python, stage / "python.tar.gz")
    notice = {"version": VERSION, "runtime": url, "python_sha256": expected, "wheels": {}}
    if os.environ.get("GITHUB_ACTIONS") == "true":
        notice.update(source_commit=os.environ["GITHUB_SHA"], source_ref=os.environ["GITHUB_REF"])
    windows = sys.platform == "win32"
    launcher = stage / ("OEA-Workbench.exe" if windows else "OEA-Workbench")
    uninstaller = stage / ("OEA-Uninstall.exe" if windows else "OEA-Uninstall")
    icon = stage / ("oea.ico" if windows else "oea.png")
    entries = resources(stage)
    flags = "-s -w -H windowsgui" if windows else "-s -w"
    window = "window_windows.go" if windows else "window_linux.go"
    compile_program(HERE / "launcher", launcher, ["main.go", window], flags, entries)
    compile_program(HERE, uninstaller, ["uninstall.go"], flags, entries)
    platform_go = "setup_windows.go" if windows else "setup_linux.go"
    shutil.copyfile(HERE / platform_go, stage / platform_go)
    if windows:
        notice["vc_minimum"] = windows_runtime(stage, python)
        flags += " -X main.vcMinimum=" + notice["vc_minimum"]
        print("VC++ runtime minimum", notice["vc_minimum"])
    bundle = stage / "setup.pyz"
    with ZipFile(bundle, "w", compression=ZIP_STORED) as package:
        package.write(HERE / "install.py", "__main__.py")
        with ZipFile(wheel) as z:
            schema = re.search(rb"INSERT INTO metadata VALUES\('schema_revision','(\d+)'\)", z.read("oea/storage/persistence.py"))
            if not schema:
                raise ValueError("The wheel must declare its state revision")
            package.writestr("schema.txt", schema[1])
            catalog = json.loads(z.read("oea-integrations/catalog.json"))
            bundled = {name: json.loads(z.read(f"oea-integrations/{name}/provider/plugin.json"))
                       for name in catalog["providers"]}
            package.writestr("compatibility.py", z.read("oea/plugins/providers/compatibility.py"))
            package.writestr("compatibility.json", json.dumps([bundled, catalog["projection_digests"]]))
        package.writestr("wizard.png", png(128))
        for entry in (HERE / "desktop.py", HERE / "wizard.py", HERE / "maintenance.py",
                      HERE / "uninstall.py", launcher, uninstaller, icon):
            package.write(entry, entry.name)
        for path in sorted(wheels.glob("*.whl")):
            notice["wheels"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            package.write(path, "wheels/" + path.name)
        for name, (source, checksum) in NOTICES.items():
            item = download(work / (name + ".txt"), "https://raw.githubusercontent.com/" + source, checksum)
            package.write(item, "notices/" + item.name)
        package.write(ROOT / "LICENSE", "notices/OEA.txt")
        goroot = Path(subprocess.check_output(["go", "env", "GOROOT"], text=True).strip())
        package.write(goroot / "LICENSE", "notices/Go.txt")
        package.writestr("notices/components.json", json.dumps(notice, indent=2))
    digest = hashlib.sha256(python.read_bytes())
    digest.update(bundle.read_bytes())
    flags += f" -X main.digest={digest.hexdigest()} -X main.version={VERSION}"
    target = output / f"OEA-Setup-{VERSION}-{suffix}"
    compile_program(stage, target, ["main.go", platform_go], flags, entries)
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("wheel", "work", "output"):
        parser.add_argument("--" + field, required=True, type=Path)
    args = parser.parse_args()
    build(args.wheel.resolve(), args.work.resolve(), args.output.resolve())

"""Exercise the installed desktop entry, login, reuse and offline upgrade in an isolated home."""
import argparse
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import re
import shlex
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from zipfile import ZipFile


WINDOWS = os.name == "nt"
ROOT = Path(__file__).resolve().parents[2]


def wait_for(check, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.25)
    raise TimeoutError("Desktop activation did not finish")


def verify_ticket(capture, origin):
    wait_for(lambda: capture.exists() and capture.stat().st_size)
    url = urllib.parse.urlsplit(capture.read_text(encoding="utf-8"))
    assert url.scheme + "://" + url.netloc == origin
    ticket, = urllib.parse.parse_qs(url.fragment)["oea-login"]
    capture.unlink()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    request = urllib.request.Request(origin + "/api/browser-login/redeem",
                                     data=json.dumps({"ticket": ticket}).encode(),
                                     headers={"Content-Type": "application/json"})
    with opener.open(request, timeout=10) as response:
        assert json.load(response)["result"]["authenticated"]
    with opener.open(origin + "/api/protocol", timeout=10) as response:
        assert json.load(response)["protocol_version"] == "9.0"
    try:
        opener.open(request, timeout=10)
    except urllib.error.HTTPError as exc:
        assert exc.code == 403
    else:
        raise AssertionError("A sign-in link worked twice")
    return ticket


def verify_entry(home, desktop, menu, python):
    if WINDOWS:
        path = desktop / "OEA (2).lnk"
        subprocess.run([python, "-I", "-B", "-X", "utf8", "-c", """
from pathlib import Path
import sys
from win32com.shell import shell
import pythoncom
home, path = map(Path, sys.argv[1:])
link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
assert Path(link.GetPath(shell.SLGP_RAWPATH)[0]) == home / 'bin/OEA-Workbench.exe'
assert Path(link.GetIconLocation()[0]) == home / 'bin/oea.ico'
assert Path(link.GetWorkingDirectory()) == home
from PIL import Image
assert (256,256) in Image.open(home / 'bin/oea.ico').ico.sizes()
""", home, path], check=True)
        return home / "bin/OEA-Workbench.exe"
    path = desktop / "OEA (2).desktop"
    body = path.read_text(encoding="utf-8")
    assert (menu / "applications/OEA.desktop").read_text(encoding="utf-8") == body
    assert "Terminal=false" in body and f"Icon={home}/bin/oea.png" in body and os.access(path, os.X_OK)
    target, = shlex.split(next(line[5:] for line in body.splitlines() if line.startswith("Exec=")))
    assert Path(target) == home / "bin/OEA-Workbench"
    return Path(target)


def check(setup, wheel, root):
    if root.is_relative_to(ROOT):
        raise ValueError("Use an external test root")
    root.mkdir(parents=True, exist_ok=False)
    home, desktop, menu = root / "OEA 测试", root / "Test Desktop", root / "menu"
    capture = root / "browser"
    stub = root / "capture.py"
    stub.write_text("import sys,pathlib;pathlib.Path(sys.argv[1]).write_text(sys.argv[2],encoding='utf-8')",encoding="utf-8")
    browser = f'"{Path(sys.executable).as_posix()}" -B "{stub.as_posix()}" "{capture.as_posix()}" %s'
    env = dict(os.environ, OEA_HOME=str(home), XDG_DATA_HOME=str(menu), BROWSER=browser,
               PIP_NO_INDEX="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
               OEA_DESKTOP_UPDATES="0")
    env.pop("PYTHONPATH", None)
    desktop.mkdir()
    other = desktop / ("OEA.lnk" if WINDOWS else "OEA.desktop")
    other.write_bytes(b"unrelated")
    python = home / ("runtime/Scripts/python.exe" if WINDOWS else "runtime/bin/python")
    command = home / ("bin/oea.exe" if WINDOWS else "bin/oea")
    def install(*flags, reject=False):
        p = subprocess.run([setup, "--no-start", "--desktop-dir", desktop, *flags], env=env,
                           cwd=root, timeout=420, capture_output=True)
        if bool(p.returncode) != reject:
            raise RuntimeError((p.stdout + p.stderr).decode("utf-8", "replace")[-2000:])
        return p.stderr

    def registry(root):
        import winreg
        suffix = hashlib.sha256(os.fsencode(str(root).casefold())).hexdigest()[:20]
        snapshot = {}
        for kind in ("Path", "App"):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"Software\\OEA-Test-{kind}-{suffix}") as key:
                    snapshot[kind] = {k: v for k, v, _ in (winreg.EnumValue(key, i) for i in range(winreg.QueryInfoKey(key)[1]))}
            except FileNotFoundError:
                continue
        return snapshot

    def uninstall(directory, *flags):
        env["OEA_HOME"] = str(directory)
        binary = directory / "bin" / ("OEA-Uninstall.exe" if WINDOWS else "OEA-Uninstall")
        assert binary.is_file()
        subprocess.run([binary, *flags], env=env, cwd=root, timeout=120, check=True)
        wait_for(lambda: not (directory / "runtime").exists() and not binary.exists()
                 and not (directory / "setup.lock").exists(), seconds=120)
        if WINDOWS:
            assert not registry(directory)

    install()
    if WINDOWS:
        installed = registry(home)
        assert installed["App"]["InstallLocation"] == str(home)
        assert installed["App"]["UninstallString"] == f'"{home / "bin" / "OEA-Uninstall.exe"}"'
        assert installed["Path"]["Path"].split(";").count(str(home / "bin")) == 1
    else:
        assert "OEA-Uninstall" in (menu / "applications/Uninstall OEA.desktop").read_text(encoding="utf-8")
    version = subprocess.check_output([command,"--version"],cwd=root,env=env,text=True).strip()
    assert version == wheel.name.split("-")[1]
    paths = json.loads(subprocess.check_output([command, "paths"],cwd=root,env=env))
    data = home / "data"
    assert Path(paths["data"]) == data and not (data / "oea.sqlite").exists()
    site = Path(subprocess.check_output([python, "-I", "-B", "-X", "utf8", "-c",
        "import sysconfig;print(sysconfig.get_path('purelib'))"],env=env,text=True,encoding="utf-8").strip())
    with ZipFile(wheel) as package:
        for name in package.namelist():
            if name.startswith(("oea/","oea-integrations/")) and not name.endswith("/"):
                assert (site / name).read_bytes() == package.read(name), name
    assert other.read_bytes() == b"unrelated"
    launch = verify_entry(home, desktop, menu, python)
    print("Verified private runtime, exact wheel contents, icon and dedicated desktop entry.", flush=True)
    data.mkdir(exist_ok=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        origin = "http://127.0.0.1:" + str(sock.getsockname()[1])
    (data / "client.json").write_text(json.dumps({"url":origin,"protocol_version":"9.0"}),encoding="utf-8")
    (data / "client-token").write_text(os.urandom(32).hex(),encoding="utf-8")
    original = subprocess.Popen([launch],cwd=root,env=env)
    try:
        first = verify_ticket(capture, origin)
        subprocess.run([launch],cwd=root,env=env,check=True,timeout=60)
        assert first != verify_ticket(capture, origin)
        assert original.poll() is None
        assert b"Close OEA" in install(reject=True)
        print("Verified two one-time sign-ins, single Host and active update refusal.",flush=True)
    finally:
        if original.poll() is None:
            subprocess.run([launch, "--stop"],cwd=root,env=env,timeout=45,check=True)
            original.wait(timeout=45)
    assert original.returncode == 0
    with closing(sqlite3.connect(data / "oea.sqlite")) as db:
        db.execute("INSERT INTO metadata VALUES('setup_test','preserve')")
        db.commit()
    install()
    with closing(sqlite3.connect(data / "oea.sqlite")) as db:
        assert db.execute("SELECT value FROM metadata WHERE key='setup_test'").fetchone() == ("preserve",)
    assert verify_entry(home,desktop,menu,python) == launch
    assert len(list(desktop.glob("OEA*"))) == 2
    print("Verified desktop exit, stopped upgrade and retained data.",flush=True)

    before_entries = {p: p.read_bytes() for folder in (desktop, menu)
                      for p in folder.rglob("*") if p.is_file()}
    before_receipt = (home / "runtime/installation.json").read_bytes()
    with closing(sqlite3.connect(data / "oea.sqlite")) as db:
        db.execute("UPDATE metadata SET value='19' WHERE key='schema_revision'")
        db.commit()
    # The offline converter rejects the mismatched checksum after shell changes.
    assert b"upgrade" in install("--upgrade-state", reject=True).lower()
    assert before_receipt == (home / "runtime/installation.json").read_bytes()
    assert before_entries == {p: p.read_bytes() for folder in (desktop, menu)
                              for p in folder.rglob("*") if p.is_file()}
    if WINDOWS:
        assert registry(home) == installed
    with closing(sqlite3.connect(data / "oea.sqlite")) as db:
        db.execute("UPDATE metadata SET value='21' WHERE key='schema_revision'")
        db.commit()
    uninstall(home, "--keep-data")
    assert other.read_bytes() == b"unrelated" and not command.exists()
    assert [p for p in desktop.rglob("*") if p.is_file()] == [other]
    assert not [p for p in menu.rglob("*") if p.is_file()]
    with closing(sqlite3.connect(data / "oea.sqlite")) as db:
        assert db.execute("SELECT value FROM metadata WHERE key='setup_test'").fetchone() == ("preserve",)
    print("Verified late failure rollback and uninstall with retained state.", flush=True)

    # Simulate a stopped schema-19 installation using its original table definitions.
    legacy = root / "previous"
    state = legacy / "data"
    state.mkdir(parents=True)
    env["OEA_HOME"] = str(legacy)
    env["XDG_DATA_HOME"] = str(legacy / "menu")
    desktop = legacy / "desktop"
    with ZipFile(wheel) as package:
        sql = package.read("oea/storage/schema-v9.sql").decode("utf-8").split(
            "ALTER TABLE provider_conversations ADD COLUMN launch_mode", 1)[0]
        previous = re.search(r'SCHEMA_19 = "([a-f0-9]+)"',
                             package.read("oea/migration/peers.py").decode("utf-8"))[1]
    database = state / "oea.sqlite"
    with closing(sqlite3.connect(database)) as db:
        db.executescript(sql)
        db.executemany("INSERT INTO metadata VALUES(?,?)", [
            ("protocol_version", "9.0"), ("schema_revision", "19"), ("schema_sha256", previous)])
        db.commit()
    before = hashlib.sha256(database.read_bytes()).digest()
    assert b"--upgrade-state" in install(reject=True)
    assert hashlib.sha256(database.read_bytes()).digest() == before and not (legacy / "runtime").exists()
    with closing(sqlite3.connect(database)) as db:
        db.execute("UPDATE metadata SET value='invalid' WHERE key='schema_sha256'")
        db.commit()
    assert b"upgrade" in install("--upgrade-state", reject=True).lower()
    assert not (legacy / "runtime").exists()
    assert not [p for folder in (desktop, legacy / "menu") for p in folder.rglob("*") if p.is_file()]
    if WINDOWS:
        assert not registry(legacy)
    with closing(sqlite3.connect(database)) as db:
        db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", (previous,))
        db.commit()
    before = hashlib.sha256(database.read_bytes()).digest()
    install("--upgrade-state")
    saved, = (legacy / "backups").glob("setup-*/data/oea.sqlite")
    assert hashlib.sha256(saved.read_bytes()).digest() == before
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT value FROM metadata WHERE key='schema_revision'").fetchone() == ("21",)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    print("Verified declined upgrade, original backup and offline conversion.", flush=True)
    retained = legacy / "keep.txt"
    retained.write_text("unrelated", encoding="utf-8")
    uninstall(legacy, "--delete-data", "--confirm-delete-data")
    assert not state.exists() and saved.exists() and retained.read_text(encoding="utf-8") == "unrelated"
    print("Verified confirmed data removal while retaining backups and unrelated files.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("setup", "wheel", "work"):
        parser.add_argument("--" + field, type=Path, required=True)
    args = parser.parse_args()
    check(args.setup.resolve(), args.wheel.resolve(), args.work.resolve())

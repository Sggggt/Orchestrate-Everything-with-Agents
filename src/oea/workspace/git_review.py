"""Project-owned, read-only Git review. Only the native file worker opens the repository."""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from oea.contracts.errors import RuntimeFault, require
from oea.workspace.environment import ExecutionEnvironment, WorkspacePaths, toolchains
from oea.workspace.paths import safe_child

SECTIONS = ("staged", "unstaged", "untracked")
PATCH_LIMIT = 192 * 1024
FILE_LIMIT = 2 * 1024 * 1024
LIST_LIMIT = 1024
FRAME_LIMIT = 384 * 1024


def relative(name):
    return (isinstance(name, str) and 0 < len(name) <= 4096 and "\0" not in name and not Path(name).anchor
            and (os.name != "nt" or "\\" not in name and ":" not in name)
            and all(part.lower() not in {"", ".", "..", ".git"} for part in name.split("/")))


async def review(host, project_id, section, path):
    from oea.contracts.configuration import ProjectWorkspace, Workspace
    from oea.interfaces.registry import provider_thread
    from oea.storage.persistence import one

    require(not provider_thread.get(), "PERMISSION_DENIED", "Git review is a project management operation")
    require(section is None and path is None or section in SECTIONS and relative(path),
            "INVALID_REQUEST", "Select a file in the current Git changes")

    def current(db):
        host.assert_project_available(project_id)
        row = one(db, "SELECT folder,workspace_json,revision,created_at FROM projects WHERE id=? AND archived=0", (project_id,))
        require(row, "NOT_FOUND", "Project unavailable")
        return row

    project = await host.store.call(current)
    if not project["folder"]:
        return {"state": "no_folder"}
    directory = Path(project["folder"])
    defaults = ProjectWorkspace.model_validate_json(project["workspace_json"])
    git = toolchains(os.environ.get("PATH", ""), ())[1]["git"]
    if not git:
        return {"state": "no_git"}
    git = Path(git).resolve()
    require(not git.is_relative_to(directory) and (os.name != "nt" or git.suffix.lower() == ".exe"),
            "PERMISSION_DENIED", "Use Git installed outside the project")
    runtime = git.parent
    if os.name == "nt" and runtime.name.lower() in {"cmd", "bin"} and (runtime.parent / "mingw64").is_dir():
        runtime = runtime.parent
    settings = Workspace(project=directory, references=(runtime,), read_scope="configured", write_scope="configured",
                         denied_directories=defaults.denied_directories, network="deny", environment_mode="isolated",
                         sandbox="native", command_timeout_seconds=30)
    parent = safe_child(host.root, "workspaces")
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="review-", dir=parent) as scratch:
        identity = Path(scratch).name
        paths = WorkspacePaths.for_instance(settings, identity, "review", host.root)
        require(paths.project_dir == directory, "WORKSPACE_UNSAFE", "Project directory changed")
        paths = host.protect_workspace(paths, identity)
        paths.authorize_target(directory)
        paths.authorize_target(git)
        environment = ExecutionEnvironment(paths, settings)
        result = await environment.observe_files({"operation": "git_review", "git": str(git),
                                                  "section": section, "path": path})
    require(await host.store.call(current) == project, "REVISION_CONFLICT", "Project settings changed during review")
    return result


class Repository:
    def __init__(self, paths, executable):
        self.paths = paths
        self.root = paths.project_dir
        self.metadata = self.root / ".git"
        self.shadow = paths.work_dir / "review.git"
        self.git = [executable, "--no-pager", "--literal-pathspecs", "-c", "core.bigFileThreshold=2m"]
        self.env = dict(os.environ, GIT_DIR=str(self.shadow), GIT_WORK_TREE=str(self.root),
                        GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_ATTR_NOSYSTEM="1", GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
                        GIT_TERMINAL_PROMPT="0", LC_ALL="C")

    def command(self, *args, limit=2 * 1024 * 1024, accept=(0,)):
        with subprocess.Popen([*self.git, *args], env=self.env, cwd=self.paths.work_dir,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0) as process:
            output = process.stdout.read(limit + 1)
            if len(output) > limit:
                process.kill()
                raise RuntimeFault("GIT_REVIEW_TOO_LARGE", "Too many Git changes to display")
            require(process.wait() in accept, "GIT_REVIEW_FAILED", "Git could not read the project changes")
            return output

    def checked(self, path):
        require(self.paths.resolve(str(path)) == path, "PERMISSION_DENIED", "Linked paths are unavailable")
        return path

    def head(self):
        def read(file):
            with self.paths.open_read(str(self.checked(file))) as stream:
                return stream.readline(4096).strip()

        revision = read(self.metadata / "HEAD")
        branch = None
        if revision.startswith(b"ref: refs/heads/"):
            ref = revision[5:]
            require(relative(ref.decode()), "GIT_REVIEW_FAILED", "Invalid branch reference")
            branch = ref[11:].decode()
            loose = self.checked(self.metadata / ref.decode())
            packed = self.checked(self.metadata / "packed-refs")
            if loose.is_file():
                revision = read(loose)
            elif packed.is_file():
                with self.paths.open_read(str(packed)) as stream:
                    while line := stream.readline(4096):
                        value, _, name = line.rstrip().partition(b" ")
                        if name == ref:
                            revision = value
                            break
        if revision.startswith(b"ref: "):
            require(branch, "GIT_REVIEW_FAILED", "Unsupported branch reference")
            revision = b"ref: refs/heads/unborn"
        else:
            require(re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", revision), "GIT_REVIEW_FAILED", "Invalid Git revision")
        (self.shadow / "HEAD").write_bytes(revision + b"\n")
        return branch

    def prepare(self):
        # Keep the actual repository config, includes, hooks, filters, fsmonitor and
        # external diff programs out of Git's execution context. Only scalar settings
        # affecting comparisons are carried into the private, disposable Git directory.
        self.shadow.mkdir()
        (self.shadow / "refs").mkdir()
        self.env.update(GIT_OBJECT_DIRECTORY=str(self.checked(self.metadata / "objects")),
                        GIT_INDEX_FILE=str(self.checked(self.metadata / "index")))
        branch = self.head()
        config = self.checked(self.metadata / "config")
        settings = {}
        if config.is_file():
            values = self.command("config", "--no-includes", "--file", str(config), "-z", "--get-regexp",
                                  r"^(core\.(autocrlf|ignorecase|filemode|symlinks)|extensions\.objectformat)$",
                                  limit=8192, accept=(0, 1))
            for record in values.split(b"\0")[:-1]:
                key, _, value = record.decode().partition("\n")
                if key == "extensions.objectformat" and value == "sha256":
                    (self.shadow / "config").write_bytes(b"[core]\nrepositoryformatversion=1\n[extensions]\nobjectformat=sha256\n")
                elif key.startswith("core.") and value.lower() in {"true", "false", "input", "1", "0"}:
                    settings[key] = value
        if os.name == "nt" and "core.autocrlf" not in settings:
            # Git for Windows commonly normalizes CRLF at installation level.
            value = self.command("config", "--no-includes", "--system", "--get", "core.autocrlf",
                                 accept=(0, 1), limit=128).strip()
            if value.lower() in {b"true", b"input", b"1"}:
                settings["core.autocrlf"] = value.decode()
        for key, value in settings.items():
            self.git.extend(("-c", key + "=" + value))
        exclude = self.checked(self.metadata / "info/exclude")
        if exclude.is_file():
            self.git.extend(("-c", "core.excludesFile=" + str(exclude)))
        return branch

    def permitted(self, name):
        if not relative(name):
            return False
        try:
            self.checked(self.root / name)
            return True
        except (OSError, RuntimeFault):
            return False

    @staticmethod
    def diff_args(section):
        options = ("--cached", "--find-renames", "-l200") if section == "staged" else ("--no-renames",)
        return ("diff", "--no-color", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all",
                "--ita-invisible-in-index", *options)

    def entries(self, section, selected):
        # The detail path must still be an actual change. In particular, never
        # turn a stale untracked-file request into a general project file read.
        scope = ("--", selected) if selected and section != "staged" else ()
        if section == "untracked":
            data = self.command("ls-files", "--others", "--exclude-standard", "-z", *scope)
            for name in data.split(b"\0")[:-1]:
                yield {"path": name.decode(), "status": "?"}
            return
        data = self.command(*self.diff_args(section), "--raw", "-z",
                            "--no-abbrev" if selected else "--numstat", *scope)
        records = iter(data.split(b"\0"))
        items = {}
        for item in records:
            if not item:
                break
            if item.startswith(b":"):
                status = item.rsplit(b" ", 1)[1][:1].decode()
                old = next(records).decode() if status == "R" else None
                name = next(records).decode()
                if name not in items:
                    items[name] = {"path": name, "status": status}
                    if name == selected:
                        items[name]["objects"] = [v.decode() for v in item.split()[2:4] if v.strip(b"0")]
                    if old:
                        items[name]["from"] = old
            else:
                plus, minus, name = item.split(b"\t", 2)
                if not name:  # numstat -z emits a separate source and destination for renames.
                    next(records)
                    name = next(records)
                entry = items.get(name.decode())
                if entry and plus.isdigit() and minus.isdigit():
                    entry.update(added=int(plus), deleted=int(minus))
        yield from items.values()

    def patch(self, section, entry):
        name = entry["path"]
        file = self.root / name
        if entry["status"] == "U":
            return {"state": "conflict"}
        if section != "staged" and file.is_file() and file.stat().st_size > FILE_LIMIT:
            return {"state": "large"}
        if section == "untracked":
            with self.paths.open_read(str(file)) as stream:
                data = stream.read(PATCH_LIMIT + 1)
            if b"\0" in data:
                return {"state": "binary"}
            if not data:
                return {"state": "empty"}
            if len(data) > PATCH_LIMIT or data.count(b"\n") > 3000:
                return {"state": "large"}
            lines = data.removesuffix(b"\n").split(b"\n")
            patch = b"@@ -0,0 +1,%d @@\n" % len(lines) + b"".join(b"+" + line + b"\n" for line in lines)
            if not data.endswith(b"\n"):
                patch += b"\\ No newline at end of file\n"
        else:
            paths = (entry["from"], name) if "from" in entry else (name,)
            try:
                data = self.command(*self.diff_args(section), "--unified=3", "--", *paths, limit=PATCH_LIMIT)
            except RuntimeFault as error:
                if error.code == "GIT_REVIEW_TOO_LARGE":
                    return {"state": "large"}
                raise
            start = data.find(b"\n@@ ")
            if start < 0:
                if b"\nBinary files " in data:
                    # Git treats blobs above core.bigFileThreshold as binary.
                    if any(int(self.command("cat-file", "-s", oid)) > FILE_LIMIT for oid in entry["objects"]):
                        return {"state": "large"}
                    return {"state": "binary"}
                return {"state": "metadata" if data else "changed"}
            patch = data[start + 1:]
        if len(patch) > PATCH_LIMIT or patch.count(b"\n") > 3000:
            return {"state": "large"}
        try:
            text = patch.decode("utf-8")
        except UnicodeDecodeError:
            return {"state": "binary"}
        if len(json.dumps(text, ensure_ascii=False).encode()) > FRAME_LIMIT:
            return {"state": "large"}
        return {"state": "ready", "patch": text}


def inspect_changes(request, paths):
    repo = Repository(paths, request["git"])
    selected = request["path"]
    try:
        if not repo.checked(repo.metadata).is_dir():
            return {"state": "not_git"}
        branch = repo.prepare()
        entries, size = [], 0
        for section in ([request["section"]] if selected else SECTIONS):
            for entry in repo.entries(section, selected):
                if selected and entry["path"] != selected:
                    continue
                if not repo.permitted(entry["path"]) or "from" in entry and not repo.permitted(entry["from"]):
                    continue
                if selected:
                    return repo.patch(section, entry)
                entry["section"] = section
                size += len(json.dumps(entry, ensure_ascii=False).encode()) + 1
                if size > FRAME_LIMIT or len(entries) >= LIST_LIMIT:
                    return {"state": "ready", "branch": branch, "items": entries, "truncated": True}
                entries.append(entry)
        if selected:
            return {"state": "changed"}
        return {"state": "ready", "branch": branch, "items": entries, "truncated": False}
    except (OSError, UnicodeError):
        raise RuntimeFault("GIT_REVIEW_FAILED", "Git could not read the project changes") from None

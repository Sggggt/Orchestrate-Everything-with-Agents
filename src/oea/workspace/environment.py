"""Resolved filesystem grants and one effective local execution environment."""

from __future__ import annotations

import os
import stat
import sys
import shutil
import hashlib
import json
import asyncio
import subprocess
from functools import lru_cache
from dataclasses import dataclass, field, replace
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from oea.contracts.errors import RuntimeFault, require
from oea.workspace.paths import safe_child, directory_intersection

if TYPE_CHECKING:
    from oea.contracts.configuration import Workspace


BASE_ENV = frozenset("PATH SYSTEMROOT SYSTEMDRIVE WINDIR COMSPEC PATHEXT LANG LC_ALL".split())
HOST_DEVELOPMENT_ENV = BASE_ENV | frozenset("HOME USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA PROGRAMFILES PROGRAMFILES(X86) PROGRAMDATA COMMONPROGRAMFILES COMMONPROGRAMFILES(X86) JAVA_HOME JDK_HOME GOROOT GOPATH GOTOOLCHAIN RUSTUP_HOME CARGO_HOME DOTNET_ROOT DOTNET_ROOT(X86) VIRTUAL_ENV CONDA_PREFIX CONDA_DEFAULT_ENV PYENV_ROOT NVM_DIR NVM_HOME NVM_SYMLINK VOLTA_HOME PNPM_HOME BUN_INSTALL SDKMAN_DIR ANDROID_HOME ANDROID_SDK_ROOT FLUTTER_ROOT DART_SDK VCINSTALLDIR VSINSTALLDIR VCTOOLSINSTALLDIR WINDOWSSDKDIR WINDOWSSDKVERSION INCLUDE LIB LIBPATH PKG_CONFIG_PATH CMAKE_PREFIX_PATH CC CXX AR LD HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY SSL_CERT_FILE SSL_CERT_DIR REQUESTS_CA_BUNDLE CURL_CA_BUNDLE TZ TERM COLORTERM PSModulePath PYTHONPATH PYTHONHOME NODE_PATH LD_LIBRARY_PATH DYLD_LIBRARY_PATH DYLD_FALLBACK_LIBRARY_PATH LIBRARY_PATH CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH OBJC_INCLUDE_PATH".upper().split())


@lru_cache(maxsize=1)
def host_read_roots():
    """Local filesystem roots, without traversing directories or discovering tools."""
    if os.name != "nt":
        return (Path("/"),)
    import ctypes
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return tuple(Path(chr(65 + index) + ":\\") for index in range(26) if mask & (1 << index))


@lru_cache(maxsize=1)
def linux_host_mounts():
    # A later bind of / would hide MXC's private proc/dev namespaces. Only
    # enumerate root entries once; never traverse the host filesystem.
    # MXC can delegate only readable entries; directories also need traversal.
    return tuple(path for path in Path("/").iterdir()
                 if path.name not in {"proc", "dev", "sys"}
                 and os.access(path, os.R_OK | (os.X_OK if path.is_dir() else 0)))


def worker_error(error, exit_code):
    try:
        detail = json.loads(error)
    except (ValueError, UnicodeDecodeError):
        return RuntimeFault("FILE_WORKER_FAILED", "File workload failed before returning its result",
                            details={"exit_code": exit_code, "stderr": error.decode("utf-8", errors="replace")[:8192]})
    return RuntimeFault(detail["code"], detail["safe_message"], details={"exit_code": exit_code})


@lru_cache(maxsize=16)
def toolchains(search_path, shell):
    """Discover a fixed set of development programs once per configured PATH."""
    # Empty/relative PATH entries must not turn an Agent's cwd into a host runtime grant.
    search_path = os.pathsep.join(value for value in search_path.split(os.pathsep) if value and Path(value).is_absolute())
    programs = {name: shutil.which(name, path=search_path) for name in ("git", "rg", "node", "pwsh")}
    programs["python"] = sys.executable
    if shell:
        programs["shell"] = shutil.which(shell[0], path=search_path)
    roots = []
    home = Path.home().resolve()
    for path in programs.values():
        if not path:
            continue
        directory = Path(path).resolve().parent
        if os.name == "nt" and directory.name.lower() in {"cmd", "bin"} and (directory.parent / "mingw64").is_dir():
            directory = directory.parent  # Git for Windows keeps its DLLs beside cmd/bin.
        if directory != home and directory != Path(directory.anchor):
            roots.append(str(directory))
    return tuple(dict.fromkeys(roots)), programs


@lru_cache(maxsize=256)
def windows_profile_directory(directory):
    """Keep Win32 application profile paths short without changing their owner."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    short_path = kernel.GetShortPathNameW
    short_path.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    short_path.restype = wintypes.DWORD
    size = short_path(directory, None, 0)
    require(size, "WORKSPACE_UNAVAILABLE", "Windows private profile directory could not be resolved",
            details={"win32_error": ctypes.get_last_error()})
    value = ctypes.create_unicode_buffer(size)
    written = short_path(directory, value, size)
    require(0 < written < size, "WORKSPACE_UNAVAILABLE", "Windows private profile directory changed during preparation")
    return value.value


@dataclass(frozen=True)
class WorkspacePaths:
    project_dir: Path | None
    work_dir: Path
    output_dir: Path
    reference_dirs: tuple[Path, ...] = ()
    writable_project_dirs: tuple[Path, ...] = ()
    writable_directories: tuple[Path, ...] = ()
    host_state_dir: Path | None = None
    temp_dir: Path | None = None
    input_dirs: tuple[Path, ...] = ()
    readable_roots: tuple[Path, ...] = ()
    denied_directories: tuple[Path, ...] = ()
    private_directories: tuple[Path, ...] = ()
    protected_storage_roots: tuple[Path, ...] = ()
    storage_work_roots: tuple[Path, ...] = ()
    native_scope: object = field(default=None, compare=False, repr=False)

    @classmethod
    def for_instance(cls, settings: Workspace, instance_id, run_id, state_dir, *, binding=None, scope=None):
        project = settings.project.expanduser().resolve() if settings.project else None
        state = Path(state_dir).resolve()
        if project:
            require(project.is_dir(), "WORKSPACE_UNAVAILABLE",
                    "Restore the project directory or select an accessible folder in project settings.",
                    details={"path": str(project)})
            require(not state.is_relative_to(project) and not project.is_relative_to(state),
                    "PERMISSION_DENIED", "Project cannot expose host state")
        temporary, inputs = None, ()
        if scope is not None and scope.source == "application":
            from oea.applications.execution import instance_directory
            require(project is None and settings.work is None, "PERMISSION_DENIED", "Application workspace must use its managed binding")
            directory = instance_directory(state, scope, instance_id)
            work = safe_child(directory, "work")
            require(os.name != "nt" or len(str(work).encode("utf-16-le")) // 2 < 259,
                    "WORKSPACE_PATH_TOO_LONG", "Windows application work directory exceeds MAX_PATH; choose a shorter state directory")
            temporary = safe_child(directory, "temp")
            inputs = (safe_child(directory.parent.parent, "inputs"),)
            require(not binding or not binding.get("work_dir") or Path(binding["work_dir"]) == work,
                    "PERMISSION_DENIED", "Application workspace binding does not match its ownership")
        else:
            from oea.workspace.lifecycle import managed_paths
            work, temporary = managed_paths(state, instance_id, workflow=scope is not None and scope.source == "workflow")
            if binding and binding.get("work_dir") and Path(binding["work_dir"]) != work:
                require(not Path(binding["work_dir"]).exists(), "WORKSPACE_MIGRATION_REQUIRED",
                        "Stop the Host and run oea migrate-workspaces to retain the existing private files.")
        output = safe_child(work, "outputs/" + run_id)
        write_scope = settings.write_scope or "configured"
        writable = []
        if write_scope == "project":
            require(project is not None, "WORKSPACE_UNAVAILABLE", "Project write access requires a project directory")
            writable.append(project)
        for relative in settings.writable_project_paths if write_scope == "configured" else ():
            require(project is not None, "INVALID_REQUEST", "Project write grants need a project")
            path = (project / relative).resolve()
            require(path.is_relative_to(project) and path != project, "PERMISSION_DENIED", "Choose a project subdirectory for writing")
            writable.append(path)
        references = tuple(path.expanduser().resolve() for path in settings.references)
        external = tuple(path.expanduser().resolve() for path in settings.writable_directories) if write_scope == "configured" else ()
        require(all(not path.is_relative_to(state) and not state.is_relative_to(path) for path in (*references, *external)),
                "PERMISSION_DENIED", "Explicit directories cannot expose host state")
        broad = settings.read_scope != "configured" and (scope is None or scope.source != "application")
        readable = host_read_roots() if broad else ()
        denied = tuple(path.expanduser().resolve() for path in settings.denied_directories)
        require(not any(work.is_relative_to(path) or (temporary and temporary.is_relative_to(path)) for path in denied),
                "PERMISSION_DENIED", "Denied directories cannot contain the private execution directories")
        return cls(project, work, output, references, tuple(writable), external, state, temporary, inputs, readable, denied)

    @classmethod
    def prepare(cls, settings: Workspace, instance_id, run_id, state_dir, *, binding=None, scope=None, protect=None):
        paths = cls.for_instance(settings, instance_id, run_id, state_dir, binding=binding, scope=scope)
        if protect is not None:
            paths = protect(paths)
            paths.authorize_target(paths.work_dir,write=True)
            paths.authorize_target(paths.output_dir,write=True)
            if paths.temp_dir:
                paths.authorize_target(paths.temp_dir,write=True)
        paths.materialize()
        return paths

    def materialize(self):
        self.authorize_target(self.work_dir, write=True)
        self.authorize_target(self.output_dir, write=True)
        if self.temp_dir is not None:
            self.authorize_target(self.temp_dir, write=True)
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            for directory in (*self.input_dirs, *((self.temp_dir,) if self.temp_dir else ())):
                directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise RuntimeFault("WORKSPACE_UNAVAILABLE", "Check the private workspace volume and directory permissions.",
                               details={"errno": error.errno}) from error

    def as_dict(self, *, internal=False):
        value = {"project_dir": str(self.project_dir) if self.project_dir else None, "work_dir": str(self.work_dir),
                "output_dir": str(self.output_dir), "reference_dirs": [str(path) for path in self.reference_dirs],
                "writable_project_dirs": [str(path) for path in self.writable_project_dirs],
                "writable_directories": [str(path) for path in self.writable_directories],
                "temp_dir": str(self.temp_dir) if self.temp_dir else None, "input_dirs": [str(path) for path in self.input_dirs],
                "readable_roots": list(map(str, self.readable_roots)), "denied_directories": list(map(str, self.denied_directories))}
        if internal:
            value.update(host_state_dir=str(self.host_state_dir) if self.host_state_dir else None,
                         private_directories=list(map(str, self.private_directories)),
                         protected_storage_roots=list(map(str,self.protected_storage_roots)),storage_work_roots=list(map(str,self.storage_work_roots)))
        return value

    def roots(self, *, write=False):
        roots = (self.work_dir, *self.writable_project_dirs, *self.writable_directories, *((self.temp_dir,) if self.temp_dir else ()))
        if not write:
            roots = (*roots, *self.readable_roots, *self.reference_dirs, *self.input_dirs, *((self.project_dir,) if self.project_dir else ()))
        private = (self.work_dir,*self.input_dirs,*((self.temp_dir,) if self.temp_dir else ()))
        return tuple(root for root in roots if not any(root.is_relative_to(denied) for denied in (*self.denied_directories, *self.private_directories))
                     and (not any(root.is_relative_to(storage) for storage in self.protected_storage_roots) or any(root.is_relative_to(own) for own in self.storage_work_roots)))

    def authorize_target(self, target, *, write=False):
        """Check an OS-resolved handle name without following a second pathname."""
        require(target.is_absolute(),"PERMISSION_DENIED","A resolved absolute target is required")
        require(not any(target.is_relative_to(root) for root in (*self.denied_directories, *self.private_directories)), "PERMISSION_DENIED", "Path is explicitly denied")
        if any(target.is_relative_to(root) for root in self.protected_storage_roots):
            require(any(target.is_relative_to(root) for root in self.storage_work_roots),"PERMISSION_DENIED","Registered storage is private")
        if self.host_state_dir and target.is_relative_to(self.host_state_dir):
            private = (self.work_dir, *self.input_dirs, *((self.temp_dir,) if self.temp_dir else ()))
            require(any(target.is_relative_to(root) for root in private), "PERMISSION_DENIED", "Host state is private")
        roots = self.roots(write=write)
        require(any(target.is_relative_to(root) for root in roots), "PERMISSION_DENIED", "Path is outside the granted directories")
        return roots

    def resolve(self, value, *, write=False):
        require(isinstance(value, str) and value and "\x00" not in value, "INVALID_PATH", "Path must be nonempty text")
        raw = Path(value).expanduser()
        raw = raw if raw.is_absolute() else self.work_dir / raw
        target = raw.resolve()
        roots = self.authorize_target(target,write=write)
        # Resolve links before comparing roots; reject write-through hard links
        # and reparse points at the I/O boundary, without scanning directories.
        if write:
            lexical_roots = [root for root in roots if raw.is_relative_to(root)]
            require(lexical_roots, "PERMISSION_DENIED", "Write paths must start within a granted directory")
            boundary = max(lexical_roots, key=lambda root: len(root.parts))
            for part in (raw, *raw.parents):
                if part.exists():
                    info = part.lstat()
                    require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
                            "PERMISSION_DENIED", "Writes through linked paths are not granted")
                    require(not stat.S_ISREG(info.st_mode) or info.st_nlink == 1,
                            "PERMISSION_DENIED", "Writing hard-linked files is not granted")
                if part == boundary:
                    break
        return target

    @contextmanager
    def parent(self, value, *, write=False, create=False):
        """Hold an authorized directory inode while untrusted commands can rename paths."""
        target = self.resolve(value, write=write)
        if os.name == "nt":
            # Native tools run this operation inside PSEC; trusted mode has no OS isolation.
            if create:
                target.parent.mkdir(parents=True, exist_ok=True)
            yield target, None
            return
        roots = self.roots(write=write)
        root = max((root for root in roots if target.is_relative_to(root)), key=lambda root: len(root.parts))
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in target.relative_to(root).parts[:-1]:
                if create:
                    try:
                        os.mkdir(part, dir_fd=descriptor)
                    except FileExistsError:
                        pass
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            yield target, descriptor
        finally:
            os.close(descriptor)

    @contextmanager
    def open_read(self, value):
        with self.parent(value) as (path, parent):
            if parent is None:
                with path.open("rb") as stream:
                    yield stream
            else:
                descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                with os.fdopen(descriptor, "rb") as stream:
                    require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "INVALID_PATH", "Choose a regular file")
                    yield stream


def intersect_workspace(paths, before, after):
    """A pinned workspace can retain only grants still present in its configuration."""
    current_project = after.project.expanduser().resolve() if after.project else None
    references = {path.expanduser().resolve() for path in after.references}
    writable = {(current_project / relative).resolve() for relative in after.writable_project_paths} if current_project else set()
    external = {path.expanduser().resolve() for path in after.writable_directories}
    current_writes = (current_project,) if after.write_scope == "project" and current_project else (*writable, *external) if after.write_scope != "project" else ()
    current_reads = host_read_roots() if after.read_scope != "configured" else (
        paths.work_dir, *paths.input_dirs, *((paths.temp_dir,) if paths.temp_dir else ()),
        *references, *current_writes, *((current_project,) if current_project else ()))
    readable = directory_intersection(paths.roots(), current_reads)
    paths = replace(paths,
                    readable_roots=readable,
                    denied_directories=tuple(dict.fromkeys((*paths.denied_directories, *(path.expanduser().resolve() for path in after.denied_directories)))),
                    project_dir=paths.project_dir if current_project == paths.project_dir else None,
                    reference_dirs=directory_intersection(paths.reference_dirs, references),
                    writable_project_dirs=directory_intersection(paths.writable_project_dirs, current_writes),
                    writable_directories=directory_intersection(paths.writable_directories, current_writes))
    settings = before.model_copy(update={
        "sandbox": "native" if "native" in {before.sandbox, after.sandbox} else "trusted",
        "network": "allow" if before.network == after.network == "allow" else "deny",
        "read_scope": "host" if before.read_scope != "configured" and after.read_scope != "configured" else "configured",
        "write_scope": before.write_scope if before.write_scope == after.write_scope else "configured",
        "environment_mode": "host" if before.environment_mode != "isolated" and after.environment_mode != "isolated" else "isolated",
        "shared_changes": before.shared_changes and after.shared_changes,
        "environment": {key: value for key, value in before.environment.items() if after.environment.get(key) == value},
        "shell": before.shell if before.shell == after.shell else (),
        **{field: min(getattr(before, field), getattr(after, field)) for field in
           ("command_timeout_seconds", "command_output_bytes", "command_inline_bytes")}})
    return paths, settings


@dataclass(frozen=True)
class ExecutionEnvironment:
    paths: WorkspacePaths
    settings: Workspace

    def describe(self):
        runtime_dirs, programs = self.programs()
        policy = {**self.paths.as_dict(internal=True), "sandbox": self.settings.sandbox,
                  "network": self.settings.network, "shell": self.settings.shell,
                  "environment": self.settings.environment, "environment_mode": self.settings.environment_mode, "runtime_dirs": runtime_dirs}
        policy.pop("private_directories")
        policy.pop("protected_storage_roots")
        policy["filesystem"] = self.filesystem_policy(runtime_dirs)
        return {"sandbox": self.settings.sandbox, "isolation_required": self.settings.sandbox == "native",
                "backend": ("process_container" if os.name == "nt" else "bubblewrap") if self.settings.sandbox == "native" else "trusted",
                "network": (self.settings.network or "allow") if self.settings.sandbox == "native" else "unrestricted",
                "revision": hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest(),
                "programs": programs, "runtime_dirs": runtime_dirs,
                **self.paths.as_dict()}

    def programs(self):
        roots, programs = toolchains(self.settings.environment.get("PATH", os.environ.get("PATH", "")), self.settings.shell)
        roots = tuple(dict.fromkeys((*self.runtime_dirs(), *(roots if self.settings.read_scope != "configured" else ()))))
        require(self.paths.host_state_dir is None or all(not self.paths.host_state_dir.is_relative_to(Path(root)) for root in roots),
                "PERMISSION_DENIED", "A runtime directory cannot expose the host state directory")
        return roots, programs

    def shell(self):
        if self.settings.shell:
            return self.settings.shell
        if os.name == "nt":
            _, programs = self.programs()
            program = programs["pwsh"] or str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")
            return (program, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command")
        return ("/bin/sh", "-c")

    @staticmethod
    @lru_cache(maxsize=1)
    def runtime_dirs():
        return tuple(dict.fromkeys(str(Path(path).resolve()) for path in (sys.prefix, sys.base_prefix, Path(__file__).resolve().parents[2])))

    def available(self):
        if self.settings.sandbox == "native":
            from oea.workspace.native import executable
            executable()

    def variables(self, additions=None):
        temporary = self.paths.temp_dir or self.paths.work_dir / "tmp"
        # A user can remove the active directory between tools. Recreate only
        # owned directories before launch, never a caller-supplied cwd.
        if not self.paths.output_dir.is_dir():
            safe_child(self.paths.work_dir, "outputs/" + self.paths.output_dir.name)
            self.paths.materialize()
        if temporary.is_symlink() or temporary.is_junction():
            raise RuntimeFault("WORKSPACE_UNSAFE", "Private temporary directories cannot be links")
        temporary.mkdir(exist_ok=True)
        # Win32 child-process initialization expands paths beneath APPDATA.
        # An existing DOS name keeps these expansions bounded; it names the
        # same private directory and creates no junction or extra file grant.
        profile = windows_profile_directory(str(temporary)) if os.name == "nt" and self.settings.sandbox == "native" else str(temporary)
        # Development configuration is separate from model/MCP/controller credentials.
        names = HOST_DEVELOPMENT_ENV if self.settings.environment_mode != "isolated" else BASE_ENV
        env = {key: value for key, value in os.environ.items() if key.upper() in names}
        if self.settings.environment_mode == "isolated":
            env.update(HOME=str(self.paths.work_dir), USERPROFILE=str(self.paths.work_dir), LOCALAPPDATA=profile, APPDATA=profile)
        env.update(XDG_CACHE_HOME=str(temporary / "cache"), PIP_CACHE_DIR=str(temporary / "pip-cache"),
                   npm_config_cache=str(temporary / "npm-cache"), GOCACHE=str(temporary / "go-cache"),
                   PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        if os.name == "nt" and self.settings.sandbox == "native":
            # The container may virtualize GetTempPath to a non-existent package directory.
            env["GOTMPDIR"] = str(temporary)
        env.update(self.settings.environment)
        env.update(additions or {})
        env.update(TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary),
                   OEA_PROJECT_DIR=str(self.paths.project_dir or ""), OEA_WORK_DIR=str(self.paths.work_dir),
                   OEA_OUTPUT_DIR=str(self.paths.output_dir))
        return env

    def filesystem_policy(self, runtime_dirs=None):
        runtime_dirs = runtime_dirs if runtime_dirs is not None else self.programs()[0]
        state = self.paths.host_state_dir
        protect_state = state is not None and any(state.is_relative_to(root) for root in self.paths.roots())
        # User denies cannot be overridden by more-specific positive grants.
        private = (self.paths.work_dir,*self.paths.input_dirs,*((self.paths.temp_dir,) if self.paths.temp_dir else ()))
        permitted = lambda root: not any(Path(root).is_relative_to(path) for path in (*self.paths.denied_directories, *self.paths.private_directories)) and (
            not any(Path(root).is_relative_to(path) for path in self.paths.protected_storage_roots) or any(Path(root).is_relative_to(own) for own in self.paths.storage_work_roots))
        readwrite = self.paths.roots(write=True)
        readonly = [Path(root) for root in (*runtime_dirs, *self.paths.roots()) if permitted(root) and Path(root) not in readwrite]
        if sys.platform == "linux":
            readonly = [entry for root in readonly for entry in (linux_host_mounts() if root == Path("/") else (root,))]
        automatic = tuple(root for root in (*self.paths.private_directories, *self.paths.protected_storage_roots)
                          if any(root.is_relative_to(allowed) for allowed in (*readonly, *readwrite)))
        if self.paths.native_scope is not None:
            automatic = self.paths.native_scope.physical(automatic)
        denied = (*self.paths.denied_directories, *automatic, *((state,) if protect_state else ()))
        return {"readonly": list(dict.fromkeys(map(str, readonly))),
                "readwrite": list(map(str, readwrite)),
                "denied": list(map(str, denied))}

    async def spawn(self, argv, cwd, additions=None, *, timeout=None, limit=65536, kind="command"):
        from oea.stdio.process_tree import OwnedProcessTree
        self.available()
        async def launch(environment, policy):
            env = environment.variables(additions)
            if environment.settings.sandbox == "native":
                from oea.workspace.native import spawn
                process = await spawn({"operation": "exec", "argv": list(argv), "cwd": str(cwd), **policy,
                    "environment": env, "network": environment.settings.network or "allow",
                    "timeout_ms": max(1, int((timeout or environment.settings.command_timeout_seconds) * 1000))}, limit=limit)
                return process, process
            process = await asyncio.create_subprocess_exec(*argv, cwd=cwd, env=env,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=limit,
                **({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}))
            try:
                return process, OwnedProcessTree(process)
            except BaseException:
                process.terminate()
                await process.wait()
                raise
        if self.paths.native_scope is not None:
            return await self.paths.native_scope.spawn(self, launch, kind)
        return await launch(self, self.filesystem_policy())

    async def worker(self, request):
        bootstrap = "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('oea.workspace.worker',run_name='__main__')"
        process, _ = await self.spawn([sys.executable, "-I", "-B", "-X", "utf8", "-c", bootstrap, str(Path(__file__).resolve().parents[2])], self.paths.work_dir, kind="file")
        process.stdin.write(json.dumps({**request, "paths": self.paths.as_dict(internal=True)}, ensure_ascii=False).encode() + b"\n")
        await process.stdin.drain()
        process.stdin.close()
        return process

    async def patch(self, arguments, *, baseline=None, collect=False):
        from oea.contracts.errors import RuntimeFault
        process = await self.worker({"operation": "patch", "arguments": arguments, "baseline": baseline, "collect": collect})
        output, error, _ = await asyncio.gather(process.stdout.read(), process.stderr.read(), process.wait())
        if process.returncode != 0:
            raise worker_error(error, process.returncode)
        return json.loads(output)

    async def observe_files(self, request):
        process = await self.worker(request)
        output, error, _ = await asyncio.gather(process.stdout.read(), process.stderr.read(), process.wait())
        if process.returncode != 0:
            raise worker_error(error, process.returncode)
        return json.loads(output)

    async def copy_to(self, path, destination, *, max_bytes, collect=False):
        from oea.contracts.errors import RuntimeFault
        process = await self.worker({"operation": "read", "path": str(path), "max_bytes": max_bytes,"capture_metadata":collect})
        stderr = asyncio.create_task(process.stderr.read())
        fingerprint, size = hashlib.sha256(), 0
        try:
            with destination.open("xb") as output:
                while chunk := await process.stdout.read(65536):
                    size += len(chunk)
                    require(size <= max_bytes, "FILE_TOO_LARGE", "File exceeds the publication size limit")
                    fingerprint.update(chunk)
                    output.write(chunk)
            await process.wait()
            error = await stderr
            if process.returncode != 0:
                raise worker_error(error, process.returncode)
            result = (size,fingerprint.hexdigest())
            return (*result,json.loads(error)["file_metadata"]) if collect else result
        except BaseException:
            process.close()
            await asyncio.gather(process.wait(), stderr, return_exceptions=True)
            raise

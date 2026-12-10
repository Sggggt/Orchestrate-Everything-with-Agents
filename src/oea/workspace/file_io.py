"""File observations from bytes actually read, independent of writer attribution."""

import base64
import hashlib
import os
import stat
from pathlib import Path
from functools import lru_cache

from oea.contracts.errors import require, RuntimeFault


@lru_cache(maxsize=1)
def windows_metadata_api():
    import ctypes
    from ctypes import wintypes
    class BasicInfo(ctypes.Structure):
        _fields_ = [(name, ctypes.c_longlong) for name in ("creation", "access", "write", "change")] + [("attributes", wintypes.DWORD)]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetFileInformationByHandleEx.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.GetFileInformationByHandleEx.restype = wintypes.BOOL
    kernel.CreateFileW.argtypes = (wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.GetFinalPathNameByHandleW.argtypes = (wintypes.HANDLE,wintypes.LPWSTR,wintypes.DWORD,wintypes.DWORD)
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    return kernel, BasicInfo


def change_stamp(info, *, descriptor=None, path=None):
    if os.name != "nt":
        return "posix:" + str(info.st_ctime_ns)
    if descriptor is None and path is None:
        return None  # Python's Windows st_ctime is not a reliable change stamp.
    import ctypes
    import msvcrt
    kernel, BasicInfo = windows_metadata_api()
    handle = msvcrt.get_osfhandle(descriptor) if descriptor is not None else kernel.CreateFileW(str(path),0x80,7,None,3,0x02000000,None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        value = BasicInfo()
        if not kernel.GetFileInformationByHandleEx(handle,0,ctypes.byref(value),ctypes.sizeof(value)):
            raise ctypes.WinError(ctypes.get_last_error())
        return "windows:" + str(value.change) if value.change else None
    finally:
        if descriptor is None:
            kernel.CloseHandle(handle)


def metadata(info=None, *, descriptor=None, path=None):
    return {"exists": info is not None, "identity": {"device": info.st_dev, "inode": info.st_ino} if info else None,
            "bytes": info.st_size if info else 0, "modified_ns": info.st_mtime_ns if info else None,
            "change_stamp": change_stamp(info,descriptor=descriptor,path=path) if info else None}


def windows_final_path(kernel, handle):
    import ctypes
    size = kernel.GetFinalPathNameByHandleW(handle,None,0,0)
    if not size:
        raise ctypes.WinError(ctypes.get_last_error())
    value = ctypes.create_unicode_buffer(size)
    written = kernel.GetFinalPathNameByHandleW(handle,value,size,0)
    require(0 < written < size,"SOURCE_VERSION_CHANGED","File handle name changed during observation")
    name = value.value
    if name.startswith("\\\\?\\UNC\\"):
        name = "\\\\" + name[8:]
    elif name.startswith("\\\\?\\"):
        name = name[4:]
    return Path(name)


def authorized_metadata(paths, value):
    """Read attributes only, checking the actual same handle against current R."""
    descriptor = None
    handle = None
    try:
        path = paths.resolve(value)
        if os.name == "nt":
            import ctypes
            import msvcrt
            kernel,_ = windows_metadata_api()
            handle = kernel.CreateFileW(str(path),0x80,7,None,3,0x02000000,None)
            if handle == ctypes.c_void_p(-1).value:
                error = ctypes.get_last_error()
                handle = None
                if error in {2,3}:
                    return metadata()
                raise ctypes.WinError(error)
            converted = msvcrt.open_osfhandle(handle,os.O_RDONLY)
            if converted < 0:
                raise OSError("File metadata handle could not be wrapped")
            descriptor = converted
            handle = None  # The CRT descriptor now owns exactly this handle.
            owned = msvcrt.get_osfhandle(descriptor)
            final = windows_final_path(kernel,owned)
            paths.authorize_target(final)
            info = os.fstat(descriptor)
            require(stat.S_ISREG(info.st_mode),"SOURCE_VERSION_CHANGED","Observed target is no longer a regular file")
            result = metadata(info,descriptor=descriptor)
            require(windows_final_path(kernel,owned) == final,"SOURCE_VERSION_CHANGED","File moved during metadata observation")
        else:
            with paths.parent(str(path)) as (target,parent):
                descriptor = os.open(target.name,getattr(os,"O_PATH",os.O_RDONLY) | os.O_NOFOLLOW,dir_fd=parent)
            final = Path(os.readlink("/proc/self/fd/" + str(descriptor)))
            require(not str(final).endswith(" (deleted)"),"SOURCE_VERSION_CHANGED","File was removed during metadata observation")
            paths.authorize_target(final)
            info = os.fstat(descriptor)
            require(stat.S_ISREG(info.st_mode),"SOURCE_VERSION_CHANGED","Observed target is no longer a regular file")
            result = metadata(info,descriptor=descriptor)
            require(Path(os.readlink("/proc/self/fd/" + str(descriptor))) == final,"SOURCE_VERSION_CHANGED","File moved during metadata observation")
        return result
    except FileNotFoundError:
        return metadata()
    except (OSError,RuntimeFault) as error:
        return {"observation_error":error.code if isinstance(error,RuntimeFault) else "FILE_UNAVAILABLE"}
    finally:
        if descriptor is not None:
            os.close(descriptor)
        elif handle is not None:
            windows_metadata_api()[0].CloseHandle(handle)


def metadata_batch(paths, values):
    return [authorized_metadata(paths,value) for value in values]


def observed(data, info=None, *, state=None, fingerprint=None):
    return {**(metadata(info) if state is None else state), "sha256": (fingerprint or hashlib.sha256(data).hexdigest()) if data is not None else None}


def same_revision(left, right):
    return all(left.get(key) == right.get(key) for key in ("exists", "identity", "sha256"))


def capture(before, after, previous, data, *, include_content=True):
    encoded = lambda value: base64.b64encode(value).decode("ascii") if include_content and value is not None else None
    return {"before": before, "after": after, "before_content": encoded(previous), "after_content": None if data == previous else encoded(data)}


def read_file(paths, path, *, limit):
    path = paths.resolve(path)
    try:
        with paths.open_read(str(path)) as stream:
            before = metadata(os.fstat(stream.fileno()),descriptor=stream.fileno())
            data = stream.read(limit + 1)
            require(len(data) <= limit, "FILE_TOO_LARGE", "Choose a file within the managed editing size limit")
            after = metadata(os.fstat(stream.fileno()),descriptor=stream.fileno())
            require(before == after, "SOURCE_VERSION_CHANGED", "File changed while it was being read")
    except FileNotFoundError:
        return capture(observed(None), observed(None), None, None)
    value = observed(data,state=after)
    return capture(value, value, data, data)


def digest_file(paths, path):
    """Hash only an affected active file, without retaining its full bytes."""
    path = paths.resolve(path)
    try:
        with paths.open_read(str(path)) as stream:
            before = metadata(os.fstat(stream.fileno()),descriptor=stream.fileno())
            require(before["bytes"] <= 50 * 1024 * 1024,"FILE_TOO_LARGE","Automatic changed-file hashing is limited to 50 MiB")
            digest = hashlib.sha256()
            remaining = before["bytes"]
            while remaining:
                chunk = stream.read(min(65536,remaining))
                require(chunk,"SOURCE_VERSION_CHANGED","File changed while it was being hashed")
                digest.update(chunk)
                remaining -= len(chunk)
            after = metadata(os.fstat(stream.fileno()),descriptor=stream.fileno())
            require(before == after,"SOURCE_VERSION_CHANGED","File changed while it was being hashed")
    except FileNotFoundError:
        value = observed(None)
    else:
        value = {**after,"sha256":digest.hexdigest()}
    return {"before":value,"after":value,"before_content":None,"after_content":None}

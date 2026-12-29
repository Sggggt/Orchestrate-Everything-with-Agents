"""Rasterize the product mark and set the Windows user-level execution manifest."""

from pathlib import Path
import os
import struct

from resvg_py import svg_to_bytes


MARK = Path(__file__).resolve().parents[2] / "src/oea/web/static/mark.svg"
MANIFEST = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security><requestedPrivileges>
      <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
    </requestedPrivileges></security>
  </trustInfo>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
    </windowsSettings>
  </application>
</assembly>"""


def png(size):
    return svg_to_bytes(svg_path=str(MARK), width=size, height=size, skip_system_fonts=True)


def resources(folder):
    if os.name != "nt":
        (folder / "oea.png").write_bytes(png(512))
        return {}
    images = {size: png(size) for size in (16, 24, 32, 48, 64, 128, 256)}
    header = struct.pack("<HHH", 0, 1, len(images))
    entries, group = bytearray(header), bytearray(header)
    offset = len(header) + 16 * len(images)
    result = {(24, 1): MANIFEST}
    for i, (size, image) in enumerate(images.items(), 1):
        entry = struct.pack("<BBBBHHI", size % 256, size % 256, 0, 0, 1, 32, len(image))
        entries.extend(entry + struct.pack("<I", offset))
        group.extend(entry + struct.pack("<H", i))
        offset += len(image)
        result[3, i] = image
    result[14, 1] = bytes(group)
    (folder / "oea.ico").write_bytes(bytes(entries) + b"".join(images.values()))
    return result


def apply_resources(path, entries):
    if not entries:
        return
    import ctypes as c
    kernel = c.WinDLL("kernel32", use_last_error=True)
    begin, update, finish = kernel.BeginUpdateResourceW, kernel.UpdateResourceW, kernel.EndUpdateResourceW
    begin.argtypes, begin.restype = (c.c_wchar_p, c.c_int), c.c_void_p
    update.argtypes = (c.c_void_p, c.c_void_p, c.c_void_p, c.c_ushort, c.c_char_p, c.c_uint32)
    finish.argtypes = (c.c_void_p, c.c_int)
    handle = begin(str(path), 0)
    if not handle:
        raise c.WinError(c.get_last_error())
    for (kind, index), data in entries.items():
        if not update(handle, kind, index, 0, data, len(data)):
            error = c.WinError(c.get_last_error())
            finish(handle, 1)
            raise error
    if not finish(handle, 0):
        raise c.WinError(c.get_last_error())

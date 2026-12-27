"""Moves files to the Windows Recycle Bin. Windows itself asks first if a drive has no bin."""
import ctypes,os
DELETE=3
# Undo allowed, no routine question, no error window, no progress window, but do warn before a permanent delete.
FLAGS=0x40|0x10|0x400|0x4|0x4000
class _Op(ctypes.Structure):
    _fields_=[("hwnd",ctypes.c_void_p),("func",ctypes.c_uint),("source",ctypes.c_void_p),("target",ctypes.c_void_p),("flags",ctypes.c_uint16),
              ("aborted",ctypes.c_int),("names",ctypes.c_void_p),("title",ctypes.c_wchar_p)]
def to_bin(paths):
    """The caller checks which files are really gone, so a refusal or an open file is never counted as deleted."""
    if os.name!="nt":raise OSError("The Recycle Bin is only available on Windows.")
    if not paths:return
    ole=ctypes.windll.ole32;ready=ole.CoInitialize(None)>=0
    try:
        names=ctypes.create_unicode_buffer("\0".join(map(str,paths))+"\0")
        ctypes.windll.shell32.SHFileOperationW(ctypes.byref(_Op(None,DELETE,ctypes.addressof(names),None,FLAGS,0,None,None)))
    finally:
        if ready:ole.CoUninitialize()

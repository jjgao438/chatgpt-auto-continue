"""Prevent duplicate tray/CLI instances within the Windows login session."""
import ctypes
from contextlib import contextmanager

@contextmanager
def single_instance():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel.CreateMutexW(None, False, 'Local\\ChatGPTAutoContinueSchedule')
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    already = ctypes.get_last_error() == 183
    try:
        yield not already
    finally:
        kernel.CloseHandle(handle)

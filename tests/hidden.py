"""Runs a Python script on its own hidden Windows desktop: its windows can never appear on, or take the focus from, the real
screen, and it sees none of the real screen's windows. The desktop and the process are always cleaned up."""
import ctypes
import json
import os
import shutil
import sys
import tempfile
import uuid
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.CreateDesktopW.restype = ctypes.c_void_p
user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
user32.CloseDesktop.argtypes = [ctypes.c_void_p]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD), ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
                ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


kernel32.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD,
                                    ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION)]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def run_on_hidden_desktop(script: str, timeout: int = 90) -> dict:
    """Runs `python script <result file>` on a new desktop and returns the JSON the script wrote ({} if it wrote none)."""
    return run_command(lambda result: f'"{sys.executable}" "{script}" "{result}"', os.path.dirname(script), timeout)


def run_command(make_cmdline, cwd: str, timeout: int = 90) -> dict:
    """Runs make_cmdline(result file) on a new desktop (any program; it is always cleaned up) and returns the JSON it wrote."""
    name = "SidenoteTest-" + uuid.uuid4().hex[:8]
    desktop = user32.CreateDesktopW(name, None, None, 0, 0x10000000, None)  # GENERIC_ALL
    if not desktop:
        raise OSError("CreateDesktopW failed: %d" % ctypes.get_last_error())
    result = os.path.join(tempfile.mkdtemp(prefix="sidenote-hidden-"), "result.json")
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    si.lpDesktop = "WinSta0\\" + name
    pi = PROCESS_INFORMATION()
    cmd = ctypes.create_unicode_buffer(make_cmdline(result))
    # the tests run with Qt's offscreen platform (conftest.py): the program under test must use the real windows one
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    block = ctypes.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in env.items()) + "\0")
    try:
        if not kernel32.CreateProcessW(None, cmd, None, None, False, 0x08000000 | 0x400, block, cwd, ctypes.byref(si), ctypes.byref(pi)):
            raise OSError("CreateProcessW failed: %d" % ctypes.get_last_error())
        try:
            if kernel32.WaitForSingleObject(pi.hProcess, timeout * 1000) != 0:
                kernel32.TerminateProcess(pi.hProcess, 1)
        finally:
            kernel32.CloseHandle(pi.hThread)
            kernel32.CloseHandle(pi.hProcess)
    finally:
        user32.CloseDesktop(desktop)
    try:
        if os.path.exists(result):
            with open(result, encoding="utf-8") as f:
                return json.load(f)
        return {}
    finally:
        shutil.rmtree(os.path.dirname(result), ignore_errors=True)  # (nothing is left in %TEMP%)

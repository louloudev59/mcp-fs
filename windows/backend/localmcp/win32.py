"""Appels directs à l'API Windows : objets Job, mutex et gestionnaire d'identification."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
iphlpapi = ctypes.WinDLL("iphlpapi")

CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000

ERROR_INSUFFICIENT_BUFFER = 122
ERROR_ALREADY_EXISTS = 183
ERROR_MORE_DATA = 234
ERROR_NOT_FOUND = 1168

_PROCESS_ACCESS = 0x0001 | 0x0100 | 0x0800  # TERMINATE, SET_QUOTA, SUSPEND_RESUME
_JOB_PROCESS_LIST = 3
_JOB_EXTENDED_LIMITS = 9
_KILL_ON_JOB_CLOSE = 0x2000


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def _declare(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype, function.argtypes = result, arguments
    return function


_CreateJobObject = _declare(
    kernel32, "CreateJobObjectW", wintypes.HANDLE, ctypes.c_void_p, wintypes.LPCWSTR
)
_SetJobInformation = _declare(
    kernel32, "SetInformationJobObject",
    wintypes.BOOL, wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
)
_QueryJobInformation = _declare(
    kernel32, "QueryInformationJobObject",
    wintypes.BOOL, wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
)
_AssignProcess = _declare(
    kernel32, "AssignProcessToJobObject", wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE
)
_TerminateJob = _declare(kernel32, "TerminateJobObject", wintypes.BOOL, wintypes.HANDLE, wintypes.UINT)
_OpenProcess = _declare(
    kernel32, "OpenProcess", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
)
_CloseHandle = _declare(kernel32, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
_CreateMutex = _declare(
    kernel32, "CreateMutexW", wintypes.HANDLE, ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR
)
_ResumeProcess = _declare(ntdll, "NtResumeProcess", ctypes.c_long, wintypes.HANDLE)

_CredRead = _declare(
    advapi32, "CredReadW",
    wintypes.BOOL, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
    ctypes.POINTER(ctypes.POINTER(_Credential)),
)
_CredWrite = _declare(
    advapi32, "CredWriteW", wintypes.BOOL, ctypes.POINTER(_Credential), wintypes.DWORD
)
_CredDelete = _declare(
    advapi32, "CredDeleteW", wintypes.BOOL, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD
)
_CredEnumerate = _declare(
    advapi32, "CredEnumerateW",
    wintypes.BOOL, wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(ctypes.POINTER(ctypes.POINTER(_Credential))),
)
_CredFree = _declare(advapi32, "CredFree", None, ctypes.c_void_p)

_FindWindow = _declare(user32, "FindWindowW", wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
_ShowWindow = _declare(user32, "ShowWindow", wintypes.BOOL, wintypes.HWND, ctypes.c_int)
_SetForeground = _declare(user32, "SetForegroundWindow", wintypes.BOOL, wintypes.HWND)


_GetTcpTable = _declare(
    iphlpapi, "GetExtendedTcpTable",
    wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL,
    wintypes.ULONG, ctypes.c_int, wintypes.ULONG,
)


def _last_error() -> OSError:
    return ctypes.WinError(ctypes.get_last_error())


class Job:
    """Groupe de processus. Windows tue tous ses membres dès que son dernier handle se ferme,
    donc aussi quand le gestionnaire s'interrompt brutalement."""

    def __init__(self) -> None:
        self._handle = _CreateJobObject(None, None)
        if not self._handle:
            raise _last_error()
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        if not _SetJobInformation(
            self._handle, _JOB_EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            error = _last_error()
            self.close()
            raise error

    def adopt(self, pid: int) -> None:
        """Ajoute un processus créé suspendu, puis le laisse démarrer."""
        process = _OpenProcess(_PROCESS_ACCESS, False, pid)
        if not process:
            raise _last_error()
        try:
            if not _AssignProcess(self._handle, process):
                raise _last_error()
            if status := _ResumeProcess(process):
                raise OSError(f"reprise du processus refusée (0x{status & 0xFFFFFFFF:08X})")
        finally:
            _CloseHandle(process)

    def pids(self) -> list[int]:
        if not self._handle:
            return []
        capacity = 64
        while True:

            class ProcessList(ctypes.Structure):
                _fields_ = [
                    ("assigned", wintypes.DWORD),
                    ("count", wintypes.DWORD),
                    ("ids", ctypes.c_size_t * capacity),
                ]

            found = ProcessList()
            if _QueryJobInformation(
                self._handle, _JOB_PROCESS_LIST, ctypes.byref(found), ctypes.sizeof(found), None
            ):
                return list(found.ids[: found.count])
            if ctypes.get_last_error() != ERROR_MORE_DATA:
                raise _last_error()
            capacity *= 4

    def terminate(self) -> None:
        if self._handle:
            _TerminateJob(self._handle, 1)

    def close(self) -> None:
        if self._handle:
            _CloseHandle(self._handle)
            self._handle = None


class SingleInstance:
    """Mutex nommé de la session. `acquired` est faux si un autre processus le détient."""

    def __init__(self, name: str):
        self._handle = _CreateMutex(None, False, f"Local\\{name}")
        self.acquired = bool(self._handle) and ctypes.get_last_error() != ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self._handle:
            _CloseHandle(self._handle)
            self._handle = None


def show_existing_window(title: str) -> bool:
    window = _FindWindow(None, title)
    if not window:
        return False
    _ShowWindow(window, 9)  # SW_RESTORE
    _SetForeground(window)
    return True


_GENERIC = 1
_PERSIST_LOCAL_MACHINE = 2
MAX_CREDENTIAL = 2560  # limite imposée par Windows, en octets


def read_credential(target: str) -> str | None:
    pointer = ctypes.POINTER(_Credential)()
    if not _CredRead(target, _GENERIC, 0, ctypes.byref(pointer)):
        if ctypes.get_last_error() == ERROR_NOT_FOUND:
            return None
        raise _last_error()
    try:
        credential = pointer.contents
        return ctypes.string_at(credential.CredentialBlob, credential.CredentialBlobSize).decode("utf-8")
    finally:
        _CredFree(pointer)


def write_credential(target: str, value: str) -> None:
    content = value.encode("utf-8")
    blob = (ctypes.c_ubyte * len(content)).from_buffer_copy(content)
    credential = _Credential(
        Type=_GENERIC,
        TargetName=target,
        CredentialBlobSize=len(content),
        CredentialBlob=ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte)),
        Persist=_PERSIST_LOCAL_MACHINE,
        UserName="LocalMCP Connector",
    )
    if not _CredWrite(ctypes.byref(credential), 0):
        raise _last_error()


def delete_credential(target: str) -> None:
    if not _CredDelete(target, _GENERIC, 0) and ctypes.get_last_error() != ERROR_NOT_FOUND:
        raise _last_error()



def list_credentials(prefix: str) -> list[str]:
    count, found = wintypes.DWORD(0), ctypes.POINTER(ctypes.POINTER(_Credential))()
    if not _CredEnumerate(prefix + "*", 0, ctypes.byref(count), ctypes.byref(found)):
        if ctypes.get_last_error() == ERROR_NOT_FOUND:
            return []
        raise _last_error()
    try:
        return [found[index].contents.TargetName for index in range(count.value)]
    finally:
        _CredFree(found)


_TCP_LISTENERS = 3
# Famille d'adresses, taille d'une ligne, position du port local (MIB_TCPROW et MIB_TCP6ROW).
_TCP_TABLES = ((2, 24, 8), (23, 56, 20))


def listening_ports() -> set[int]:
    """Ports TCP en écoute, lus dans la table du système sans ouvrir de connexion."""
    ports = set()
    for family, row_size, port_offset in _TCP_TABLES:
        size, status, table = wintypes.DWORD(0), ERROR_INSUFFICIENT_BUFFER, None
        for _ in range(5):  # la table peut grandir entre deux appels
            table = ctypes.create_string_buffer(max(size.value, 4))
            status = _GetTcpTable(table, ctypes.byref(size), False, family, _TCP_LISTENERS, 0)
            if status != ERROR_INSUFFICIENT_BUFFER:
                break
        if status:
            continue  # famille désactivée sur ce PC
        content = table.raw
        for index in range(int.from_bytes(content[:4], "little")):
            start = 4 + index * row_size + port_offset
            ports.add(int.from_bytes(content[start : start + 2], "big"))
    return ports

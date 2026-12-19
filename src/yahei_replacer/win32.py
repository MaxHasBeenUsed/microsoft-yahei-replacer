"""Windows platform abstraction implemented solely with stdlib winreg and ctypes."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import time
from typing import Any, Protocol
import winreg

from yahei_replacer.constants import (
    FNTCACHE_DAT_PATH,
    FONTCACHE_SERVICE_DIR,
    REG_CURRENT_VERSION,
    REG_HKCU_FONTS,
    REG_HKLM_FONTS,
    REG_SYSTEM_LINK,
    WINDOWS_FONTS_DIR,
)


def _is_yahei_font_entry(name: str, value: str) -> bool:
    n = name.lower()
    v = value.lower()
    return ("yahei" in n) or ("msyh" in n) or ("雅黑" in name) or ("msyh" in v)


class WindowsPlatform(Protocol):
    """Protocol decoupling deployment/verification logic from live Win32 calls."""

    fonts_dir: Path
    fntcache_dat: Path
    fontcache_dir: Path

    def is_admin(self) -> bool: ...
    def get_boot_session_id(self) -> str: ...
    def get_os_version(self) -> dict[str, str]: ...
    def get_hardlinks(self, path: Path) -> list[str]: ...
    def read_hklm_fonts(self) -> dict[str, str]: ...
    def read_hkcu_fonts(self) -> dict[str, str]: ...
    def set_hklm_font_value(self, name: str, value: str) -> None: ...
    def delete_hklm_font_value(self, name: str) -> None: ...
    def read_system_link(self) -> dict[str, list[str]]: ...
    def read_single_system_link(self, name: str) -> list[str] | None: ...
    def set_system_link_value(self, name: str, lines: list[str]) -> None: ...
    def system_link_value_exists(self, name: str) -> bool: ...
    def get_font_cache_service_status(self) -> str: ...
    def list_font_cache_dir(self) -> tuple[list[str] | None, bool]: ...
    def clear_font_caches(self) -> list[str]: ...
    def schedule_delete_on_reboot(self, path: Path) -> bool: ...
    def schedule_replace_on_reboot(self, src: Path, dst: Path) -> bool: ...
    def probe_dwrite_gdi(self) -> dict[str, Any]: ...


class _ServiceStatus(ctypes.Structure):
    _fields_ = [
        ("dwServiceType", wintypes.DWORD),
        ("dwCurrentState", wintypes.DWORD),
        ("dwControlsAccepted", wintypes.DWORD),
        ("dwWin32ExitCode", wintypes.DWORD),
        ("dwServiceSpecificExitCode", wintypes.DWORD),
        ("dwCheckPoint", wintypes.DWORD),
        ("dwWaitHint", wintypes.DWORD),
    ]


_SERVICE_STATE_NAMES = {
    1: "stopped",
    2: "start_pending",
    3: "stop_pending",
    4: "running",
    5: "continue_pending",
    6: "pause_pending",
    7: "paused",
}

_SC_MANAGER_CONNECT = 0x0001
_SERVICE_QUERY_STATUS = 0x0004
_SERVICE_START = 0x0010
_SERVICE_STOP = 0x0020
_SERVICE_CONTROL_STOP = 0x00000001

_HWND_BROADCAST = 0xFFFF
_WM_FONTCHANGE = 0x001D
_SMTO_ABORTIFHUNG = 0x0002

_MOVEFILE_REPLACE_EXISTING = 0x00000001
_MOVEFILE_DELAY_UNTIL_REBOOT = 0x00000004


# --- DirectWrite COM helpers (ctypes vtable dispatch) ---
class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, text: str) -> "_GUID":
        import uuid

        u = uuid.UUID(text)
        g = cls()
        g.Data1 = u.time_low
        g.Data2 = u.time_mid
        g.Data3 = u.time_hi_version
        for i, b in enumerate(u.bytes[8:]):
            g.Data4[i] = b
        return g


def _vcall(ptr: int, index: int, restype: Any, *argtypes: Any):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn_addr = vtbl[index]
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(fn_addr)


def _com_release(ptr: int) -> None:
    if ptr:
        release = _vcall(ptr, 2, wintypes.ULONG)
        release(ptr)


def _read_localized_string(strings_ptr: int) -> str:
    if not strings_ptr:
        return ""
    get_count = _vcall(strings_ptr, 3, wintypes.UINT)
    if get_count(strings_ptr) == 0:
        return ""
    find_locale = _vcall(
        strings_ptr,
        4,
        ctypes.c_int32,
        wintypes.LPCWSTR,
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(wintypes.BOOL),
    )
    idx = wintypes.UINT(0)
    exists = wintypes.BOOL(False)
    find_locale(strings_ptr, "en-us", ctypes.byref(idx), ctypes.byref(exists))
    if not exists.value:
        idx.value = 0

    get_len = _vcall(
        strings_ptr, 7, ctypes.c_int32, wintypes.UINT, ctypes.POINTER(wintypes.UINT)
    )
    length = wintypes.UINT(0)
    if get_len(strings_ptr, idx.value, ctypes.byref(length)) != 0:
        return ""

    buf = ctypes.create_unicode_buffer(length.value + 1)
    get_str = _vcall(
        strings_ptr, 8, ctypes.c_int32, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT
    )
    if get_str(strings_ptr, idx.value, buf, length.value + 1) != 0:
        return ""
    return buf.value


def _get_font_file_paths(face_ptr: int) -> list[str]:
    paths: list[str] = []
    # IDWriteFontFace::GetFiles = slot 4
    get_files = _vcall(
        face_ptr,
        4,
        ctypes.c_int32,
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(ctypes.c_void_p),
    )
    count = wintypes.UINT(0)
    if get_files(face_ptr, ctypes.byref(count), None) != 0 or count.value == 0:
        return paths

    arr = (ctypes.c_void_p * count.value)()
    if get_files(face_ptr, ctypes.byref(count), arr) != 0:
        return paths

    iid_local = _GUID.from_str("b2d9f3ec-c9fe-4a11-a2ec-d86208f7c0a2")

    for i in range(count.value):
        file_ptr = arr[i]
        if not file_ptr:
            continue
        try:
            get_ref_key = _vcall(
                file_ptr,
                3,
                ctypes.c_int32,
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.POINTER(wintypes.UINT),
            )
            get_loader = _vcall(
                file_ptr, 4, ctypes.c_int32, ctypes.POINTER(ctypes.c_void_p)
            )
            key_ptr = ctypes.c_void_p(0)
            key_size = wintypes.UINT(0)
            if get_ref_key(file_ptr, ctypes.byref(key_ptr), ctypes.byref(key_size)) != 0:
                continue

            loader_ptr = ctypes.c_void_p(0)
            if get_loader(file_ptr, ctypes.byref(loader_ptr)) != 0 or not loader_ptr.value:
                continue
            try:
                qi = _vcall(
                    loader_ptr.value,
                    0,
                    ctypes.c_int32,
                    ctypes.POINTER(_GUID),
                    ctypes.POINTER(ctypes.c_void_p),
                )
                local_ptr = ctypes.c_void_p(0)
                if qi(loader_ptr.value, ctypes.byref(iid_local), ctypes.byref(local_ptr)) == 0 and local_ptr.value:
                    try:
                        # IDWriteLocalFontFileLoader::GetFilePathLengthFromKey = slot 4
                        # IDWriteLocalFontFileLoader::GetFilePathFromKey = slot 5
                        get_plen = _vcall(
                            local_ptr.value,
                            4,
                            ctypes.c_int32,
                            ctypes.c_void_p,
                            wintypes.UINT,
                            ctypes.POINTER(wintypes.UINT),
                        )
                        get_path = _vcall(
                            local_ptr.value,
                            5,
                            ctypes.c_int32,
                            ctypes.c_void_p,
                            wintypes.UINT,
                            wintypes.LPWSTR,
                            wintypes.UINT,
                        )
                        plen = wintypes.UINT(0)
                        if get_plen(local_ptr.value, key_ptr, key_size, ctypes.byref(plen)) == 0:
                            buf = ctypes.create_unicode_buffer(plen.value + 1)
                            if get_path(local_ptr.value, key_ptr, key_size, buf, plen.value + 1) == 0:
                                paths.append(buf.value)
                    finally:
                        _com_release(local_ptr.value)
            finally:
                _com_release(loader_ptr.value)
        finally:
            _com_release(file_ptr)
    return paths


def _probe_directwrite() -> dict[str, Any]:
    dwrite = ctypes.WinDLL("dwrite")
    iid_factory2 = _GUID.from_str("0439fc60-ca44-4994-8dee-3a9af7b732ec")
    factory_ptr = ctypes.c_void_p(0)
    dwrite.DWriteCreateFactory.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    dwrite.DWriteCreateFactory.restype = ctypes.c_int32
    hr = dwrite.DWriteCreateFactory(0, ctypes.byref(iid_factory2), ctypes.byref(factory_ptr))
    if hr != 0 or not factory_ptr.value:
        return {"error": f"DWriteCreateFactory failed: 0x{hr & 0xFFFFFFFF:08X}", "families": {}}

    families_out: dict[str, list[dict[str, Any]]] = {}
    try:
        # IDWriteFactory::GetSystemFontCollection = slot 3
        get_col = _vcall(
            factory_ptr.value,
            3,
            ctypes.c_int32,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.BOOL,
        )
        col_ptr = ctypes.c_void_p(0)
        hr = get_col(factory_ptr.value, ctypes.byref(col_ptr), True)
        if hr != 0 or not col_ptr.value:
            return {"error": f"GetSystemFontCollection failed: 0x{hr & 0xFFFFFFFF:08X}", "families": {}}

        try:
            find_fam = _vcall(
                col_ptr.value,
                5,
                ctypes.c_int32,
                wintypes.LPCWSTR,
                ctypes.POINTER(wintypes.UINT),
                ctypes.POINTER(wintypes.BOOL),
            )
            get_fam = _vcall(
                col_ptr.value,
                4,
                ctypes.c_int32,
                wintypes.UINT,
                ctypes.POINTER(ctypes.c_void_p),
            )

            for fam_name in ("Microsoft YaHei", "Microsoft YaHei UI"):
                idx = wintypes.UINT(0)
                exists = wintypes.BOOL(False)
                hr = find_fam(col_ptr.value, fam_name, ctypes.byref(idx), ctypes.byref(exists))
                faces: list[dict[str, Any]] = []
                if hr == 0 and exists.value:
                    fam_ptr = ctypes.c_void_p(0)
                    if get_fam(col_ptr.value, idx.value, ctypes.byref(fam_ptr)) == 0 and fam_ptr.value:
                        try:
                            get_font_count = _vcall(fam_ptr.value, 4, wintypes.UINT)
                            get_font = _vcall(
                                fam_ptr.value,
                                5,
                                ctypes.c_int32,
                                wintypes.UINT,
                                ctypes.POINTER(ctypes.c_void_p),
                            )
                            count = get_font_count(fam_ptr.value)
                            for i in range(count):
                                font_ptr = ctypes.c_void_p(0)
                                if get_font(fam_ptr.value, i, ctypes.byref(font_ptr)) == 0 and font_ptr.value:
                                    try:
                                        weight = _vcall(font_ptr.value, 4, ctypes.c_int32)(font_ptr.value)
                                        style = _vcall(font_ptr.value, 6, ctypes.c_int32)(font_ptr.value)
                                        # DWRITE_INFORMATIONAL_STRING_VERSION_STRINGS = 2
                                        get_info = _vcall(
                                            font_ptr.value,
                                            9,
                                            ctypes.c_int32,
                                            ctypes.c_int32,
                                            ctypes.POINTER(ctypes.c_void_p),
                                            ctypes.POINTER(wintypes.BOOL),
                                        )
                                        ver_ptr = ctypes.c_void_p(0)
                                        has_ver = wintypes.BOOL(False)
                                        version = ""
                                        if (
                                            get_info(
                                                font_ptr.value,
                                                2,
                                                ctypes.byref(ver_ptr),
                                                ctypes.byref(has_ver),
                                            )
                                            == 0
                                            and has_ver.value
                                            and ver_ptr.value
                                        ):
                                            try:
                                                version = _read_localized_string(ver_ptr.value)
                                            finally:
                                                _com_release(ver_ptr.value)

                                        # IDWriteFont::CreateFontFace = slot 13
                                        create_face = _vcall(
                                            font_ptr.value,
                                            13,
                                            ctypes.c_int32,
                                            ctypes.POINTER(ctypes.c_void_p),
                                        )
                                        face_ptr = ctypes.c_void_p(0)
                                        ttc_index = -1
                                        file_paths: list[str] = []
                                        if create_face(font_ptr.value, ctypes.byref(face_ptr)) == 0 and face_ptr.value:
                                            try:
                                                # IDWriteFontFace::GetIndex = slot 5
                                                ttc_index = int(_vcall(face_ptr.value, 5, wintypes.UINT)(face_ptr.value))
                                                file_paths = _get_font_file_paths(face_ptr.value)
                                            finally:
                                                _com_release(face_ptr.value)

                                        faces.append(
                                            {
                                                "weight": int(weight),
                                                "style": int(style),
                                                "ttc_index": ttc_index,
                                                "version": version,
                                                "file_paths": file_paths,
                                            }
                                        )
                                    finally:
                                        _com_release(font_ptr.value)
                        finally:
                            _com_release(fam_ptr.value)
                families_out[fam_name] = faces
        finally:
            _com_release(col_ptr.value)
    finally:
        _com_release(factory_ptr.value)

    return {"families": families_out}


def _probe_gdi_revisions() -> list[dict[str, Any]]:
    gdi32 = ctypes.WinDLL("gdi32")
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.SelectObject.restype = ctypes.c_void_p
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.CreateFontW.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPCWSTR,
    ]
    gdi32.CreateFontW.restype = ctypes.c_void_p
    gdi32.GetFontData.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    gdi32.GetFontData.restype = wintypes.DWORD

    results: list[dict[str, Any]] = []
    hdc = gdi32.CreateCompatibleDC(None)
    if not hdc:
        return results
    try:
        head_tag = 0x64616568  # 'head' little-endian
        for family in ("Microsoft YaHei", "Microsoft YaHei UI"):
            for weight in (290, 400, 700):
                hfont = gdi32.CreateFontW(
                    -16, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 0, 0, family
                )
                if not hfont:
                    continue
                prev = gdi32.SelectObject(hdc, hfont)
                try:
                    buf = (ctypes.c_ubyte * 8)()
                    read = gdi32.GetFontData(hdc, head_tag, 0, buf, 8)
                    rev: float | None = None
                    if read == 8:
                        major = (buf[4] << 8) | buf[5]
                        minor = (buf[6] << 8) | buf[7]
                        rev = round(major + minor / 65536.0, 4)
                    results.append(
                        {
                            "family": family,
                            "requested_weight": weight,
                            "head_font_revision": rev,
                        }
                    )
                finally:
                    gdi32.SelectObject(hdc, prev)
                    gdi32.DeleteObject(hfont)
    finally:
        gdi32.DeleteDC(hdc)
    return results


class LiveWindowsPlatform:
    """Concrete Windows 11 implementation using stdlib winreg and ctypes."""

    def __init__(
        self,
        fonts_dir: Path = WINDOWS_FONTS_DIR,
        fntcache_dat: Path = FNTCACHE_DAT_PATH,
        fontcache_dir: Path = FONTCACHE_SERVICE_DIR,
    ) -> None:
        self.fonts_dir = fonts_dir
        self.fntcache_dat = fntcache_dat
        self.fontcache_dir = fontcache_dir

    def is_admin(self) -> bool:
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    def get_boot_session_id(self) -> str:
        buf = ctypes.create_string_buffer(48)
        status = ctypes.windll.ntdll.NtQuerySystemInformation(3, buf, len(buf), None)
        if status != 0:
            return "unknown"
        boot_time = int.from_bytes(buf.raw[:8], "little")
        return str(boot_time)

    def get_os_version(self) -> dict[str, str]:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REG_CURRENT_VERSION) as key:
            def _q(name: str) -> str:
                try:
                    val, _ = winreg.QueryValueEx(key, name)
                    return str(val)
                except OSError:
                    return ""

            return {
                "product_name": _q("ProductName"),
                "display_version": _q("DisplayVersion"),
                "current_build": _q("CurrentBuild"),
                "ubr": _q("UBR"),
            }

    def get_hardlinks(self, path: Path) -> list[str]:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.FindFirstFileNameW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPWSTR,
        ]
        kernel32.FindFirstFileNameW.restype = wintypes.HANDLE
        kernel32.FindNextFileNameW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPWSTR,
        ]
        kernel32.FindNextFileNameW.restype = wintypes.BOOL
        kernel32.FindClose.argtypes = [wintypes.HANDLE]

        invalid = wintypes.HANDLE(-1).value
        buf_len = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        handle = kernel32.FindFirstFileNameW(
            str(path), 0, ctypes.byref(buf_len), buf
        )
        if handle == invalid:
            return []

        drive = path.drive or "C:"
        links: list[str] = []
        try:
            links.append(drive + buf.value)
            while True:
                buf_len.value = len(buf)
                if not kernel32.FindNextFileNameW(handle, ctypes.byref(buf_len), buf):
                    break
                links.append(drive + buf.value)
        finally:
            kernel32.FindClose(handle)
        return links

    def _read_fonts_hive(self, hive: int, subkey: str) -> dict[str, str]:
        out: dict[str, str] = {}
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
                idx = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, idx)
                    except OSError:
                        break
                    idx += 1
                    sval = str(value)
                    if _is_yahei_font_entry(name, sval):
                        out[name] = sval
        except OSError:
            pass
        return out

    def read_hklm_fonts(self) -> dict[str, str]:
        return self._read_fonts_hive(winreg.HKEY_LOCAL_MACHINE, REG_HKLM_FONTS)

    def read_hkcu_fonts(self) -> dict[str, str]:
        return self._read_fonts_hive(winreg.HKEY_CURRENT_USER, REG_HKCU_FONTS)

    def set_hklm_font_value(self, name: str, value: str) -> None:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, REG_HKLM_FONTS, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete_hklm_font_value(self, name: str) -> None:
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, REG_HKLM_FONTS, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass

    def read_system_link(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, REG_SYSTEM_LINK, 0, winreg.KEY_READ
            ) as key:
                idx = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, idx)
                    except OSError:
                        break
                    idx += 1
                    lines = value if isinstance(value, list) else [str(value)]
                    if any("msyh" in line.lower() for line in lines):
                        out[name] = [str(line) for line in lines]
        except OSError:
            pass
        return out

    def read_single_system_link(self, name: str) -> list[str] | None:
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, REG_SYSTEM_LINK, 0, winreg.KEY_READ
            ) as key:
                value, _ = winreg.QueryValueEx(key, name)
                return list(value) if isinstance(value, list) else [str(value)]
        except FileNotFoundError:
            return None

    def system_link_value_exists(self, name: str) -> bool:
        return self.read_single_system_link(name) is not None

    def set_system_link_value(self, name: str, lines: list[str]) -> None:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, REG_SYSTEM_LINK, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_MULTI_SZ, lines)

    def _open_fontcache_service(self, access: int) -> tuple[Any, Any, Any]:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        advapi32.OpenSCManagerW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
        ]
        advapi32.OpenSCManagerW.restype = ctypes.c_void_p
        advapi32.OpenServiceW.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            wintypes.DWORD,
        ]
        advapi32.OpenServiceW.restype = ctypes.c_void_p
        advapi32.QueryServiceStatus.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_ServiceStatus),
        ]
        advapi32.QueryServiceStatus.restype = wintypes.BOOL
        advapi32.StartServiceW.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        advapi32.StartServiceW.restype = wintypes.BOOL
        advapi32.ControlService.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_ServiceStatus),
        ]
        advapi32.ControlService.restype = wintypes.BOOL
        advapi32.CloseServiceHandle.argtypes = [ctypes.c_void_p]
        advapi32.CloseServiceHandle.restype = wintypes.BOOL
        scm = advapi32.OpenSCManagerW(None, None, _SC_MANAGER_CONNECT)
        if not scm:
            raise OSError(f"OpenSCManagerW failed: {ctypes.get_last_error()}")
        svc = advapi32.OpenServiceW(scm, "FontCache", access)
        if not svc:
            err = ctypes.get_last_error()
            advapi32.CloseServiceHandle(scm)
            raise OSError(f"OpenServiceW('FontCache') failed: {err}")
        return advapi32, scm, svc

    def get_font_cache_service_status(self) -> str:
        try:
            advapi32, scm, svc = self._open_fontcache_service(_SERVICE_QUERY_STATUS)
        except OSError:
            return "unknown"
        try:
            st = _ServiceStatus()
            if not advapi32.QueryServiceStatus(svc, ctypes.byref(st)):
                return "unknown"
            return _SERVICE_STATE_NAMES.get(st.dwCurrentState, f"state_{st.dwCurrentState}")
        finally:
            advapi32.CloseServiceHandle(svc)
            advapi32.CloseServiceHandle(scm)

    def _control_fontcache_service(self, *, start: bool, timeout: float = 15.0) -> None:
        access = _SERVICE_QUERY_STATUS | (_SERVICE_START if start else _SERVICE_STOP)
        advapi32, scm, svc = self._open_fontcache_service(access)
        try:
            st = _ServiceStatus()
            if start:
                advapi32.StartServiceW(svc, 0, None)
                desired = 4  # running
            else:
                advapi32.ControlService(svc, _SERVICE_CONTROL_STOP, ctypes.byref(st))
                desired = 1  # stopped

            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if advapi32.QueryServiceStatus(svc, ctypes.byref(st)):
                    if st.dwCurrentState == desired:
                        return
                time.sleep(0.25)
        finally:
            advapi32.CloseServiceHandle(svc)
            advapi32.CloseServiceHandle(scm)

    def list_font_cache_dir(self) -> tuple[list[str] | None, bool]:
        try:
            entries = sorted(p.name for p in self.fontcache_dir.iterdir())
            return entries, False
        except PermissionError:
            return None, True
        except FileNotFoundError:
            return [], False

    def clear_font_caches(self) -> list[str]:
        actions: list[str] = []
        try:
            self._control_fontcache_service(start=False)
            actions.append("Stopped FontCache service")
        except OSError as exc:
            actions.append(f"Warning: could not stop FontCache service ({exc})")

        if self.fntcache_dat.exists():
            try:
                self.fntcache_dat.unlink()
                actions.append(f"Deleted {self.fntcache_dat}")
            except OSError as exc:
                actions.append(f"Warning: could not delete {self.fntcache_dat} ({exc})")

        if self.fontcache_dir.exists():
            removed = 0
            for item in self.fontcache_dir.iterdir():
                if item.is_file():
                    try:
                        item.unlink()
                        removed += 1
                    except OSError:
                        pass
            actions.append(f"Cleared {removed} file(s) from {self.fontcache_dir}")

        try:
            self._control_fontcache_service(start=True)
            actions.append("Started FontCache service")
        except OSError as exc:
            actions.append(f"Warning: could not start FontCache service ({exc})")

        result = ctypes.c_size_t(0)
        ctypes.windll.user32.SendMessageTimeoutW(
            _HWND_BROADCAST,
            _WM_FONTCHANGE,
            0,
            0,
            _SMTO_ABORTIFHUNG,
            3000,
            ctypes.byref(result),
        )
        actions.append("Broadcast WM_FONTCHANGE")
        return actions

    def schedule_delete_on_reboot(self, path: Path) -> bool:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.MoveFileExW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
        ]
        kernel32.MoveFileExW.restype = wintypes.BOOL
        return bool(
            kernel32.MoveFileExW(
                os.path.abspath(str(path)),
                None,
                _MOVEFILE_DELAY_UNTIL_REBOOT,
            )
        )

    def schedule_replace_on_reboot(self, src: Path, dst: Path) -> bool:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.MoveFileExW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
        ]
        kernel32.MoveFileExW.restype = wintypes.BOOL
        return bool(
            kernel32.MoveFileExW(
                os.path.abspath(str(src)),
                os.path.abspath(str(dst)),
                _MOVEFILE_DELAY_UNTIL_REBOOT | _MOVEFILE_REPLACE_EXISTING,
            )
        )

    def probe_dwrite_gdi(self) -> dict[str, Any]:
        return {
            "dwrite": _probe_directwrite(),
            "gdi_head_revisions": _probe_gdi_revisions(),
        }

"""DPAPI-encrypted key store for Simorgh.

The API key never has to live in plaintext on disk: it is encrypted for the
current Windows user (crypt32 `CryptProtectData`) and stored in
`%LOCALAPPDATA%\\Simorgh\\keys.dpapi`. Only a process running as the same
Windows user can decrypt it — a copied repo or a leaked file is useless
without the user account.

Priority in `config.load`: 1) SIMORGH_API_KEY env, 2) DPAPI store,
3) .env file (dotEnv loading happens before this module is consulted).
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import os
import sys
from pathlib import Path

_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_DESCRIPTION = "Simorgh API Key"


def keystore_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    d = Path(base) / "Simorgh"
    d.mkdir(parents=True, exist_ok=True)
    return d / "keys.dpapi"


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _make_blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data) if data else (ctypes.c_ubyte * 1)()
    blob = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    return blob, buf


def _protect(plaintext: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.restype = wintypes.BOOL
    in_blob, _buf = _make_blob(plaintext)
    out = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), _DESCRIPTION, None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        if out.pbData:
            kernel32.LocalFree(out.pbData)


def _unprotect(ciphertext: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    in_blob, _buf = _make_blob(ciphertext)
    out = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        if out.pbData:
            kernel32.LocalFree(out.pbData)


def store_key(name: str, value: str) -> Path:
    """Save one key into the DPAPI store (merges with existing entries)."""
    data: dict[str, str] = {}
    p = keystore_path()
    if p.exists():
        try:
            data = json.loads(_unprotect(p.read_bytes()).decode("utf-8"))
        except Exception:
            data = {}
    data[name] = value
    p.write_bytes(_protect(json.dumps(data).encode("utf-8")))
    return p


def load_key(name: str) -> str | None:
    """Read one key from the DPAPI store, or None."""
    p = keystore_path()
    if not p.exists():
        return None
    try:
        data = json.loads(_unprotect(p.read_bytes()).decode("utf-8"))
        return data.get(name)
    except Exception:
        return None


def api_key() -> str | None:
    """The Simorgh API key: DPAPI store first, environment second."""
    return load_key("SIMORGH_API_KEY") or os.environ.get("SIMORGH_API_KEY")


def is_windows() -> bool:
    return sys.platform == "win32"

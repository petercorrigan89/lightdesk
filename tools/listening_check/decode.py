"""Any song file Windows can play (mp3, flac, m4a, ...) decoded to samples in memory, silently, with Windows' own
Media Foundation decoders: nothing to install, nothing played out loud. Windows only; elsewhere use a WAV.
"""
from __future__ import annotations

import ctypes
import sys
import uuid
from ctypes import POINTER, byref, c_int64, c_uint32, c_void_p
from pathlib import Path

import numpy as np


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    @classmethod
    def of(cls, text: str) -> "GUID":
        g = cls()
        ctypes.memmove(g.data, uuid.UUID(text).bytes_le, 16)
        return g


MF_MT_MAJOR_TYPE = GUID.of("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")
MF_MT_SUBTYPE = GUID.of("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
MF_MT_AUDIO_NUM_CHANNELS = GUID.of("37e48bf5-645e-4c5b-89de-ada9e29b696a")
MF_MT_AUDIO_SAMPLES_PER_SECOND = GUID.of("5faeeae7-0290-4c31-9e8a-c534f68d9dba")
MFMediaType_Audio = GUID.of("73647561-0000-0010-8000-00aa00389b71")
MFAudioFormat_Float = GUID.of("00000003-0000-0010-8000-00aa00389b71")
FIRST_AUDIO = 0xFFFFFFFD
END_OF_STREAM = 0x2
MF_VERSION = 0x00020070


def _call(obj: c_void_p, index: int, *args, types=()):
    """Method `index` of a COM object's table, called with args (types: their ctypes types)."""
    table = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *types)(table[index])
    return _ok(fn(obj, *args))


def _ok(hr: int) -> int:
    """Raise if a Windows call failed (a negative HRESULT)."""
    if hr < 0:
        raise OSError(f"Media Foundation error 0x{hr & 0xFFFFFFFF:08X}")
    return hr


def _release(obj: c_void_p) -> None:
    if obj:
        table = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        ctypes.WINFUNCTYPE(c_uint32, c_void_p)(table[2])(obj)


def decode(path: Path) -> tuple[np.ndarray, int]:
    """(float32 samples [n, channels], sample rate) of the song at path."""
    if sys.platform != "win32":
        raise RuntimeError("decoding needs Windows (Media Foundation); use a WAV here")
    ole, plat, rw = ctypes.windll.ole32, ctypes.windll.mfplat, ctypes.windll.mfreadwrite
    ole.CoInitializeEx(None, 0)
    _ok(plat.MFStartup(MF_VERSION, 0))
    reader, want, got = c_void_p(), c_void_p(), c_void_p()
    try:
        rw.MFCreateSourceReaderFromURL.argtypes = [ctypes.c_wchar_p, c_void_p, POINTER(c_void_p)]
        if not Path(path).is_file():
            raise FileNotFoundError(path)
        _ok(rw.MFCreateSourceReaderFromURL(str(Path(path).absolute()), None, byref(reader)))
        _ok(plat.MFCreateMediaType(byref(want)))
        _call(want, 24, byref(MF_MT_MAJOR_TYPE), byref(MFMediaType_Audio), types=(c_void_p, c_void_p))   # SetGUID
        _call(want, 24, byref(MF_MT_SUBTYPE), byref(MFAudioFormat_Float), types=(c_void_p, c_void_p))
        _call(reader, 7, FIRST_AUDIO, None, want, types=(c_uint32, c_void_p, c_void_p))    # SetCurrentMediaType
        _call(reader, 6, FIRST_AUDIO, byref(got), types=(c_uint32, c_void_p))              # GetCurrentMediaType
        ch, rate = c_uint32(), c_uint32()
        _call(got, 7, byref(MF_MT_AUDIO_NUM_CHANNELS), byref(ch), types=(c_void_p, c_void_p))   # GetUINT32
        _call(got, 7, byref(MF_MT_AUDIO_SAMPLES_PER_SECOND), byref(rate), types=(c_void_p, c_void_p))
        parts = []
        while True:
            stream, flags, stamp, sample = c_uint32(), c_uint32(), c_int64(), c_void_p()
            _call(reader, 9, FIRST_AUDIO, 0, byref(stream), byref(flags), byref(stamp), byref(sample),
                  types=(c_uint32, c_uint32, c_void_p, c_void_p, c_void_p, c_void_p))   # ReadSample
            if sample:
                buf, data, size = c_void_p(), c_void_p(), c_uint32()
                _call(sample, 41, byref(buf), types=(c_void_p,))                      # ConvertToContiguousBuffer
                _call(buf, 3, byref(data), None, byref(size), types=(c_void_p, c_void_p, c_void_p))   # Lock
                parts.append(np.frombuffer(ctypes.string_at(data, size.value), dtype=np.float32).copy())
                _call(buf, 4)                                                          # Unlock
                _release(buf)
                _release(sample)
            if flags.value & END_OF_STREAM:
                break
        x = np.concatenate(parts) if parts else np.zeros(0, np.float32)
        return x.reshape(-1, max(1, ch.value)), int(rate.value)
    finally:
        for o in (got, want, reader):
            _release(o)
        plat.MFShutdown()

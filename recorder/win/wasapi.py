# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows의 소리 잡기: ctypes로 WASAPI를 직접 부른다(패키지를 늘리지 않는다).

  Capture("system")   기본 출력 장치에서 나는 소리(loopback). Windows는 이것에 권한을 묻지 않는다
  Capture("mic")      기본 녹음 장치. device=끝점 ID를 주면 그 기기에 고정한다(기본 입력이 바뀌어도 따라가지 않는다)
  inputs()            녹음 기기 목록과 기본 입력 (소리는 듣지 않는다)
  outputs()           출력 기기 목록과 기본 출력. Capture("system", device=ID)로 그 기기의 소리를 잡는다
  Player(device)      그 출력 기기로 소리를 낸다(시험 소리, 녹음해 들어 보기). 공유 모드

read(지금) → 조각들 (종류, 첫 샘플의 시각(초), 샘플 배열 (샘플 수, 채널 수) float32, 표본율).
시각은 Windows의 성능 카운터다(now()와 같은 시계). WASAPI가 조각마다 그 시계로 찍어 준다. 두 종류가 같은 시계를 쓴다.

지키는 것:
- 소리가 없는 동안에도 트랙이 시계대로 이어지게 무음 조각을 만든다(loopback은 아무 소리도 나지 않으면 데이터를 주지 않는다).
- 기본 장치가 바뀌거나 사라지면 새 기본 장치로 다시 연다. 그 사이는 무음이다. 고정한 기기는 사라지면 같은 기기가 돌아올 때 다시 연다.
- 아무것도 저장하거나 보내지 않는다. 받은 샘플을 부른 쪽에 넘길 뿐이다.
"""
import ctypes
from ctypes import POINTER, byref, c_int, c_long, c_uint, c_uint32, c_uint64, c_ushort, c_void_p, c_wchar_p

import numpy as np

QUIET_AFTER = 0.10   # 이만큼 조각이 없으면 무음을 만든다 (초)
BEHIND = 0.05        # 무음은 지금에서 이만큼 앞까지만 만든다: 곧 올 진짜 소리와 겹치지 않게
LOOK_EVERY = 2.0     # 기본 장치가 그대로인지 보는 간격
RETRY_EVERY = 1.0    # 장치를 열지 못했을 때 다시 해 보는 간격

E_NOTFOUND = 0x80070490
E_ACCESSDENIED = 0x80070005
CLSCTX_ALL = 23
RENDER, CAPTURE, CONSOLE = 0, 1, 0
ACTIVE = 1               # DEVICE_STATE_ACTIVE
VT_LPWSTR = 31
LOOPBACK = 0x00020000
SILENT = 0x2             # AUDCLNT_BUFFERFLAGS_SILENT
PCM, FLOAT, EXTENSIBLE = 1, 3, 0xFFFE


class Unavailable(Exception):
    """그 소리를 잡을 수 없다. reason: nodevice(장치가 없다) | denied(Windows가 막고 있다) | format | error"""

    def __init__(self, reason, text):
        super().__init__(text)
        self.reason = reason


class DeviceLost(Exception):
    """잡던 장치가 사라졌다(뽑았다, 바뀌었다)."""


def samples(raw, frames, channels, bits, is_float):
    """장치가 준 바이트 → (샘플 수, 채널 수) float32. 32비트 실수와 16비트 정수를 안다."""
    if is_float and bits == 32:
        data = np.frombuffer(raw, np.float32, frames * channels)
    elif not is_float and bits == 16:
        data = np.frombuffer(raw, np.int16, frames * channels).astype(np.float32) / 32768
    else:
        raise Unavailable("format", f"이 장치의 소리 형식은 지원하지 않습니다 ({bits}비트 {'실수' if is_float else '정수'})")
    return data.reshape(frames, channels).astype(np.float32, copy=True)


# --- COM (Windows에서만 불린다) ---

class GUID(ctypes.Structure):
    _fields_ = [("d1", c_uint32), ("d2", c_ushort), ("d3", c_ushort), ("d4", ctypes.c_ubyte * 8)]


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", c_ushort), ("channels", c_ushort), ("rate", c_uint32), ("avg", c_uint32),
                ("align", c_ushort), ("bits", c_ushort), ("cb", c_ushort)]


_com = {}


def _setup():
    """COM을 준비하고 장치 목록을 여는 것(IMMDeviceEnumerator)을 돌려준다. 한 번만."""
    if _com:
        return _com["enum"]
    ole32 = ctypes.OleDLL("ole32")
    kernel32 = ctypes.WinDLL("kernel32")
    ole32.CoTaskMemFree.argtypes = [c_void_p]
    ole32.CoTaskMemFree.restype = None

    def guid(text):
        g = GUID()
        ole32.CLSIDFromString(c_wchar_p(text), byref(g))
        return g
    try:
        ole32.CoInitializeEx(None, 0)
    except OSError:
        pass   # 이 스레드가 이미 다른 방식으로 준비돼 있다. 그대로 쓴다
    enum = c_void_p()
    ole32.CoCreateInstance(byref(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, CLSCTX_ALL,
                           byref(guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), byref(enum))
    freq = ctypes.c_int64()
    kernel32.QueryPerformanceFrequency(byref(freq))
    ole32.PropVariantClear.argtypes = [c_void_p]
    _com.update(ole32=ole32, kernel32=kernel32, enum=enum, freq=freq.value, guid=guid,
                client=guid("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}"), capture=guid("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}"),
                render=guid("{F294ACFC-3146-4483-A7BF-ADDCA7C260E2}"))
    return enum


def now():
    """성능 카운터의 지금(초). WASAPI가 조각에 찍는 시각과 같은 시계다."""
    _setup()
    ticks = ctypes.c_int64()
    _com["kernel32"].QueryPerformanceCounter(byref(ticks))
    return ticks.value / _com["freq"]


def _call(obj, index, *args, types=()):
    """COM 인터페이스 obj의 index번째 함수를 부른다 → HRESULT(부호 없는 수)"""
    table = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(c_long, c_void_p, *types)(table[index])
    return fn(obj, *args) & 0xFFFFFFFF


def _release(obj):
    if obj:
        _call(obj, 2)


def _endpoint(flow):
    """기본 장치(IMMDevice). 없으면 Unavailable(nodevice)"""
    dev = c_void_p()
    hr = _call(_setup(), 4, flow, CONSOLE, byref(dev), types=(c_int, c_int, POINTER(c_void_p)))
    if hr == E_NOTFOUND or (hr == 0 and not dev):
        raise Unavailable("nodevice", "장치가 없습니다")
    if hr:
        raise Unavailable("error", f"기본 장치를 찾지 못했습니다 (0x{hr:08x})")
    return dev


def _id(dev):
    text = c_void_p()
    if _call(dev, 5, byref(text), types=(POINTER(c_void_p),)) or not text:
        return None
    try:
        return ctypes.wstring_at(text)
    finally:
        _com["ole32"].CoTaskMemFree(text)


def _device(device_id):
    """끝점 ID로 고른 기기(IMMDevice). 없거나 연결돼 있지 않으면 Unavailable(nodevice)"""
    dev = c_void_p()
    hr = _call(_setup(), 5, c_wchar_p(device_id), byref(dev), types=(c_wchar_p, POINTER(c_void_p)))   # GetDevice
    if hr or not dev:
        raise Unavailable("nodevice", "그 기기를 찾지 못했습니다")
    state = c_uint()
    if _call(dev, 6, byref(state), types=(POINTER(c_uint),)) or state.value != ACTIVE:   # GetState
        _release(dev)
        raise Unavailable("nodevice", "선택한 기기가 연결되어 있지 않습니다")
    return dev


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", c_uint32)]


def _text_property(store, fmtid, pid):
    """속성 저장소(IPropertyStore)에서 글자 속성 하나. 없으면 None"""
    key = PROPERTYKEY(_com["guid"](fmtid), pid)
    value = (ctypes.c_ubyte * 24)()   # PROPVARIANT (64비트에서 24바이트)
    if _call(store, 5, byref(key), byref(value), types=(c_void_p, c_void_p)):   # GetValue
        return None
    try:
        kind = value[0] | value[1] << 8
        pointer = c_void_p.from_buffer(value, 8).value
        return ctypes.wstring_at(pointer) if kind == VT_LPWSTR and pointer else None
    finally:
        _com["ole32"].PropVariantClear(byref(value))


DEVICE = "{a45c254e-df1c-4efd-8020-67d146a850e0}"   # PKEY_Device_*: 14 이름(FriendlyName), 24 열거자(EnumeratorName)


def inputs():
    """녹음 기기 목록: {"inputs": [{"id", "name", "virtual"}], "default": id|None}. 연결된(활성) 기기만, 소리는 듣지 않는다.
    virtual: 장치의 열거자가 ROOT(가상 케이블 같은 소프트웨어 장치). USB·블루투스·내장 오디오는 USB, BTHHFENUM, HDAUDIO 등이다."""
    found = _listing(CAPTURE)
    chosen = default_id("mic")
    return {"inputs": found, "default": chosen if any(x["id"] == chosen for x in found) else None}


def outputs():
    """출력 기기 목록: {"outputs": [{"id", "name"}], "default": id|None}. 그 기기에서 나는 소리를 녹음할 수 있다(loopback)"""
    found = [{"id": x["id"], "name": x["name"]} for x in _listing(RENDER)]
    chosen = default_id("system")
    return {"outputs": found, "default": chosen if any(x["id"] == chosen for x in found) else None}


def _listing(flow):
    """연결된(활성) 끝점들 [{"id", "name", "virtual"}]"""
    found = []
    try:
        enum = _setup()
    except OSError:
        return found
    coll = c_void_p()
    if _call(enum, 3, flow, ACTIVE, byref(coll), types=(c_int, c_uint, POINTER(c_void_p))) or not coll:   # EnumAudioEndpoints
        return found
    try:
        count = c_uint()
        _call(coll, 3, byref(count), types=(POINTER(c_uint),))
        for i in range(count.value):
            dev, store = c_void_p(), c_void_p()
            if _call(coll, 4, i, byref(dev), types=(c_uint, POINTER(c_void_p))) or not dev:   # Item
                continue
            try:
                device_id = _id(dev)
                if not device_id or _call(dev, 4, 0, byref(store), types=(c_uint, POINTER(c_void_p))):   # OpenPropertyStore(STGM_READ)
                    continue
                name = _text_property(store, DEVICE, 14) or device_id
                where = (_text_property(store, DEVICE, 24) or "").upper()
                found.append({"id": device_id, "name": name, "virtual": where == "ROOT"})
            finally:
                _release(store)
                _release(dev)
    finally:
        _release(coll)
    return found


def default_id(kind):
    """지금의 기본 장치를 가리키는 글자. 없으면 None"""
    try:
        dev = _endpoint(RENDER if kind == "system" else CAPTURE)
    except Unavailable:
        return None
    try:
        return _id(dev)
    finally:
        _release(dev)


class Capture:
    """한 종류의 소리를 잡는다. open(지금) → read(지금)… → close()"""

    def __init__(self, kind, device=None):
        self.kind = kind
        self.device = device   # 고정한 기기의 끝점 ID. None이면 기본 장치를 쓰고, 바뀌면 따라간다
        self.client = self.service = None
        self.rate = self.channels = self.device_id = None
        self.bits, self.is_float = 32, True
        self.last_end = None   # 여기까지 조각을 냈다 (초)
        self._looked = self._tried = 0.0
        self._changed = False

    # 장치에 닿는 넷. 시험은 이 넷만 가짜로 바꾼다

    def _open(self):
        dev = _device(self.device) if self.device else _endpoint(RENDER if self.kind == "system" else CAPTURE)
        client, fmt = c_void_p(), POINTER(WAVEFORMATEX)()
        try:
            self.device_id = _id(dev)
            hr = _call(dev, 3, byref(_com["client"]), CLSCTX_ALL, None, byref(client), types=(POINTER(GUID), c_uint, c_void_p, POINTER(c_void_p)))
            if not hr:
                hr = _call(client, 8, byref(fmt), types=(POINTER(POINTER(WAVEFORMATEX)),))
            if not hr:
                f = fmt.contents
                tag = f.tag
                if tag == EXTENSIBLE:   # 진짜 형식은 뒤에 붙은 SubFormat의 첫 네 바이트에 있다
                    tag = ctypes.cast(ctypes.addressof(f) + 24, POINTER(c_uint32)).contents.value
                self.rate, self.channels, self.bits, self.is_float = f.rate, f.channels, f.bits, tag == FLOAT
                if tag not in (PCM, FLOAT) or (self.bits, self.is_float) not in ((32, True), (16, False)):
                    raise Unavailable("format", f"이 장치의 소리 형식은 지원하지 않습니다 ({self.bits}비트)")
                # 공유 모드, 버퍼 1초. PC 소리는 출력 장치를 loopback으로 연다
                hr = _call(client, 3, 0, LOOPBACK if self.kind == "system" else 0, 10_000_000, 0, fmt, None,
                           types=(c_int, c_uint, c_uint64, c_uint64, POINTER(WAVEFORMATEX), c_void_p))
            service = c_void_p()
            if not hr:
                hr = _call(client, 14, byref(_com["capture"]), byref(service), types=(POINTER(GUID), POINTER(c_void_p)))
            if not hr:
                hr = _call(client, 10)   # Start
            if hr:
                _release(service)
                raise Unavailable("denied" if hr == E_ACCESSDENIED else "error",
                                  "Windows가 막고 있습니다" if hr == E_ACCESSDENIED else f"장치를 열지 못했습니다 (0x{hr:08x})")
            self.client, self.service, client = client, service, None
        finally:
            if fmt:
                _com["ole32"].CoTaskMemFree(fmt)
            _release(client)
            _release(dev)

    def _close(self):
        if self.client:
            _call(self.client, 11)   # Stop
        _release(self.service)
        _release(self.client)
        self.client = self.service = None

    def _drain(self, now):
        """장치에 쌓인 것을 모두 꺼낸다 → [(시각, 배열)]"""
        got = []
        size, data, count, flags, where, stamp = c_uint(), c_void_p(), c_uint(), c_uint(), c_uint64(), c_uint64()
        while True:
            if _call(self.service, 5, byref(size), types=(POINTER(c_uint),)):
                raise DeviceLost()
            if not size.value:
                return got
            if _call(self.service, 3, byref(data), byref(count), byref(flags), byref(where), byref(stamp),
                     types=(POINTER(c_void_p), POINTER(c_uint), POINTER(c_uint), POINTER(c_uint64), POINTER(c_uint64))):
                raise DeviceLost()
            n = count.value
            if flags.value & SILENT or not data:
                block = np.zeros((n, self.channels), np.float32)
            else:
                block = samples(ctypes.string_at(data, n * self.channels * self.bits // 8), n, self.channels, self.bits, self.is_float)
            _call(self.service, 4, n, types=(c_uint,))
            t = stamp.value / 1e7   # 100나노초 단위로 온다
            if abs(t - now) > 1.0:  # 믿기 어려운 시각을 주는 장치: 이어 붙인다
                t = got[-1][0] + len(got[-1][1]) / self.rate if got else (self.last_end if self.last_end is not None else now - n / self.rate)
            if n:
                got.append((t, block))

    def _default_id(self):
        return default_id(self.kind)

    # 규칙

    def open(self, now):
        """연다. 못 열면 Unavailable"""
        self._open()
        self.last_end = now
        self._looked = self._tried = now

    def _reopen(self, now):
        self._tried = self._looked = now
        try:
            self._open()
        except Unavailable:
            self.client = None
            return
        self._changed = True

    def changed(self):
        """지난번에 물은 뒤로 장치를 다시 열었는가 (한 번만 참)"""
        was, self._changed = self._changed, False
        return was

    def read(self, now):
        packets = []
        if self.client is None:
            if now - self._tried >= RETRY_EVERY:
                self._reopen(now)
        else:
            try:
                packets = self._drain(now)
            except DeviceLost:
                self._close()
                self._reopen(now)
            else:
                if self.device is None and now - self._looked >= LOOK_EVERY:
                    self._looked = now
                    if self._default_id() != self.device_id:   # 이어폰을 꽂았다, 블루투스가 통화 모드로 바뀌었다
                        self._close()
                        self._reopen(now)
        blocks = []
        for t, data in packets:
            blocks.append((self.kind, t, data, self.rate))
            self.last_end = t + len(data) / self.rate
        if not packets and self.rate and now - self.last_end > QUIET_AFTER + BEHIND:
            n = int((now - BEHIND - self.last_end) * self.rate)
            blocks.append((self.kind, self.last_end, np.zeros((n, self.channels), np.float32), self.rate))
            self.last_end += n / self.rate
        return blocks

    def close(self):
        self._close()


def microphone():
    """마이크의 상태: granted | denied | nodevice. 소리를 잡지 않고 장치가 있는지만 본다.
    Windows가 기본 입력을 정하지 않았어도(블루투스 이어폰의 마이크 등) 켜진 기기가 있으면 쓸 수 있다: 녹화 도구는 목록의 첫 기기로 녹음한다."""
    try:
        _release(_endpoint(CAPTURE))
    except Unavailable as e:
        if e.reason != "nodevice":
            return "denied"
        return "granted" if inputs()["inputs"] else "nodevice"
    return "granted"


def output():
    """소리를 내는 장치가 있는가 (그 장치에서 나는 소리를 잡는다)"""
    return default_id("system") is not None


class Player:
    """그 출력 기기(없으면 기본 출력)로 소리를 낸다. play(샘플, 표본율)로 넣고, pump()를 자주 불러 장치의 버퍼를 채운다.
    장치의 형식(GetMixFormat)으로 바꿔 쓴다: 표본율은 선형 보간, 채널은 같은 소리를 모든 채널에"""

    def __init__(self, device=None):
        self.device = device
        self.client = self.service = None
        self.rate = self.channels = self.size = None
        self.bits, self.is_float = 32, True
        self.waiting = np.zeros((0,), np.float32)   # 아직 장치에 넣지 않은 소리(모노, 장치의 표본율)
        self.started = False

    def open(self):
        dev = _device(self.device) if self.device else _endpoint(RENDER)
        client, fmt = c_void_p(), POINTER(WAVEFORMATEX)()
        try:
            hr = _call(dev, 3, byref(_com["client"]), CLSCTX_ALL, None, byref(client), types=(POINTER(GUID), c_uint, c_void_p, POINTER(c_void_p)))
            if not hr:
                hr = _call(client, 8, byref(fmt), types=(POINTER(POINTER(WAVEFORMATEX)),))
            if not hr:
                f = fmt.contents
                tag = f.tag
                if tag == EXTENSIBLE:
                    tag = ctypes.cast(ctypes.addressof(f) + 24, POINTER(c_uint32)).contents.value
                self.rate, self.channels, self.bits, self.is_float = f.rate, f.channels, f.bits, tag == FLOAT
                if (self.bits, self.is_float) not in ((32, True), (16, False)):
                    raise Unavailable("format", f"이 장치의 소리 형식은 지원하지 않습니다 ({self.bits}비트)")
                hr = _call(client, 3, 0, 0, 2_000_000, 0, fmt, None,   # 공유 모드, 버퍼 0.2초
                           types=(c_int, c_uint, c_uint64, c_uint64, POINTER(WAVEFORMATEX), c_void_p))
            size, service = c_uint(), c_void_p()
            if not hr:
                hr = _call(client, 4, byref(size), types=(POINTER(c_uint),))   # GetBufferSize
            if not hr:
                hr = _call(client, 14, byref(_com["render"]), byref(service), types=(POINTER(GUID), POINTER(c_void_p)))
            if hr:
                _release(service)
                raise Unavailable("error", f"소리를 낼 장치를 열지 못했습니다 (0x{hr:08x})")
            self.client, self.service, self.size, client = client, service, size.value, None
        finally:
            if fmt:
                _com["ole32"].CoTaskMemFree(fmt)
            _release(client)
            _release(dev)

    def play(self, data, rate):
        """모노 float32 샘플을 넣는다(이어서 낸다)"""
        data = np.asarray(data, np.float32).reshape(-1)
        if rate != self.rate and len(data):
            n = max(1, int(round(len(data) * self.rate / rate)))
            data = np.interp(np.arange(n) * (rate / self.rate), np.arange(len(data)), data).astype(np.float32)
        self.waiting = np.concatenate([self.waiting, data])

    def busy(self):
        """아직 낼 것이 남았거나 장치가 아직 내고 있다"""
        if len(self.waiting):
            return True
        padding = c_uint()
        return bool(self.client) and not _call(self.client, 6, byref(padding), types=(POINTER(c_uint),)) and padding.value > 0

    def pump(self):
        """장치의 버퍼에 들어갈 만큼 넣는다"""
        if not self.client or not len(self.waiting):
            return
        padding = c_uint()
        if _call(self.client, 6, byref(padding), types=(POINTER(c_uint),)):   # GetCurrentPadding
            raise DeviceLost()
        n = min(self.size - padding.value, len(self.waiting))
        if n <= 0:
            return
        where = c_void_p()
        if _call(self.service, 3, n, byref(where), types=(c_uint, POINTER(c_void_p))) or not where:   # GetBuffer
            raise DeviceLost()
        block = np.repeat(self.waiting[:n, None], self.channels, axis=1)
        raw = block.astype(np.float32).tobytes() if self.is_float else (np.clip(block, -1, 1) * 32767).astype(np.int16).tobytes()
        ctypes.memmove(where, raw, len(raw))
        _call(self.service, 4, n, 0, types=(c_uint, c_uint))   # ReleaseBuffer
        self.waiting = self.waiting[n:]
        if not self.started:
            _call(self.client, 10)   # Start
            self.started = True

    def close(self):
        if self.client and self.started:
            _call(self.client, 11)   # Stop
        _release(self.service)
        _release(self.client)
        self.client = self.service = None

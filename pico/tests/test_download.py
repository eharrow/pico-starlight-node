import types
import sys
import time as _pytime

# create lightweight stubs for hardware-specific modules so starlight can be imported in tests
sys.modules.setdefault('WIFI_CONFIG', types.SimpleNamespace())
sys.modules.setdefault('SERVER_CONFIG', types.SimpleNamespace(URL='http://example', UPDATE_INTERVAL=60))
sys.modules.setdefault('network_manager', types.SimpleNamespace(NetworkManager=lambda *a, **k: None))
# provide a minimal urequests placeholder; individual tests will patch this with real behavior
sys.modules.setdefault('urequests', types.SimpleNamespace(get=lambda *a, **k: None))
# stub uasyncio used by starlight
sys.modules.setdefault('uasyncio', types.SimpleNamespace())
# provide a fake 'time' module implementing micropython ticks_* helpers used by starlight
# override the standard time module with a micropython-like shim for ticks_* helpers
sys.modules['time'] = types.SimpleNamespace(ticks_ms=lambda: int(_pytime.time()*1000), ticks_diff=lambda now, last: now - last, sleep=_pytime.sleep)
# plasma and plasma_stick stubs
sys.modules.setdefault('plasma', types.SimpleNamespace(WS2812=lambda *a, **k: None, COLOR_ORDER_RGB=None, plasma_stick=types.SimpleNamespace(DAT=0)))
# machine.Pin stub
class _Pin:
    OUT = 0
    def __init__(self, *a, **k):
        pass
    def value(self, *a, **k):
        return None
sys.modules.setdefault('machine', types.SimpleNamespace(Pin=_Pin))

import starlight

class DummyResponse:
    def __init__(self, data):
        self._data = data
    def json(self):
        return self._data
    def close(self):
        pass


def test_download_json_file_timeout():
    called = {}
    def fake_get(url, timeout=None):
        called['timeout'] = timeout
        return DummyResponse({'ok': True})

    # patch urequests on the starlight module and restore after
    old_urequests = getattr(starlight, 'urequests', None)
    starlight.urequests = types.SimpleNamespace(get=fake_get)
    try:
        result = starlight.download_json_file('http://example', timeout_seconds=2)
        assert result == {'ok': True}
        assert called['timeout'] == 2
    finally:
        if old_urequests is not None:
            starlight.urequests = old_urequests


def test_download_json_file_if_elapsed():
    # replace the real network call with a stub
    old_download = getattr(starlight, 'download_json_file')
    starlight.download_json_file = lambda url: {'a':1}
    try:
        res1 = starlight.download_json_file_if_elapsed('u', None, 1000)
        if res1 != {'a':1}:
            raise AssertionError(f'expected {{"a":1}}, got {res1!r}')
        last = starlight.time.ticks_ms()
        # when last_checked is recent compared to min_elapsed_time_ms, expect None
        res2 = starlight.download_json_file_if_elapsed('u', last, 10**12)
        if res2 is not None:
            raise AssertionError(f'expected None for recent last_checked, got {res2!r}')
    finally:
        starlight.download_json_file = old_download

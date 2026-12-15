import importlib.util
from pathlib import Path
import sys
import time
import types
import unittest
from unittest.mock import patch


class Pin:
    OUT = 0

    def __init__(self, *args, **kwargs):
        pass

    def value(self, *args):
        pass


def load_firmware():
    modules = {
        "WIFI_CONFIG": types.SimpleNamespace(),
        "SERVER_CONFIG": types.SimpleNamespace(URL="http://example", UPDATE_INTERVAL=60),
        "network_manager": types.SimpleNamespace(NetworkManager=lambda *args: None),
        "urequests": types.SimpleNamespace(get=lambda *args, **kwargs: None),
        "uasyncio": types.SimpleNamespace(),
        "time": types.SimpleNamespace(
            ticks_ms=lambda: int(time.time() * 1000),
            ticks_diff=lambda now, last: now - last,
            sleep=time.sleep,
        ),
        "plasma": types.SimpleNamespace(WS2812=lambda *args, **kwargs: None, COLOR_ORDER_RGB=None),
        "machine": types.SimpleNamespace(Pin=Pin),
        "network": types.SimpleNamespace(WLAN=lambda *a: types.SimpleNamespace(isconnected=lambda: True), STA_IF=0),
    }
    spec = importlib.util.spec_from_file_location("pico_firmware", Path(__file__).resolve().parents[1] / "main.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.firmware = load_firmware()

    def test_download_uses_five_second_timeout_and_closes_response(self):
        response = unittest.mock.Mock()
        response.json.return_value = {"ok": True}
        self.firmware.urequests.get = unittest.mock.Mock(return_value=response)

        self.assertEqual(self.firmware.download_json_file("http://example"), {"ok": True})

        self.firmware.urequests.get.assert_called_once_with("http://example", timeout=5)
        response.close.assert_called_once_with()

    def test_download_only_after_interval(self):
        self.firmware.download_json_file = unittest.mock.Mock(return_value={"a": 1})
        self.assertEqual(self.firmware.download_json_file_if_elapsed("u", None, 1000), {"a": 1})
        last = self.firmware.time.ticks_ms()
        self.assertIsNone(self.firmware.download_json_file_if_elapsed("u", last, 10**12))
        self.firmware.download_json_file.assert_called_once_with("u", timeout=5)


if __name__ == "__main__":
    unittest.main()

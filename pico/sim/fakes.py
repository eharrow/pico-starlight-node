"""Stand-ins for the MicroPython modules main.py imports."""

import colorsys
import io
import types

from .clock import DeviceReset


class Strip:
    """Records when the LED strip is written to; we judge liveness from this, not from pixels."""

    def __init__(self, clock, num_leds, write_cost_s=1e-4, stall_threshold_s=2.0):
        self.clock = clock
        self.n = num_leds
        self.write_cost_s = write_cost_s
        self.stall_threshold_s = stall_threshold_s
        self.pixels = [(0, 0, 0)] * num_leds
        self.writes = 0
        self.last_write_t = None
        self.last_change_t = None
        self.write_stalls = []      # (start, end) gaps between writes longer than the threshold
        self.started = False

    def start(self):
        self.started = True

    def _write(self, i, rgb):
        now = self.clock.now
        if self.last_write_t is not None and now - self.last_write_t > self.stall_threshold_s:
            self.write_stalls.append((self.last_write_t, now))
        self.last_write_t = now
        self.writes += 1
        if self.pixels[i] != rgb:
            self.pixels[i] = rgb
            self.last_change_t = now
        self.clock.advance(self.write_cost_s)

    def set_rgb(self, i, r, g, b):
        self._write(i, (int(r), int(g), int(b)))

    def set_hsv(self, i, h, s, v, *args):
        r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
        self._write(i, (int(r * 255), int(g * 255), int(b * 255)))

    def reset_for_boot(self):
        # the PIO keeps driving the last frame across a soft reset; writes only resume when the firmware does
        self.started = False


class FakeFS:
    """Flash filesystem: survives reboots."""

    def __init__(self):
        self.files = {}

    def open(self, name, mode="r", *args, **kwargs):
        if "r" in mode and name not in self.files:
            raise OSError(2, "ENOENT")
        if "w" in mode:
            self.files[name] = ""
        elif "a" in mode:
            self.files.setdefault(name, "")
        fs = self

        class _File(io.StringIO):
            def close(self_inner):
                if "r" not in mode or "+" in mode:
                    fs.files[name] = self_inner.getvalue()
                super().close()

        f = _File(self.files[name] if ("r" in mode or "a" in mode) else "")
        if "a" in mode:
            f.seek(0, io.SEEK_END)
        return f


def make_modules(sim):
    """Build the sys.modules patch for one boot of the firmware."""
    clock, net, strip = sim.clock, sim.net, sim.strip

    class Pin:
        OUT = 0
        IN = 1

        def __init__(self, *a, **k):
            self.v = 0

        def value(self, v=None):
            if v is None:
                return self.v
            self.v = v
            sim.led_events.append((clock.now, bool(v)))

    class WDT:
        def __init__(self, id=0, timeout=5000):
            clock.arm_wdt(timeout)

        def feed(self):
            clock.feed_wdt()

    def reset():
        raise DeviceReset("machine.reset")

    machine = types.SimpleNamespace(Pin=Pin, WDT=WDT, reset=reset, reset_cause=lambda: sim.last_reset_cause,
                                    WDT_RESET=3, PWRON_RESET=1, SOFT_RESET=4)

    time_mod = types.SimpleNamespace(sleep=clock.sleep, sleep_ms=clock.sleep_ms, ticks_ms=clock.ticks_ms,
                                     ticks_diff=clock.ticks_diff, time=lambda: clock.now)

    plasma = types.SimpleNamespace(WS2812=lambda *a, **k: strip, COLOR_ORDER_RGB=0)

    class _Loop:
        def run_until_complete(self, coro):
            try:
                while True:
                    coro.send(None)
            except StopIteration as e:
                return e.value

    uasyncio = types.SimpleNamespace(get_event_loop=lambda: _Loop(), sleep=lambda s: clock.advance(s))

    class NetworkManager:
        def __init__(self, country, status_handler=None):
            self._handler = status_handler

        async def client(self, ssid, psk):
            self._handler("STA", None, None)
            waited = 0.0
            while not net.associate():
                if waited >= net.connect_budget_s:
                    self._handler("STA", False, None)
                    return
                clock.advance(net.connect_attempt_s)
                waited += net.connect_attempt_s
            self._handler("STA", True, "192.168.1.50")

    class WLAN:
        def __init__(self, interface=0):
            pass

        def isconnected(self):
            return net.is_connected()

        def active(self, *a):
            return True

        def connect(self, *a):
            pass

        def disconnect(self):
            net.link_up = False

    network = types.SimpleNamespace(WLAN=WLAN, STA_IF=0, AP_IF=1)

    return {
        "WIFI_CONFIG": types.SimpleNamespace(SSID="sim", PSK="sim", COUNTRY="GB"),
        "SERVER_CONFIG": types.SimpleNamespace(URL=sim.config_url, UPDATE_INTERVAL=sim.update_interval_s),
        "network_manager": types.SimpleNamespace(NetworkManager=NetworkManager),
        "network": network,
        "uasyncio": uasyncio,
        "urequests": types.SimpleNamespace(get=net.get, post=net.post),
        "time": time_mod,
        "plasma": plasma,
        "machine": machine,
    }

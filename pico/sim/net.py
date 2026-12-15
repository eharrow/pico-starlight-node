"""Fault-injecting model of the Pico W network path (Wi-Fi link, lwIP sockets, urequests, the server).

Modelling assumptions (from MicroPython/lwIP behaviour, to be confirmed on hardware):
  * urequests closes its socket itself if get() raises, but NOT if the caller's r.json() raises.
  * lwIP has a small fixed pool of TCP sockets; leaked sockets are never returned.
  * The `timeout` argument bounds connect and each recv, but not DNS resolution.
  * With `wifi_sticky` a dropped Wi-Fi link only comes back if the firmware reconnects itself.
"""

import json
import re
from dataclasses import dataclass, field

KINDS = (
    "wifi_down",         # radio link lost
    "dns_hang",          # name resolution blocks, ignoring the timeout
    "connect_timeout",   # SYN goes unanswered
    "server_down",       # connection refused
    "http_500",          # server answers with a non-JSON error page
    "garbage_json",      # 200 with a body that is not JSON
    "truncated_json",    # body cut short
    "reset_mid_body",    # connection reset while reading the body
    "slow_body",         # body trickles in, each read exceeds the timeout
)


@dataclass(frozen=True)
class Fault:
    kind: str
    start: float
    end: float

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"unknown fault {self.kind}")


@dataclass
class FaultSchedule:
    faults: list = field(default_factory=list)

    def add(self, kind, start, end):
        self.faults.append(Fault(kind, start, end))
        return self

    def active(self, now, kind):
        for f in self.faults:
            if f.kind == kind and f.start <= now < f.end:
                return f
        return None

    def windows(self, kind):
        return [f for f in self.faults if f.kind == kind]

    @property
    def last_end(self):
        return max((f.end for f in self.faults), default=0.0)

    def describe(self):
        return ", ".join(f"{f.kind}[{f.start:g}-{f.end:g}]" for f in self.faults) or "none"


class Response:
    def __init__(self, net, body, failure=None):
        self._net = net
        self._body = body
        self._failure = failure
        self._closed = False
        self.status_code = 200

    def json(self):
        if self._failure == "slow_body":
            self._net.clock.sleep(self._net.recv_timeout)
            raise OSError(110, "ETIMEDOUT")
        if self._failure == "reset_mid_body":
            self._net.clock.sleep(0.05)
            raise OSError(104, "ECONNRESET")
        return json.loads(self._body)

    @property
    def text(self):
        return self._body

    def close(self):
        if not self._closed:
            self._closed = True
            self._net.sockets_in_use -= 1


class Network:
    def __init__(self, clock, faults=None, socket_limit=4, wifi_sticky=True, dns_hang_s=30.0,
                 latency_s=0.05, connect_attempt_s=5.0, connect_budget_s=60.0):
        self.clock = clock
        self.faults = faults or FaultSchedule()
        self.socket_limit = socket_limit
        self.wifi_sticky = wifi_sticky
        self.dns_hang_s = dns_hang_s
        self.latency_s = latency_s
        self.connect_attempt_s = connect_attempt_s
        self.connect_budget_s = connect_budget_s
        self.recv_timeout = 5.0
        self.routes = []            # (url substring, callable(now) -> python object)
        self.link_up = False
        self.last_sync = 0.0
        self.sockets_in_use = 0
        self.peak_sockets = 0
        self.requests = []          # (t, url, outcome)
        self.posts = []             # (t, url, payload) health reports the firmware tried to send
        self.link_drops = []
        self.reconnects = 0

    def reset_for_boot(self):
        self.link_up = False
        self.sockets_in_use = 0
        self.last_sync = self.clock.now

    def _sync(self):
        # a sticky link drops at the start of a wifi_down window and stays down until re-associated
        now = self.clock.now
        if self.link_up and self.wifi_sticky:
            for f in self.faults.windows("wifi_down"):
                if self.last_sync < f.start <= now:
                    self.link_up = False
                    self.link_drops.append(f.start)
                    break
        self.last_sync = now

    def is_connected(self):
        self._sync()
        if self.wifi_sticky:
            return self.link_up
        return self.link_up and not self.faults.active(self.clock.now, "wifi_down")

    def associate(self):
        """Bring the link up if the radio environment allows it (fake NetworkManager / firmware reconnect)."""
        self._sync()
        if self.faults.active(self.clock.now, "wifi_down"):
            return False
        self.link_up = True
        self.reconnects += 1
        return True

    def route(self, substring, fn):
        self.routes.append((substring, fn))

    def _serve(self, url):
        for sub, fn in self.routes:
            if sub in url:
                return fn(self.clock.now)
        return {}

    def get(self, url, timeout=None, **kwargs):
        t0 = self.clock.now
        bound = 120.0 if timeout is None else float(timeout)
        self.recv_timeout = bound
        try:
            resp = self._get(url, bound)
        except OSError as e:
            self.requests.append((t0, url, f"error:{e.args[0] if e.args else e}"))
            raise
        self.requests.append((t0, url, "ok"))
        return resp

    def post(self, url, data=None, json=None, timeout=None, **kwargs):
        self.posts.append((self.clock.now, url, json))
        return self.get(url, timeout=timeout)

    def _get(self, url, bound):
        clock, faults = self.clock, self.faults
        if not self.is_connected():
            clock.sleep(bound)
            raise OSError(113, "EHOSTUNREACH")
        host = re.sub(r"^\w+://([^/:]+).*$", r"\1", url)
        needs_dns = not re.fullmatch(r"[\d.]+", host)   # IP literals skip name resolution
        if needs_dns and faults.active(clock.now, "dns_hang"):
            clock.sleep(self.dns_hang_s)
            raise OSError(-2, "EAI_NONAME")
        if faults.active(clock.now, "connect_timeout"):
            clock.sleep(bound)
            raise OSError(110, "ETIMEDOUT")
        if faults.active(clock.now, "server_down"):
            clock.sleep(0.02)
            raise OSError(111, "ECONNREFUSED")
        if self.sockets_in_use >= self.socket_limit:
            raise OSError(12, "ENOMEM")
        self.sockets_in_use += 1
        self.peak_sockets = max(self.peak_sockets, self.sockets_in_use)
        clock.sleep(self.latency_s)
        now = clock.now
        if faults.active(now, "http_500"):
            return Response(self, "<html><h1>500 Internal Server Error</h1></html>")
        if faults.active(now, "garbage_json"):
            return Response(self, "\x00\xff not json")
        if faults.active(now, "truncated_json"):
            return Response(self, json.dumps(self._serve(url))[:12])
        if faults.active(now, "reset_mid_body"):
            return Response(self, "", failure="reset_mid_body")
        if faults.active(now, "slow_body"):
            return Response(self, "", failure="slow_body")
        return Response(self, json.dumps(self._serve(url)))

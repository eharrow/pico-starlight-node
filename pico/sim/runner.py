"""Runs the real pico/main.py against the simulated board and returns a Report."""

import builtins
import json
import math
import os
import random
import sys
import traceback
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import patch

from .clock import Clock, DeviceReset, HorizonReached
from .fakes import FakeFS, Strip, make_modules
from .net import FaultSchedule, Network
from .oracle import Verdict, judge

PICO_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = PICO_DIR.parent
CONFIG_URL = "http://192.168.178.2:3000/config.json"
MAX_BOOTS = 500


def default_config(animation="fire"):
    cfg = json.loads((REPO_DIR / "SAMPLE_CONFIG.json").read_text())
    cfg["current_animation"] = animation
    return cfg


@dataclass
class Scenario:
    animation: str = "fire"
    duration_s: float = 300.0
    faults: FaultSchedule = field(default_factory=FaultSchedule)
    config_changes: list = field(default_factory=list)   # [(t, config dict)] served from time t
    seed: int = 1
    socket_limit: int = 4
    wifi_sticky: bool = True
    update_interval_s: int = 10
    tick_offset_ms: int = 0
    num_leds: int = 50
    firmware: Path = Path(os.environ.get("SIM_FIRMWARE", PICO_DIR / "main.py"))
    grace_s: float = 60.0
    max_gap_s: float = 2.0
    boot_at_start: bool = True


class Sim:
    """Everything the fake modules need to share."""

    def __init__(self, sc):
        self.clock = Clock(sc.duration_s, sc.tick_offset_ms)
        self.net = Network(self.clock, sc.faults, socket_limit=sc.socket_limit, wifi_sticky=sc.wifi_sticky)
        self.strip = Strip(self.clock, sc.num_leds, stall_threshold_s=sc.max_gap_s)
        self.led_events = []
        self.config_url = CONFIG_URL
        self.update_interval_s = sc.update_interval_s
        self.last_reset_cause = 1
        self.fs = FakeFS()


@dataclass
class Report:
    scenario: Scenario
    sim: Sim
    resets: list = field(default_factory=list)      # (t, reason)
    crashes: list = field(default_factory=list)     # (t, error text)
    exits: list = field(default_factory=list)       # (t, how)
    prints: list = field(default_factory=list)      # (t, boot number, line)
    boots: int = 0
    verdict: Verdict = None

    @property
    def strip(self):
        return self.sim.strip

    @property
    def net(self):
        return self.sim.net

    def grep(self, text):
        return [p for p in self.prints if text in p[2]]

    def format(self, tail=25):
        v, sc = self.verdict, self.scenario
        lines = [
            f"scenario: {sc.animation} for {sc.duration_s:g}s, faults: {sc.faults.describe()}, seed {sc.seed}",
            f"boots={self.boots} resets={self.resets} crashes={self.crashes} exits={self.exits}",
            f"strip writes={self.strip.writes} stalls>{sc.max_gap_s:g}s={[(round(a, 1), round(b, 1)) for a, b in v.stalls][:12]}",
            f"longest stall={v.longest_stall_s:.1f}s total frozen={v.frozen_s:.1f}s permanent_hang={v.hung}",
            f"sockets in use={self.net.sockets_in_use} peak={self.net.peak_sockets} link_up={self.net.link_up} "
            f"link_drops={self.net.link_drops} reconnects={self.net.reconnects}",
            f"max watchdog feed gap={self.sim.clock.max_feed_gap_s:.1f}s",
            "last console lines:",
        ]
        lines += [f"  [{t:8.1f}s boot{b}] {s}" for t, b, s in self.prints[-tail:]]
        return "\n".join(lines)


def run(sc: Scenario) -> Report:
    sim = Sim(sc)
    report = Report(sc, sim)
    random.seed(sc.seed)

    def config_at(now):
        cfg = default_config(sc.animation)
        for t, c in sc.config_changes:
            if t <= now:
                cfg = c
        return cfg

    sim.net.route("thingspeak", lambda now: {"field2": "#ff8800"})
    sim.net.route(CONFIG_URL, config_at)

    boot_no = [0]

    def sim_print(*args, sep=" ", end="\n", **kw):
        if len(report.prints) < 20000:
            report.prints.append((sim.clock.now, boot_no[0], sep.join(str(a) for a in args)))

    source = (sc.firmware).read_text()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        code = compile(source, str(sc.firmware), "exec")

    while report.boots < MAX_BOOTS:
        report.boots += 1
        boot_no[0] = report.boots
        sim.clock.boot()
        sim.net.reset_for_boot()
        sim.strip.reset_for_boot()
        mods = make_modules(sim)
        env = dict(vars(builtins))
        env["print"] = sim_print
        env["open"] = sim.fs.open
        ns = {"__name__": "__main__", "__builtins__": env, "__file__": str(sc.firmware)}
        try:
            try:
                with patch.dict(sys.modules, mods):
                    exec(code, ns)
                report.exits.append((sim.clock.now, "returned"))
            except Exception as e:
                tb = traceback.extract_tb(e.__traceback__)[-1]
                report.crashes.append((round(sim.clock.now, 1), f"{type(e).__name__}: {e} (line {tb.lineno})"))
                sim_print(f"Traceback: {type(e).__name__}: {e}")
            # firmware has stopped; only an armed watchdog (or the end of the experiment) ends this
            sim.clock.advance(math.inf)
        except DeviceReset as r:
            report.resets.append((round(sim.clock.now, 1), r.reason))
            sim.last_reset_cause = 3 if r.reason == "watchdog" else 4
        except HorizonReached:
            break
    report.verdict = judge(report)
    return report

"""Reproductions of the "animation hangs after a network glitch" family, one per hypothesis.

Each test states the behaviour we WANT. Against the unfixed firmware they fail, and the failure message
carries the simulator's timeline so the cause is visible.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sim.net import FaultSchedule
from sim.runner import Scenario, default_config, run


def faults(*items):
    s = FaultSchedule()
    for kind, start, end in items:
        s.add(kind, start, end)
    return s


class WifiBlipTests(unittest.TestCase):
    def test_short_wifi_drop_that_does_not_self_heal_is_recovered(self):
        # H1: the link drops for 5 s; the radio does not come back by itself. Firmware must reconnect.
        r = run(Scenario(duration_s=400, faults=faults(("wifi_down", 60, 65)), wifi_sticky=True))
        self.assertFalse(r.verdict.hung, r.format())
        self.assertTrue(r.net.link_up, r.format())

    def test_blip_that_does_self_heal_only_freezes_briefly(self):
        r = run(Scenario(duration_s=400, faults=faults(("wifi_down", 60, 65)), wifi_sticky=False))
        self.assertFalse(r.verdict.hung, r.format())

    def test_boot_while_wifi_is_down_eventually_starts(self):
        # H1b: power cut -> router and Pico boot together, router is slower. Nothing arms the watchdog yet.
        r = run(Scenario(duration_s=400, faults=faults(("wifi_down", 0, 90))))
        self.assertFalse(r.verdict.hung, r.format())


class NetworkOutageTests(unittest.TestCase):
    def test_animation_keeps_moving_while_the_server_is_unreachable(self):
        # H2: every frame retried the download and blocked for the 5 s timeout. Allow the one
        # unavoidable freeze when the outage is first discovered, nothing more.
        r = run(Scenario(duration_s=300, faults=faults(("connect_timeout", 60, 120))))
        self.assertLessEqual(r.verdict.frozen_s, 6.0, r.format())

    def test_animation_keeps_moving_through_slow_bodies(self):
        r = run(Scenario(duration_s=300, faults=faults(("slow_body", 60, 120))))
        self.assertLessEqual(r.verdict.frozen_s, 6.0, r.format())


class SocketLeakTests(unittest.TestCase):
    def test_failed_reads_do_not_leak_sockets_or_block_later_config_changes(self):
        # H3: r.close() is skipped when r.json() raises, so lwIP runs out of sockets for good
        for kind in ("truncated_json", "reset_mid_body", "http_500", "garbage_json", "slow_body"):
            with self.subTest(fault=kind):
                r = run(Scenario(duration_s=300, faults=faults((kind, 60, 100)),
                                 config_changes=[(150, default_config("snow"))]))
                self.assertEqual(r.net.sockets_in_use, 0, r.format())
                self.assertTrue(r.grep("Now running new animation snow"), r.format())


class CheerLightsTests(unittest.TestCase):
    def test_network_error_inside_cheerlights_does_not_kill_the_main_loop(self):
        # H4: CheerLights downloads inside the generator, so exceptions escape the guarded loop
        r = run(Scenario(animation="cheerlights", duration_s=600, faults=faults(("connect_timeout", 230, 300))))
        self.assertEqual(r.crashes, [], r.format())
        self.assertEqual(r.resets, [], r.format())

    def test_cheerlights_dns_hang_recovers(self):
        r = run(Scenario(animation="cheerlights", duration_s=600, faults=faults(("dns_hang", 230, 300))))
        self.assertEqual(r.crashes, [], r.format())
        self.assertGreater(r.strip.last_write_t, 300, r.format())


class BadConfigTests(unittest.TestCase):
    def test_animation_that_fails_to_start_shows_error_then_recovers(self):
        # H5: ErrorAnimation fallback
        bad = default_config("spooky_rainbows")
        bad["spooky_rainbows"]["speed"] = "fast"
        r = run(Scenario(animation="fire", duration_s=200, config_changes=[(30, bad), (100, default_config("fire"))]))
        self.assertEqual(r.crashes, [], r.format())
        self.assertFalse(r.verdict.hung, r.format())
        self.assertTrue(r.grep("Animation failed to run"), r.format())


if __name__ == "__main__":
    unittest.main()

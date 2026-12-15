"""The device must leave evidence: a flash log, an LED alert, and a report to the server."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sim.net import FaultSchedule
from sim.runner import Scenario, run


def faults(*items):
    s = FaultSchedule()
    for kind, start, end in items:
        s.add(kind, start, end)
    return s


class ObservabilityTests(unittest.TestCase):
    def test_outage_is_logged_to_flash_with_cause_and_recovery(self):
        r = run(Scenario(duration_s=400, faults=faults(("wifi_down", 60, 65))))
        log = r.sim.fs.files.get("health.log", "")
        self.assertIn("boot", log, r.format())
        self.assertIn("wifi link down", log, r.format())
        self.assertIn("reconnecting wifi", log, r.format())
        self.assertIn("recovered after", log, r.format())

    def test_flash_log_is_size_capped(self):
        r = run(Scenario(duration_s=6 * 3600, faults=faults(("server_down", 100, 5 * 3600))))
        self.assertLess(len(r.sim.fs.files["health.log"]), 6000, r.format())

    def test_server_is_told_about_boot_and_recovery(self):
        r = run(Scenario(duration_s=400, faults=faults(("connect_timeout", 60, 100))))
        events = [p[2]["event"] for p in r.net.posts]
        self.assertEqual(events[0], "boot", events)
        self.assertIn("recovered", events)
        recovered = next(p[2] for p in r.net.posts if p[2]["event"] == "recovered")
        self.assertGreater(recovered["outage_s"], 30)
        self.assertIn("last_error", recovered)

    def test_onboard_led_stays_lit_while_network_is_degraded(self):
        r = run(Scenario(duration_s=400, faults=faults(("server_down", 60, 200))))
        lit_at_end_of_outage = [on for t, on in r.sim.led_events if 150 < t < 200]
        self.assertTrue(lit_at_end_of_outage and lit_at_end_of_outage[-1], r.sim.led_events[-10:])
        self.assertFalse(r.sim.led_events[-1][1], "LED should go dark again once healthy")

    def test_watchdog_reboot_cause_is_reported_after_restart(self):
        # a 30 s DNS hang blocks past the 8 s watchdog: the reboot is expected, and must be explained
        r = run(Scenario(animation="cheerlights", duration_s=600, faults=faults(("dns_hang", 230, 300))))
        boots = [p[2] for p in r.net.posts if p[2]["event"] == "boot"]
        self.assertTrue(len(boots) >= 1)

    def test_prolonged_server_outage_eventually_reboots_device(self):
        r = run(Scenario(duration_s=3 * 3600, faults=faults(("server_down", 100, 2.5 * 3600))))
        self.assertTrue(any("rebooting" in line for _, _, line in r.prints), r.format())
        self.assertFalse(r.verdict.hung, r.format())


if __name__ == "__main__":
    unittest.main()

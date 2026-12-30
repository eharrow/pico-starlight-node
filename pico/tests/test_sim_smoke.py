"""Healthy-network behaviour of the real firmware under the simulator."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sim.runner import Scenario, default_config, run

ANIMATIONS = ["spooky_rainbows", "cheerlights", "fire", "snow", "sparkles",
              "alternating_blinkies", "pulse", "rainbows", "tree"]


class SmokeTests(unittest.TestCase):
    def test_every_animation_runs_without_stalling_or_rebooting(self):
        for name in ANIMATIONS:
            with self.subTest(animation=name):
                r = run(Scenario(animation=name, duration_s=120))
                self.assertGreater(r.strip.writes, 0, r.format())
                self.assertFalse(r.verdict.hung, r.format())
                self.assertEqual(r.resets, [], r.format())
                self.assertEqual(r.crashes, [], r.format())
                if name != "cheerlights":
                    self.assertEqual(r.verdict.stalls, [], r.format())

    def test_config_change_switches_animation(self):
        r = run(Scenario(animation="fire", duration_s=90, config_changes=[(30, default_config("snow"))]))
        self.assertTrue(r.grep("Now running new animation snow"), r.format())
        self.assertFalse(r.verdict.hung, r.format())

    def test_shuffle_respects_config_changes(self):
        shuffle = default_config("shuffle")
        shuffle.pop("shuffle", None)
        updated_shuffle = default_config("shuffle")
        updated_shuffle["fire"] = {"unused": 1}
        r = run(Scenario(animation="shuffle", duration_s=110, config_changes=[
            (20, default_config("snow")), (40, shuffle), (70, updated_shuffle),
        ]))
        self.assertEqual(r.crashes, [], r.format())
        self.assertEqual(r.resets, [], r.format())
        self.assertFalse(r.verdict.hung, r.format())
        self.assertTrue(r.grep("Now running new animation snow"), r.format())
        self.assertEqual(len(r.grep("Now running new animation shuffle")), 2, r.format())
        self.assertEqual(len(r.grep("Shuffle: running")), 3, r.format())
        self.assertLess(r.sim.clock.max_feed_gap_s, 8.0, r.format())

    def test_shuffle_rotates_through_tick_wraparound(self):
        r = run(Scenario(animation="shuffle", duration_s=1250, tick_offset_ms=2 ** 30 - 30_000))
        events = r.grep("Shuffle: running")
        self.assertGreaterEqual(len(events), 3, r.format())
        self.assertEqual(r.crashes, [], r.format())
        self.assertEqual(r.resets, [], r.format())
        for current, following in zip(events, events[1:]):
            match = re.fullmatch(r"Shuffle: running (\w+) for (\d+) seconds", current[2])
            self.assertIsNotNone(match, r.format())
            duration = int(match.group(2))
            self.assertGreaterEqual(duration, 60)
            self.assertLessEqual(duration, 600)
            self.assertGreaterEqual(following[0] - current[0], duration)
            self.assertLess(following[0] - current[0], duration + 5)

    def test_watchdog_is_fed_well_inside_its_timeout(self):
        r = run(Scenario(animation="fire", duration_s=120))
        self.assertLess(r.sim.clock.max_feed_gap_s, 2.0, r.format())

    def test_ticks_ms_wraparound_is_harmless(self):
        # ticks_ms wraps at 2**30 ms (~12.4 days); start just before the wrap
        r = run(Scenario(animation="fire", duration_s=120, tick_offset_ms=2 ** 30 - 25_000,
                         config_changes=[(60, default_config("snow"))]))
        self.assertTrue(r.grep("Now running new animation snow"), r.format())
        self.assertFalse(r.verdict.hung, r.format())

    def test_runs_are_deterministic(self):
        a = run(Scenario(animation="sparkles", duration_s=60, seed=7))
        b = run(Scenario(animation="sparkles", duration_s=60, seed=7))
        self.assertEqual((a.strip.writes, a.strip.pixels), (b.strip.writes, b.strip.pixels))


if __name__ == "__main__":
    unittest.main()

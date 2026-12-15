"""Randomised fault schedules. A failure prints the seed; replay it with SIM_FUZZ_SEED=<n>."""

import os
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sim.net import KINDS, FaultSchedule
from sim.runner import Scenario, default_config, run

RUNS = int(os.environ.get("SIM_FUZZ_RUNS", "15"))
ANIMATIONS = ["fire", "snow", "cheerlights", "sparkles", "spooky_rainbows"]


def random_scenario(seed):
    rng = random.Random(seed)
    schedule = FaultSchedule()
    t = rng.uniform(10, 60)
    for _ in range(rng.randint(1, 4)):
        length = rng.choice([1, 3, 5, 10, 30, 90])
        schedule.add(rng.choice(KINDS), t, t + length)
        t += length + rng.uniform(1, 120)
    return Scenario(
        animation=rng.choice(ANIMATIONS),
        duration_s=t + 400,
        faults=schedule,
        wifi_sticky=rng.random() < 0.7,
        seed=seed,
        config_changes=[(t + 100, default_config("snow"))],
    )


class FuzzTests(unittest.TestCase):
    def test_random_faults_never_leave_the_lights_hung(self):
        only = os.environ.get("SIM_FUZZ_SEED")
        seeds = [int(only)] if only else range(RUNS)
        for seed in seeds:
            sc = random_scenario(seed)
            with self.subTest(seed=seed, faults=sc.faults.describe(), animation=sc.animation, sticky=sc.wifi_sticky):
                r = run(sc)
                self.assertFalse(r.verdict.hung, r.format())
                self.assertEqual(r.crashes, [], r.format())
                self.assertLessEqual(r.net.sockets_in_use, 1, r.format())
                self.assertTrue(r.net.link_up, r.format())
                self.assertTrue(r.grep("Now running new animation snow") or sc.animation == "snow", r.format())


if __name__ == "__main__":
    unittest.main()

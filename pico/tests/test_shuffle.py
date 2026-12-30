import random
import types
import unittest
from unittest.mock import Mock, patch

from pico.tests.test_download import load_firmware
from pico.sim.clock import TICKS_PERIOD, Clock


class ShuffleTests(unittest.TestCase):
    def setUp(self):
        self.firmware = load_firmware()
        self.now = TICKS_PERIOD - 30_000
        self.firmware.time = types.SimpleNamespace(
            ticks_ms=lambda: self.now % TICKS_PERIOD,
            ticks_diff=Clock.ticks_diff,
        )
        self.started = []
        self.stopped = []
        started = self.started
        stopped = self.stopped

        class Child:
            def __init__(self, key):
                self.config_key = key

            def start(self):
                pass

            def stop(self):
                stopped.append(self.config_key)

            def run(self, config):
                started.append((self.config_key, config))
                while True:
                    yield

        self.firmware.ALL_ANIMATIONS = {key: Child(key) for key in ("a", "b", "c")}
        self.shuffle = self.firmware.Shuffle()
        self.shuffle.start()

    def test_cycles_timing_defaults_and_wraparound(self):
        candidates = []

        def choose(options):
            candidates.append([child.config_key for child in options])
            return options[0]

        durations = [60, 600, 60, 600, 60, 600]
        self.firmware.choice = choose
        self.firmware.randint = Mock(side_effect=durations + [60])
        iterator = self.shuffle.run({"a": {"speed": 3}})
        with patch("builtins.print"):
            next(iterator)
            for duration in durations:
                self.now += duration * 1000 - 1
                count = len(self.started)
                next(iterator)
                self.assertEqual(len(self.started), count)
                self.now += 1
                next(iterator)

        self.assertEqual([name for name, _ in self.started[:6]], ["a", "b", "c", "a", "b", "c"])
        self.assertNotIn("c", candidates[3])
        self.assertEqual(self.started[0][1], {"speed": 3})
        self.assertEqual(self.started[1][1], {})
        self.assertTrue(all(call.args == (60, 600) for call in self.firmware.randint.call_args_list))
        self.shuffle.stop()
        self.assertEqual(self.stopped[-1], "a")
        iterator.close()

    def test_invalid_child_section_is_not_silently_ignored(self):
        self.firmware.choice = lambda options: options[0]
        iterator = self.shuffle.run({"a": None})
        with self.assertRaisesRegex(ValueError, "config section a must be an object"):
            next(iterator)

    def test_two_cycles_include_every_registered_animation(self):
        names = list(load_firmware().ALL_ANIMATIONS)
        child_type = type(self.firmware.ALL_ANIMATIONS["a"])
        self.firmware.ALL_ANIMATIONS = {name: child_type(name) for name in names}
        self.firmware.choice = random.Random(7).choice
        self.firmware.randint = lambda low, high: low
        iterator = self.shuffle.run({})
        with patch("builtins.print"):
            next(iterator)
            for _ in range(2 * len(names) - 1):
                self.now += 60_000
                next(iterator)
        selected = [name for name, _ in self.started]
        self.assertEqual(set(selected[:len(names)]), set(names))
        self.assertEqual(set(selected[len(names):]), set(names))
        self.assertNotEqual(selected[len(names) - 1], selected[len(names)])
        self.shuffle.stop()
        iterator.close()

    def test_closing_old_iterator_does_not_stop_restarted_child(self):
        self.firmware.choice = lambda options: options[0]
        old_iterator = self.shuffle.run({})
        with patch("builtins.print"):
            next(old_iterator)
            self.shuffle.stop()
            self.shuffle.start()
            new_iterator = self.shuffle.run({})
            next(new_iterator)
            stops_before_close = list(self.stopped)
            old_iterator.close()
        self.assertEqual(self.stopped, stops_before_close)
        self.shuffle.stop()
        new_iterator.close()

    def test_shuffle_loads_without_a_section(self):
        config = {"current_animation": "shuffle"}
        animation, settings = self.firmware.load_animation_from_config(config)
        self.assertEqual(animation.config_key, "shuffle")
        self.assertIs(settings, config)

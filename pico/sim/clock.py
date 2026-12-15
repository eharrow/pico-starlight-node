"""Virtual time. Nothing in the simulator ever waits for real."""

TICKS_PERIOD = 2 ** 30  # MicroPython's time.ticks_ms() wraps at 2**30 on RP2


class DeviceReset(BaseException):
    """The board rebooted (watchdog or machine.reset). BaseException so firmware `except Exception` can't hide it."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class HorizonReached(BaseException):
    """The virtual experiment is over."""


class Clock:
    def __init__(self, horizon_s, tick_offset_ms=0):
        self.now = 0.0
        self.horizon = float(horizon_s)
        self.tick_offset_ms = tick_offset_ms
        self.boot_t = 0.0
        self.wdt_timeout_s = None
        self.wdt_fed_at = None
        self.wdt_feeds = 0
        self.max_feed_gap_s = 0.0
        self.poll_cost_s = 5e-4

    def boot(self):
        self.boot_t = self.now
        self.wdt_timeout_s = None
        self.wdt_fed_at = None

    def advance(self, dt):
        if dt <= 0:
            return
        target = self.now + dt
        deadline = None
        if self.wdt_timeout_s is not None:
            deadline = self.wdt_fed_at + self.wdt_timeout_s
        if deadline is not None and deadline <= target and deadline < self.horizon:
            self.now = deadline
            raise DeviceReset("watchdog")
        if target >= self.horizon:
            self.now = self.horizon
            raise HorizonReached()
        self.now = target

    # MicroPython time API
    def sleep(self, seconds):
        self.advance(seconds)

    def sleep_ms(self, ms):
        self.advance(ms / 1000.0)

    def ticks_ms(self):
        # busy loops that never sleep (Snow, CheerLights) still burn CPU time on real hardware
        self.advance(self.poll_cost_s)
        return (int((self.now - self.boot_t) * 1000) + self.tick_offset_ms) % TICKS_PERIOD

    @staticmethod
    def ticks_diff(a, b):
        return ((a - b + TICKS_PERIOD // 2) % TICKS_PERIOD) - TICKS_PERIOD // 2

    def arm_wdt(self, timeout_ms):
        if timeout_ms > 8388:
            raise ValueError("RP2 watchdog timeout must be <= 8388 ms")
        self.wdt_timeout_s = timeout_ms / 1000.0
        self.wdt_fed_at = self.now

    def feed_wdt(self):
        self.max_feed_gap_s = max(self.max_feed_gap_s, self.now - self.wdt_fed_at)
        self.wdt_fed_at = self.now
        self.wdt_feeds += 1

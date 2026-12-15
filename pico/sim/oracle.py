"""The outside judge. Decides hung / recovered from what the strip did, never from the firmware's own claims."""

from dataclasses import dataclass, field

# animations that legitimately stop writing once their one-off colour is set
STATIC_ANIMATIONS = {"cheerlights"}


@dataclass
class Verdict:
    stalls: list = field(default_factory=list)    # (start, end) gaps with no strip write
    longest_stall_s: float = 0.0
    frozen_s: float = 0.0
    hung: bool = False                            # still not animating after faults ended + grace
    settle_from: float = 0.0


def judge(report):
    sc, strip = report.scenario, report.strip
    horizon = sc.duration_s
    stalls = list(strip.write_stalls)
    if strip.last_write_t is None:
        stalls.append((0.0, horizon))
    elif horizon - strip.last_write_t > sc.max_gap_s:
        stalls.append((strip.last_write_t, horizon))

    settle_from = min(horizon - sc.max_gap_s, sc.faults.last_end + sc.grace_s)
    v = Verdict(stalls=stalls, settle_from=settle_from)
    v.longest_stall_s = max((b - a for a, b in stalls), default=0.0)
    v.frozen_s = sum(b - a for a, b in stalls)
    if sc.animation not in STATIC_ANIMATIONS:
        v.hung = any(b > settle_from for a, b in stalls)
    return v

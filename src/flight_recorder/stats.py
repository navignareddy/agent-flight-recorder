"""How far a measured pass rate can be trusted."""

from math import sqrt


def likely_range(passes: int, runs: int) -> tuple[float, float]:
    """The 95% Wilson interval: where the true pass rate probably lies.

    Unlike the usual plus-or-minus formula, it stays sensible for small counts and for 0% or 100%.
    """
    if runs == 0:
        return 0.0, 1.0
    z = 1.96
    rate = passes / runs
    middle = rate + z * z / (2 * runs)
    spread = z * sqrt(rate * (1 - rate) / runs + z * z / (4 * runs * runs))
    scale = 1 + z * z / runs
    return max(0.0, (middle - spread) / scale), min(1.0, (middle + spread) / scale)

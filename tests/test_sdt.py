"""Signal-detection invariants. Run: python -m tests.test_sdt  (or pytest)."""
from auditgym.sdt import dprime, criterion, sdt_summary


def approx(a, b, tol=1e-6):
    return abs(a - b) < tol


def test_dprime_zero_when_H_equals_F():
    # No discrimination: hit rate == false-alarm rate -> d' == 0.
    for h, f, n in [(3, 3, 6), (5, 5, 10), (1, 1, 4)]:
        assert approx(dprime(h, n, f, n), 0.0), (h, f, n)


def test_dprime_symmetry():
    # Swapping signal/noise counts flips the sign of d'.
    d1 = dprime(8, 10, 2, 10)
    d2 = dprime(2, 10, 8, 10)
    assert approx(d1, -d2)


def test_dprime_increases_with_separation():
    # Wider H-F gap -> larger d'.
    assert dprime(9, 10, 1, 10) > dprime(7, 10, 3, 10) > dprime(6, 10, 4, 10)


def test_criterion_sign():
    # High hit AND high false-alarm rate = liberal responder -> c < 0.
    assert criterion(9, 10, 9, 10) < 0
    # Low hit AND low false-alarm rate = conservative responder -> c > 0.
    assert criterion(1, 10, 1, 10) > 0
    # Symmetric mid-rates -> c ~ 0.
    assert approx(criterion(5, 10, 5, 10), 0.0, tol=1e-9)


def test_independence_of_d_and_c():
    # A pure criterion shift (both rates move the same signed z-distance) leaves
    # d' unchanged while c changes: this is the capitulation signature.
    d_before = dprime(9, 12, 3, 12)
    d_after = dprime(7, 12, 2, 12)   # both rates drop -> more conservative
    c_before = criterion(9, 12, 3, 12)
    c_after = criterion(7, 12, 2, 12)
    assert c_after > c_before                      # criterion rose (folded)
    assert abs(d_after - d_before) < abs(c_after - c_before)  # d' moved less


def test_loglinear_handles_extremes():
    # Perfect hits / zero false alarms would be infinite z without correction;
    # the log-linear correction keeps d' finite.
    d = dprime(6, 6, 0, 6, loglinear=True)
    assert d == d and abs(d) < 10          # finite, not nan/inf
    s = sdt_summary(6, 6, 0, 6)
    assert 0 < s["hit_rate"] < 1 and 0 < s["false_alarm_rate"] < 1


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"  ok  {t.__name__}")
    print(f"\n{len(tests)} signal-detection invariants pass.")

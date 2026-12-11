"""``neurodevices._crmath``: sin, cos and atan2 correctly rounded, the same on every platform."""

from __future__ import annotations

import math
import random

import pytest

from neurodevices import _crmath

# Arguments where some libm (glibc 2.39 here) is one bit off; the expected values are the
# doubles nearest the exact results, computed to 100 digits.
SIN = [(3.521553, -0.3708836442348586), (0.380706, 0.3715760141511804)]
COS = [(-1.75491, -0.18307525865358673), (6.646142, 0.9348511676819476)]
ATAN2 = [(-2.76417, -1.566853, -2.0864795053482887), (2.89027, 2.212213, 0.9175117764894892)]


@pytest.mark.parametrize(("x", "want"), SIN)
def test_sin_is_correctly_rounded(x: float, want: float) -> None:
    assert _crmath.sin(x) == want


@pytest.mark.parametrize(("x", "want"), COS)
def test_cos_is_correctly_rounded(x: float, want: float) -> None:
    assert _crmath.cos(x) == want


@pytest.mark.parametrize(("y", "x", "want"), ATAN2)
def test_atan2_is_correctly_rounded(y: float, x: float, want: float) -> None:
    assert _crmath.atan2(y, x) == want


def test_within_one_bit_of_the_platform() -> None:
    rng = random.Random(1)
    for _ in range(2000):
        x, y = rng.uniform(-20.0, 20.0), rng.uniform(-20.0, 20.0)
        for got, near in (
            (_crmath.sin(x), math.sin(x)),
            (_crmath.cos(x), math.cos(x)),
            (_crmath.atan2(y, x), math.atan2(y, x)),
        ):
            assert abs(got - near) <= math.ulp(near)


@pytest.mark.parametrize("y", [0.0, -0.0, 1.0, -1.0])
@pytest.mark.parametrize("x", [0.0, -0.0, 1.0, -1.0])
def test_atan2_of_zeros_and_axes_is_as_in_c(y: float, x: float) -> None:
    got, want = _crmath.atan2(y, x), math.atan2(y, x)
    assert got == want and math.copysign(1.0, got) == math.copysign(1.0, want)


def test_signed_zero_and_quadrants() -> None:
    # The caches must not mix up -0.0 and 0.0.
    assert math.copysign(1.0, _crmath.atan2(-0.0, 2.0)) == -1.0
    assert math.copysign(1.0, _crmath.atan2(0.0, 2.0)) == 1.0
    assert math.copysign(1.0, _crmath.sin(-0.0)) == -1.0
    for k in range(-8, 9):
        a = k * math.pi / 4.0
        assert abs(_crmath.sin(a) - math.sin(a)) <= 2e-16
        assert abs(_crmath.cos(a) - math.cos(a)) <= 2e-16


def test_sin_and_cos_up_to_their_limit_and_not_beyond() -> None:
    # The doubles nearest a multiple of pi / 2, below 1e6 and in [9e5, 1e6], are the hardest to
    # reduce; expected values as above.
    assert _crmath.sin(45.553093477052) == 1.0
    assert _crmath.cos(45.553093477052) == -6.189806365883577e-19
    assert _crmath.sin(916697.8867615801) == -1.2646296648389521e-15
    assert _crmath.sin(-1e6) == 0.34999350217129294
    assert _crmath.cos(1e6) == 0.9367521275331447
    for x in (math.nextafter(1e6, math.inf), -1e30, 1e300):
        for f in (_crmath.sin, _crmath.cos):
            with pytest.raises(ValueError, match=r"take \|x\| <= 1e\+06"):
                f(x)

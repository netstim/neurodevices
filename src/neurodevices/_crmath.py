"""``sin``, ``cos`` and ``atan2`` correctly rounded: the double nearest the exact value, the same
on every platform; ``sin`` and ``cos`` for ``|x| <= 1e6`` (:data:`SINCOS_LIMIT`) only, beyond
that they raise ``ValueError``.

The platform's ``math`` functions are not: glibc, macOS and Windows differ in the last bit for
some arguments. The cortical-array mesh (:mod:`neurodevices.grids.mesh`) decides its triangles
by comparing angles that are equal on paper, so a last bit there changes the mesh. Computed in
:mod:`decimal` to 40 digits and rounded once to a double, these give the same bits everywhere.
"""

from __future__ import annotations

import math
from decimal import Decimal, localcontext
from functools import lru_cache

__all__ = ["SINCOS_LIMIT", "atan2", "cos", "sin"]

_DIGITS = 40
_EPS = Decimal(10) ** -(_DIGITS + 4)
_TABLE = 64  # atan's argument is reduced by the nearest k / _TABLE

#: The largest ``|x|`` :func:`sin` and :func:`cos` take: their reduction by pi / 2 is off by
#: about 1e-45 * ``|x|``, far below the last bit of the result up to here, not at 1e30.
SINCOS_LIMIT = 1e6


def _atan_series(z: Decimal) -> Decimal:
    """atan(z) for small |z| (Taylor series)."""
    z2 = z * z
    total = term = z
    k = 1
    while abs(term) > _EPS * k:
        term = -term * z2
        k += 2
        total += term / k
    return total


def _pi() -> Decimal:
    with localcontext() as ctx:
        ctx.prec = _DIGITS + 10
        return +(16 * _atan_series(Decimal(1) / 5) - 4 * _atan_series(Decimal(1) / 239))


with localcontext() as _ctx:
    _ctx.prec = _DIGITS + 10
    _PI = _pi()
    _ATAN = [
        _atan_series(Decimal(k) / _TABLE) if k < _TABLE else _PI / 4 for k in range(_TABLE + 1)
    ]


def _atan01(z: Decimal) -> Decimal:
    """atan(z) for 0 <= z <= 1: atan(c) + atan((z - c) / (1 + z c)), c the nearest k / 64."""
    k = int((z * _TABLE).to_integral_value())
    c = Decimal(k) / _TABLE
    return _ATAN[k] + _atan_series((z - c) / (1 + z * c))


def atan2(y: float, x: float) -> float:
    """``math.atan2(y, x)``, correctly rounded; signed zeros as in C."""
    if not (math.isfinite(x) and math.isfinite(y)):
        return math.atan2(y, x)
    if y == 0.0:
        return math.copysign(math.pi if math.copysign(1.0, x) < 0.0 else 0.0, y)
    if x == 0.0:
        return math.copysign(math.pi / 2.0, y)
    return _atan2(y, x)


@lru_cache(maxsize=1 << 14)  # never sees a zero: the cache would not tell -0.0 from 0.0
def _atan2(y: float, x: float) -> float:
    with localcontext() as ctx:
        ctx.prec = _DIGITS
        ay, ax = abs(Decimal(y)), abs(Decimal(x))
        a = _atan01(ay / ax) if ay <= ax else _PI / 2 - _atan01(ax / ay)
        if x < 0.0:
            a = _PI - a
        return math.copysign(float(a), y)


@lru_cache(maxsize=1 << 12)
def _sincos(x: float) -> tuple[float, float]:
    if abs(x) > SINCOS_LIMIT:
        raise ValueError(f"sin and cos take |x| <= {SINCOS_LIMIT:g}, not {x!r}")
    with localcontext() as ctx:
        ctx.prec = _DIGITS + 10
        d = Decimal(x)
        quarter = _PI / 2
        q = int((d / quarter).to_integral_value())
        r = d - q * quarter  # |r| <= pi / 4
        r2 = r * r
        s = term = r
        k = 1
        while abs(term) > _EPS:
            term = -term * r2 / ((k + 1) * (k + 2))
            k += 2
            s += term
        c = term = Decimal(1)
        k = 0
        while abs(term) > _EPS:
            term = -term * r2 / ((k + 1) * (k + 2))
            k += 2
            c += term
        s, c = ((s, c), (c, -s), (-s, -c), (-c, s))[q % 4]
        return float(s), float(c)


def sin(x: float) -> float:
    """``math.sin(x)``, correctly rounded; ``ValueError`` for ``|x|`` > :data:`SINCOS_LIMIT`."""
    if x == 0.0 or not math.isfinite(x):
        return math.sin(x)
    return _sincos(x)[0]


def cos(x: float) -> float:
    """``math.cos(x)``, correctly rounded; ``ValueError`` for ``|x|`` > :data:`SINCOS_LIMIT`."""
    if x == 0.0 or not math.isfinite(x):
        return math.cos(x)
    return _sincos(x)[1]

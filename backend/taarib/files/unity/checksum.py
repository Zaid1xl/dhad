"""Keeps the checksum of a changed bundle as it was.

Games with Addressables can have the CRC-32 of every bundle's contents in a list, and do not load one
that differs. Between two objects lie a few unused bytes. Four of them are enough to reach any sum."""

import zlib

_POLYNOMIAL = 0xEDB88320


def _times(matrix: list[int], value: int) -> int:
    result = 0
    for column in matrix:
        if value & 1:
            result ^= column
        value >>= 1
    return result


def correction(now: int, wanted: int, after: int) -> bytes:
    """What to write over four zero bytes that have `after` more bytes behind them."""
    # One bit back in time, as a matrix. Then to the power of all bits from the four bytes on.
    back = [((1 << n ^ _POLYNOMIAL) << 1 | 1) & 0xFFFFFFFF if n == 31 else 1 << (n + 1) for n in range(32)]
    value, steps = now ^ wanted, 8 * (after + 4)
    while steps:
        if steps & 1:
            value = _times(back, value)
        back = [_times(back, column) for column in back]
        steps >>= 1
    return value.to_bytes(4, "little")


def keep(parts: list[bytes], which: int, slack: int, wanted: int) -> bytes:
    """Part `which`, changed at the unused bytes at `slack` so that all parts together have the sum."""
    now = 0
    for part in parts:
        now = zlib.crc32(part, now)
    part = parts[which]
    after = len(part) - slack - 4 + sum(len(p) for p in parts[which + 1 :])
    return part[:slack] + correction(now, wanted, after) + part[slack + 4 :]

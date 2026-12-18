"""Reference consensus arithmetic for PBTC mainnet engineering.

This module is deliberately not wired into the devnet chain. Network parameters
must be frozen in a reviewed, versioned consensus specification first.
"""
from __future__ import annotations

UINT256_MAX = (1 << 256) - 1


def decode_compact(bits: int, *, pow_limit: int | None = None, require_canonical: bool = True) -> int:
    """Decode Bitcoin-style compact target and reject negative/zero/overflow values."""
    if not isinstance(bits, int) or bits < 0 or bits > 0xFFFFFFFF:
        raise ValueError("compact target must be uint32")
    size = bits >> 24
    word = bits & 0x007FFFFF
    negative = bool(bits & 0x00800000) and word != 0
    if negative:
        raise ValueError("negative compact target")
    if word == 0:
        raise ValueError("zero compact target")
    if size <= 3:
        target = word >> (8 * (3 - size))
    else:
        target = word << (8 * (size - 3))
    if target <= 0 or target > UINT256_MAX:
        raise ValueError("compact target overflow")
    if require_canonical and encode_compact(target) != bits:
        raise ValueError("non-canonical compact target")
    if pow_limit is not None and target > pow_limit:
        raise ValueError("target exceeds proof-of-work limit")
    return target


def encode_compact(target: int) -> int:
    """Encode a positive uint256 target using Bitcoin compact representation."""
    if not isinstance(target, int) or target <= 0 or target > UINT256_MAX:
        raise ValueError("target must be a positive uint256")
    size = (target.bit_length() + 7) // 8
    if size <= 3:
        compact = target << (8 * (3 - size))
    else:
        compact = target >> (8 * (size - 3))
    if compact & 0x00800000:
        compact >>= 8
        size += 1
    return (size << 24) | (compact & 0x007FFFFF)


def block_proof(bits: int, *, pow_limit: int | None = None) -> int:
    """Return per-block chainwork, matching floor(2^256 / (target + 1))."""
    target = decode_compact(bits, pow_limit=pow_limit)
    return (1 << 256) // (target + 1)


def median_time_past(previous_timestamps: list[int], window: int = 11) -> int:
    """Median of up to the most recent `window` ancestor timestamps."""
    if window <= 0:
        raise ValueError("window must be positive")
    if not previous_timestamps:
        raise ValueError("at least one ancestor timestamp is required")
    values = previous_timestamps[-window:]
    if any(not isinstance(x, int) or x < 0 for x in values):
        raise ValueError("timestamps must be non-negative integers")
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def retarget_bits(
    previous_bits: int,
    first_timestamp: int,
    last_timestamp: int,
    *,
    interval: int,
    target_spacing: int,
    pow_limit: int,
) -> int:
    """Calculate a clamped interval retarget; caller decides exact boundary heights."""
    if interval <= 0 or target_spacing <= 0:
        raise ValueError("interval and target_spacing must be positive")
    previous_target = decode_compact(previous_bits, pow_limit=pow_limit)
    target_timespan = interval * target_spacing
    actual_timespan = last_timestamp - first_timestamp
    actual_timespan = max(target_timespan // 4, min(actual_timespan, target_timespan * 4))
    new_target = previous_target * actual_timespan // target_timespan
    new_target = min(new_target, pow_limit)
    return encode_compact(new_target)

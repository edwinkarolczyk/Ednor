"""Screen-only outlines of the planned pieces. No stock, kerf or CNC arithmetic."""
from math import isfinite, radians, tan


def strip_outlines(parts, top, bottom):
    """Return one polygon per (screen start, screen end, left angle, right angle).

    Angles keep their sign. When two different slopes meet, separate their
    outlines on screen only. Keep the drawing within the nominal stock strip.
    """
    half_h = max(0, bottom - top) / 2
    limits = [max(0, end - start) * .18 for start, end, _, _ in parts]
    starts, ends, slopes = [], [], []

    def delta(angle):
        a = float(angle)
        return half_h * tan(radians(a)) if isfinite(a) and abs(a) <= 60 else 0.0

    def scaled(left, right, cap):
        factor = min(1.0, cap / max(1.0, abs(left), abs(right)))
        return left * factor, right * factor

    for start, end, left, right in parts:
        starts.append(start)
        ends.append(end)
        slopes.append([delta(left), delta(right)])

    if not parts:
        return []
    slopes[0][0], _ = scaled(slopes[0][0], 0, min(11, limits[0]))
    slopes[-1][1], _ = scaled(slopes[-1][1], 0, min(11, limits[-1]))
    starts[0] += abs(slopes[0][0])
    ends[-1] -= abs(slopes[-1][1])

    for i in range(len(parts) - 1):
        previous, following = scaled(slopes[i][1], slopes[i + 1][0], min(11, limits[i], limits[i + 1]))
        slopes[i][1], slopes[i + 1][0] = previous, following
        # Both endpoints must remain in sequence; only a screen gap is adjusted.
        shortage = max(0.0, abs(previous - following) - (starts[i + 1] - ends[i]))
        ends[i] -= shortage / 2
        starts[i + 1] += shortage / 2

    return [
        (start + left, top, end + right, top, end - right, bottom, start - left, bottom)
        for start, end, (left, right) in zip(starts, ends, slopes)
    ]

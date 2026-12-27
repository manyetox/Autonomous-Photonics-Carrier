"""Paraxial thin-lens model of a relay of lenses between a fixed target (z = 0) and a sensor (z = L)."""
import math


def _system(positions, focals, track):
    """Ray-transfer matrix (A, B, C, D) from the target plane to the sensor plane."""
    a, b, c, d = 1.0, 0.0, 0.0, 1.0
    z = 0.0
    for zi, f in zip(positions, focals):
        gap = zi - z
        a, b = a + gap * c, b + gap * d             # free space
        c, d = c - a / f, d - b / f                 # thin lens
        z = zi
    gap = track - z
    return a + gap * c, b + gap * d, c, d


def magnification(positions, focals, track):
    return _system(positions, focals, track)[0]


def defocus(positions, focals, track):
    """Distance from the sensor to the image plane (mm); 0 means in focus. Positive: image behind the sensor."""
    _, b, _, d = _system(positions, focals, track)
    return math.inf if d == 0 else -b / d


def focus_sensitivity(positions, focals, track, step=0.01):
    """Image shift along the axis per mm of travel of each lens."""
    out = []
    for i in range(len(positions)):
        hi = list(positions); lo = list(positions)
        hi[i] += step; lo[i] -= step
        out.append((defocus(hi, focals, track) - defocus(lo, focals, track)) / (2 * step))
    return out


def _last_lens_positions(image_z, focal, track):
    """Positions of the last lens that relay an intermediate image at image_z onto the sensor."""
    span = track - image_z
    disc = span * span - 4 * span * focal
    if not math.isfinite(span) or disc < 0: return []
    root = math.sqrt(disc)
    return [image_z + (span + root) / 2, image_z + (span - root) / 2]


def _image_after(positions, focals):
    z_obj = 0.0
    for z, f in zip(positions, focals):
        s = z - z_obj
        if abs(s) < 1e-9: z_obj = z; continue      # object in the lens plane images onto itself
        if abs(s - f) < 1e-9: return None          # object at the focal point: image at infinity
        z_obj = z + 1 / (1 / f - 1 / s)
    return z_obj


def solve_layout(focals, track, target_magnification, min_lens_gap, min_end_gap, grid=1.0):
    """Lens positions (mm from the target) that image the target on the sensor at |magnification|.

    Lenses stay in the given order. Of all layouts that meet the spacing limits, returns the one with the
    widest spacing margin. Raises ValueError when no layout exists.
    """
    n = len(focals)
    if n < 2: raise ValueError("The layout solver needs at least two lenses")
    if not (math.isfinite(target_magnification) and target_magnification > 0):
        raise ValueError("magnification must be a positive number")

    def complete(front, branch):
        """Front lens positions -> the in-focus layout on one branch of the last lens, or None."""
        image = _image_after(front, focals[:-1])
        if image is None: return None
        roots = _last_lens_positions(image, focals[-1], track)
        if not roots: return None
        z = roots[branch]
        if z < front[-1] + min_lens_gap or z > track - min_end_gap: return None
        return front + [z]

    def error(front, branch):
        p = complete(front, branch)
        return None if p is None else (abs(magnification(p, focals, track)) - target_magnification, p)

    def margin(p):
        gaps = [p[0]] + [p[i + 1] - p[i] for i in range(n - 1)] + [track - p[-1]]
        return min(min(gaps[1:-1]) - min_lens_gap, min(gaps[0], gaps[-1]) - min_end_gap)

    def prefixes(prefix, count):
        if count == 0:
            yield prefix; return
        z = (prefix[-1] + min_lens_gap) if prefix else min_end_gap
        stop = track - min_end_gap - (n - 1 - len(prefix)) * min_lens_gap
        while z <= stop + 1e-9:
            yield from prefixes(prefix + [z], count - 1)
            z += grid

    best = None
    for prefix in prefixes([], n - 2):
        start = (prefix[-1] + min_lens_gap) if prefix else min_end_gap
        stop = track - min_end_gap - min_lens_gap
        for branch in (0, 1):
            previous = None
            z = start
            while z <= stop + 1e-9:
                current = error(prefix + [z], branch)
                if current and previous and (current[0] > 0) != (previous[1][0] > 0):
                    lo, hi = previous, (z, current)          # the exact magnification lies between them
                    for _ in range(40):
                        mid_z = (lo[0] + hi[0]) / 2
                        mid = error(prefix + [mid_z], branch)
                        if mid is None: break
                        if (mid[0] > 0) == (lo[1][0] > 0): lo = (mid_z, mid)
                        else: hi = (mid_z, mid)
                    found = min((lo[1], hi[1]), key=lambda e: abs(e[0]))
                    if abs(found[0]) < 1e-4 * target_magnification and (best is None or margin(found[1]) > best[0]):
                        best = (margin(found[1]), found[1])
                previous = (z, current) if current else None
                z += grid
    if best is None:
        raise ValueError(f"No layout gives {target_magnification:g}x with these lenses, track and spacing limits")
    positions = best[1]
    return dict(positions_mm=[round(z, 2) for z in positions],
                magnification=round(magnification(positions, focals, track), 4),
                defocus_mm=round(defocus(positions, focals, track), 4),
                spacing_margin_mm=round(best[0], 1),
                image_shift_per_mm=[round(s, 3) for s in focus_sensitivity(positions, focals, track)])

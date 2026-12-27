"""Image sensor at the end of the optical track: grab a frame and reduce it to numbers a model can plan with."""
import math
import time
from http.client import HTTPException
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import cv2
import numpy as np


def grab(source, timeout_s=10.0):
    """Return one BGR or grey frame from an http(s) snapshot URL, an OpenCV camera index or an image file."""
    if isinstance(source, int) or (isinstance(source, str) and source.isdigit()):
        capture = cv2.VideoCapture(int(source))
        try:
            ok, frame = capture.read()
            for _ in range(2):                      # drop buffered frames so the image is current
                ok2, frame2 = capture.read()
                if ok2: ok, frame = ok2, frame2
        finally:
            capture.release()
        if not ok: raise RuntimeError(f"Camera {source} returned no frame")
        return frame
    if isinstance(source, str) and source.lower().startswith(("http://", "https://")):
        try:
            with build_opener(ProxyHandler({})).open(source, timeout=timeout_s) as response:
                data = np.frombuffer(response.read(), np.uint8)
        except (OSError, HTTPException) as exc:
            raise RuntimeError(f"No image from the sensor at {source}: {exc}") from None
        frame = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data.size else None
        if frame is None: raise RuntimeError(f"The sensor at {source} did not return an image")
        return frame
    frame = cv2.imread(str(Path(source).expanduser()), cv2.IMREAD_UNCHANGED)
    if frame is None: raise RuntimeError(f"Cannot read an image from {source}")
    return frame


def to_grey(frame):
    if frame.ndim == 3:
        frame = cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2GRAY)
    if frame.dtype != np.uint8:                    # scale by the full range of the type, not by the frame's content
        if np.issubdtype(frame.dtype, np.integer): full = float(np.iinfo(frame.dtype).max)
        else: full = 1.0 if float(frame.max(initial=0)) <= 1.0 else 255.0
        frame = np.clip(frame.astype(np.float32) * (255.0 / full), 0, 255).astype(np.uint8)
    return frame


def sharpness(grey):
    """Gradient energy, divided by the squared mean brightness so that exposure changes do not move it."""
    small = grey if grey.shape[1] <= 1280 else cv2.resize(grey, (1280, round(grey.shape[0] * 1280 / grey.shape[1])),
                                                           interpolation=cv2.INTER_AREA)
    f = small.astype(np.float32)
    gx = cv2.Sobel(f, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(f, cv2.CV_32F, 0, 1, ksize=3)
    mean = float(f.mean())
    return 0.0 if mean < 1 else float((gx * gx + gy * gy).mean()) / (mean * mean)


class ScaleMatcher:
    """Estimate magnification by finding the frame's centre inside a reference picture of the target.

    reference: grey picture of the whole target, bright where the target transmits, at a known scale
    (reference_mm_per_px). It must cover at least the area the sensor sees at the lowest magnification.
    sensor_mm_per_px: pixel pitch of the delivered frame (pitch x binning).
    """

    def __init__(self, reference, reference_mm_per_px, sensor_mm_per_px, magnification_range=(0.3, 2.5),
                 work_width=256):
        self.reference = to_grey(reference)
        self.reference_mm_per_px = float(reference_mm_per_px)
        self.sensor_mm_per_px = float(sensor_mm_per_px)
        self.range = (float(magnification_range[0]), float(magnification_range[1]))
        self.work_width = int(work_width)

    def _score(self, patch, patch_mm_per_px):
        """Best normalised cross-correlation of the patch inside the reference resampled to the patch's scale."""
        factor = self.reference_mm_per_px / patch_mm_per_px
        height, width = self.reference.shape
        size = (max(1, round(width * factor)), max(1, round(height * factor)))
        if size[0] < patch.shape[1] or size[1] < patch.shape[0] or size[0] * size[1] > 40_000_000:
            return -1.0
        scaled = cv2.resize(self.reference, size, interpolation=cv2.INTER_AREA if factor < 1 else cv2.INTER_LINEAR)
        return float(cv2.matchTemplate(scaled, patch, cv2.TM_CCOEFF_NORMED).max())

    def match(self, grey):
        """Find the magnification. Returns a dict: magnification (None for a featureless frame), match_score
        (peak correlation, -1..1; low means the target is not in view), image_rotated_180 (lenses can turn the
        image upside down, so both ways are tried) and, when a clearly different magnification matches almost
        as well, alternative_magnification and alternative_score."""
        shrink = self.work_width / grey.shape[1]
        work = cv2.resize(grey, (self.work_width, max(8, round(grey.shape[0] * shrink))), interpolation=cv2.INTER_AREA)
        h, w = work.shape
        upright = work[h // 4:h - h // 4, w // 4:w - w // 4]        # central half: least affected by distortion
        if float(upright.std()) < 2.0: return dict(magnification=None, match_score=0.0)     # featureless frame
        patches = (upright, cv2.rotate(upright, cv2.ROTATE_180))
        work_mm_per_px = self.sensor_mm_per_px / shrink               # sensor-plane mm per working pixel

        def score(m, turned):
            return self._score(patches[turned], work_mm_per_px / m)   # target-plane mm per working pixel

        steps = max(2, math.ceil(math.log(self.range[1] / self.range[0]) / math.log(1.03)))
        ratio = (self.range[1] / self.range[0]) ** (1 / steps)
        grid = [self.range[0] * ratio ** i for i in range(steps + 1)]
        scores = [[score(m, turned) for m in grid] for turned in (0, 1)]
        turned = max((0, 1), key=lambda t: max(scores[t]))
        best = max(range(len(grid)), key=scores[turned].__getitem__)
        m, s = grid[best], scores[turned][best]
        if s <= -1.0:           # no scale fitted: the reference is smaller than the sensor's view at every magnification
            return dict(magnification=None, match_score=0.0,
                        note="the reference picture does not cover the sensor's view at any magnification in range")
        for k in range(-12, 13):                                      # fine scan, 0.25 % steps
            candidate = grid[best] * (1 + 0.0025 * k)
            c = score(candidate, turned)
            if c > s: m, s = candidate, c
        out = dict(magnification=m, match_score=s, image_rotated_180=bool(turned))
        others = [(scores[t][i], grid[i]) for t in (0, 1) for i in range(len(grid)) if abs(math.log(grid[i] / m)) > math.log(1.1)]
        if others:
            runner_score, runner = max(others)
            if runner_score >= s - 0.05:                              # a repeating target can match at two scales
                out.update(alternative_magnification=runner, alternative_score=runner_score)
        return out

    def measure(self, grey):
        """Return (magnification, score) only; see match for the full result."""
        found = self.match(grey)
        return found["magnification"], found["match_score"]


def measure(source, matcher=None, save_to=None):
    """Grab a frame and return its numbers; optionally save the frame as a JPEG for the run record."""
    frame = grab(source)
    grey = to_grey(frame)
    out = dict(width_px=int(grey.shape[1]), height_px=int(grey.shape[0]),
               mean_brightness=round(float(grey.mean()), 1),
               saturated_fraction=round(float((grey >= 250).mean()), 4),
               sharpness=round(sharpness(grey), 5))
    if matcher is not None:
        for key, value in matcher.match(grey).items():
            out[key] = round(value, 4 if "magnification" in key else 3) if isinstance(value, float) else value
    if save_to is not None:
        path = Path(save_to) / f"sensor-{time.strftime('%Y%m%d-%H%M%S')}-{int(time.time() * 1000) % 1000:03d}.jpg"
        try: written = cv2.imwrite(str(path), frame if frame.dtype == np.uint8 else grey)
        except cv2.error: written = False
        if written: out["saved_as"] = path.name
    return out

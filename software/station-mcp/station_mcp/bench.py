"""Configuration and table geometry: workspace limits, robot spacing, and the optical axis with its lenses."""
import json
import math
from dataclasses import dataclass, field
from pathlib import Path


def _number(value, name, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a number")
    if low is not None and value < low or high is not None and value > high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return float(value)


def _point(value, name):
    if not isinstance(value, (list, tuple)) or len(value) != 2: raise ValueError(f"{name} must be [x_mm, y_mm]")
    return (_number(value[0], name), _number(value[1], name))


@dataclass
class Lens:
    name: str
    robot: str
    focal_mm: float
    offset_mm: tuple = (0.0, 0.0)        # lens centre from the robot's tracked point, [forward, left]
    facing_deg: float = 0.0              # robot heading minus optical-axis direction when the lens is square


@dataclass
class Optics:
    target_xy: tuple
    sensor_xy: tuple
    lenses: list
    min_lens_gap_mm: float = 95.0
    min_end_gap_mm: float = 60.0
    max_lateral_mm: float = 30.0         # a lens further than this from the axis is treated as parked

    @property
    def track_mm(self):
        return math.dist(self.target_xy, self.sensor_xy)

    @property
    def axis(self):
        dx, dy = self.sensor_xy[0] - self.target_xy[0], self.sensor_xy[1] - self.target_xy[1]
        return (dx / self.track_mm, dy / self.track_mm)

    @property
    def axis_deg(self):
        return math.degrees(math.atan2(self.axis[1], self.axis[0]))

    def lens(self, name):
        for lens in self.lenses:
            if lens.name == name: return lens
        raise ValueError(f"Unknown lens {name!r}; lenses are {[l.name for l in self.lenses]}")

    def lens_state(self, lens, pose):
        """Where a lens is, in axis coordinates, given its robot's pose {x_mm, y_mm, heading_deg}."""
        h = math.radians(pose["heading_deg"])
        x = pose["x_mm"] + lens.offset_mm[0] * math.cos(h) - lens.offset_mm[1] * math.sin(h)
        y = pose["y_mm"] + lens.offset_mm[0] * math.sin(h) + lens.offset_mm[1] * math.cos(h)
        rx, ry = x - self.target_xy[0], y - self.target_xy[1]
        ux, uy = self.axis
        tilt = (pose["heading_deg"] - lens.facing_deg - self.axis_deg + 180) % 360 - 180
        return dict(z_mm=round(rx * ux + ry * uy, 2), lateral_mm=round(-rx * uy + ry * ux, 2), tilt_deg=round(tilt, 2))

    def robot_goal(self, lens, z_mm):
        """Table pose that puts the lens centre on the axis at z_mm, square to the axis."""
        heading = self.axis_deg + lens.facing_deg
        h = math.radians(heading)
        ux, uy = self.axis
        x = self.target_xy[0] + ux * z_mm - (lens.offset_mm[0] * math.cos(h) - lens.offset_mm[1] * math.sin(h))
        y = self.target_xy[1] + uy * z_mm - (lens.offset_mm[0] * math.sin(h) + lens.offset_mm[1] * math.cos(h))
        return (x, y, (heading + 180) % 360 - 180)


@dataclass
class Config:
    station_url: str = "http://127.0.0.1:8765"
    workspace_x: tuple = None            # optional [low, high]; None means no limit is checked
    workspace_y: tuple = None
    min_separation_mm: float = 90.0      # distance between two robots' tracked points that counts as too close
    spacing_checks: str = "warn"         # "warn": moves always run and the result lists warnings; "refuse": block
    keep_out: list = field(default_factory=list)       # [{name, xy_mm, radius_mm}]
    max_camera_age_s: float = 1.0
    goal_timeout_s: float = 60.0
    tolerance_mm: float = 4.0
    min_tolerance_mm: float = 2.0        # tolerances asked for below this are raised to it
    approach_mm: float = 35.0            # the station's lead-in distance when a goal has a final heading; 0 = off
    heading_tolerance_deg: float = 3.0
    speed_percent: float = 40.0
    optics: Optics = None
    sensor: dict = None
    log_dir: str = "runs"


KEYS = {
    "": {"station_url", "workspace_mm", "min_separation_mm", "spacing_checks", "keep_out", "max_camera_age_s",
         "goal", "optics", "sensor", "log_dir"},
    "workspace_mm": {"x", "y"},
    "keep_out[]": {"name", "xy_mm", "radius_mm"},
    "goal": {"timeout_s", "tolerance_mm", "min_tolerance_mm", "heading_tolerance_deg", "speed_percent", "approach_mm"},
    "optics": {"target_xy_mm", "sensor_xy_mm", "lenses", "min_lens_gap_mm", "min_end_gap_mm", "max_lateral_mm"},
    "optics.lenses[]": {"name", "robot", "focal_mm", "lens_offset_mm", "facing_deg"},
    "sensor": {"source", "pixel_um", "binning", "reference_image", "reference_mm_per_px", "magnification_range",
               "min_match_score", "save_frames"},
}


def _section(value, where, required=()):
    """A misspelled key would otherwise be ignored without a word, so name it when the server starts."""
    if not isinstance(value, dict): raise ValueError(f"{where or 'The configuration file'} must be a JSON object")
    unknown = sorted(set(value) - KEYS[where])
    if unknown: raise ValueError(f"Unknown configuration keys in {where or 'the top level'}: {unknown}; "
                                 f"known keys are {sorted(KEYS[where])}")
    missing = [key for key in required if key not in value]
    if missing: raise ValueError(f"{where} needs {missing}")
    return value


def load(path):
    path = Path(path).expanduser()
    try:
        raw = json.loads(path.read_text(encoding="utf8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from None
    _section(raw, "")
    c = Config()
    c.station_url = raw.get("station_url", c.station_url)
    if not isinstance(c.station_url, str) or not c.station_url.startswith(("http://", "https://")):
        raise ValueError('station_url must be an address such as "http://127.0.0.1:8765"')
    if not isinstance(raw.get("log_dir", ""), str): raise ValueError("log_dir must be a folder name")
    if raw.get("workspace_mm"):
        _section(raw["workspace_mm"], "workspace_mm", ("x", "y"))
        c.workspace_x = _point(raw["workspace_mm"]["x"], "workspace_mm.x")
        c.workspace_y = _point(raw["workspace_mm"]["y"], "workspace_mm.y")
        if c.workspace_x[0] >= c.workspace_x[1] or c.workspace_y[0] >= c.workspace_y[1]:
            raise ValueError("workspace_mm.x and workspace_mm.y must each be [low, high]")
    c.spacing_checks = raw.get("spacing_checks", c.spacing_checks)
    if c.spacing_checks not in ("warn", "refuse"): raise ValueError('spacing_checks must be "warn" or "refuse"')
    c.min_separation_mm = _number(raw.get("min_separation_mm", c.min_separation_mm), "min_separation_mm", 0)
    c.max_camera_age_s = _number(raw.get("max_camera_age_s", c.max_camera_age_s), "max_camera_age_s", 0.05)
    for zone in raw.get("keep_out", []):
        _section(zone, "keep_out[]", ("name", "xy_mm", "radius_mm"))
        c.keep_out.append(dict(name=str(zone["name"]), xy=_point(zone["xy_mm"], "keep_out.xy_mm"),
                               radius=_number(zone["radius_mm"], "keep_out.radius_mm", 0)))
    goal = _section(raw.get("goal", {}), "goal")
    c.goal_timeout_s = _number(goal.get("timeout_s", c.goal_timeout_s), "goal.timeout_s", 1, 600)
    c.tolerance_mm = _number(goal.get("tolerance_mm", c.tolerance_mm), "goal.tolerance_mm", 0.1)
    c.min_tolerance_mm = _number(goal.get("min_tolerance_mm", c.min_tolerance_mm), "goal.min_tolerance_mm", 0.1)
    c.heading_tolerance_deg = _number(goal.get("heading_tolerance_deg", c.heading_tolerance_deg),
                                      "goal.heading_tolerance_deg", 0.1)
    c.speed_percent = _number(goal.get("speed_percent", c.speed_percent), "goal.speed_percent", 1, 100)
    c.approach_mm = _number(goal.get("approach_mm", c.approach_mm), "goal.approach_mm", 0, 200)
    if c.min_tolerance_mm > c.tolerance_mm: raise ValueError("goal.min_tolerance_mm cannot be above goal.tolerance_mm")
    if raw.get("optics"):
        o = _section(raw["optics"], "optics", ("target_xy_mm", "sensor_xy_mm", "lenses"))
        if not isinstance(o["lenses"], list) or not o["lenses"]: raise ValueError("optics.lenses must list at least one lens")
        for l in o["lenses"]: _section(l, "optics.lenses[]", ("name", "robot", "focal_mm"))
        lenses = [Lens(name=str(l["name"]), robot=str(l["robot"]), focal_mm=_number(l["focal_mm"], "focal_mm", 1),
                       offset_mm=_point(l.get("lens_offset_mm", [0, 0]), "lens_offset_mm"),
                       facing_deg=_number(l.get("facing_deg", 0), "facing_deg", -180, 180)) for l in o["lenses"]]
        if len({l.name for l in lenses}) != len(lenses) or len({l.robot for l in lenses}) != len(lenses):
            raise ValueError("Each lens needs its own name and its own robot")
        c.optics = Optics(target_xy=_point(o["target_xy_mm"], "target_xy_mm"),
                          sensor_xy=_point(o["sensor_xy_mm"], "sensor_xy_mm"), lenses=lenses,
                          min_lens_gap_mm=_number(o.get("min_lens_gap_mm", 95), "min_lens_gap_mm", 0),
                          min_end_gap_mm=_number(o.get("min_end_gap_mm", 60), "min_end_gap_mm", 0),
                          max_lateral_mm=_number(o.get("max_lateral_mm", 30), "max_lateral_mm", 1))
        if c.optics.track_mm < 1: raise ValueError("target_xy_mm and sensor_xy_mm must differ")
    if raw.get("sensor"):
        s = dict(_section(raw["sensor"], "sensor"))
        if "source" not in s: raise ValueError("sensor.source is required (URL, camera index or file)")
        if s.get("reference_image"):
            for key in ("pixel_um", "reference_mm_per_px"):
                if key not in s: raise ValueError(f"sensor.{key} is required when sensor.reference_image is set")
                _number(s[key], f"sensor.{key}", 1e-6)
        _number(s.get("binning", 1), "sensor.binning", 1)
        _number(s.get("min_match_score", 0.5), "sensor.min_match_score", -1, 1)
        span = s.get("magnification_range", [0.3, 2.5])
        if not isinstance(span, (list, tuple)) or len(span) != 2 or not 0 < _number(span[0], "sensor.magnification_range") < \
                _number(span[1], "sensor.magnification_range"):
            raise ValueError("sensor.magnification_range must be [lowest, highest] with 0 < lowest < highest")
        for key in ("reference_image",):
            if s.get(key): s[key] = str((path.parent / Path(s[key]).expanduser()).resolve())
        c.sensor = s
    log_dir = Path(raw.get("log_dir", c.log_dir)).expanduser()
    c.log_dir = str(log_dir if log_dir.is_absolute() else (path.parent / log_dir).resolve())
    return c


# ---- planar geometry used by the spacing checks ----

def point_segment_distance(p, a, b):
    ax, ay = b[0] - a[0], b[1] - a[1]
    length2 = ax * ax + ay * ay
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / length2))
    return math.dist(p, (a[0] + t * ax, a[1] + t * ay))


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def segment_distance(a, b, c, d):
    """Shortest distance between segments a-b and c-d."""
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 * d2 != 0 and d3 * d4 != 0:
        return 0.0
    return min(point_segment_distance(a, c, d), point_segment_distance(b, c, d),
               point_segment_distance(c, a, b), point_segment_distance(d, a, b))

"""MCP server for the V3 robot station.

It sits between an LLM agent (Open WebUI, OpenCode, Codex, Claude, ...) and the station's local HTTP API and
exposes a small set of bounded tools. The station still owns Bluetooth, the overhead camera, sensor fusion and
the closed-loop goals; this server adds the optical-axis view of the bench, spacing warnings and a run log.

    python -m station_mcp --config config.json
"""
import argparse
import asyncio
import concurrent.futures
import functools
import hmac
import json
import math
import os
import sys
import time
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from . import __version__, bench as geometry, optics, sensor
from .station import Station, StationError

INSTRUCTIONS = """These tools operate small wheeled robots on a tabletop. Each robot carries one optical component.
Positions are millimetres in the table frame (origin lower-left, +X right, +Y up); headings are degrees,
counter-clockwise from +X. Every motion tool waits until the robots have stopped and then reports where they
actually are, measured by the overhead camera. Read those numbers: robots do not land exactly on target, and
they stop as soon as they are within the tolerance, so expect an error of about one tolerance.
A motion result has "reached": true when the robot stopped within tolerance. "reached": false means it stopped
short (time limit, stall, lost tracking, lost Bluetooth link): read "error_mm" and "problem", then retry or
accept the position. "tracked": false means the camera does not see the robot and its position is an estimate.
"warnings" list concerns such as a path that passes close to another robot or a step too small for the robot
to make; the move still ran. A result with "ok": false failed: read its "error", and call list_robots before
trying something else, because robots may have moved. stop_all is always available."""

FINISHED = ("done", "failed", "cancelled")
RECONNECT = "The station reconnects a robot by itself, usually within 30 s; then call again."
STOP_REQUESTED = "not started: a stop was requested"


class RunLog:
    """One JSON line per tool call, so a run can be replayed and scored afterwards."""

    def __init__(self, folder, label=""):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in label).strip("-")
        self.path = self.folder / f"{time.strftime('%Y%m%d-%H%M%S')}{'-' + safe if safe else ''}.jsonl"
        self.label = label
        self.complained = False
        self.write(event="start", label=label, version=__version__)

    def write(self, **record):
        """Append one record. A log that cannot be written must never stop a tool, so failures only print."""
        record = dict(time=time.strftime("%Y-%m-%dT%H:%M:%S%z"), unix_s=round(time.time(), 3), **record)
        try:
            with self.path.open("a", encoding="utf8") as handle:
                handle.write(json.dumps(record, default=str) + "\n")
        except (OSError, ValueError) as exc:
            if not self.complained:
                print(f"Run log {self.path} cannot be written ({exc}); the tools keep working.", file=sys.stderr, flush=True)
            self.complained = True


class Bench:
    """Runtime state shared by the tools."""

    def __init__(self, config, station=None, label=""):
        self.c = config
        self.station = station or Station(config.station_url)
        self.motion = asyncio.Lock()                # one planned motion at a time; stops never wait for it
        self.log = RunLog(config.log_dir, label)
        self._matcher = None
        self.stops = 0                              # stop requests so far; motion tools compare against it
        self.stop_all_at = 0
        self.stop_at = {}
        self.stop_pool = concurrent.futures.ThreadPoolExecutor(2, "station-stop")     # stops never queue behind other calls

    async def call(self, op, http_timeout_s=None, **fields):
        """One station operation. http_timeout_s is how long to wait for the reply; fields go to the station."""
        work = functools.partial(self.station.call, op, http_timeout_s, **fields)
        if op in ("stop", "stop_all"):
            return await asyncio.get_running_loop().run_in_executor(self.stop_pool, work)
        return await asyncio.to_thread(work)

    # ---- stop requests ----

    def note_stop(self, name=None):
        self.stops += 1
        if name is None: self.stop_all_at = self.stops
        else: self.stop_at[name] = self.stops

    def stopped(self, name, since):
        """True if stop_all, or stop_robot for this robot, was called after the motion tool noted `since`."""
        return max(self.stop_all_at, self.stop_at.get(name, 0)) > since

    # ---- reading the table ----

    async def robots(self):
        world = await self.call("world")
        if not isinstance(world, dict) or not isinstance(world.get("carriers"), dict):
            raise StationError("The station's reply has no list of robots", reached=False)
        out = {}
        for name, r in world["carriers"].items():
            pose = r.get("pose") or {}
            task = r.get("task") or {}
            age = pose.get("camera_age_s")
            entry = dict(connected=bool(r.get("connected")),
                         moving=bool(task) and task.get("state") not in FINISHED)
            if "x_mm" in pose:
                entry.update(x_mm=pose["x_mm"], y_mm=pose["y_mm"], heading_deg=pose["heading_deg"], camera_age_s=age)
                entry["tracked"] = age is not None and age <= self.c.max_camera_age_s
                if not entry["tracked"]:
                    entry["note"] = "no recent camera fix; the position is an estimate"
            else:
                entry.update(tracked=False, note=str(pose.get("unavailable", "position unknown")))
            out[name] = entry
        return out

    # ---- spacing concerns ----

    def known(self, robots, name):
        if name not in robots: raise ValueError(f"Unknown robot {name!r}; robots are {sorted(robots)}")
        return robots[name]

    def route(self, me, target, heading=None, tolerance=None):
        """Points the station drives through. With a final heading it first lines up at a lead-in point
        approach_mm behind the target, unless the robot is already lined up there (station motion.py, park)."""
        if "x_mm" not in me: return [target, target]
        start = (me["x_mm"], me["y_mm"])
        approach = self.c.approach_mm
        if heading is None or approach <= 0: return [start, target]
        h = math.radians(heading)
        dx, dy = target[0] - start[0], target[1] - start[1]
        along = dx * math.cos(h) + dy * math.sin(h)
        across = -dx * math.sin(h) + dy * math.cos(h)
        turned = abs((me["heading_deg"] - heading + 180) % 360 - 180)
        if 0 <= along <= 2 * approach and abs(across) <= (tolerance or self.c.tolerance_mm) and turned <= 10:
            return [start, target]
        return [start, (target[0] - approach * math.cos(h), target[1] - approach * math.sin(h)), target]

    def problems(self, robots, name, target, heading=None, moving_with=None, tolerance=None):
        """Spacing concerns about driving `name` to `target` now, as sentences; empty when there are none.
        moving_with: {id: route} of robots that would move at the same time. Whether a robot is connected
        and tracked is left to the station, which waits for the camera or reports why it cannot move."""
        c = self.c
        moving_with = moving_with or {}
        me = self.known(robots, name)
        out = []
        where = f"({target[0]:.1f}, {target[1]:.1f})"
        if c.workspace_x and not (c.workspace_x[0] <= target[0] <= c.workspace_x[1]
                                  and c.workspace_y[0] <= target[1] <= c.workspace_y[1]):
            out.append(f"{name}: {where} is outside the workspace x {list(c.workspace_x)}, y {list(c.workspace_y)} mm")
        if "x_mm" not in me: return out
        path = self.route(me, target, heading, tolerance)
        legs = list(zip(path, path[1:]))
        start = path[0]
        via = " (through the station's lead-in point)" if len(path) > 2 else ""
        for zone in c.keep_out:
            if math.dist(start, zone["xy"]) >= zone["radius"] and \
                    min(geometry.point_segment_distance(zone["xy"], a, b) for a, b in legs) < zone["radius"]:
                out.append(f"{name}: the path to {where}{via} crosses the keep-out zone around {zone['name']}")
        for other, r in robots.items():
            if other == name or "x_mm" not in r: continue       # no position: nothing to compare with
            at = (r["x_mm"], r["y_mm"])
            if other in moving_with:
                theirs = moving_with[other]
                gap = min(geometry.segment_distance(a, b, p, q) for a, b in legs for p, q in zip(theirs, theirs[1:]))
                if gap < c.min_separation_mm:
                    out.append(f"{name}: its path{via} comes within {gap:.0f} mm of the path of {other} "
                               f"(spacing {c.min_separation_mm:.0f} mm)")
                continue
            end_gap = math.dist(target, at)
            if end_gap < c.min_separation_mm:
                out.append(f"{name}: the target is {end_gap:.0f} mm from {other} (spacing {c.min_separation_mm:.0f} mm)")
                continue
            allowed = min(c.min_separation_mm, math.dist(start, at)) - 1e-6     # moving away is never a concern
            gap = min(geometry.point_segment_distance(at, a, b) for a, b in legs)
            if gap < allowed:
                out.append(f"{name}: its path{via} passes {gap:.0f} mm from {other} "
                           f"(spacing {c.min_separation_mm:.0f} mm)")
        return out

    def accept(self, problems, what="Move"):
        """Return the problems as warnings, or refuse when the configuration asks for strict spacing."""
        if problems and self.c.spacing_checks == "refuse":
            raise ValueError(f"{what} refused: " + "; ".join(problems) + ".")
        return list(problems)

    def tolerance_for(self, label, me, target, requested=None):
        """Tolerance to send for one goal, and notes for the model. The station treats a robot that is already
        inside the tolerance as arrived, so a step smaller than the tolerance would not move it: when no
        tolerance was asked for, a small step gets a tighter one, down to goal.min_tolerance_mm."""
        c = self.c
        notes = []
        if requested is None:
            tolerance = c.tolerance_mm
        elif requested < c.min_tolerance_mm:
            tolerance = c.min_tolerance_mm
            notes.append(f"{label}: tolerance {requested:g} mm raised to {tolerance:g} mm, the smallest the robots "
                         f"are set to hold (goal.min_tolerance_mm)")
        else:
            tolerance = requested
        if "x_mm" in me:
            step = math.dist((me["x_mm"], me["y_mm"]), target)
            if requested is None and step <= tolerance:
                tolerance = min(tolerance, max(c.min_tolerance_mm, round(step / 2, 2)))
            if step <= tolerance:
                notes.append(f"{label}: already {step:.1f} mm from its target, inside the {tolerance:g} mm tolerance, "
                             f"so the robot will not move; a step this small is below what the robots can do")
        return tolerance, notes

    # ---- running goals on the station ----

    async def run_goals(self, goals, since=None):
        """Run goals {id: (x, y, heading or None, tolerance)} together; x None turns on the spot. Returns
        {id: outcome} with the measured pose. One robot failing to start or to arrive does not stop the
        others. since: value of self.stops when the tool was called; robots stopped after it do not start."""
        c = self.c
        attempted, started, marks, not_started, infos = [], [], {}, {}, {}
        flight = None
        try:
            for name, (x, y, heading, tolerance) in goals.items():
                if since is not None and self.stopped(name, since):
                    not_started[name] = STOP_REQUESTED
                    continue
                common = dict(id=name, wait=False, heading_tolerance_deg=c.heading_tolerance_deg,
                              timeout_s=c.goal_timeout_s, max_camera_age_s=c.max_camera_age_s)
                attempted.append(name)              # before the request: a cancel during it must still stop the robot
                try:
                    if x is None: request = self.call("turn_to", heading_deg=heading, **common)
                    else: request = self.call("goto", x_mm=x, y_mm=y, heading_deg=heading, speed=c.speed_percent,
                                              tolerance_mm=tolerance, approach_mm=c.approach_mm, **common)
                    flight = asyncio.ensure_future(request)
                    reply = await asyncio.shield(flight)
                    flight = None
                    started.append(name)
                    marks[name] = reply.get("started") if isinstance(reply, dict) else None
                    if since is not None and self.stopped(name, since):
                        await self.halt([name])     # a stop overtook the start request: stop again, after it
                except StationError as exc:
                    flight = None
                    if not exc.reached: raise       # no station: the other robots cannot start either
                    not_started[name] = str(exc)
            if started: infos = await self._wait(started, marks)
        except asyncio.CancelledError:              # the client cancelled the tool call: do not leave robots moving
            await asyncio.shield(self._settle(flight, attempted))
            raise
        except StationError as exc:
            await self.halt(attempted)
            raise StationError(f"{exc}" + (" Robots that had started were sent a stop; call list_robots to see "
                                           "where they are." if started else ""), reached=exc.reached) from None
        except Exception:
            await self.halt(attempted)
            raise
        robots = await self._robots_or_empty()
        out = {}
        for name, (x, y, heading, tolerance) in goals.items():
            info = infos.get(name) or {}
            result = info.get("result") or {}
            r = robots.get(name, {})
            done = info.get("state") == "done"
            entry = dict(started=name in started, reached=done and result.get("reached", True) is not False)
            if "x_mm" in r:
                entry.update(x_mm=r["x_mm"], y_mm=r["y_mm"], heading_deg=r["heading_deg"])
                if x is not None: entry["error_mm"] = round(math.dist((x, y), (r["x_mm"], r["y_mm"])), 2)
                if heading is not None:
                    entry["heading_error_deg"] = round((r["heading_deg"] - heading + 180) % 360 - 180, 2)
                if not r.get("tracked", True):
                    entry.update(tracked=False, camera_age_s=r.get("camera_age_s"))
            if x is not None: entry["tolerance_mm"] = tolerance
            if not entry["reached"]:
                raw = (not_started.get(name) or info.get("error")
                       or (result.get("note") or "stopped outside the tolerance" if done else None)
                       or info.get("state") or "no result from the station")
                entry["problem"] = self.explain(str(raw), r)
                if raw in ("stopped", STOP_REQUESTED): entry["stopped"] = True
                if raw == "stopped" and since is not None and not self.stopped(name, since):
                    self.note_stop()                # stopped from the station's dashboard: queued moves must not start
            out[name] = entry
        return out

    async def _settle(self, flight, names):
        """After a cancel: let a start request that is still on its way arrive, then stop, so the stop comes last."""
        if flight is not None:
            try: await asyncio.wait_for(flight, 35)
            except Exception: pass
        await self.halt(names)

    def explain(self, text, r):
        """Turn the station's short status into something a model can act on."""
        low = text.lower()
        if "timed out" in low:
            if "x_mm" in r and not r.get("tracked", True):
                age = r.get("camera_age_s")
                return ("the camera has not seen this robot" + (f" for {age:.0f} s" if age is not None else "") +
                        ", so the station held it until the time limit; the position shown is an estimate. "
                        "Check that the robot's tag is visible to the overhead camera.")
            return f"time limit of {self.c.goal_timeout_s:.0f} s reached before the robot settled on the target"
        if low == "cancelled" and r and not r.get("connected", True):
            return "Bluetooth link lost during the move. " + RECONNECT
        if "disconnected" in low:
            return f"{text.rstrip('.')}. " + RECONNECT
        if low == "stopped": return "stopped by a stop request"
        if low.startswith("no progress"):
            return f"{text.rstrip('.')}. A tolerance tighter than the robot can hold also ends this way."
        if low.startswith("stopped close to the goal"):
            return "stopped just outside the tolerance after the station's correction rounds"
        return text

    async def _wait(self, names, marks):
        c = self.c
        infos = await self.call("wait", http_timeout_s=c.goal_timeout_s + 40, ids=names, timeout_s=c.goal_timeout_s + 10)
        if not isinstance(infos, dict): infos = {}
        for n in names:
            info = infos.get(n) if isinstance(infos.get(n), dict) else None
            if info is None:
                await self.halt([n])
                infos[n] = dict(state="failed", error="the station returned no result for this robot; it was sent a stop")
            elif info.get("started") != marks.get(n):       # someone else gave this robot a new goal: leave it alone
                infos[n] = dict(state="replaced", error="replaced by another command (the dashboard or another client)")
            elif info.get("state") not in FINISHED:
                await self.halt([n])
                infos[n] = dict(state="failed", error=f"still moving {c.goal_timeout_s + 10:.0f} s after the start; "
                                                      f"the robot was stopped")
        return infos

    async def halt(self, names):
        for name in names:
            try: await self.call("stop", id=name)
            except StationError: pass

    async def _robots_or_empty(self):
        try: return await self.robots()
        except StationError: return {}

    # ---- optics ----

    def lens_states(self, robots):
        o = self.c.optics
        out = {}
        for lens in o.lenses:
            r = robots.get(lens.robot)
            if r is None or "x_mm" not in r:
                out[lens.name] = dict(robot=lens.robot, focal_mm=lens.focal_mm, position="unknown",
                                      note=(r or {}).get("note", "robot not known to the station"))
                continue
            state = o.lens_state(lens, r)
            state.update(robot=lens.robot, focal_mm=lens.focal_mm, on_axis=abs(state["lateral_mm"]) <= o.max_lateral_mm,
                         tracked=r["tracked"])
            out[lens.name] = state
        return out

    def matcher(self):
        """(matcher or None, note or None). A missing reference picture only costs the magnification."""
        s = self.c.sensor
        if not s.get("reference_image"): return None, None
        if self._matcher is None:
            import cv2
            reference = cv2.imread(s["reference_image"], cv2.IMREAD_GRAYSCALE) if Path(s["reference_image"]).is_file() else None
            if reference is None:
                return None, f"reference image {s['reference_image']} cannot be read, so magnification was not measured"
            pitch = float(s["pixel_um"]) * float(s.get("binning", 1)) / 1000
            self._matcher = sensor.ScaleMatcher(reference, float(s["reference_mm_per_px"]), pitch,
                                                s.get("magnification_range", (0.3, 2.5)))
        return self._matcher, None


def _tool(bench, server, **options):
    """Register a tool: log every call and turn failures into {"ok": false, "error": ...} results."""
    def register(function):
        @functools.wraps(function)
        async def wrapper(*args, **kwargs):
            started = time.monotonic()

            def record(result):
                bench.log.write(event="tool", tool=function.__name__, arguments=kwargs or list(args), result=result,
                                duration_s=round(time.monotonic() - started, 3))
            try:
                result = dict(ok=True, **(await function(*args, **kwargs)))
            except asyncio.CancelledError:
                record(dict(ok=False, error="cancelled by the client"))
                raise
            except (ValueError, StationError, RuntimeError, OSError) as exc:
                result = dict(ok=False, error=str(exc) or type(exc).__name__)
            except Exception as exc:                # a fault in this server must still come back as a result
                result = dict(ok=False, error=f"Unexpected error in the MCP server ({type(exc).__name__}: {exc})")
            record(result)
            return result
        server.tool(**options)(wrapper)
        return wrapper
    return register


def _finite(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _single(name, outcome, warnings):
    """Result of a one-robot motion. A robot that could not start at all is an error; one that stopped short is not."""
    outcome.pop("stopped", None)
    if not outcome.pop("started"):
        raise ValueError(f"{name} did not start: {outcome['problem']}")
    if warnings: outcome["warnings"] = warnings
    return outcome


def build(config, station=None, label=""):
    """Create the MCP server and its tools for one configuration."""
    bench = Bench(config, station, label)
    c = config
    server = MCPServer("photonics-station", title="Photonics robot station", version=__version__,
                       instructions=INSTRUCTIONS)
    server.bench = bench
    tool = functools.partial(_tool, bench, server)

    async def lock_unless_stopped(since, name=None):
        """Take the motion lock; refuse to start if a stop arrived while this call was waiting for it."""
        await bench.motion.acquire()
        if bench.stop_all_at > since or (name is not None and bench.stopped(name, since)):
            bench.motion.release()
            raise ValueError("Not started: a stop was requested while this call was waiting for another move to finish.")

    @tool()
    async def list_robots() -> dict:
        """List every robot with its measured position (mm), heading (degrees), whether the overhead camera
        currently tracks it, and whether it is moving. Also returns the workspace limits, if any are set, and
        the spacing robots should keep from each other. Call this before planning a move."""
        return dict(frame="table mm, origin lower-left, +X right, +Y up; heading degrees counter-clockwise from +X",
                    workspace_mm=dict(x=list(c.workspace_x), y=list(c.workspace_y)) if c.workspace_x else None,
                    min_separation_mm=c.min_separation_mm, position_tolerance_mm=c.tolerance_mm,
                    keep_out=[dict(name=z["name"], xy_mm=list(z["xy"]), radius_mm=z["radius"]) for z in c.keep_out],
                    robots=await bench.robots())

    @tool()
    async def move_robot(robot_id: str, x_mm: float, y_mm: float, heading_deg: float | None = None) -> dict:
        """Drive one robot to a table position, optionally finishing at a heading, and wait until it stops.
        Returns the measured final position, its distance from the target (error_mm) and reached (true when
        it stopped within tolerance_mm). If reached is false the robot stopped short; problem says why, and
        calling again retries from where it is. warnings appear when the target or the path comes close to
        another robot, or when the step is too small for the robot to make; to keep clear of another robot,
        move that one first or go through an intermediate point. With a heading the robot first lines up
        a short distance behind the target, so it may back away before it comes forward.
        :param robot_id: Robot ID from list_robots.
        :param x_mm: Target X in table millimetres.
        :param y_mm: Target Y in table millimetres.
        :param heading_deg: Optional final heading, degrees counter-clockwise from +X.
        """
        target = (_finite(x_mm, "x_mm"), _finite(y_mm, "y_mm"))
        heading = None if heading_deg is None else _finite(heading_deg, "heading_deg")
        since = bench.stops
        await lock_unless_stopped(since, robot_id)
        try:
            robots = await bench.robots()
            tolerance, notes = bench.tolerance_for(robot_id, bench.known(robots, robot_id), target)
            warnings = bench.accept(bench.problems(robots, robot_id, target, heading, tolerance=tolerance))
            outcome = (await bench.run_goals({robot_id: (*target, heading, tolerance)}, since))[robot_id]
        finally:
            bench.motion.release()
        return _single(robot_id, outcome, warnings + notes)

    @tool()
    async def turn_robot(robot_id: str, heading_deg: float) -> dict:
        """Turn one robot on the spot to a heading and wait until it stops. Returns the measured heading,
        heading_error_deg and reached (true when it stopped within tolerance; otherwise problem says why).
        :param robot_id: Robot ID from list_robots.
        :param heading_deg: Final heading, degrees counter-clockwise from +X.
        """
        heading = _finite(heading_deg, "heading_deg")
        since = bench.stops
        await lock_unless_stopped(since, robot_id)
        try:
            bench.known(await bench.robots(), robot_id)
            outcome = (await bench.run_goals({robot_id: (None, None, heading, None)}, since))[robot_id]
        finally:
            bench.motion.release()
        return _single(robot_id, outcome, [])

    @tool()
    async def stop_robot(robot_id: str) -> dict:
        """Stop one robot immediately and cancel its current move; it will not start a move that is still
        queued for it. Works while another tool is still waiting.
        :param robot_id: Robot ID from list_robots.
        """
        bench.note_stop(robot_id)
        try:
            reply = await bench.call("stop", id=robot_id)
        except StationError as exc:
            if exc.reached and "disconnected" in str(exc).lower():
                return dict(stopped=False, note=f"{robot_id} is not connected, so the station is not driving it")
            raise
        return dict(stopped=not isinstance(reply, dict) or reply.get("stopped", True) is not False)

    @tool()
    async def stop_all() -> dict:
        """Stop every robot immediately and cancel all moves, including lens moves that have not started yet.
        Works while another tool is still waiting. all_stopped is false if a robot did not confirm the stop;
        call again in that case."""
        bench.note_stop()
        reply = await bench.call("stop_all")
        unconfirmed = {}
        if isinstance(reply, dict):
            for name, state in reply.items():
                if isinstance(state, dict) and state.get("stopped") is False \
                        and "disconnected" not in str(state.get("error", "")).lower():
                    unconfirmed[name] = state.get("error") or "no confirmation from the robot"
        out = dict(all_stopped=not unconfirmed, station=reply)
        if unconfirmed: out["not_confirmed"] = unconfirmed
        return out

    if c.optics:
        o = c.optics
        focals = [lens.focal_mm for lens in o.lenses]

        @tool()
        async def describe_bench() -> dict:
            """Describe the optical bench: a fixed target, lenses carried by robots, and a fixed image sensor,
            all on one straight optical axis. z_mm is distance along the axis from the target. For each lens it
            returns the focal length, measured z_mm, lateral_mm (sideways distance from the axis), tilt_deg
            (rotation away from square to the axis) and whether it is on the axis or parked beside it.
            position_tolerance_mm is how close a robot gets before it counts as arrived; smallest_tolerance_mm
            is the tightest that can be asked for."""
            return dict(track_mm=round(o.track_mm, 2), target_z_mm=0.0, sensor_z_mm=round(o.track_mm, 2),
                        lens_order_from_target=[lens.name for lens in o.lenses],
                        min_gap_between_lenses_mm=o.min_lens_gap_mm, min_gap_to_target_or_sensor_mm=o.min_end_gap_mm,
                        position_tolerance_mm=c.tolerance_mm, smallest_tolerance_mm=c.min_tolerance_mm,
                        target_xy_mm=list(o.target_xy), sensor_xy_mm=list(o.sensor_xy),
                        axis_heading_deg=round(o.axis_deg, 2),
                        image_sensor=bool(c.sensor), lenses=bench.lens_states(await bench.robots()))

        @tool()
        async def solve_layout(magnification: float) -> dict:
            """Calculate lens positions that form a focused image of the target on the sensor at the requested
            magnification, using the thin-lens model. Nothing moves. Returns z_mm for each lens, the model's
            magnification (negative means the image is inverted) and, for each lens, how far the image plane
            shifts per millimetre of lens travel (useful for choosing which lens to focus with). Real lenses
            and placement errors differ from the model, so check the result with measure_image.
            :param magnification: Wanted image size divided by object size, for example 0.5, 1 or 1.5.
            """
            m = _finite(magnification, "magnification")
            if len(focals) > 4: raise ValueError("solve_layout handles up to four lenses")
            solution = await asyncio.to_thread(optics.solve_layout, focals, o.track_mm, m, o.min_lens_gap_mm,
                                               o.min_end_gap_mm, 1.0 if len(focals) <= 3 else 5.0)
            names = [lens.name for lens in o.lenses]
            return dict(positions_mm=dict(zip(names, solution["positions_mm"])),
                        model_magnification=solution["magnification"],
                        image_shift_per_mm_of_lens_travel=dict(zip(names, solution["image_shift_per_mm"])))

        @tool()
        async def move_lenses(positions_mm: dict[str, float], tolerance_mm: float | None = None) -> dict:
            """Move one or more lenses to positions along the optical axis and wait until they stop. Each robot
            drives so that its lens sits on the axis, square to it, at the requested z_mm. Lenses that can
            move without coming close to another robot move together; the rest follow in an order that keeps
            them apart. Returns the groups that moved together and every lens's measured z_mm, lateral_mm and
            tilt_deg afterwards. not_reached lists lenses that stopped short or did not start, with the reason;
            the other lenses still move. warnings appear when the layout breaks the gaps from describe_bench,
            a path comes close to another robot, or a step is too small for the robot to make. A robot stops
            as soon as it is within the tolerance, so read the measured z_mm and correct with another call if
            needed. Two lenses cannot swap places on the axis: park one beside the axis with move_robot first.
            :param positions_mm: Lens name to target z_mm, for example {"L2": 287.5}. Lenses not named stay put.
            :param tolerance_mm: Optional positioning tolerance for these moves; smaller is slower and may not be reached.
            """
            if not isinstance(positions_mm, dict) or not positions_mm:
                raise ValueError("positions_mm must map lens names to z_mm")
            wanted = {o.lens(name).name: _finite(z, f"positions_mm[{name!r}]") for name, z in positions_mm.items()}
            requested = None
            if tolerance_mm is not None:
                requested = _finite(tolerance_mm, "tolerance_mm")
                if requested <= 0: raise ValueError("tolerance_mm must be greater than 0")
            since = bench.stops
            await lock_unless_stopped(since)
            try:
                robots = await bench.robots()
                states = bench.lens_states(robots)
                final = []
                for lens in o.lenses:
                    state = states[lens.name]
                    if lens.name in wanted: final.append((lens.name, wanted[lens.name]))
                    elif state.get("on_axis"): final.append((lens.name, state["z_mm"]))
                layout = []
                for (a, za), (b, zb) in zip(final, final[1:]):
                    if not (a in wanted or b in wanted): continue
                    if zb <= za:                    # the one layout that can never work, whatever the robots do
                        raise ValueError(f"Layout refused: {b} would be at or before {a} on the axis, and lenses cannot "
                                         f"pass through each other. Park one beside the axis with move_robot first.")
                    if zb - za < o.min_lens_gap_mm - 1e-6:
                        layout.append(f"{b} would be {zb - za:.1f} mm after {a}; the gap between lenses should be at "
                                      f"least {o.min_lens_gap_mm:.0f} mm")
                for name, z in final:
                    if name in wanted and not (o.min_end_gap_mm - 1e-6 <= z <= o.track_mm - o.min_end_gap_mm + 1e-6):
                        layout.append(f"{name} at {z:.1f} mm is closer than {o.min_end_gap_mm:.0f} mm to the target "
                                      f"(0) or the sensor ({o.track_mm:.0f})")
                warnings = bench.accept(layout, "Layout")
                by_robot = {lens.robot: lens.name for lens in o.lenses}
                pending, groups, not_reached = {}, [], {}
                for name, z in wanted.items():
                    lens = o.lens(name)
                    if lens.robot in robots: pending[lens.robot] = o.robot_goal(lens, z)
                    else: not_reached[name] = dict(problem=f"robot {lens.robot} is not known to the station; "
                                                           f"scan and connect it there")
                try:
                    while pending:
                        if bench.stop_all_at > since:
                            for robot in pending: not_reached[by_robot[robot]] = dict(problem=STOP_REQUESTED)
                            break
                        robots = await bench.robots()
                        for robot in [r for r in pending if r not in robots]:       # vanished from the station's list
                            not_reached[by_robot[robot]] = dict(problem=f"robot {robot} is no longer known to the station")
                            del pending[robot]
                        if not pending: break
                        batch, held, routes, sizing = {}, {}, {}, {}
                        for robot, goal in pending.items():     # the tolerance decides whether the station leads in
                            sizing[robot] = bench.tolerance_for(by_robot[robot], robots[robot], goal[:2], requested)
                            found = bench.problems(robots, robot, goal[:2], goal[2], routes, sizing[robot][0])
                            if found: held[robot] = found
                            else:
                                batch[robot] = goal
                                routes[robot] = bench.route(robots[robot], goal[:2], goal[2], sizing[robot][0])
                        if not batch:               # nothing is clear: take the next one by itself, with a warning
                            if c.spacing_checks == "refuse":
                                if not groups and not not_reached: bench.accept(sum(held.values(), []), "Moves")
                                for robot, found in held.items():
                                    not_reached[by_robot[robot]] = dict(problem="not started: " + "; ".join(found))
                                break
                            robot = next(iter(pending))
                            warnings += held[robot]
                            batch = {robot: pending[robot]}
                        goals = {}
                        for robot, goal in batch.items():
                            warnings += sizing[robot][1]
                            goals[robot] = (*goal, sizing[robot][0])
                        outcome = await bench.run_goals(goals, since)
                        group = [by_robot[robot] for robot, result in outcome.items() if result["started"]]
                        if group: groups.append(group)
                        halted = False
                        for robot, result in outcome.items():
                            del pending[robot]
                            if result["reached"]: continue
                            entry = dict(problem=result["problem"])
                            if "error_mm" in result: entry["error_mm"] = result["error_mm"]
                            not_reached[by_robot[robot]] = entry
                            halted = halted or result.get("stopped", False)
                        if halted:                  # stopped from here or from the station's dashboard: start nothing more
                            for robot in pending: not_reached[by_robot[robot]] = dict(problem=STOP_REQUESTED)
                            break
                except StationError as exc:
                    if not groups: raise
                    for robot in pending: not_reached[by_robot[robot]] = dict(problem=str(exc))
                try:
                    lenses = bench.lens_states(await bench.robots())
                except StationError as exc:
                    lenses = dict(unavailable=str(exc))
            finally:
                bench.motion.release()
            out = dict(moved_in_groups=groups, lenses=lenses)
            if not_reached: out["not_reached"] = not_reached
            if warnings: out["warnings"] = list(dict.fromkeys(warnings))
            return out

    if c.sensor:
        @tool()
        async def measure_image() -> dict:
            """Take one frame from the image sensor and return measurements, not the picture: sharpness
            (higher is sharper; compare values only at the same magnification), mean brightness, the fraction of
            saturated pixels and, when a reference picture of the target is configured, the measured
            magnification with a match score. target_in_view is false when the score is low, for example
            when the frame is badly out of focus or shows a reflection instead of the target; the
            magnification is then still reported but is a rough estimate. image_rotated_180 says whether the
            image matched upside down. alternative_magnification appears when a second, different
            magnification matches almost as well; decide between them from the lens positions."""
            s = c.sensor
            matcher, note = bench.matcher()
            out = await asyncio.to_thread(sensor.measure, s["source"], matcher,
                                          bench.log.folder if s.get("save_frames", True) else None)
            if matcher is not None:
                out["target_in_view"] = out["match_score"] >= float(s.get("min_match_score", 0.5))
                if not out["target_in_view"]:
                    out.pop("alternative_magnification", None); out.pop("alternative_score", None)
                    note = out.get("note") or "low match score: treat the magnification as a rough estimate"
            if note: out["note"] = note
            return out

    return server


class BearerGate:
    """Reject HTTP requests that do not carry the configured bearer token."""

    def __init__(self, app, token):
        self.app, self.expected = app, f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            given = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(given, self.expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": b'{"error":"missing or wrong bearer token"}'})
                return
        await self.app(scope, receive, send)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="station_mcp", description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", required=True, help="JSON configuration file (see config.example.json)")
    parser.add_argument("--host", default="127.0.0.1", help="Address to listen on (default: this computer only)")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--label", default="", help="Name for this run's log file, e.g. the model under test")
    parser.add_argument("--token", default=os.environ.get("STATION_MCP_TOKEN"),
                        help="Bearer token clients must send (or set STATION_MCP_TOKEN)")
    parser.add_argument("--no-token", action="store_true",
                        help="Listen beyond this computer without a token (anyone on the network can move the robots)")
    args = parser.parse_args(argv)
    token = None if args.no_token else args.token
    loopback = args.host in ("127.0.0.1", "localhost", "::1")
    if not loopback and not token and not args.no_token:
        parser.error("Listening beyond this computer needs --token (or STATION_MCP_TOKEN), or --no-token to go without.")
    try:
        config = geometry.load(args.config)
        server = build(config, label=args.label)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(f"Problem in {args.config}: {exc}")
    if loopback:        # browsers on this PC: only accept requests addressed to this PC
        hosts = [f"127.0.0.1:{args.port}", f"localhost:{args.port}", f"[::1]:{args.port}"]
        security = TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=[f"http://{h}" for h in hosts])
        where = f"http://{'[::1]' if args.host == '::1' else args.host}:{args.port}/mcp"
    else:               # reached by other names (IP address, host.docker.internal): the token is the gate
        security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
        where = (f"port {args.port} on {args.host}; clients use http://<this computer's name or address>:{args.port}/mcp"
                 + ("" if token else "  (NO TOKEN: anyone on the network can move the robots)"))
    app = server.streamable_http_app(host=args.host, transport_security=security)
    if token: app = BearerGate(app, token)
    import uvicorn
    print(f"Photonics station MCP server {__version__} at {where} (Streamable HTTP)\n"
          f"Station: {config.station_url}   Log: {server.bench.log.path}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()

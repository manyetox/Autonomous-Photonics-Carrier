"""Tests that need no robots, station or network: python -m unittest discover -s tests -v"""
import asyncio
import json
import math
import sys
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp import Client

from station_mcp import bench, optics, sensor, server
from station_mcp.station import StationError

FOCALS, TRACK = (50.0, 100.0, 75.0), 600.0


class FakeStation:
    """Stands in for the station: robots jump to their goals, 1 mm short, unless told otherwise."""

    def __init__(self, poses):
        self.poses = {k: dict(x_mm=x, y_mm=y, heading_deg=h, camera_age_s=0.05) for k, (x, y, h) in poses.items()}
        self.tasks, self.calls, self.unreachable, self.count = {}, [], False, 0
        self.fail, self.offline, self.short = set(), set(), set()    # stall / refuse to start / stop outside tolerance
        self.dashboard_stop, self.replaced = set(), set()            # stopped or re-commanded by the operator
        self.slow = {}                                               # op -> seconds to take

    def call(self, op, http_timeout_s=None, **fields):
        self.calls.append((op, fields))
        if op in self.slow: time.sleep(self.slow[op])
        if self.unreachable: raise StationError("No reply from the station", reached=False)
        if op == "world":
            return dict(carriers={k: dict(connected=k not in self.offline, pose=dict(p), task=self.tasks.get(k))
                                  for k, p in self.poses.items()})
        if op in ("goto", "turn_to"):
            name = fields["id"]
            if name not in self.poses: raise StationError("Unknown carrier ID; scan first")
            if name in self.offline: raise StationError(f"{name} is disconnected")
            if "x_mm" not in self.poses[name]: raise StationError(f"{name}: no camera position yet. Start camera tracking.")
            self.count += 1
            if name in self.fail:
                self.tasks[name] = dict(state="failed", error="No progress for 8 s; check the wheels, surface and min PWM")
            elif name in self.dashboard_stop:
                self.tasks[name] = dict(state="cancelled", error="stopped")
            else:
                p = self.poses[name]
                if op == "goto": p.update(x_mm=fields["x_mm"] - (9.0 if name in self.short else 1.0), y_mm=fields["y_mm"])
                if fields.get("heading_deg") is not None: p["heading_deg"] = fields["heading_deg"]
                result = dict(reached=False, note="Stopped close to the goal after the refine rounds; see error_mm") \
                    if name in self.short else {}
                self.tasks[name] = dict(state="done", result=result)
            self.tasks[name]["started"] = self.count
            return dict(self.tasks[name])
        if op == "wait":
            return {k: (dict(state="driving", started=-1) if k in self.replaced else self.tasks.get(k)) for k in fields["ids"]}
        if op == "stop": return {"stopped": True}
        if op == "stop_all": return {k: {"stopped": True} for k in self.poses}
        raise StationError(f"unexpected op {op}")


def make_config(folder, **extra):
    raw = dict(workspace_mm=dict(x=[0, 800], y=[0, 300]), min_separation_mm=90, log_dir=str(folder),
               keep_out=[dict(name="target", xy_mm=[60, 150], radius_mm=25)],
               optics=dict(target_xy_mm=[100, 150], sensor_xy_mm=[700, 150], lenses=[
                   dict(name="L1", robot="A", focal_mm=50), dict(name="L2", robot="B", focal_mm=100),
                   dict(name="L3", robot="C", focal_mm=75, lens_offset_mm=[10, 0])]), **extra)
    path = Path(folder) / "config.json"
    path.write_text(json.dumps(raw))
    return bench.load(path)


class Optics(unittest.TestCase):
    def test_paper_layouts_are_in_focus(self):
        for positions, m in (((98, 236, 502), 0.50), ((84, 287, 515), 0.99), ((76, 335, 532), 1.49)):
            self.assertAlmostEqual(optics.magnification(positions, FOCALS, TRACK), m, places=2)
            self.assertLess(abs(optics.defocus(positions, FOCALS, TRACK)), 0.5)

    def test_solver_meets_request_and_limits(self):
        for m in (0.5, 1.0, 1.5, 2.0):
            s = optics.solve_layout(FOCALS, TRACK, m, 95, 60)
            z = s["positions_mm"]
            self.assertAlmostEqual(abs(s["magnification"]), m, places=3)
            self.assertLess(abs(s["defocus_mm"]), 1e-3)
            self.assertGreaterEqual(z[0], 60); self.assertLessEqual(z[2], TRACK - 60)
            self.assertGreaterEqual(min(z[1] - z[0], z[2] - z[1]), 95 - 0.01)

    def test_single_lens_imaging_equation(self):
        # One 100 mm lens 150 mm from the target images at 300 mm behind it with magnification -2.
        self.assertAlmostEqual(optics.magnification((150,), (100.0,), 450.0), -2.0, places=6)
        self.assertAlmostEqual(optics.defocus((150,), (100.0,), 450.0), 0.0, places=6)

    def test_impossible_request(self):
        with self.assertRaises(ValueError): optics.solve_layout(FOCALS, TRACK, 0.05, 95, 60)
        with self.assertRaises(ValueError): optics.solve_layout(FOCALS, TRACK, -1, 95, 60)


class Geometry(unittest.TestCase):
    def test_distances(self):
        self.assertAlmostEqual(bench.point_segment_distance((5, 3), (0, 0), (10, 0)), 3)
        self.assertAlmostEqual(bench.point_segment_distance((-4, 3), (0, 0), (10, 0)), 5)
        self.assertEqual(bench.segment_distance((0, 0), (10, 10), (0, 10), (10, 0)), 0.0)
        self.assertAlmostEqual(bench.segment_distance((0, 0), (10, 0), (0, 7), (10, 7)), 7)
        self.assertAlmostEqual(bench.segment_distance((0, 0), (10, 0), (13, 4), (20, 4)), 5)

    def test_lens_axis_coordinates_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            o = make_config(folder).optics
            lens = o.lens("L3")
            x, y, heading = o.robot_goal(lens, 400.0)
            state = o.lens_state(lens, dict(x_mm=x, y_mm=y, heading_deg=heading))
            self.assertAlmostEqual(state["z_mm"], 400.0, places=2)
            self.assertAlmostEqual(state["lateral_mm"], 0.0, places=2)
            self.assertAlmostEqual(state["tilt_deg"], 0.0, places=2)
            self.assertAlmostEqual(x, 100 + 400 - 10, places=6)      # lens sits 10 mm ahead of the tracked point


class Sensor(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        ref = np.full((1600, 2000), 235, np.uint8)                  # 10 x 8 mm at 0.005 mm/px
        for _ in range(40):
            x, y = int(rng.integers(60, 1800)), int(rng.integers(60, 1400))
            pitch = int(rng.choice([6, 8, 12, 16, 24, 32, 48])); vertical = rng.random() < 0.5
            for b in range(3):
                if vertical: cv2.rectangle(ref, (x + 2 * b * pitch, y), (x + 2 * b * pitch + pitch - 1, y + 5 * pitch), 15, -1)
                else: cv2.rectangle(ref, (x, y + 2 * b * pitch), (x + 5 * pitch, y + 2 * b * pitch + pitch - 1), 15, -1)
        self.ref, self.rng = ref, rng
        self.pixel = 0.00112 * 4

    def view(self, m, blur=0.0):
        w, h = 820, 616
        s = self.pixel / m / 0.005
        matrix = np.array([[s, 0, 1060 - s * w / 2], [0, s, 760 - s * h / 2]], np.float32)
        img = cv2.warpAffine(self.ref, matrix, (w, h), flags=cv2.INTER_AREA | cv2.WARP_INVERSE_MAP, borderValue=235)
        if blur: img = cv2.GaussianBlur(img, (0, 0), blur)
        return np.clip(img * 0.8 + self.rng.normal(0, 3, img.shape), 0, 255).astype(np.uint8)

    def test_magnification_within_two_percent(self):
        matcher = sensor.ScaleMatcher(self.ref, 0.005, self.pixel)
        for m in (0.5, 1.0, 1.5):
            for blur in (0, 3):
                estimate, score = matcher.measure(self.view(m, blur))
                self.assertLess(abs(estimate / m - 1), 0.02, f"{m}x blur {blur}: {estimate}")
                self.assertGreater(score, 0.8)

    def test_an_upside_down_image_is_matched_too(self):
        matcher = sensor.ScaleMatcher(self.ref, 0.005, self.pixel)
        for m in (0.5, 1.0, 1.5):
            found = matcher.match(cv2.rotate(self.view(m), cv2.ROTATE_180))
            self.assertLess(abs(found["magnification"] / m - 1), 0.02, f"{m}x rotated: {found}")
            self.assertTrue(found["image_rotated_180"]); self.assertGreater(found["match_score"], 0.8)
        self.assertFalse(matcher.match(self.view(1.0))["image_rotated_180"])

    def test_brightness_of_a_16_bit_frame_is_not_stretched(self):
        frame = (self.view(1.0).astype(np.uint16) // 2) * 257       # half brightness, 16-bit
        self.assertAlmostEqual(float(sensor.to_grey(frame).mean()), float((self.view(1.0) // 2).mean()), delta=3)

    def test_a_reference_too_small_for_the_view_says_so(self):
        found = sensor.ScaleMatcher(self.ref[:60, :60], 0.005, self.pixel).match(self.view(1.0))
        self.assertIsNone(found["magnification"]); self.assertIn("does not cover", found["note"])
        self.assertNotIn("alternative_magnification", found)

    def test_a_frame_that_cannot_be_saved_is_not_reported_as_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            cv2.imwrite(str(Path(folder) / "frame.png"), self.view(1.0))
            out = sensor.measure(str(Path(folder) / "frame.png"), None, Path(folder) / "missing")
            self.assertNotIn("saved_as", out); self.assertGreater(out["sharpness"], 0)

    def test_no_target_gives_low_score(self):
        matcher = sensor.ScaleMatcher(self.ref, 0.005, self.pixel)
        self.assertEqual(matcher.measure(np.full((616, 820), 200, np.uint8)), (None, 0.0))
        noise = self.rng.integers(0, 255, (616, 820)).astype(np.uint8)
        self.assertLess(matcher.measure(noise)[1], 0.3)

    def test_sharpness_falls_with_blur_and_ignores_exposure(self):
        sharp, soft = self.view(1.0), self.view(1.0, blur=4)
        self.assertGreater(sensor.sharpness(sharp), 3 * sensor.sharpness(soft))
        dim = (sharp * 0.5).astype(np.uint8)
        self.assertAlmostEqual(sensor.sharpness(dim) / sensor.sharpness(sharp), 1.0, delta=0.15)


class Tools(unittest.IsolatedAsyncioTestCase):
    EXTRA = {}

    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.station = FakeStation(dict(A=(200, 60, 0), B=(400, 60, 0), C=(600, 60, 0)))
        self.config = make_config(self.folder.name, **self.EXTRA)
        self.server = server.build(self.config, station=self.station, label="unit test")

    async def asyncTearDown(self):
        self.folder.cleanup()

    async def call(self, name, **arguments):
        return json.loads((await self.server.call_tool(name, arguments)).content[0].text)

    def sent(self, *ops):
        return [f["id"] for op, f in self.station.calls if op in (ops or ("goto",))]

    def on_axis(self):
        for name, x in (("A", 184), ("B", 387), ("C", 605)):
            self.station.poses[name].update(x_mm=x, y_mm=150)      # on the axis at z = 84, 287, 515 (C offset 10)
        self.station.calls.clear()

    # ---- the tool set ----

    async def test_tool_set_through_an_mcp_client(self):
        async with Client(self.server) as client:
            tools = (await client.list_tools()).tools
            self.assertEqual([t.name for t in tools], ["list_robots", "move_robot", "turn_robot", "stop_robot",
                                                       "stop_all", "describe_bench", "solve_layout", "move_lenses"])
            self.assertTrue(all(t.description for t in tools))
            self.assertEqual(tools[1].input_schema["required"], ["robot_id", "x_mm", "y_mm"])
            reply = json.loads((await client.call_tool("list_robots", {})).content[0].text)
            self.assertEqual(sorted(reply["robots"]), ["A", "B", "C"])

    async def test_move_reports_measured_error(self):
        out = await self.call("move_robot", robot_id="A", x_mm=250, y_mm=100, heading_deg=90)
        self.assertTrue(out["ok"]); self.assertTrue(out["reached"])
        self.assertAlmostEqual(out["error_mm"], 1.0); self.assertEqual(out["heading_error_deg"], 0)
        self.assertEqual(out["tolerance_mm"], 4.0)
        for key in ("warnings", "started", "stopped", "tracked"): self.assertNotIn(key, out)

    async def test_bad_requests_send_nothing(self):
        for arguments, phrase in ((dict(robot_id="Z", x_mm=20, y_mm=20), "Unknown robot"),
                                  (dict(robot_id="A", x_mm=float("nan"), y_mm=20), "finite")):
            out = await self.call("move_robot", **arguments)
            self.assertFalse(out["ok"], arguments); self.assertIn(phrase, out["error"])
        self.assertFalse((await self.call("turn_robot", robot_id="Z", heading_deg=0))["ok"])
        self.assertEqual(self.sent("goto", "turn_to"), [])

    # ---- spacing: warnings by default ----

    async def test_spacing_concerns_warn_and_the_move_still_runs(self):
        for arguments, phrase in ((dict(robot_id="A", x_mm=380, y_mm=60), "from B"),
                                  (dict(robot_id="A", x_mm=560, y_mm=100), "passes"),
                                  (dict(robot_id="A", x_mm=900, y_mm=60), "outside the workspace"),
                                  (dict(robot_id="A", x_mm=60, y_mm=160), "keep-out")):
            self.station.poses["A"].update(x_mm=200, y_mm=60)
            out = await self.call("move_robot", **arguments)
            self.assertTrue(out["ok"], out); self.assertTrue(out["reached"])
            self.assertIn(phrase, " ".join(out["warnings"]))
        self.assertEqual(self.sent(), ["A"] * 4)

    async def test_the_stations_lead_in_is_part_of_the_path(self):
        self.station.poses["B"].update(x_mm=300, y_mm=150); self.station.poses["A"].update(x_mm=420, y_mm=150)
        straight = self.server.bench.route(dict(x_mm=420, y_mm=150, heading_deg=0), (418, 150))
        self.assertEqual(len(straight), 2)
        lead = self.server.bench.route(dict(x_mm=420, y_mm=150, heading_deg=0), (418, 150), heading=0)
        self.assertEqual(lead[1], (383.0, 150.0))                   # backs up to 35 mm behind the target first
        ahead = self.server.bench.route(dict(x_mm=420, y_mm=150, heading_deg=0), (440, 150), heading=0)
        self.assertEqual(len(ahead), 2)                             # already lined up behind the target: straight in
        out = await self.call("move_robot", robot_id="A", x_mm=418, y_mm=150, heading_deg=0)
        self.assertIn("lead-in", " ".join(out["warnings"])); self.assertIn("83 mm from B", " ".join(out["warnings"]))
        self.assertEqual([f["approach_mm"] for op, f in self.station.calls if op == "goto"], [35.0])

    async def test_the_path_check_uses_the_tolerance_that_is_sent(self):
        self.on_axis()
        self.station.poses["A"].update(x_mm=290); self.station.poses["B"].update(y_mm=152.5)     # L2 2.5 mm off the axis
        out = await self.call("move_lenses", positions_mm=dict(L2=290))             # 3 mm step: sent with tolerance 2,
        if self.EXTRA:
            self.assertFalse(out["ok"]); self.assertIn("lead-in", out["error"]); self.assertEqual(self.sent(), []); return
        self.assertEqual([f["tolerance_mm"] for op, f in self.station.calls if op == "goto"], [2.0])
        self.assertIn("lead-in", " ".join(out["warnings"]))         # so the station leads in, back towards L1

    # ---- imperfect robots ----

    async def test_imperfect_tracking_does_not_block(self):
        self.station.poses["B"]["camera_age_s"] = 5.0               # stale fix: the station waits for the camera itself
        self.station.poses["C"] = dict(unavailable="C: no camera position yet. Start camera tracking.")
        robots = (await self.call("list_robots"))["robots"]
        self.assertFalse(robots["B"]["tracked"]); self.assertFalse(robots["C"]["tracked"])
        out = await self.call("move_robot", robot_id="B", x_mm=400, y_mm=200)
        self.assertTrue(out["reached"]); self.assertFalse(out["tracked"]); self.assertEqual(out["camera_age_s"], 5.0)
        self.assertTrue((await self.call("move_robot", robot_id="A", x_mm=250, y_mm=100))["reached"])
        out = await self.call("move_robot", robot_id="C", x_mm=600, y_mm=100)       # the station says why
        self.assertFalse(out["ok"]); self.assertIn("did not start", out["error"]); self.assertIn("camera", out["error"])

    async def test_short_stop_and_stall_are_results_not_errors(self):
        self.station.short.add("A")
        out = await self.call("move_robot", robot_id="A", x_mm=250, y_mm=100)
        self.assertTrue(out["ok"]); self.assertFalse(out["reached"])
        self.assertAlmostEqual(out["error_mm"], 9.0); self.assertIn("just outside the tolerance", out["problem"])
        self.station.short.clear(); self.station.fail.add("A")
        out = await self.call("move_robot", robot_id="A", x_mm=250, y_mm=100)
        self.assertTrue(out["ok"]); self.assertFalse(out["reached"]); self.assertIn("No progress", out["problem"])
        self.assertIn("x_mm", out)

    async def test_station_messages_are_explained(self):
        explain = self.server.bench.explain
        hidden = explain("Goal timed out (raise timeout_s, or 0 for none)", dict(x_mm=1, tracked=False, camera_age_s=57.2))
        self.assertIn("camera has not seen this robot for 57 s", hidden); self.assertNotIn("raise timeout_s", hidden)
        self.assertIn("time limit of 60 s", explain("Goal timed out (raise timeout_s, or 0 for none)", dict(x_mm=1, tracked=True)))
        self.assertIn("Bluetooth link lost", explain("cancelled", dict(connected=False)))
        self.assertEqual(explain("cancelled", dict(connected=True)), "cancelled")
        self.station.offline.add("A")
        out = await self.call("move_robot", robot_id="A", x_mm=250, y_mm=100)
        self.assertFalse(out["ok"]); self.assertIn("reconnects", out["error"])

    async def test_a_step_smaller_than_the_tolerance_still_moves(self):
        self.on_axis()
        out = await self.call("move_lenses", positions_mm=dict(L2=290))             # 3 mm step, default tolerance 4
        self.assertEqual([f["tolerance_mm"] for op, f in self.station.calls if op == "goto"], [2.0])
        self.assertNotIn("warnings", out)
        self.station.poses["B"].update(x_mm=387); self.station.calls.clear()
        out = await self.call("move_lenses", positions_mm=dict(L2=288.5))           # 1.5 mm: below what can be asked
        self.assertTrue(out["ok"]); self.assertIn("will not move", " ".join(out["warnings"]))
        self.assertEqual(self.sent(), ["B"])                        # still sent: the station decides
        for robot_step, expected in ((3.0, 2.0), (4.0, 2.0), (6.0, 4.0), (30.0, 4.0)):
            self.station.poses["A"].update(x_mm=200, y_mm=60); self.station.calls.clear()
            await self.call("move_robot", robot_id="A", x_mm=200 + robot_step, y_mm=60)
            self.assertEqual([f["tolerance_mm"] for op, f in self.station.calls if op == "goto"], [expected])

    async def test_requested_tolerance(self):
        self.on_axis()
        out = await self.call("move_lenses", positions_mm=dict(L2=310), tolerance_mm=0.5)
        self.assertTrue(out["ok"]); self.assertIn("raised to 2 mm", " ".join(out["warnings"]))
        self.assertEqual([f["tolerance_mm"] for op, f in self.station.calls if op == "goto"], [2.0])
        for bad in (0, -3):
            out = await self.call("move_lenses", positions_mm=dict(L2=310), tolerance_mm=bad)
            self.assertFalse(out["ok"]); self.assertIn("greater than 0", out["error"])
        bench_info = await self.call("describe_bench")
        self.assertEqual((bench_info["position_tolerance_mm"], bench_info["smallest_tolerance_mm"]), (4.0, 2.0))

    async def test_turn(self):
        out = await self.call("turn_robot", robot_id="A", heading_deg=90)
        self.assertTrue(out["ok"]); self.assertTrue(out["reached"])
        self.assertEqual(out["heading_deg"], 90); self.assertEqual(out["heading_error_deg"], 0)
        self.assertNotIn("error_mm", out); self.assertNotIn("tolerance_mm", out)
        self.station.offline.add("A")
        out = await self.call("turn_robot", robot_id="A", heading_deg=0)
        self.assertFalse(out["ok"]); self.assertIn("disconnected", out["error"])

    async def test_a_goal_replaced_from_the_dashboard_is_left_alone(self):
        self.station.replaced.add("A")
        out = await self.call("move_robot", robot_id="A", x_mm=250, y_mm=100)
        self.assertTrue(out["ok"]); self.assertFalse(out["reached"]); self.assertIn("replaced by another command", out["problem"])
        self.assertEqual(self.sent("stop"), [])

    # ---- lenses ----

    async def test_assembly_orders_and_groups_moves(self):
        layout = await self.call("solve_layout", magnification=1.0)
        out = await self.call("move_lenses", positions_mm=layout["positions_mm"])
        self.assertTrue(out["ok"], out); self.assertNotIn("warnings", out); self.assertNotIn("not_reached", out)
        for name, z in layout["positions_mm"].items():
            self.assertAlmostEqual(out["lenses"][name]["z_mm"], z - 1.0, delta=0.05)
            self.assertTrue(out["lenses"][name]["on_axis"])
        waits = [f["ids"] for op, f in self.station.calls if op == "wait"]
        self.assertEqual(sorted(sum(waits, [])), ["A", "B", "C"])

    async def test_collinear_moves_run_in_an_order_that_keeps_them_apart(self):
        self.on_axis()
        out = await self.call("move_lenses", positions_mm=dict(L1=200, L2=300))     # L1 would close in on L2's old place
        self.assertTrue(out["ok"], out); self.assertNotIn("warnings", out)
        self.assertEqual(self.sent(), ["B", "A"])                  # L2 clears the way before L1 follows
        self.assertEqual(out["moved_in_groups"], [["L2"], ["L1"]])
        self.station.calls.clear()
        out = await self.call("move_lenses", positions_mm=dict(L1=150, L3=540))     # far apart: together
        self.assertTrue(out["ok"], out)
        self.assertEqual([f["ids"] for op, f in self.station.calls if op == "wait"], [["A", "C"]])

    async def test_layout_concerns_warn_and_the_lenses_still_move(self):
        for positions, phrase in ((dict(L2=150), "gap between lenses"), (dict(L1=20), "closer than"), (dict(L3=560), "closer than")):
            self.on_axis()
            out = await self.call("move_lenses", positions_mm=positions)
            self.assertTrue(out["ok"], out); self.assertIn(phrase, " ".join(out["warnings"]))
            self.assertEqual(len(self.sent()), 1)
        self.assertEqual(len(out["warnings"]), len(set(out["warnings"])))

    async def test_bad_lens_requests_send_nothing(self):
        self.on_axis()
        for positions, phrase in ((dict(L7=100), "Unknown lens"), (dict(L1=float("inf")), "finite"), ({}, "must map"),
                                  (dict(L2=50), "pass through"), (dict(L1=300, L2=300), "pass through")):
            out = await self.call("move_lenses", positions_mm=positions)
            self.assertFalse(out["ok"], positions); self.assertIn(phrase, out["error"])
        self.assertEqual(self.sent(), [])

    async def test_a_lens_already_close_to_its_neighbour_can_still_be_adjusted(self):
        self.on_axis()
        self.station.poses["B"].update(x_mm=270)                    # L2 landed 86 mm from L1, inside the 95 mm gap
        out = await self.call("move_lenses", positions_mm=dict(L3=520))             # L3 is not involved: no warning
        self.assertTrue(out["ok"], out); self.assertNotIn("warnings", out)
        out = await self.call("move_lenses", positions_mm=dict(L2=290))             # moving L2 away is fine
        self.assertTrue(out["ok"], out); self.assertNotIn("warnings", out)

    async def test_one_lens_failing_does_not_stop_the_others(self):
        self.station.fail.add("C"); self.station.offline.add("A")
        out = await self.call("move_lenses", positions_mm=dict(L1=84, L2=287, L3=515))
        self.assertTrue(out["ok"], out)
        self.assertEqual(sorted(out["not_reached"]), ["L1", "L3"])
        self.assertIn("disconnected", out["not_reached"]["L1"]["problem"])
        self.assertIn("No progress", out["not_reached"]["L3"]["problem"]); self.assertIn("error_mm", out["not_reached"]["L3"])
        self.assertAlmostEqual(out["lenses"]["L2"]["z_mm"], 286.0, delta=0.05)
        self.assertNotIn("L1", sum(out["moved_in_groups"], []))     # it never started

    async def test_a_lens_whose_robot_the_station_does_not_list(self):
        del self.station.poses["C"]
        out = await self.call("move_lenses", positions_mm=dict(L1=84, L2=287, L3=515))
        self.assertTrue(out["ok"], out); self.assertIn("not known to the station", out["not_reached"]["L3"]["problem"])
        self.assertEqual(sorted(self.sent()), ["A", "B"])

    # ---- stopping ----

    async def test_stop_all_ends_a_lens_sequence(self):
        self.on_axis()
        self.station.slow["wait"] = 0.4
        task = asyncio.create_task(self.call("move_lenses", positions_mm=dict(L1=200, L2=300)))      # two groups
        await asyncio.sleep(0.15)
        stop = await self.call("stop_all")
        self.assertTrue(stop["ok"]); self.assertTrue(stop["all_stopped"])
        out = await task
        self.assertEqual(self.sent(), ["B"])                        # the second group never started
        self.assertIn("stop was requested", out["not_reached"]["L1"]["problem"])

    async def test_stop_robot_keeps_a_queued_lens_from_starting(self):
        self.on_axis()
        self.station.slow["wait"] = 0.4
        task = asyncio.create_task(self.call("move_lenses", positions_mm=dict(L1=200, L2=300)))
        await asyncio.sleep(0.15)
        self.assertTrue((await self.call("stop_robot", robot_id="A"))["stopped"])
        out = await task
        self.assertEqual(self.sent(), ["B"]); self.assertIn("stop was requested", out["not_reached"]["L1"]["problem"])

    async def test_a_stop_from_the_dashboard_ends_a_lens_sequence(self):
        self.on_axis()
        self.station.dashboard_stop.add("B")
        out = await self.call("move_lenses", positions_mm=dict(L1=200, L2=300))
        self.assertEqual(self.sent(), ["B"])
        self.assertIn("stopped by a stop request", out["not_reached"]["L2"]["problem"])
        self.assertIn("stop was requested", out["not_reached"]["L1"]["problem"])

    async def test_a_move_waiting_behind_another_does_not_start_after_stop_all(self):
        self.station.slow["wait"] = 0.4
        first = asyncio.create_task(self.call("move_robot", robot_id="A", x_mm=250, y_mm=100))
        await asyncio.sleep(0.1)
        second = asyncio.create_task(self.call("move_robot", robot_id="B", x_mm=450, y_mm=100))
        await asyncio.sleep(0.1)
        await self.call("stop_all")
        await first
        out = await second
        self.assertFalse(out["ok"]); self.assertIn("stop was requested", out["error"]); self.assertEqual(self.sent(), ["A"])
        self.assertTrue((await self.call("move_robot", robot_id="B", x_mm=450, y_mm=100))["reached"])    # and the next one works

    async def test_a_dashboard_stop_keeps_a_waiting_move_from_starting(self):
        self.station.slow["wait"] = 0.4
        self.station.dashboard_stop.add("A")
        first = asyncio.create_task(self.call("move_robot", robot_id="A", x_mm=250, y_mm=100))
        await asyncio.sleep(0.1)
        second = asyncio.create_task(self.call("move_robot", robot_id="B", x_mm=450, y_mm=100))
        self.assertIn("stopped by a stop request", (await first)["problem"])
        out = await second
        self.assertFalse(out["ok"]); self.assertIn("stop was requested", out["error"]); self.assertEqual(self.sent(), ["A"])

    async def test_a_stop_that_overtakes_the_start_request_is_repeated_after_it(self):
        self.station.slow["goto"] = 0.4
        task = asyncio.create_task(self.call("move_robot", robot_id="A", x_mm=250, y_mm=100))
        await asyncio.sleep(0.15)
        await self.call("stop_all")
        await task
        ops = [(op, f.get("id")) for op, f in self.station.calls]
        self.assertGreater(len(ops) - 1 - ops[::-1].index(("stop", "A")), ops.index(("goto", "A")))

    async def test_stop_is_not_held_up_by_other_calls(self):
        self.station.slow["world"] = 0.5
        busy = [asyncio.create_task(self.call("list_robots")) for _ in range(40)]
        await asyncio.sleep(0.05)
        began = time.monotonic()
        self.assertTrue((await self.call("stop_all"))["ok"])
        self.assertLess(time.monotonic() - began, 0.4)
        await asyncio.gather(*busy)

    async def test_stop_results(self):
        self.assertTrue((await self.call("stop_robot", robot_id="A"))["stopped"])
        original = self.station.call
        def partly(op, http_timeout_s=None, **fields):
            if op == "stop_all": return dict(A={"stopped": True}, B={"stopped": False, "error": ""},
                                             C={"stopped": False, "error": "Carrier disconnected"})
            if op == "stop": raise StationError("Carrier disconnected")
            return original(op, http_timeout_s, **fields)
        self.station.call = partly
        out = await self.call("stop_all")
        self.assertTrue(out["ok"]); self.assertFalse(out["all_stopped"]); self.assertEqual(list(out["not_confirmed"]), ["B"])
        out = await self.call("stop_robot", robot_id="C")
        self.assertTrue(out["ok"]); self.assertFalse(out["stopped"]); self.assertIn("not connected", out["note"])

    async def test_cancelled_move_stops_the_robot(self):
        self.station.slow["wait"] = 0.4
        task = asyncio.create_task(self.call("move_robot", robot_id="A", x_mm=250, y_mm=100))
        await asyncio.sleep(0.15)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task
        await asyncio.sleep(0.5)
        self.assertIn(("stop", {"id": "A"}), self.station.calls)
        log = [json.loads(line) for line in self.server.bench.log.path.read_text().splitlines()]
        self.assertEqual(log[-1]["result"]["error"], "cancelled by the client")

    async def test_cancel_while_the_start_request_is_in_flight_still_stops_the_robot(self):
        self.station.slow["goto"] = 0.4
        task = asyncio.create_task(self.call("move_robot", robot_id="A", x_mm=250, y_mm=100))
        await asyncio.sleep(0.15)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task
        await asyncio.sleep(0.6)
        self.assertIn(("stop", {"id": "A"}), self.station.calls)

    # ---- the station and the server itself ----

    async def test_station_out_of_reach(self):
        self.station.unreachable = True
        for name, arguments in (("list_robots", {}), ("move_lenses", dict(positions_mm=dict(L1=84)))):
            out = await self.call(name, **arguments)
            self.assertFalse(out["ok"]); self.assertIn("No reply", out["error"])

    async def test_station_lost_while_waiting_stops_what_started(self):
        original = self.station.call
        def lost(op, http_timeout_s=None, **fields):
            if op == "wait": raise StationError("No reply from the station", reached=False)
            return original(op, http_timeout_s, **fields)
        self.station.call = lost
        out = await self.call("move_robot", robot_id="A", x_mm=250, y_mm=100)
        self.assertFalse(out["ok"]); self.assertIn("sent a stop", out["error"])
        self.assertIn(("stop", {"id": "A"}), self.station.calls)

    async def test_station_lost_between_lens_groups_reports_what_moved(self):
        self.on_axis()
        original, waits = self.station.call, []
        def lost(op, http_timeout_s=None, **fields):
            if op == "wait":
                waits.append(1)
                if len(waits) == 2: raise StationError("No reply from the station", reached=False)
            return original(op, http_timeout_s, **fields)
        self.station.call = lost
        out = await self.call("move_lenses", positions_mm=dict(L1=200, L2=300))
        self.assertTrue(out["ok"], out); self.assertEqual(out["moved_in_groups"], [["L2"]])
        self.assertIn("No reply", out["not_reached"]["L1"]["problem"])

    async def test_a_fault_in_the_server_or_the_log_still_returns_a_result(self):
        self.server.bench.log.path = Path(self.folder.name) / "no-such-folder" / "run.jsonl"       # the log cannot be written
        out = await self.call("move_robot", robot_id="A", x_mm=250, y_mm=100)
        self.assertTrue(out["ok"]); self.assertTrue(out["reached"])
        self.station.call = lambda *a, **k: (_ for _ in ()).throw(KeyError("surprise"))
        out = await self.call("list_robots")
        self.assertFalse(out["ok"]); self.assertIn("Unexpected error", out["error"]); self.assertIn("surprise", out["error"])

    async def test_stops_and_log(self):
        self.assertTrue((await self.call("stop_all"))["ok"])
        self.assertTrue((await self.call("stop_robot", robot_id="A"))["ok"])
        lines = [json.loads(line) for line in self.server.bench.log.path.read_text().splitlines()]
        self.assertEqual(lines[0]["event"], "start"); self.assertEqual(lines[0]["label"], "unit test")
        self.assertEqual([l["tool"] for l in lines[1:]], ["stop_all", "stop_robot"])
        self.assertIn("duration_s", lines[1])


class StrictSpacing(Tools):
    """spacing_checks = "refuse": the same concerns block the move instead of warning. Everything else is unchanged."""
    EXTRA = dict(spacing_checks="refuse")

    async def test_a_refusal_keeps_the_reason_another_lens_did_not_start(self):
        self.station.offline.add("A"); self.station.poses["B"].update(x_mm=605, y_mm=200)
        out = await self.call("move_lenses", positions_mm=dict(L1=84, L3=515))
        self.assertTrue(out["ok"], out)
        self.assertIn("disconnected", out["not_reached"]["L1"]["problem"]); self.assertIn("not started", out["not_reached"]["L3"]["problem"])

    async def test_spacing_concerns_warn_and_the_move_still_runs(self):
        for arguments, phrase in ((dict(robot_id="A", x_mm=380, y_mm=60), "from B"),
                                  (dict(robot_id="A", x_mm=560, y_mm=100), "passes"),
                                  (dict(robot_id="A", x_mm=900, y_mm=60), "outside the workspace"),
                                  (dict(robot_id="A", x_mm=60, y_mm=160), "keep-out")):
            out = await self.call("move_robot", **arguments)
            self.assertFalse(out["ok"], arguments); self.assertIn(phrase, out["error"])
        self.assertEqual(self.sent(), [])

    async def test_the_stations_lead_in_is_part_of_the_path(self):
        self.station.poses["B"].update(x_mm=300, y_mm=150); self.station.poses["A"].update(x_mm=420, y_mm=150)
        out = await self.call("move_robot", robot_id="A", x_mm=418, y_mm=150, heading_deg=0)
        self.assertFalse(out["ok"]); self.assertIn("lead-in", out["error"])

    async def test_layout_concerns_warn_and_the_lenses_still_move(self):
        self.on_axis()
        for positions, phrase in ((dict(L2=150), "gap between lenses"), (dict(L1=20), "closer than"), (dict(L3=560), "closer than")):
            out = await self.call("move_lenses", positions_mm=positions)
            self.assertFalse(out["ok"], positions); self.assertIn(phrase, out["error"])
        self.assertEqual(self.sent(), [])

    async def test_robot_may_move_away_when_already_too_close(self):
        self.station.poses["B"].update(x_mm=250)
        self.assertTrue((await self.call("move_robot", robot_id="A", x_mm=100, y_mm=60))["ok"])
        self.assertFalse((await self.call("move_robot", robot_id="B", x_mm=180, y_mm=60))["ok"])

    async def test_a_refusal_after_some_lenses_moved_is_reported_with_what_moved(self):
        self.station.poses["A"].update(x_mm=300, y_mm=240); self.station.poses["B"].update(x_mm=330, y_mm=200)
        out = await self.call("move_lenses", positions_mm=dict(L3=540, L1=210))
        self.assertTrue(out["ok"], out)                             # L3 moved; L1's target next to B stays refused
        self.assertEqual(out["moved_in_groups"], [["L3"]]); self.assertEqual(self.sent(), ["C"])
        self.assertIn("not started: A: the target is 54 mm from B", out["not_reached"]["L1"]["problem"])


class SensorTool(unittest.IsolatedAsyncioTestCase):
    async def test_measure_image_from_file(self):
        with tempfile.TemporaryDirectory() as folder:
            helper = Sensor(); helper.setUp()
            cv2.imwrite(str(Path(folder) / "reference.png"), helper.ref)
            cv2.imwrite(str(Path(folder) / "frame.png"), helper.view(1.5))
            config = make_config(folder, sensor=dict(source=str(Path(folder) / "frame.png"), pixel_um=1.12, binning=4,
                                                     reference_image="reference.png", reference_mm_per_px=0.005))
            srv = server.build(config, station=FakeStation(dict(A=(200, 60, 0), B=(400, 60, 0), C=(600, 60, 0))))
            class client:
                call_tool = staticmethod(srv.call_tool)
            if True:
                out = json.loads((await client.call_tool("measure_image", {})).content[0].text)
                self.assertTrue(out["ok"], out); self.assertTrue(out["target_in_view"])
                self.assertAlmostEqual(out["magnification"], 1.5, delta=0.03)
                self.assertGreater(out["sharpness"], 0)
                self.assertTrue((Path(folder) / out["saved_as"]).exists())
                cv2.imwrite(str(Path(folder) / "frame.png"), np.full((616, 820), 180, np.uint8))
                out = json.loads((await client.call_tool("measure_image", {})).content[0].text)
                self.assertTrue(out["ok"], out); self.assertFalse(out["target_in_view"]); self.assertIn("note", out)

    async def test_a_missing_reference_picture_only_costs_the_magnification(self):
        with tempfile.TemporaryDirectory() as folder:
            helper = Sensor(); helper.setUp()
            cv2.imwrite(str(Path(folder) / "frame.png"), helper.view(1.0))
            config = make_config(folder, sensor=dict(source=str(Path(folder) / "frame.png"), pixel_um=1.12,
                                                     reference_image="not-there.png", reference_mm_per_px=0.005))
            srv = server.build(config, station=FakeStation(dict(A=(200, 60, 0))))
            out = json.loads((await srv.call_tool("measure_image", {})).content[0].text)
            self.assertTrue(out["ok"], out); self.assertGreater(out["sharpness"], 0)
            self.assertNotIn("magnification", out); self.assertIn("cannot be read", out["note"])
            config.sensor["source"] = "http://127.0.0.1:9/none.jpg"
            out = json.loads((await srv.call_tool("measure_image", {})).content[0].text)
            self.assertFalse(out["ok"]); self.assertIn("No image from the sensor at http://127.0.0.1:9/none.jpg", out["error"])


class ConfigFile(unittest.TestCase):
    def test_example_loads(self):
        example = Path(__file__).resolve().parents[1] / "config.example.json"
        c = bench.load(example)
        self.assertEqual([l.name for l in c.optics.lenses], ["L1", "L2", "L3"])
        self.assertAlmostEqual(c.optics.track_mm, 600.0)

    def test_defaults_do_not_limit_the_table(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "c.json"
            path.write_text("{}")
            c = bench.load(path)
            self.assertIsNone(c.workspace_x); self.assertEqual(c.spacing_checks, "warn")
            path.write_text(json.dumps(dict(spacing_checks="strict")))
            with self.assertRaises(ValueError): bench.load(path)

    def test_rejects_unknown_keys_and_duplicates(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "c.json"
            path.write_text(json.dumps(dict(stattion_url="x")))
            with self.assertRaises(ValueError): bench.load(path)
            path.write_text(json.dumps(dict(optics=dict(target_xy_mm=[0, 0], sensor_xy_mm=[600, 0], lenses=[
                dict(name="L1", robot="A", focal_mm=50), dict(name="L2", robot="A", focal_mm=50)]))))
            with self.assertRaises(ValueError): bench.load(path)

    def test_wrong_kinds_of_values_are_rejected_with_a_message(self):
        for raw in (dict(station_url=5), dict(station_url=None), dict(log_dir=3),
                    dict(workspace_mm=dict(x=[800, 0], y=[0, 300])), dict(goal=dict(min_tolerance_mm=6, tolerance_mm=4))):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "c.json"
                path.write_text(json.dumps(raw))
                with self.assertRaises(ValueError): bench.load(path)

    def test_misspelled_nested_keys_are_named(self):
        lenses = [dict(name="L1", robot="A", focal_mm=50)]
        for raw, word in ((dict(goal=dict(tolerence_mm=2)), "tolerence_mm"),
                          (dict(optics=dict(target_xy_mm=[0, 0], sensor_xy_mm=[600, 0], lenses=lenses, min_gap=5)), "min_gap"),
                          (dict(optics=dict(target_xy_mm=[0, 0], sensor_xy_mm=[600, 0], lenses=[dict(lenses[0], focal=5)])), "focal"),
                          (dict(sensor=dict(source="0", refrence_image="x.png")), "refrence_image"),
                          (dict(sensor=dict(source="0", reference_image="x.png")), "pixel_um"),
                          (dict(keep_out=[dict(name="t", xy=[0, 0], radius_mm=5)]), "xy")):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "c.json"
                path.write_text(json.dumps(raw))
                with self.assertRaises(ValueError) as caught: bench.load(path)
                self.assertIn(word, str(caught.exception))


class StationReplies(unittest.TestCase):
    """Whatever the station sends back becomes a StationError, never another exception."""

    def test_unusable_replies(self):
        import http.server, threading
        from station_mcp.station import Station
        bodies = [b"[1, 2]", b"not json", b"", b'{"ok": true}', b'{"ok": false, "error": "Carrier disconnected"}']

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                body = bodies.pop(0)
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args): pass

        web = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        try:
            station = Station(f"http://127.0.0.1:{web.server_address[1]}")
            for expected in (False, False, False):
                with self.assertRaises(StationError) as caught: station.call("world")
                self.assertEqual(caught.exception.reached, expected)
            self.assertIsNone(station.call("stop_all"))
            with self.assertRaises(StationError) as caught: station.call("stop", id="A")
            self.assertTrue(caught.exception.reached); self.assertIn("disconnected", str(caught.exception))
        finally:
            web.shutdown(); web.server_close()


if __name__ == "__main__":
    unittest.main()

"""End-to-end check over Streamable HTTP with simulated robots. Nothing is sent to real hardware.

1. Start the V3 station with three virtual robots:  Start_Station.cmd --virtual 3   (in the station folder;
   Start_Virtual_Station.cmd starts only two)
2. From this package folder:                        .venv\\Scripts\\python.exe tests\\e2e_virtual_station.py

The script starts the MCP server with a bearer token, connects as an MCP client and exercises list_robots,
solve_layout, move_lenses, move_robot, turn_robot and stop_all.
"""
import asyncio
import json
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import httpx2
from mcp import Client

ROOT = Path(__file__).resolve().parents[1]
PORT, TOKEN = 8799, "e2e-token"
URL = f"http://127.0.0.1:{PORT}/mcp"
FIRST = "V3-0000000000A0"


class Bearer(httpx2.Auth):
    def auth_flow(self, request):
        request.headers["Authorization"] = f"Bearer {TOKEN}"
        yield request


async def exercise(check):
    async with Client(URL, auth=Bearer()) as client:
        async def call(name, **arguments):
            started = time.time()
            data = json.loads((await client.call_tool(name, arguments)).content[0].text)
            print(f"  {name}({arguments}) -> {json.dumps(data)[:300]}  ({time.time() - started:.1f} s)")
            return data

        names = [t.name for t in (await client.list_tools()).tools]
        check("tools listed", names == ["list_robots", "move_robot", "turn_robot", "stop_robot", "stop_all",
                                        "describe_bench", "solve_layout", "move_lenses"], str(names))
        robots = (await call("list_robots"))["robots"]
        check("three tracked robots", len(robots) == 3 and all(r["tracked"] for r in robots.values()))

        layout = await call("solve_layout", magnification=1.0)
        check("layout solved", layout["ok"] and abs(layout["model_magnification"] - 1) < 1e-3)
        result = await call("move_lenses", positions_mm=layout["positions_mm"])
        check("assembly from parked positions", result["ok"], result.get("error", ""))
        for name, z in layout["positions_mm"].items():
            state = result.get("lenses", {}).get(name, {})
            check(f"{name} on the axis near {z}", bool(state.get("on_axis")) and abs(state["z_mm"] - z) < 8,
                  f"z {state.get('z_mm')} lateral {state.get('lateral_mm')} tilt {state.get('tilt_deg')}")

        tight = await call("move_lenses", positions_mm={"L3": layout["positions_mm"]["L3"] + 4,
                                                        "L2": layout["positions_mm"]["L3"] - 55})
        check("a gap below the configured minimum warns and still moves", tight["ok"] and "L3 would be" in " ".join(tight.get("warnings", [])),
              json.dumps(tight)[:300])
        check("unknown robot is an error", not (await call("move_robot", robot_id="V3-NOPE", x_mm=100, y_mm=50))["ok"])

        layout = await call("solve_layout", magnification=0.5)
        result = await call("move_lenses", positions_mm=layout["positions_mm"])
        check("zoom change", result["ok"], result.get("error", ""))
        z2 = result["lenses"]["L2"]["z_mm"] if result["ok"] else 150
        check("focus step", (await call("move_lenses", positions_mm={"L2": z2 + 6}, tolerance_mm=2))["ok"])

        moving = asyncio.create_task(call("move_robot", robot_id=FIRST, x_mm=60, y_mm=40))
        await asyncio.sleep(1.0)
        check("stop_all answers during a move", (await call("stop_all"))["ok"])
        stopped = await moving
        check("interrupted move reports where the robot stopped", stopped["ok"] and not stopped["reached"] and "x_mm" in stopped,
              json.dumps(stopped)[:300])
        check("stop results say every robot confirmed", (await call("stop_all")).get("all_stopped") is True)
        spread = await call("move_lenses", positions_mm=(await call("solve_layout", magnification=1.0))["positions_mm"])
        check("lenses move again after a stop", spread["ok"] and sorted(sum(spread["moved_in_groups"], [])) == ["L1", "L2", "L3"],
              json.dumps(spread)[:300])           # a lens may still stop just outside the tolerance: that is not_reached, not a failure
        z = {name: state["z_mm"] for name, state in spread["lenses"].items()}
        sequence = asyncio.create_task(call("move_lenses", positions_mm={"L1": z["L1"] + 40, "L2": z["L2"] + 60, "L3": z["L3"] + 25}))
        await asyncio.sleep(1.5)
        await call("stop_all")
        halted = await sequence
        check("stop_all ends a lens sequence", halted["ok"] and len(halted.get("not_reached", {})) >= 1
              and all("stop" in entry["problem"] for entry in halted["not_reached"].values()), json.dumps(halted)[:400])
        await asyncio.sleep(1.0)
        check("nothing moves after the stop", not any(r["moving"] for r in (await call("list_robots"))["robots"].values()))
        small = await call("move_lenses", positions_mm={"L2": halted["lenses"]["L2"]["z_mm"] + 3})
        check("a 3 mm step is sent with a tighter tolerance and moves the lens",
              small["ok"] and abs(small["lenses"]["L2"]["z_mm"] - halted["lenses"]["L2"]["z_mm"]) > 0.8, json.dumps(small)[:400])
        turned = await call("turn_robot", robot_id=FIRST, heading_deg=90)
        check("turn on the spot", turned["ok"] and turned["reached"] and abs(turned["heading_error_deg"]) < 5, json.dumps(turned)[:300])


def main():
    failures = []

    def check(name, condition, detail=""):
        print(("PASS " if condition else "FAIL ") + name + (f"  [{detail}]" if detail and not condition else ""))
        if not condition: failures.append(name)

    with tempfile.TemporaryDirectory() as folder:
        config = json.loads((ROOT / "tests" / "virtual.json").read_text())
        config["log_dir"] = folder
        path = Path(folder) / "config.json"
        path.write_text(json.dumps(config))
        server = subprocess.Popen([sys.executable, "-m", "station_mcp", "--config", str(path), "--port", str(PORT),
                                   "--token", TOKEN, "--label", "e2e"], cwd=ROOT)
        try:
            time.sleep(4)
            try:
                urllib.request.urlopen(urllib.request.Request(URL, data=b"{}", headers={"Content-Type": "application/json"}), timeout=5)
                check("request without the token refused", False)
            except urllib.error.HTTPError as exc:
                check("request without the token refused", exc.code == 401, f"HTTP {exc.code}")
            asyncio.run(exercise(check))
            log = next(Path(folder).glob("*.jsonl")).read_text().splitlines()
            check("run log written", len(log) > 10 and json.loads(log[0])["label"] == "e2e")
        finally:
            server.terminate()
            server.wait(timeout=10)
    print("\nRESULT:", "all checks passed" if not failures else f"FAILED: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

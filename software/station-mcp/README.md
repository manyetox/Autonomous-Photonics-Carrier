# Station MCP server (V3)

An MCP server that lets a language-model agent operate the V3 robots through a small set of bounded tools. It
speaks the Model Context Protocol over Streamable HTTP, so the same tools serve any MCP client: Open WebUI,
OpenCode, Codex, Claude and others. Every model under test gets identical tools.

**Status: version 0.1.0, tested with simulated robots only.** The robot tools pass an end-to-end test against
the station's virtual mode (three simulated robots). They have not yet been run on hardware. The image
measurements are tested on synthetic images only.

```text
LLM agent (Open WebUI, OpenCode, ...)
        |  MCP, Streamable HTTP  (http://127.0.0.1:8766/mcp)
Station MCP server  (this package: tools, optical-axis view, spacing warnings, run log)
        |  local HTTP  (http://127.0.0.1:8765/api)
V3 station  (Bluetooth links, overhead camera, sensor fusion, closed-loop goals)
        |  Bluetooth Low Energy
V3 robots
```

The station keeps the fast loops: it owns the Bluetooth links and the camera, and it stops the motors when a
goal ends, times out or the link drops. This server never sends wheel commands; it only sets goals.

> The V3 station program is not yet part of this repository, and this package cannot move robots without it
> running on the same PC. Until it is published, ask the author for the station package (it provides
> `Start_Station.cmd`). From this repository alone only the unit tests below can be run.

## Tools

| Tool | What it does |
| --- | --- |
| `list_robots` | Measured position, heading, tracking and motion state of every robot; the spacing, the position tolerance and any workspace limits. |
| `move_robot` | Drive one robot to a table position, optionally ending at a heading. Returns the measured final pose, the error and whether it stopped within tolerance. |
| `turn_robot` | Turn one robot on the spot to a heading. |
| `stop_robot`, `stop_all` | Stop at once and cancel moves, including moves that are queued but have not started. They answer even while a move is in progress. |
| `describe_bench` | The optical bench: target, sensor, the position tolerance, and each lens's focal length and measured position along the axis (`z_mm`), sideways offset and tilt. |
| `solve_layout` | Thin-lens calculation of lens positions for a requested magnification. Nothing moves. |
| `move_lenses` | Move lenses to positions along the optical axis. Lenses that can move together without coming close do; the rest follow in an order that keeps them apart. |
| `measure_image` | One frame from the image sensor, reduced to numbers: sharpness, brightness, saturation and, with a reference picture, magnification and a match score. |

`describe_bench`, `solve_layout` and `move_lenses` exist only when `optics` is in the configuration;
`measure_image` exists only when `sensor` is.

Every result from a tool is a JSON object. Motion tools wait for the robots to stop and report where the
overhead camera then sees them, so the model works from measurements, not from what it asked for. An argument
of the wrong type (text where a number belongs) is rejected by the MCP layer with an error message before the
tool runs.

| In a result | Meaning |
| --- | --- |
| `"ok": false`, `"error"` | The call failed: an unknown robot or lens, a bad value, a robot the station cannot start (disconnected, never seen by the camera), or no reply from the station. Usually nothing moved. If the station was lost during a move, robots may have moved, so call `list_robots`. |
| `"reached": true` | The robot stopped within `tolerance_mm`. |
| `"reached": false`, `"problem"` | The robot moved but stopped short: time limit, stall, tracking lost, Bluetooth link lost, or just outside the tolerance. `error_mm` says how far. Calling again retries from where it is. |
| `"tracked": false` | The camera does not see the robot, so the position shown is the station's estimate. |
| `"warnings"` | Concerns listed below. The move ran anyway. |
| `"not_reached"` (`move_lenses`) | Lenses that stopped short or did not start, each with `problem` and, if known, `error_mm`. |

## What the server checks, and what it leaves to the station

Real robots land a few millimetres off, lose the camera for a moment and sometimes stall. The server is
written so that none of this blocks a run.

- **Spacing concerns are warnings.** A target or path within `min_separation_mm` of another robot, a path
  through a keep-out zone, a target outside `workspace_mm` (if you set one), or a lens layout that breaks the
  minimum gaps: the move runs and the result carries `warnings`. Set `"spacing_checks": "refuse"` to block
  such moves instead.
- **Tracking and connection are the station's call.** The server does not refuse a move because a camera fix
  is old or another robot's position is unknown. The station pauses a robot while it has no fresh camera fix
  and carries on when the fix returns; if a robot cannot start, the station's own message is passed on. A
  robot that lost its Bluetooth link is reconnected by the station, usually within 30 s; the result says so.
- **One robot's trouble does not stop the others.** In `move_lenses` a lens that cannot start or stops short
  is listed under `not_reached`; the remaining lenses still move.
- **A short stop is a result, not an error.** The model gets the measured position and can retry or accept it.
- **A log that cannot be written does not stop a tool.** The server prints one line and carries on.
- **Low-confidence image measurements are still reported.** `target_in_view` is false when the match score
  is low, and the magnification comes with a note that it is a rough estimate. A missing reference picture
  only costs the magnification; sharpness and brightness are still returned.

What stays, because it does not get in the way:

- **Absolute goals only.** Repeating a call after a lost reply cannot move a robot twice as far.
- **Stop always works.** `stop_robot` and `stop_all` answer while a move is in progress, and a lens sequence
  or a queued move does not start anything after a stop, whether it came from these tools or from the
  station's **Stop fleet** button. Cancelling a tool call stops the robots that had started. If the station
  stops answering mid-move the server sends them a stop as well; the station's own time limit and link-loss
  stop remain the backstop.
- **Lenses cannot pass through each other.** `move_lenses` refuses a request that would put one lens at or
  beyond its neighbour on the axis. This is the one geometric refusal: it does not depend on how well the
  robots perform, and it can never succeed. To reorder, park a lens beside the axis with `move_robot` first.
- **No configuration access.** The model cannot change motor settings, calibration, the table frame or tracking.
- **Local by default.** The server listens on this computer only. Listening on the network asks for a
  bearer token, or `--no-token` if you accept that anyone on the network can move the robots.

With warnings instead of refusals, nothing in software prevents two robots from touching. Keep the station's
**Stop fleet** button within reach.

### How the station's motion affects what you see

These come from the station's goal controller, not from this server; the tools report them as they are.

- **Robots stop at the edge of the tolerance.** A robot counts as arrived as soon as it is within the
  tolerance, so a lens that "reached" is typically about one tolerance short of the requested position.
  The measured `z_mm` is what counts; ask for a correction if it matters.
- **A step smaller than the tolerance would not move the robot.** When no tolerance is given, the server
  sends a small step with a tighter tolerance (half the step, not below `goal.min_tolerance_mm`). A step
  below that minimum gets a warning that the robot will not move.
- **Tight tolerances may not be reachable.** In the station's simulator, with 0.4 mm of camera noise, goals
  with a 1 mm tolerance failed in 7 of 8 moves and often ended further away than they started; 2 mm
  succeeded in about half, 3 mm in 7 of 8 and 4 mm in all. `goal.min_tolerance_mm` defaults to 2 for that
  reason. These are simulator figures, not measurements of the robots.
- **A goal with a heading uses a lead-in.** The station first lines the robot up `goal.approach_mm` (35 mm)
  behind the target along the final heading, then drives straight in. Every lens move has a heading, so a
  lens stepping backwards first reverses about 35 mm past its target. The spacing warnings and the move
  order take this into account. With `facing_deg` 0 the lead-in lies along the optical axis, towards the
  neighbouring lens; set `goal.approach_mm` to 0 to switch it off.

## Set up (Windows)

1. Start the station (`Start_Station.cmd`), connect the robots and start tag tracking on the **Camera** page.
2. Copy `config.example.json` to `config.json`. The example describes a 600 mm bench and must be edited before
   any move:
   - set each lens's `"robot"` to an ID shown by the station (or by `list_robots`);
   - set `target_xy_mm`, `sensor_xy_mm`, `keep_out` and `focal_mm` from your own table, in the station's table frame;
   - set `min_separation_mm` and `optics.min_lens_gap_mm` from the robot's footprint;
   - remove the `"sensor"` block until a sensor is connected.

   To rehearse with the station's simulated robots instead, start the station with `Start_Station.cmd --virtual 3`
   and this server with `.venv\Scripts\python.exe -m station_mcp --config tests\virtual.json` (run
   `Start_MCP.cmd` once first so that `.venv` exists; it needs a `config.json`, which can be a copy of the example).
3. Run `Start_MCP.cmd`. The first run creates `.venv` and installs the requirements. It prints the address,
   normally `http://127.0.0.1:8766/mcp`.

Or by hand, with Python 3.11 or newer:

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m station_mcp --config config.json --label "gemma4-26b trial 1"
```

`--label` names the run's log file; use it to record the model under test.

> The station's table frame is its A3 calibration sheet, 420 x 297 mm. The camera must see, and its
> calibration must hold over, the whole optical track. With 50, 100 and 75 mm lenses the thin-lens model gives
> all three of 0.5x, 1x and 1.5x only on a track of about 480 mm or more with the example gaps (95 and 60 mm),
> or about 460 mm with gaps of 60 and 40 mm; nothing works at 420 mm. A track that long does not fit along
> one A3 sheet, so tracking beyond the sheet has to be set up and checked on the station first.

### Connect Open WebUI

1. **Admin Settings → Integrations** (called **External Tools** in older versions) → **Add Server**.
2. Set **Type** to **MCP (Streamable HTTP)** and the URL to `http://127.0.0.1:8766/mcp`. Needs Open WebUI 0.6.31 or newer.
3. In the chat, enable the server's tools and set function calling to **Native** for the model.

If Open WebUI runs in Docker, its container cannot reach `127.0.0.1` on the PC. Start the server with
`--host 0.0.0.0 --token <secret>`, use `http://host.docker.internal:8766/mcp` as the URL and enter the token
as a Bearer token. Windows may ask once whether Python may accept network connections; allow it. To go
without a token on a network you trust, use `--host 0.0.0.0 --no-token`.

### Connect OpenCode

In `opencode.jsonc` (OpenCode V2 layout):

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": { "servers": { "station": { "type": "remote", "url": "http://127.0.0.1:8766/mcp" } } }
}
```

For a fair comparison, switch off the agent's own file and shell tools so the model can act only through
these tools.

## Configuration

Misspelled keys are rejected when the server starts, with the list of known keys.

| Key | Meaning |
| --- | --- |
| `station_url` | The station's address. It only answers on `127.0.0.1` or `localhost`. |
| `workspace_mm` | Optional `x` and `y` range for robot targets, in the station's table frame. Leave it out for no limit. |
| `min_separation_mm` | Distance between two robots' tracked points that counts as too close. Set it from the robot's footprint, a little below `optics.min_lens_gap_mm` so that landing errors at the minimum gap do not raise warnings. |
| `spacing_checks` | `"warn"` (default): spacing concerns are reported and the move runs. `"refuse"`: the move is blocked. |
| `keep_out` | Circles robots should not cross, such as the target and sensor mounts, each with `name`, `xy_mm` and `radius_mm`. |
| `max_camera_age_s` | A robot whose last camera fix is older than this is shown as untracked, and the station pauses it until a fresh fix arrives. |
| `goal.timeout_s` | Time limit for one goal (default 60). |
| `goal.tolerance_mm` | How close a robot must get to count as arrived (default 4). |
| `goal.min_tolerance_mm` | Tolerances asked for below this are raised to it (default 2). Lower it only if the robots hold it. |
| `goal.heading_tolerance_deg`, `goal.speed_percent` | Heading tolerance (default 3) and drive speed (default 40). |
| `goal.approach_mm` | The station's lead-in distance for goals with a heading (default 35; 0 switches it off). |
| `optics.target_xy_mm`, `optics.sensor_xy_mm` | Table positions of the target and the sensor. They define the optical axis; `z_mm` runs from the target. |
| `optics.lenses` | Lenses in order from the target: `name`, the `robot` that carries it, `focal_mm`, `lens_offset_mm` ([forward, left] from the robot's tracked point to the lens centre) and `facing_deg` (robot heading minus axis direction when the lens is square to the axis). |
| `optics.min_lens_gap_mm`, `optics.min_end_gap_mm` | Minimum gap between neighbouring lenses, and between a lens and the target or sensor. `solve_layout` keeps to them; `move_lenses` warns when a request breaks them. |
| `optics.max_lateral_mm` | A lens further than this from the axis counts as parked. |
| `sensor.source` | Where frames come from: an `http://` snapshot URL, a camera index or an image file. |
| `sensor.pixel_um`, `sensor.binning` | Pixel pitch of the sensor and the binning of the delivered frames. |
| `sensor.reference_image`, `sensor.reference_mm_per_px` | Optional picture of the whole target at a known scale, used to measure magnification. Remove both keys to measure sharpness and brightness only. |
| `sensor.magnification_range` | [lowest, highest] magnification searched by `measure_image` (default [0.3, 2.5]). |
| `sensor.min_match_score` | Below this score `target_in_view` is false and the magnification is marked as a rough estimate (default 0.5). |
| `sensor.save_frames` | `true` (default) saves every measured frame as a JPEG in the log folder; `false` saves none. |
| `log_dir` | Folder for run logs and saved frames, relative to the configuration file. |

### Measuring magnification

`measure_image` finds the centre of the frame inside the reference picture at many scales and reports the
scale with the highest normalised cross-correlation. The reference must show the whole target, bright where
the target transmits light, and cover at least the area the sensor sees at the lowest magnification. A scan
or a contact image of the actual target works; state its scale in `reference_mm_per_px`.

- Lenses can turn the image upside down, so the frame is matched both upright and rotated by 180 degrees;
  `image_rotated_180` says which matched. A mirrored image is not handled.
- A target made of repeating bars can match at two different scales. When a second, clearly different
  magnification scores almost as well, the result also carries `alternative_magnification`. A target with
  some non-repeating detail avoids this.
- On a synthetic target of repeating bars the estimate stays within 2 % at 0.5x, 1x and 1.5x, upright or
  rotated, with a blur of up to 3 pixels. With heavier blur, or at some other magnifications (1.3x read as
  1.97x in one check), the bars match at the wrong scale and the true value appears only as
  `alternative_magnification`. It has not been checked against a real target yet.

Sharpness is gradient energy divided by squared mean brightness; compare values only at the same magnification.

## Run log

Each start writes `runs/<date>-<time>-<label>.jsonl`. The first line records the label and version; every
tool call that runs adds one line with the time, tool, arguments, full result and duration, including calls
the client cancelled. Calls rejected by the MCP layer for a wrong argument type are not logged. Saved sensor
frames go in the same folder. The log does not know which model made the calls, so put that in `--label`.

## Tests

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v          # no robots or station needed
```

For the end-to-end check, start the station with three simulated robots (`Start_Station.cmd --virtual 3` in
the station folder; `Start_Virtual_Station.cmd` starts only two) and run
`.venv\Scripts\python.exe tests\e2e_virtual_station.py`. It starts this server with a token, connects as an
MCP client and exercises assembly from parked positions, a zoom change, a focus step, a spacing warning, a
small step, a turn, and `stop_all` during a move and during a lens sequence.

## Limits

- Positioning is only as precise as the station's goals. The tools report the measured error after every
  move, so a model can correct, but they cannot make a robot more precise than its drive and tracking allow.
- `solve_layout` is a thin-lens model. Real lenses and mounting offsets shift the result; focusing on
  `measure_image` is what closes the gap. It handles up to four lenses.
- Paths are not planned around obstacles. A path that passes close to another robot gets a warning, not a
  detour; the model must plan around it.
- A motion tool can take up to `goal.timeout_s` + 10 s per group of moves, and `move_lenses` may run one
  group per lens. Set the client's tool timeout above that total. A robot whose tag is hidden from the camera
  uses the whole time limit.
- If a tool call is cancelled, or the client drops the connection (seen with version 2.4 of the MCP library,
  which then cancels the call), the server stops the robots involved. A client whose own tool timeout is
  shorter than a move therefore stops that move part-way.

## Suggested system prompt

> You operate an optical bench through the station tools. Call `list_robots` and `describe_bench` before
> planning. Use `solve_layout` for a starting layout, `move_lenses` to place lenses and `measure_image` to
> check the result; adjust and measure again until the image is sharp and at the requested magnification.
> Robots do not land exactly on target: read the measured positions. If a result has `"reached": false`,
> read `problem` and `error_mm`, then retry or accept the position. Read `warnings`. A result with
> `"ok": false` failed: read the error and call `list_robots`. Try again when the error says the robot will
> reconnect; otherwise do not repeat the same call unchanged.
> Report the final measured lens positions, magnification and sharpness. Call `stop_all` if anything looks wrong.

Prepared with assistance from Anthropic Claude; see the repository's `AI_ASSISTANCE.md`.

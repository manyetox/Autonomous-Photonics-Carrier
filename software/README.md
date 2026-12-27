# Host software

## Station MCP server 0.1.0

The server exposes a shared set of tools for the [planned Open WebUI comparison](../README.md#v3-agent-tools-mcp). It accepts Streamable HTTP at `http://127.0.0.1:8766/mcp` and sends goals to the V3 station through `POST http://127.0.0.1:8765/api`. The station handles Bluetooth LE, camera tracking and closed-loop control. The model has no direct access to motor settings or calibration.

The [server package](station-mcp/README.md) includes the source, [Windows launcher](station-mcp/Start_MCP.cmd), [example configuration](station-mcp/config.example.json) and [tests](station-mcp/README.md#tests). The V3 station and firmware remain unpublished. See the [simulation test record](../docs/validation.md) for coverage.

## Reading tool results

| Field | How to interpret it |
|---|---|
| `ok: false` | The call failed. Read `error` and check current poses before retrying. |
| `tracked: false` | The camera cannot see the carrier. Its pose is an estimate. |
| `reached: false` | Check `problem`, `error_mm` and `tolerance_mm` to see why the carrier stopped short. |
| `not_reached` | Lists lenses that missed their goals. Other lenses may still have moved. |
| `warnings` | Includes potential spacing, workspace or path conflicts. The move may already have run. |

The default `spacing_checks` setting is `warn`. Choosing `refuse` blocks moves that violate configured constraints. Lens placement rejects targets that would put one lens at or beyond its neighbour on the optical axis. The station does not automatically avoid other robots.

A goal with a final heading normally starts with an approach point 35 mm behind the target. For moves shorter than the usual 4 mm tolerance, the server requests a tighter tolerance of half the step, subject to a default 2 mm floor. A 1 mm step can therefore end without movement.

A stop request ends queued moves and lens sequences. Cancelling a tool call requests a stop for the robots involved. Inspect the resulting poses before resuming.

## Bench configuration

Use measured carrier IDs, positions, focal lengths, offsets, headings and footprint clearances. Check the [example track length](../docs/platform-v3.md#station-and-optical-bench) against the usable camera area. Configure the sensor with a frame source and reference image for magnification measurements. Log entries use JSON Lines and include the trial label and tool results.

## Overhead tracking

The V3 station identifies carriers by their fiducials and uses the calibrated overhead camera to measure each visible carrier’s x and y coordinates and heading in the table frame.

## Host architecture goals
- **Pose fusion:** combine camera, wheel angle, PAW3395 relative motion, and BNO086 (V2) or LSM6DSO (V3) information with explicit uncertainty handling.
- **Motion planning/control:** convert target table poses into carrier trajectories while handling obstacles and multiple carriers.
- **Experiment model:** represent optical components, carrier identities, and desired experimental topology.
- **Optical feedback:** use detector/camera/experiment measurements to refine physical alignment.
- **Logging:** synchronised sensor, command, pose, and optical-data capture for reproducible experiments.

## Interface philosophy

The embedded controller should own fast local actuation and low-level safety; the host should own global perception, experiment logic, optimisation, and data logging. This split keeps high-level research algorithms easy to modify without making the real-time motor-control path depend on a desktop process.

## AI assistance

Initial software architecture notes and the preliminary embedded scaffold were prepared with some assistance from OpenAI ChatGPT 5.6. Anthropic Claude assisted with the station MCP server. Future implemented algorithms should be reviewed, tested, and documented in the same way as any other research code.

# Validation status and test plan

## Station MCP 0.1.0 — 27 December 2026

The project test record reports **94 passing unit tests** and **21 end-to-end checks** over Streamable HTTP with three virtual carriers. The end-to-end run exercised robot discovery, lens assembly, changes in magnification, individual moves, turns and stopping. Image measurements used synthetic frames. The Windows launcher, Open WebUI connection, real sensor and physical robots still need testing with this server.

The [unit tests](../software/station-mcp/tests/test_station_mcp.py) run without the station. The [end-to-end script](../software/station-mcp/tests/e2e_virtual_station.py) requires three simulated carriers. See the [test instructions](../software/station-mcp/README.md#tests).

### Interpreting a run

- Record the requested and measured pose, tracking state, tolerance, elapsed time and final error for each move. A robot can stop as soon as it enters the tolerance circle.
- Compare models using the same tool configuration, calibrated geometry, starting poses and target. Keep the run logs and image frames with the model and trial identifiers.
- Use a target with non-repeating detail. Repeating bars can produce several plausible scales. Inspect any `alternative_magnification` before treating a match as a measurement.

## V3 PCB checks

KiCad CLI 10.0.7 checked the 4 November projects on 30 December 2026 using each project's saved rules and schematic parity checking. All three layouts had **zero unconnected items and zero schematic parity issues**.

| Board | Errors | Warnings | Findings |
|---|---:|---:|---|
| Mainboard | 0 | 1 | U4 differs from the installed ESP32-WROOM-32UE library footprint. |
| Optical flow | 19 | 27 | 15 annular width errors, one edge clearance error and three incomplete thermal reliefs. Warnings concern silkscreen, text and the J2 footprint. |
| Wheel encoder | 2 | 0 | Both J3 mounting pads have 0.0625 mm edge clearance against a 0.20 mm project rule. |

The supplied fabrication exports preserve the original designs. Review the findings against the manufacturer's process before ordering. Schematic parity compares the PCB with the design files. It cannot establish which component was soldered to U1 or measure positioning performance.

## Board evidence from 29 October 2026

Status below incorporates the author's project updates. V2 is reported working, including the motors, IMU, and optical-flow sensor; no new physical tests were performed as part of this repository update.

| Item | Current status | Meaning |
|---|---|---|
| Platform V1 integrated PCB | **Validated** | Historical board has been built/bench checked; retained as superseded hardware |
| MB-R2.1 mainboard | **Validated** | Controller/power board has been bench validated |
| MDI-R2.0 motor/IMU board | **Validated** | Board has been bench validated |
| ENC-R1.0 wheel encoder | **Untested** | MA730 component ordering is delayed; encoder operation has not been verified |
| OFS-R2.1.1 PAW3395 board | **Working, author-confirmed** | Optical sensor verified on the prototype; quantitative calibration/performance data still to be published |
| Platform V2 prototype | **Working, author-confirmed** | Motors, BNO086 and PAW3395 operate; magnetic encoders remain untested |
| Sensor-fusion autonomy | **Not yet validated** | Prototype IMU/optical-flow positioning developed; encoder integration and full autonomy remain unvalidated |
| Autonomous optical alignment | **Not yet validated** | Experimental goal, not a current result |

“Validated” here means practical board-level bring-up/bench validation. It does **not** mean that final localisation accuracy, drift, lifetime, EMC, temperature range, or optical-alignment performance has been fully characterised.

## Recommended board-level tests

### MB-R2.1

- input current at idle;
- 3.3 V rail value and stability;
- boot/programming through TC2030;
- IO13 LED control;
- serial communication;
- header continuity and power-pin verification.

### MDI-R2.0

- H-bridge output polarity for all input states;
- PWM response under representative motor load;
- supply droop and thermal behaviour;
- BNO086 identity/communication;
- interrupt/reset behaviour;
- coordinate-frame verification.

### OFS-R2.1.1

- 1.8 V regulation;
- SPI identity/init sequence;
- MOTION interrupt;
- raw x/y counts under calibrated linear displacement;
- sensitivity versus surface texture, speed, height, and orientation;
- repeatability over repeated traverses.

### ENC-R1.0

- SPI angle continuity through 0/360°;
- repeatability at fixed angular positions;
- magnetic field status (MGL/MGH);
- A/B/Z output validity if used;
- error versus magnet offset and air gap.

## V3 hardware verification checklist

- Verify the LSM6DSO identity, SPI communication, acceleration and angular-rate streams.
- Check mounting axes, stationary gyro bias, orientation estimation and drift.
- Verify sensor freshness and motor-stop behaviour after sensor or communication loss.
- Recheck power-rail stability under motor load; regulator failures were reported during development and their cause is unresolved.
- Confirm left and right MA730 assignments against the [installed encoder mapping](platform-v3.md#encoder-orientation), then measure angular error through a full revolution.

## System-level experiments

### 1. Straight-line motion calibration

Command several distances in both directions and compare:

- wheel-derived displacement;
- PAW3395 displacement;
- overhead-camera ground truth;
- fused estimate.

### 2. Rotation calibration

Command repeated yaw changes and compare encoder/kinematic prediction, IMU yaw, visual ground truth, and fused yaw.

### 3. Return-to-pose repeatability

Move away from a reference pose and return to it repeatedly. Report mean error, standard deviation, radial error distribution, and yaw error rather than a single “accuracy” number.

### 4. Static drift

Keep the carrier stationary for a defined duration and record each estimator. Distinguish sensor noise, estimator drift, and actual mechanical motion.

### 5. Slip/recovery test

Deliberately perturb a wheel or move the carrier without corresponding wheel rotation. Measure how quickly optical flow/global vision causes the estimator to recover.

### 6. Optical task

Define a simple measurable optical objective, e.g. beam centring or a polarisation/throughput measurement. Report initial error, convergence criterion, number of attempts, final error, and success rate.

## Data discipline

Raw data should never be overwritten by processed results. Store calibration parameters, board revisions, firmware commit, camera calibration, surface type, motor/battery configuration, and mechanical geometry with every run.

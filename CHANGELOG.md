# Changelog / design lineage

This file records architectural changes rather than every KiCad edit.

## Platform V3 — 30 December 2026

- Replaced the misclassified October designs with the [November V3 hardware](hardware/platform-v3/README.md). One six-layer PCB integrates the controller, IMU, regulator and motor driver.
- Added the matching optical and wheel encoder projects, their fabrication exports and [KiCad findings](docs/validation.md#v3-pcb-checks).
- Corrected the [connector and GPIO tables](docs/platform-v3.md) and documented the installed encoder orientation.
- Moved the [October studies](hardware/archive/2026-10-29/README.md) outside the active V3 directory.

## Platform V3 — 27 December 2026

- Published the [station MCP server 0.1.0](software/station-mcp/README.md) for carrier motion, lens placement, thin-lens layout calculations and image measurements. The station and V3 firmware remain unpublished.
- Added the [experiment history](README.md#earlier-experiments) and [simulation test record](docs/validation.md). The planned model comparison uses Open WebUI and one shared set of tools.
- Clarified how spacing warnings, final approach paths, small moves and stop requests work. Image matching checks both upright and 180° rotated frames.
- Corrected the fitted V3 IMU to **LSM6DSOTR** (LSM6DSO). The original KiCad files, schematic-derived component list and October entry retain the `LSM6DS3` symbol name.

## October design studies — 29 October 2026

- Imported a standalone motor/IMU layout and an optical sensor layout from the V2 project folders. Their original V3 classification was corrected on 30 December.
- The motor/IMU study used the LSM6DS3 symbol. The fitted V3 IMU is LSM6DSOTR.
- Added schematic-derived component lists and import checksums.
- Published the existing V2 Agent v2.4 firmware/client and retained V3 firmware as pending at the author’s request.
- Preserve V2 design files as the BNO086 hardware baseline.

## Platform V2 — working prototype update (29 October 2026)

- Author confirms V2 works; motors, BNO086 IMU, and PAW3395 optical-flow sensing operate.
- Correct earlier documentation: **PAW3395 is working; MA730 magnetic encoders are untested** because component ordering is delayed.
- Board bring-up does not establish quantitative positioning accuracy or complete autonomous optical alignment.

## Platform V2 — modular architecture (August–September 2026)

- Reworked the carrier into a modular architecture centred on an **ESP32-WROOM-32UE** mainboard.
- Replaced the V1 integrated motor/stepper approach with a dedicated **TC78H651** dual H-bridge board for low-speed DC gearmotors.
- Retained **BNO086** inertial sensing on the motor/IMU daughterboard.
- Added a dedicated **PAW3395** bottom-facing optical-flow board with local **1.8 V regulation**.
- Added a dedicated **MA730** magnetic wheel-angle encoder board.
- Removed UWB from the current core sensing architecture.
- Decoupled fine optomechanical alignment from the mobile-base electronics; the carrier now focuses on robust coarse transport/localisation while fine correction can be added as a separate optomechanical layer.
- At the August–September milestone, the hardware design was complete and assembly was awaiting parts; see the October status update above.

## Platform V1 — integrated architecture (July–August 2026)

- Developed a roughly **50 × 50 mm, 8-layer** integrated carrier PCB.
- Used **ESP32-S3-WROOM-1** as controller.
- Integrated **DWM3000 UWB** and **BNO086 IMU**.
- Included **TMC5041** stepper-control stages and **DRV8231** motor-driver stages.
- Provided the first hardware implementation of the autonomous-photonics carrier concept.
- Retained in the repository as a validated historical design and design-reference point.

## Legacy reference — before Platform V1

The `hardware/legacy-reference/` directory contains an earlier general-purpose ESP32 robot-controller design. It influenced later design choices but is **not** a version of the autonomous photonics carrier.

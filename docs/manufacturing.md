# Manufacturing and assembly guide

## Before ordering anything

1. Read `VERSIONING.md`.
2. Match the platform, PCB and fabrication export. Use the V3 packages below for the integrated carrier.
3. Open the corresponding KiCad source and compare the generated Gerbers against the source revision.
4. Check footprints, connector orientation, board stack-up, copper layers, drill files, and outline in the fabricator viewer.
5. Re-check the BOM against current component datasheets and stock. The included CSV BOMs are extraction aids, not purchasing authority.

## Published fabrication targets

### Platform V3

The controller, regulator, IMU and H-bridge share a single mainboard. The two peripheral designs connect to it by cable. The [V3 hardware index](../hardware/platform-v3/README.md) links the KiCad sources, component lists and original exports.

| PCB | Quantity | Copper layers | Gerbers and drills |
|---|---:|---:|---|
| Integrated mainboard | 1 | 6 | [Mainboard ZIP](../hardware/platform-v3/mainboard/fabrication/V3-mainboard-Gerbers.zip) |
| PAW3395 optical flow | 1 | 2 | [Optical ZIP](../hardware/platform-v3/optical-flow/fabrication/V3-optical-flow-Gerbers.zip) |
| MA730 wheel encoder | 2 | 2 | [Encoder ZIP](../hardware/platform-v3/wheel-encoder/fabrication/V3-wheel-encoder-Gerbers.zip) |

**Review the [KiCad findings](validation.md#v3-pcb-checks) before fabrication.** Check the [optical cable](platform-v3.md#optical-cable) against the pad numbers on both boards.

### Earlier platforms

| Board | Current fab revision | Layers | Approx. outline |
|---|---|---:|---:|
| Platform V1 integrated PCB | INT-R1.0.1 | 8 | 50 × 50 mm |
| V2 mainboard | MB-R2.1 | 4 | 25 × 27.1 mm |
| V2 motor/IMU | MDI-R2.0 | 4 | 25 × 27 mm |
| V2 PAW3395 optical flow | OFS-R2.1.1 | 2 | 19.3 × 24.0 mm |
| V2 MA730 encoder | ENC-R1.0 | 2 | 20 × 16.8 mm |

## V2 assembly priorities

### Mainboard

- Confirm 3.3 V regulator orientation and passive values before fitting the ESP32.
- Verify 3.3 V rail resistance to ground before first power-up.
- Bring up the board from a current-limited bench supply when possible.
- Verify EN/BOOT/programming access before connecting daughterboards.

### Motor/IMU board

- Confirm the TC78H651 package orientation and motor-output pads.
- Check the BNO086 orientation relative to the carrier coordinate frame and record the convention in software.
- Power logic and motor rails cautiously; test each H-bridge at low duty cycle with the carrier lifted off the table.

### PAW3395 optical-flow board

The author has verified the PAW3395 on V2. Repeat the following checks for every newly assembled board.

- Check the 1.8 V rail before installing/energising the PAW3395 if the assembly process allows.
- Verify sensor orientation and the optical lens/mechanical height.
- Confirm SPI idle states and nCS behaviour before attempting motion reads.
- The schematic specifies **R3 = 2 MΩ**; do not silently substitute a different value in published builds.
- Treat optical height, surface texture, and lens selection as part of the sensor system, not just PCB assembly.

> **Image placeholder — PAW3395 assembly:** I will add a close-up showing the sensor/lens spacing and the underside mounting here.

### MA730 encoder

This subsystem is still untested because the required IC ordering is delayed. The requested device is MA730GQ-P.

- The magnetic target, air gap, centring, and alignment are as important as the PCB.
- Validate angle continuity through a full revolution before using data for odometry.
- Record the exact magnet geometry used in experimental data.

> **Image placeholder — encoder magnet:** I will add the final magnet and wheel/shaft arrangement here after mechanical integration.

## Power and batteries

The repository does not include a certified charger or battery-management product. Use an appropriate protected cell/pack and charger for the selected 1S LiPo system. Never treat the PCB as a substitute for battery protection.

## KiCad-generated local files intentionally removed

The public repository excludes `.history/`, `*-backups/`, `*.kicad_prl`, and lock files. These are editor state/backups rather than reproducible design inputs and would make the project history unnecessarily confusing.

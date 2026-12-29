# Platform V3 hardware

The **25 × 27 mm six-layer mainboard** carries the ESP32, LSM6DSO, dual motor driver and 3.3 V regulator. The H-bridge drives both motors from this board. The optical sensor sits under the carrier and each magnetic encoder sits beside its wheel.

| KiCad design | Boards per carrier | Copper layers | Outline (mm) | Function |
|---|---:|---:|---:|---|
| [Mainboard](mainboard/README.md) | 1 | 6 | 25 × 27 | Control, motion sensing, motor drive and power regulation |
| [Optical flow](optical-flow/README.md) | 1 | 2 | 19.325 × 23.975 | PAW3395 and 1.8 V regulator |
| [Wheel encoder](wheel-encoder/README.md) | 2 | 2 | 17.875 × 16.825 | MA730 magnetic angle measurement |

Dimensions follow the centre lines of the KiCad board outlines. Each folder includes the native project, a component list and the original Gerber and drill ZIP. The [manifest](import-manifest.json) records file sizes and SHA-256 checksums.

## Before assembly

- Check the [V3 connector map](../../docs/platform-v3.md#mainboard-connectors). Both optical connectors are labelled J2 but their pin order differs.
- Review [KiCad checks](../../docs/validation.md#v3-pcb-checks). Both peripheral layouts have open design-rule errors. The ZIPs preserve the original exports for reference.
- Use the [V3 wiring notes](../../docs/platform-v3.md) to distinguish schematic labels from the fitted IMU and installed encoder orientation.

The [October layouts](../archive/2026-10-29/README.md) are archived separately. The [V2 boards](../platform-v2/README.md) retain their original numbering.

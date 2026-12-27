# Platform V3 — development notes

Updated 27 December 2026.

## Baseline and change

The V2 prototype used a BNO086 IMU and a PAW3395 optical-flow sensor. Its October hardware record lists MA730 encoder testing as pending.

V3 replaces the BNO086 with the lower-cost **STMicroelectronics LSM6DSO**. The fitted part is **LSM6DSOTR**. The original KiCad schematic and PCB retain the `LSM6DS3` symbol, which also appears in the schematic-derived component list. Use the fitted part number when selecting the driver.

The [V3 hardware snapshot](../hardware/platform-v3/README.md) contains **MDI-R3.0** and **OFS-R2.2**. The motor/IMU board is now two-layer, and its interface changes from the V2 13-pin connector to a 12-pin J2. No replacement mainboard or encoder source was supplied.

## MDI-R3.0 J2 connector

Extracted from the supplied schematic netlist; this is the board connector, not an ESP32 GPIO mapping.

| Pin | Net |
|---:|---|
| 1 | Vin |
| 2 | GND |
| 3 | +3.3V |
| 4 | MOTOR_R_IN2 |
| 5 | MOTOR_R_IN1 |
| 6 | MOTOR_L_IN2 |
| 7 | MOTOR_L_IN1 |
| 8 | IMU_INT_N |
| 9 | SPI_MISO |
| 10 | SPI_MOSI |
| 11 | SPI_SCLK |
| 12 | IMU_CS_N |

U1 (LSM6DSOTR, drawn with the `LSM6DS3` symbol) has the following connections. VDDIO (5) and VDD (8) connect to 3.3 V; pins 2, 3, 6 and 7 connect to GND. Pin 1 is MISO, 14 MOSI, 13 SCLK, 12 CS and 4 INT1. INT2 (9) and NC pins 10/11 have no connections. This records the supplied design, not a full electrical-design approval.

## Firmware

The LSM6DSO contains a three-axis accelerometer and three-axis gyroscope, with SPI/I2C. Replacing BNO086 requires a new driver and firmware orientation estimator instead of its rotation-vector interface. Gyro bias, timing, mounting axes and heading drift require validation.

The [ST LSM6DSO product page](https://www.st.com/en/mems-and-sensors/lsm6dso.html) links to the datasheet. The expected `WHO_AM_I` value at `0x0F` is `0x6C`.

The [V3 firmware and station](../firmware/platform-v3/README.md) remain unpublished. The [V2 Agent v2.4 package](../firmware/platform-v2/agent-v2.4/README.md) targets the BNO086.

## Station and optical bench

The [MCP interface](../software/README.md) sends goals to the V3 station. The station uses a calibrated overhead camera for absolute position and communicates with the carriers over Bluetooth LE.

The example optical layout uses 50, 100 and 75 mm lenses on a **600 mm** target-to-sensor axis. The A3 calibration sheet spans **420 × 297 mm**. Before a physical run, verify tracking across the full axis and the approach paths. Measure the carrier footprints, lens offsets and minimum gaps. The sample 85 mm carrier spacing and 95 mm lens gap are provisional.

## Remaining work

- Confirm purchased component variants, BOM and final ESP32 wiring.
- Resolve and retest the reported regulator failures under motor load; their cause and any separate 3.3 V supply redesign remain unconfirmed.
- Document V3 IMU tests, calibration, sensor freshness and communication-loss stopping.
- Publish magnetic encoder calibration and test results.
- Publish measured positioning and repeatability results.

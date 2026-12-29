# Platform V3 electronics and wiring

[Hardware files](../hardware/platform-v3/README.md) · [KiCad checks](validation.md#v3-pcb-checks) · [Station tools](../software/station-mcp/README.md)

## Integrated mainboard

V3 combines the ESP32, NCP186 regulator, TC78H651FNG dual H-bridge and LSM6DSO IMU on **one six-layer PCB**. The PAW3395 optical sensor and the MA730 wheel encoders connect to it over a shared SPI bus. The motor outputs connect directly to the mainboard.

The [mainboard project](../hardware/platform-v3/mainboard/README.md) has a root schematic and three linked sheets for power and motor drive, sensors and connectors. All four sheets describe the same board.

The KiCad symbol for U1 reads `LSM6DS3`. The fitted component is **LSM6DSOTR**. Use the [LSM6DSO documentation](https://www.st.com/en/mems-and-sensors/lsm6dso.html) for firmware. U4 is labelled ESP32-WROOM-32UE in the design files.

## Mainboard connectors

The tables use KiCad pad numbers in ascending order. Pin 1 refers to the numbered pad on each PCB. Check cable orientation and continuity before applying power.

| Connector | Function | Signals from pin 1 onwards |
|---|---|---|
| J1 | Programming | EN, +3.3 V, U0TX, GND, U0RX, ESP_BOOT |
| J2 | PAW3395 | CS, SCLK, MISO, MOSI, +3.3 V, GND, MOTION |
| J3 | Encoder A | CS (GPIO21), SCLK, MISO, MOSI, +3.3 V, GND |
| J4 | Motor 2 | Motor2_Out_−, Motor2_Out_+ |
| J5 | Motor 1 | Motor1_Out_−, Motor1_Out_+ |
| J6 | Encoder B | CS (GPIO22), SCLK, MISO, MOSI, +3.3 V, GND |
| J7 | Power input | GND, Vin |
| J8 | Expansion | IO16, IO15, IO14, IO12, IO5, IO25, IO35, IO2, IO_analog_ADC, +3.3 V, GND |

J4, J5 and J7 use JST SH footprints despite the generic screw-terminal symbols in the schematic.

## Optical cable

**The two J2 connectors have different pin orders.** The mainboard uses a seven-pin JST SH footprint. The optical board uses a seven-pin header footprint. Match signals as follows.

| Signal | Mainboard J2 | Optical board J2 |
|---|---:|---:|
| CS | 1 | 6 |
| SCLK | 2 | 3 |
| MISO | 3 | 5 |
| MOSI | 4 | 4 |
| +3.3 V | 5 | 1 |
| GND | 6 | 7 |
| MOTION | 7 | 2 |

## ESP32 GPIO assignments

| Function | GPIO |
|---|---|
| Shared SPI clock, MISO, MOSI | 18, 19, 23 |
| Onboard IMU CS, INT1 | 27, 34 |
| Optical sensor CS, MOTION | 17, 4 |
| Encoder CS on J3, J6 | 21, 22 |
| Left motor IN1, IN2 | 13, 33 |
| Right motor IN1, IN2 | 32, 26 |

## Encoder orientation

The PCB labels J3 as `ENC_L_CS_N` and J6 as `ENC_R_CS_N`. The December V1.2 firmware records the opposite physical encoder orientation on the tested carrier. Its **left encoder uses J6 (GPIO22)** and its **right encoder uses J3 (GPIO21)**. The motor input pairs retain their PCB assignment. Verify each wheel independently when assembling another carrier.

The encoder board uses J3 for SPI and power. Its two J2 pads expose MGL and MGH.

## Station and optical bench

The [MCP interface](../software/README.md) sends goals to the V3 station. The station uses a calibrated overhead camera for absolute position and communicates with the carriers over Bluetooth LE.

The example optical layout uses 50, 100 and 75 mm lenses on a **600 mm** target-to-sensor axis. The A3 calibration sheet spans **420 × 297 mm**. Before a physical run, verify tracking across the full axis and the approach paths. Measure the carrier footprints, lens offsets and minimum gaps. The sample 85 mm carrier spacing and 95 mm lens gap are provisional.

## Remaining work

- Verify fitted part variants and cable orientation on each build.
- Measure supply stability during motor starts and reversals.
- Document V3 IMU tests, calibration, sensor freshness and communication-loss stopping.
- Publish magnetic encoder calibration and test results.
- Publish measured positioning and repeatability results.

# V3 integrated mainboard

<p align="center">
  <img src="V3-top.png" width="39%" alt="V3 mainboard top with ESP32 footprint and programming header">
  &nbsp;&nbsp;
  <img src="V3-bottom.png" width="39%" alt="Reverse of the same board with H-bridge, IMU, motor outputs and sensor connectors">
</p>

<p align="center"><em>Both sides of the same V3 mainboard, rendered from KiCad. The ESP32 footprint is visible on the left because the module’s 3D model was unavailable. The reverse view shows the H-bridge at upper left and the IMU near the centre.</em></p>

Open [Main board.kicad_pro](source/Main%20board.kicad_pro) in KiCad 10. Keep the [root schematic](source/Main%20board.kicad_sch), [power and motor sheet](source/pwr.kicad_sch), [sensor sheet](source/sensors.kicad_sch) and [connector sheet](source/connector.kicad_sch) together with the [PCB layout](source/Main%20board.kicad_pcb).

| Reference | Device | Role |
|---|---|---|
| U4 | ESP32-WROOM-32UE in KiCad | Controller and Bluetooth LE link |
| U1 | LSM6DSO, fitted as LSM6DSOTR | Accelerometer and gyroscope |
| TC78H651FNG1 | TC78H651FNG | Dual H-bridge driving J4 and J5 |
| NCP1 | NCP186 | 3.3 V regulator |

The PCB is marked V3.0. It measures 25 × 27 mm and has six copper layers, including four inner layers. U1 retains the original `LSM6DS3` symbol. The [component list](bom/components.csv) records the fitted part separately. Check the module variant and ordering suffixes against the physical build.

[Connector and GPIO tables](../../../docs/platform-v3.md) · [Gerber and drill ZIP](fabrication/V3-mainboard-Gerbers.zip) · [KiCad checks](../../../docs/validation.md#v3-pcb-checks)

The ZIP's internal V1 folder denotes the first fabrication export for this mainboard. The project has one ESP32 footprint library warning. Review it before ordering.

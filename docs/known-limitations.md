# Known limitations and design-review notes

This file intentionally records unresolved items rather than hiding them.

## V3 fabrication review

The [integrated mainboard](../hardware/platform-v3/mainboard/README.md) has one footprint warning. The optical and encoder projects have unresolved [KiCad design-rule findings](validation.md#v3-pcb-checks). Review these before using the fabrication exports.

## V3 motion and imaging

The [MCP tests](validation.md) used simulated carriers and synthetic images. Path warnings allow motion by default. A final heading can add a 35 mm approach segment, even for a short change in lens position. Check this segment for conflicts with neighbouring carriers. End-to-end optical accuracy and real-world stopping distances remain unmeasured in these tests.

## V2 magnetic encoders

MA730 encoder testing is delayed by component-ordering issues. PAW3395 optical flow has been verified, but its calibration and surface/height/speed sensitivity still need quantitative documentation.

## Power reliability remains a development issue

The author reported three regulator failures in the 27 October component discussion. Their cause and any change to the MCU/IMU/motor-board 3.3 V distribution have not been confirmed. Working V2 bring-up must not be interpreted as resolved power reliability.

## V2 preliminary firmware mapping

The V3 GPIO assignments and encoder orientation are in the [wiring guide](platform-v3.md). For V2, the KiCad source documents each board's connector nets, but the public firmware does not assume a daughterboard-to-mainboard GPIO mapping that has not been proven from the final assembled interconnect. The preliminary firmware therefore leaves these peripheral assignments disabled by default.

## Mainboard ADC network review item

In the uploaded MB-R2.1 PCB source, the network labelled `IO_analog_ADC_Battery_Meter` is connected through R27 to the R25/R26 divider, and R25 is shown tied to **+3.3 V** rather than `Vin`. If this network is intended as a battery-voltage monitor, that connection should be re-checked before relying on it as a battery measurement. The firmware consequently exposes only a raw diagnostic ADC path and does not claim calibrated battery voltage.

## Mechanical design not included yet

The archive supplied for this repository contains PCB STEP files but not the final carrier chassis, wheel geometry, encoder magnet mount, or optical-post adapter. Those mechanical parameters are essential to reproducible odometry and will need to be added when finalised.

## No production battery subsystem

There is no onboard battery charger/BMS presented here as a finished product. Use an appropriate protected cell and charger.

## No measured positioning specification yet

The architecture was designed for research into high-repeatability positioning, but a final x/y/yaw accuracy number would be premature until the complete sensor-fusion and ground-truth experiments are run.

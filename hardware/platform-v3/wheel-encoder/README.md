# V3 wheel encoder

The carrier uses one MA730 board at each wheel. Both use the same [KiCad project](source/Magnetic%20wheel%20encoder.kicad_pro), [schematic](source/Magnetic%20wheel%20encoder.kicad_sch) and [PCB](source/Magnetic%20wheel%20encoder.kicad_pcb). Each board has two copper layers and measures 17.875 × 16.825 mm.

J3 carries CS, SCLK, MISO, MOSI, +3.3 V and GND in pin order. J2 exposes MGL and MGH on two pads. The [installed wheel mapping](../../../docs/platform-v3.md#encoder-orientation) accounts for the swapped encoder leads.

**Design review required.** KiCad reports two copper-to-edge clearance errors at the J3 mounting pads. The [original fabrication ZIP](fabrication/V3-wheel-encoder-Gerbers.zip) contains the narrower V2 export matching the current outline. V2 here is the export revision within Platform V3.

[Component list](bom/components.csv) · [KiCad checks](../../../docs/validation.md#v3-pcb-checks)

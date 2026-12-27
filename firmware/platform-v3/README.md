# Platform V3 firmware and station

The V3 firmware and desktop station are unpublished. The [MCP server](../../software/station-mcp/README.md) requires a running station for robot control. The station handles camera tracking, Bluetooth LE connections and closed-loop motion.

The motor/IMU board uses the **LSM6DSO** (LSM6DSOTR). The [V2 Agent v2.4 firmware](../platform-v2/agent-v2.4/README.md) targets the BNO086 and cannot drive this IMU.

The V3 board uses a 12-pin J2 connector. The V2 MDI-R2.0 used a 13-pin connector. Consult the [V3 pinout](../../docs/platform-v3.md) before wiring.

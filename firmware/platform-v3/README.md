# Platform V3 firmware and station

The [integrated V3 mainboard](../../hardware/platform-v3/mainboard/README.md) carries the ESP32, 3.3 V regulator, dual H-bridge and LSM6DSO (LSM6DSOTR). The [GPIO and connector tables](../../docs/platform-v3.md#mainboard-connectors) also explain the optical cable pin order and the physical encoder mapping.

The [V2 Agent v2.4 firmware](../platform-v2/agent-v2.4/README.md) targets the BNO086 and a different PCB layout. Use the V3 mapping for this carrier.

The V3 firmware and desktop station remain unpublished. The [MCP server](../../software/station-mcp/README.md) requires the station for robot control. The station handles overhead tracking, Bluetooth LE connections and closed-loop motion.

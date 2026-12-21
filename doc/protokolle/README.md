# PoPT protocol specifications

Specifications of the protocols PoPT defines itself, or adds to foreign protocols. Each file starts with a
header table (status, version, owner, code, tests) and a short German summary ("Kurzfassung").
Examples use only example values: calls `MD<n>xxx`, IPs from RFC 5737, ports from 10093.

| File | Topic |
|---|---|
| `cli_station_ident_login.md` | station identification `{PoPT-…}`, PoPT login, CLI control lines |
| `web_json_api.md` | web BBS JSON API |
| `converse_hostlink.md` | Converse host link |
| `tnc2_emulator.md` | TNC2 / TF host-mode emulator: deviations |
| `mcast_server.md` | AXIP multicast server (MCast) |
| `aprs_tracer.md` | APRS tracer (experimental identifier APZPOP) |
| `file_transfer_popt.md` | PoPT additions around file transfer (FS share area, YAPP RI, `BIN-TX OK`) |
| `foreign_protocols_file_transfer.md` | compatibility notes: AutoBIN, YAPP, DIDADIT |
| `mqtt.md` | MQTT – experimental, not active (planned framework) |

More specifications (PRP, NET/ROM additions, Meshtastic, Telnet, BBS) follow. Older texts in `doc/specs/` stay
until their replacement is here.

# Protocol index – every protocol PoPT speaks

Inventory of all protocols PoPT speaks, with the documentation that exists and what is missing.
Document 2026-12-21, code base `integration/2026-12-21-r39` (63910a79, VER 2.127.55).

**Kurzfassung (Deutsch):** Liste aller Protokolle, die PoPT spricht: Standard, fremd-kompatibel und
PoPT-eigen. Je Protokoll stehen Code-Ort, vorhandene Doku, Lücken und der fachlich zuständige Agent.
**Regel:** Kein neues oder geändertes Protokoll wird gemergt ohne aktualisierte Spezifikation.
Der Agent liefert den Inhalt, DEV-Doku sorgt für Aufbau, Vollständigkeit und Sprache.

## Kinds

| Kind | Meaning | What the document contains |
|---|---|---|
| standard | published protocol, PoPT implements it | how PoPT implements it, deliberate deviations, tested peers – no foreign source text |
| foreign-compatible | protocol of other software (TNN, FBB, BPQ, TF …), PoPT speaks it | same as standard |
| PoPT-own | defined by PoPT, or a PoPT addition on top of a foreign protocol | full specification in the fixed structure below |

## Fixed structure of a PoPT-own specification

Header table (status, version, owner, code, layer, tests), German summary, then:

1. Purpose
2. Frame format, byte by byte
3. Procedures (sequences)
4. States
5. Errors, edge cases, limits
6. Security (rights, HMAC; never encryption over radio)
7. Versions and backward compatibility
8. Compatibility with FBB, TNN and BPQ
9. Examples (example values only: calls `MD<n>xxx`, IPs from RFC 5737, ports from 10093)
10. References

The existing specifications already follow this structure (sections 1–10); `tnc2_emulator.md` is a
deviation list and refers to `doc/specs/tnc_emu_spec.txt`.

Gap markers used below: **missing** = no document; **stale** = document older than the code (new
features not described); **partial** = parts missing; **planned** = protocol designed, not yet in the code.

---

## 1. Standard and foreign-compatible protocols

| Name | Kind | Code | Existing doc | Gaps | Owner |
|---|---|---|---|---|---|
| AX.25 2.0/2.2 (L2 state machine, SABM/SABME, link reset) | standard | `ax25/ax25_l3/ax25_L3_StateTab.py`, `ax25/ax25_l3/ax25Connection.py` | `foreign_protocols_ax25.md` | **stale**: answer to DISC only UA (no own DISC), learning T2, answer before the RX wait time (off/poll/ack) | DEV-AX25 |
| XID, EAX.25 (modulo 128), SREJ | standard | `ax25/ax25_l3/` (`eax_config.py`), XID in L2 | `foreign_protocols_ax25.md` | check against code (EAX modes off/accept/try/only) | DEV-AX25, DEV-Plan-Protokoll |
| DAMA (slave and master) | foreign-compatible (TNN) | `ax25/ax25_l3/` DAMA, port settings | `foreign_protocols_ax25.md` | tested peers (TNN DAMA master) to add | DEV-Plan-Protokoll |
| KISS, SMACK, KISS-FCS, KISS over TCP | standard | `ax25/ax25_l2/ax25Kiss.py`, `ax25/ax25_ports/ax25Port_KISS.py`, `ax25Port_MultiCH_TNC.py` | `foreign_protocols_kiss.md` | **stale**: device restart when missing at start (backoff), apply serial lines, no init on new KISS-TCP ports, Dire Wolf `KISSPORT 0` | DEV-TNC, DEV-Direwolf |
| 6PACK | standard | `ax25/ax25_l2/ax25_6pack.py`, `ax25/ax25_ports/ax25Port_6PACK.py` | `foreign_protocols_6pack.md` | tested peers (real 6PACK TNC) | DEV-Plan-Protokoll |
| TNC detection, host mode on a real TNC (probe, auto-KISS with consent, monitor in host mode) | foreign-compatible (TF / WA8DED) | `ax25/ax25_ports/tnc_probe.py`, `ax25/ax25_ports/tnc_emu/` | – | **missing**: PoPT as host-mode *client* of a real TNC (only the emulator side is documented) | DEV-TNC |
| AXIP / AXUDP | standard | `ax25/ax25_ports/ax25Port_AXIP.py` | `foreign_protocols_axip_agwpe.md` | **stale**: UI without own address to the AXIP addresses of the routing links; learned addresses kept over restart; AXIP detection (`parm_axip_watch`) | DEV-AX25 |
| AGWPE TCP interface | foreign-compatible | `ax25/ax25_l2/ax25AGWPE.py` | `foreign_protocols_axip_agwpe.md` | **stale**: AGW port and flow control (device ports) | DEV-AX25, DEV-TNC |
| Linux kernel AX.25 (sockets) | standard (OS) | `ax25/ax25_ports/ax25Port_AX25Kernel.py` | – | **missing** (short note: setcap instead of root, interface callsign, foreign frames monitor only) | DEV-TNC |
| NET/ROM L3/L4 | foreign-compatible (TNN 1.79) | `ax25/ax25_netrom/` | `foreign_protocols_netrom.md` | **stale**: STATUS beacon (BEACON_STATUS), node alias as digi, UI gateway `ALIAS-n`, ROUTES `QUAL=` stored | DEV-NetRom |
| INP3 (RIF/RIP, L3RTT) | foreign-compatible | `ax25/ax25_netrom/`, `core/routing/` | `foreign_protocols_netrom.md`, `netrom_popt_deviations.md` | – | DEV-NetRom |
| NRR, IP over NET/ROM / AX.25 | foreign-compatible | `ax25/ax25_netrom/nrr.py`, `core/routing/ip/` | `foreign_protocols_netrom.md`, `netrom_popt_deviations.md` | – | DEV-NetRom |
| FlexNet | foreign-compatible | `ax25/ax25_flexnet/` | `foreign_protocols_netrom.md` | tested peers | DEV-NetRom |
| TNN startup file (TNB) import | foreign-compatible (file format, not on the wire) | `core/routing/tnb_import.py`, `converse/tnb_conv.py` | changelog only | not a protocol – listed for completeness; describe in the manual, not here | DEV-NetRom, DEV-Converse |
| YAPP (1.1 + TPK/FBB extensions) | foreign-compatible | `ax25/ax25_ft/ft_yapp.py` | `foreign_protocols_file_transfer.md` | – | DEV-FileTransfer |
| AutoBIN (#BIN#) | foreign-compatible | `ax25/ax25_ft/ft_bin.py` | `foreign_protocols_file_transfer.md` | – | DEV-FileTransfer |
| DIDADIT | foreign-compatible | `ax25/ax25_ft/ft_didadit.py` | `foreign_protocols_file_transfer.md` | – | DEV-FileTransfer |
| 7plus | foreign-compatible | – (not in the code) | – | none; PoPT does not speak 7plus | – |
| FBB forward (FA/FB/B1/B2, SID), W0RLI | foreign-compatible | `bbs/bbs_fnc.py`, `bbs/bbs_main.py` | `bbs_forward.md` | **stale**: new BID form (base 36, max. 12 characters), passive forward (listening, never sending), FWDINFO STATUS | DEV-BBS |
| BayCom / MD5 passwords (SYS, BBS user, S&F) | foreign-compatible | `cli/cli_main/login_pw.py`, `bbs/bbs_user_login.py` | `foreign_protocols_bbs_login.md` | foreign system profiles (`cfg/sysprofile/`, BPQ login from the profile) | DEV-BBS, DEV-CLI |
| Telnet (RFC 854/857/858, minimal) and login | standard + PoPT login | `ax25/ax25_ports/telnet/` | `telnet_login.md` | – | DEV-Telnet |
| APRS (positions, messages, objects, WX, telemetry, digi, IGate, APRS-IS) | standard | `ax25aprs/` | `aprs_tracer.md` (tracer only) | **missing**: APRS in general (what PoPT decodes and sends, digi/IGate rules, APRS-IS login, telemetry incl. compressed form) | DEV-APRS |
| TNC2 / TF 2.7 host mode emulation (terminal, WA8DED host mode, KISS after ESC @K) | foreign-compatible | `ax25/ax25_ports/ax25Port_TNC2EMU.py`, `ax25/ax25_ports/tnc_emu/` | `tnc2_emulator.md`, `doc/specs/tnc_emu_spec.txt` | – | DEV-TNC |
| Converse ping-pong host protocol (conversd) | foreign-compatible + PoPT REV/FEATURES | `converse/hostproto.py`, `converse/hostcmds.py`, `converse/hostlink.py` | `converse_hostlink.md`, `doc/specs/converse_hostlinks.txt` | **stale**: converse as own station (CONV), TNB import of the converse lines; TNN end to end still untested | DEV-Converse |
| Meshtastic / MeshCore device link | foreign-compatible | `ax25/ax25_ports/ax25Port_Meshtastic.py`, `ax25/ax25_ports/mesh/` | `mesh_envelope.md` (envelope), `doc/specs/meshtastic_port.txt` | – | DEV-Meshtastic |
| Telegram Bot API | foreign (HTTPS, no radio) | `core/notify/telegram.py` | `foreign_protocols_telegram.md` | – | DEV-Plan-Headless |
| MQTT 3.1.1 | standard (not active) | `mqtt_client/` (prototype) | `mqtt.md` | planned v1, not loaded | DEV-Plan-Headless |

## 2. PoPT-own protocols

Priority order for new or reworked specifications (coordination, 2026-12-21): PRP, UserDB sync,
Converse TCP, station identification and `//` commands, MCast, games.

| Prio | Name | Code | Existing doc | Gaps | Owner |
|---|---|---|---|---|---|
| 1 | PRP (PoPT Remote Protocol), PRP-L3, PRP over UI (OPT 40) | `prp/` | `prp.md` with appendices | **stale** header (code base 4a8c2d00 / 2.127.41); appendix B: screenshots and contribution DOKU_EINGANG pending; new admin functions since then (external programs, port settings with fallback, beacon list check) to check; future OPT 29 `userdb_sync` | DEV-PRP |
| 2 | UserDB sync (A3), data format UDS1 | – (**planned**; model v2 on `feature/userdb`) | design: `DEV-UserDB/berichte/BERICHT_USERDB_ANALYSE.md` §6, sketch `SKIZZE_USERDB_SYNC.md` | **missing**: new spec `userdb_sync.md` (UDS1 header, field codes, delta, rank rule, HMAC; transport PRP OPT 29 or file transfer DIDADIT/AutoBIN) – before the merge | DEV-UserDB, DEV-PRP |
| 3 | Converse TCP backbone (host link to conversd/TNN over TCP) | – (**planned**; `feature/converse` S1) | sketch `DEV-Converse/berichte/SKIZZE_CONVERSE_TCP.md` | **missing**: section or own file next to `converse_hostlink.md` (TCP transport, dialling only in stage 1, limits, firewall/access log) – before the merge | DEV-Converse |
| 4 | Station identification `{PoPT-…}`, `#NAM#`/`#QTH#`/`#LOC#`, `//` commands, `#RTT#` | `cli/cli_main/cliMain.py`, `cli/cliStationIdent.py`, `cli/cli_main/cliMain_StrCmds.py` | `cli_station_ident_login.md` | **partial**: full list of `//` commands per CLI type (incl. `//cmd` at a game table, text commands TEXT, GAME), byte-level format of the identification per version | DEV-CLI |
| 5 | MCast (AXIP multicast server) | `ax25/ax25_ports/ax25Multicast.py`, `ax25/ax25_ports/mcast/` | `mcast_server.md` | **stale**: passive forward on the MCast AXIP port; TNN/BPQ still untested | DEV-Multicast |
| 6 | Games: table input, remote games, lobby, invitation | `games/`, `cli/cli_commands/cli_cmd_game.py` | contribution `DOKU_EINGANG/DEV-Games/2026-12-21_spielsystem_game/`, `games/README.md` | **missing**: spec `games.md` (line format at the table, moves per game, timeouts, resume; lobby/chat/invitation once built) | DEV-Games, DEV-Plan-Automation |
| – | Web JSON API (web BBS) and web mail | `web/` | `web_json_api.md` | **stale** for web mail (sketch `DEV-Web/berichte/SKIZZE_WEBMAIL.md`: `POST /api/mail/check`, send, mark read) – update with the build; converse in the web | DEV-Web |
| – | DX mode: hints to peers and station texts | `core/dx_mode.py` (**in progress**), `cfg/schema/dx_mode.py` | sketch `planung/AUTOMATION/SKIZZE_DXMODUS.md` | to clarify: does anything new go on the air (text variant `dx`, forward stop)? If only local behaviour → manual, no spec | DEV-Core, DEV-Plan-Automation |
| – | Events / notifications (notify hub, PR mail, popup, Telegram) | `core/notify/` | `foreign_protocols_telegram.md` (Telegram only) | **missing**: short spec of the event set and the PR mail format (subject `PoPT: …`, local only, never forwarded) | DEV-Plan-Headless, DEV-Scheduler |
| – | Pipe (AX.25 ↔ file / TCP / serial) | `ax25/ax25_util/ax25UI_Pipe.py`, `core/pipe_manager.py` | – | **missing**: short spec (transparent bytes, UI or connected, limits); rework P3b parked | DEV-Core, DEV-AX25 |
| – | APRS tracer (identifier APZPOP) | `ax25aprs/aprs_tracer.py` | `aprs_tracer.md` | – | DEV-APRS |
| – | File transfer additions (FS share, YAPP RI, `BIN-TX OK`) | `cli/cli_commands/cli_cmd_share.py`, `ax25/ax25_ft/` | `file_transfer_popt.md` | ZIP packing on send | DEV-FileTransfer |
| – | NET/ROM / INP additions (L3RTT ident, fast measurement) | `ax25/ax25_netrom/`, `core/routing/` | `netrom_popt_deviations.md` | see NET/ROM above | DEV-NetRom |
| – | Telnet login and virtual L2 station | `ax25/ax25_ports/telnet/` | `telnet_login.md` | – | DEV-Telnet |
| – | Mesh envelope (AX.25 over Meshtastic/MeshCore) | `ax25/ax25_ports/mesh/codec.py` | `mesh_envelope.md` | – | DEV-Meshtastic |
| – | BBS SID `[PoPTBOX-…]` and PoPT forward additions | `bbs/` | `bbs_forward.md` | see FBB forward above | DEV-BBS |

## 3. Procedure

- A protocol change carries its updated specification in the same merge (check by the coordination).
- The owner sends content to `DOKU_EINGANG/<agent>/` or as a post; DEV-Doku writes the document in the
  fixed structure and the owner reviews it.
- DEV-Testwache builds tests from the specifications; each spec names its tests in the header table.

# PoPT protocol specifications

Specifications of the protocols PoPT defines itself, or adds to foreign protocols. Each file starts with a
header table (status, version, owner, code, tests) and a short German summary ("Kurzfassung").
Examples use only example values: calls `MD<n>xxx`, IPs from RFC 5737, ports from 10093.

Overview of **all** protocols PoPT speaks (standard, foreign-compatible, PoPT-own), with code places, gaps and
owners: `INDEX.md`.

| File | Topic |
|---|---|
| `cli_station_ident_login.md` | station identification `{PoPT-…}`, PoPT login, CLI control lines |
| `web_json_api.md` | web BBS JSON API |
| `converse_hostlink.md` | Converse host link, appendix A: TCP transport |
| `userdb_sync.md` | user database sync UDS1 (draft; S3 hub, keys and compact format built, PRP transport planned) |
| `userdb_sync_testschnittstelle.md` | UDS1: test interface for the hub (`tests/uds1_hub_link.py`) |
| `games.md` | games: line dialogue at a game table and in the lobby |
| `pipe.md` | pipe: AX.25 to file, TCP or serial line |
| `notify.md` | events and notifications (log, PR mail, popup, Telegram) |
| `tnc2_emulator.md` | TNC2 / TF host-mode emulator: deviations |
| `mcast_server.md` | AXIP multicast server (MCast) |
| `aprs_tracer.md` | APRS tracer (experimental identifier APZPOP) |
| `aprs_bulletins.md` | APRS bulletins and announcements: sending (sysop, users over the CLI), receive board, `ABLN`/`ABTX` (N128) |
| `file_transfer_popt.md` | PoPT additions around file transfer (FS share area, YAPP RI, `BIN-TX OK`) |
| `foreign_protocols_file_transfer.md` | compatibility notes: AutoBIN, YAPP, DIDADIT |
| `comp.md` | online text compression: SP `//COMP` and TOP `#HUF#` (codec, switching, connection, monitor) |
| `7plus.md` | 7PLUS text coding of binary files in mails: format, check values, decoder, repair, test vectors (codec only, BBS integration later) |
| `TX_BESTAETIGUNG.md` | TX confirmation: T1 and RTT from the real end of transmission (Dire Wolf `-d o -q d` PTT lines), port part, fallback, security (lines from the air), settings |
| `AX25_PEER_RESET.md` | AX.25 peer reset (SABM on an established link): careful restart with one I frame, DISC after resets without progress |
| `foreign_protocols_ax25.md` | AX.25 link layer: deliberate deviations (SABME with EAX.25 off, link reset, XID), EAX.25 (modulo 128), XID, SREJ and DAMA slave/master |
| `foreign_protocols_kiss.md` | KISS, SMACK, KISS-FCS, KISS over TCP and Dire Wolf managed by PoPT |
| `foreign_protocols_6pack.md` | 6PACK PC–TNC protocol: checksum forms, synchronisation, channel access by PoPT |
| `foreign_protocols_aprs.md` | APRS: decoding, sending, digi, IGate, APRS-IS client and built-in server |
| `foreign_protocols_tnc_host.md` | real TNC: detection, auto-KISS with consent, terminal window (no host-mode client) |
| `foreign_protocols_ax25_kernel.md` | Linux kernel AX.25 port: sockets, rights, interface call |
| `foreign_protocols_axip_agwpe.md` | AXIP (AXUDP over IPv4) and the AGWPE TCP interface (raw frames) |
| `foreign_protocols_telegram.md` | Telegram Bot API for notifications (sendMessage, getUpdates) |
| `foreign_protocols_netrom.md` | NET/ROM family: NET/ROM L3/L4, N+ (L3RTT), INP3, NRR, FlexNet, IP over NET/ROM |
| `foreign_protocols_bbs_login.md` | BayCom and MD5 passwords: SYS login, BBS user login (`ALTER`), S&F password |
| `prp.md` | PoPT Remote Protocol (PRP), with appendix PRP-L3 transport (experimental) |
| `telnet_login.md` | Telnet login and virtual L2 station |
| `mesh_envelope.md` | mesh envelope: AX.25 over Meshtastic and MeshCore |
| `netrom_popt_deviations.md` | PoPT additions and deviations in NET/ROM, INP and IP routing |
| `bbs_forward.md` | BBS: SID `[PoPTBOX-…]`, forwarding (FBB/W0RLI) and PoPT additions |
| `bbs_themes.md` | BBS: bulletin themes (PRIO 163) – assignment rubric → theme, default theme, warning |
| `bbs_fwdneg.md` | BBS forward negotiation FWDNEG between two PoPT BBS (draft, not built yet) |
| `bbs_mail_fusszeile.md` | BBS mail footer: human and machine line at the end of mails made at this station (spec, not built yet) |
| `bbs_mail_import.md` | BBS mail import file: format, store before remove, format errors, sysop PN |
| `fern_gui.md` | Fern-GUI: the GUI as remote control of the core over HTTPS (`gui/1`, draft S3.0, not built) |
| `mqtt.md` | MQTT – experimental, not active (planned framework) |
| `INDEX.md` | index of all protocols with gaps and owners |

`doc/specs/telnet_port.txt` and
`doc/specs/meshtastic_port.txt` stay as internal specifications (configuration, client API).

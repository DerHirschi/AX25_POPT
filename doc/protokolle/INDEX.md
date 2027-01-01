# Protocol index – every protocol PoPT speaks

Inventory of all protocols PoPT speaks, with the documentation that exists and what is missing.
Document 2026-12-22, code base `integration/2026-12-21-r39` (63910a79, VER 2.127.55); rows checked against the code
of R65 (`integration/2026-12-25-r65`, VER 2.127.82) in the gap audit of 2026-12-26.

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
| AX.25 2.0/2.2 (L2 state machine, SABM/SABME, link reset) | standard | `ax25/ax25_l3/ax25_L3_StateTab.py`, `ax25/ax25_l3/ax25Connection.py` | `foreign_protocols_ax25.md` | **stale**: answer to DISC only UA (no own DISC), learning T2; answer before the RX wait time (`parm_rx_wait_bypass`, L12) and `DISCO_FLUSH_S` (L13) added R65 | DEV-AX25 |
| XID, EAX.25 (modulo 128), SREJ | standard | `ax25/ax25_l3/` (`eax_config.py`), XID in L2 | `foreign_protocols_ax25.md` | key table checked against the R65 code (`parm_eax_xid` off, XID before the SABME) | DEV-AX25, DEV-Plan-Protokoll |
| DAMA (slave and master) | foreign-compatible (TNN) | `ax25/ax25_ports/dama_slave.py`, `dama_master.py`, port settings | `foreign_protocols_ax25.md` | tested peers (TNN DAMA master) to add | DEV-Plan-Protokoll |
| KISS, SMACK, KISS-FCS, KISS over TCP | standard | `ax25/ax25_l2/ax25Kiss.py`, `ax25/ax25_ports/ax25Port_KISS.py`, `ax25Port_MultiCH_TNC.py` | `foreign_protocols_kiss.md` | updated (DIREWOLF>DOKU-3, TNC>DOKU-9): start order, init default, serial lines, loop errors | DEV-TNC, DEV-Direwolf |
| 6PACK | standard | `ax25/ax25_l2/ax25_6pack.py`, `ax25/ax25_ports/ax25Port_6PACK.py` | `foreign_protocols_6pack.md` | tested peers (real 6PACK TNC) | DEV-Plan-Protokoll |
| TNC detection, host mode on a real TNC (probe, auto-KISS with consent, monitor in host mode) | foreign-compatible (TF / WA8DED) | `ax25/ax25_ports/tnc_probe.py`, `ax25/ax25_ports/tnc_emu/` | `foreign_protocols_tnc_host.md` | written (TNC>DOKU-9); PoPT is not a host-mode client; tested only against emulations, not real hardware | DEV-TNC |
| AXIP / AXUDP | standard | `ax25/ax25_ports/ax25Port_AXIP.py` | `foreign_protocols_axip_agwpe.md` | **stale**: UI without own address to the AXIP addresses of the routing links; learned addresses kept over restart; AXIP detection (`parm_axip_watch`) | DEV-AX25 |
| AGWPE TCP interface | foreign-compatible | `ax25/ax25_l2/ax25AGWPE.py` | `foreign_protocols_axip_agwpe.md` | updated (TNC>DOKU-9): AGW port, flow control, restart | DEV-AX25, DEV-TNC |
| Linux kernel AX.25 (sockets) | standard (OS) | `ax25/ax25_ports/ax25Port_AX25Kernel.py` | `foreign_protocols_ax25_kernel.md` | written (TNC>DOKU-9); no measurement on a real kernel interface yet | DEV-TNC |
| NET/ROM L3/L4 | foreign-compatible (TNN 1.79) | `ax25/ax25_netrom/` | `foreign_protocols_netrom.md` | **stale**: STATUS beacon (BEACON_STATUS), node alias as digi, UI gateway `ALIAS-n`, ROUTES `QUAL=` stored | DEV-NetRom |
| INP3 (RIF/RIP, L3RTT) | foreign-compatible | `ax25/ax25_netrom/`, `core/routing/` | `foreign_protocols_netrom.md`, `netrom_popt_deviations.md` | – | DEV-NetRom |
| NRR, IP over NET/ROM / AX.25 | foreign-compatible | `ax25/ax25_netrom/nrr.py`, `core/routing/ip/` | `foreign_protocols_netrom.md`, `netrom_popt_deviations.md` | – | DEV-NetRom |
| FlexNet | foreign-compatible | `ax25/ax25_flexnet/` | `foreign_protocols_netrom.md` | tested peers | DEV-NetRom |
| TNN startup file (TNB) import | foreign-compatible (file format, not on the wire) | `core/routing/tnb_import.py`, `converse/tnb_conv.py` | changelog only | not a protocol – listed for completeness; describe in the manual, not here | DEV-NetRom, DEV-Converse |
| YAPP (1.1 + TPK/FBB extensions) | foreign-compatible | `ax25/ax25_ft/ft_yapp.py` | `foreign_protocols_file_transfer.md` | – | DEV-FileTransfer |
| AutoBIN (#BIN#) | foreign-compatible | `ax25/ax25_ft/ft_bin.py` | `foreign_protocols_file_transfer.md` | – | DEV-FileTransfer |
| DIDADIT | foreign-compatible | `ax25/ax25_ft/ft_didadit.py` | `foreign_protocols_file_transfer.md` | – | DEV-FileTransfer |
| PACSAT broadcast (PID 0xBB/0xBD, PFH) | foreign-compatible + PoPT-own parts | `ax25/ax25_ft/pacsat/` (stage 1, receiver) | `PACSAT_BROADCAST.md` | stage 1 receiver built; stages 2/3 (requests, sending) planned; directory frames 0xBD and E bit open | DEV-FileTransfer |
| Online compression SP `//COMP`, TOP `#HUF#` | foreign-compatible | `ax25/ax25_comp/`, `cli/cli_commands/cli_cmd_comp.py` | `comp.md` | in R42: connection hooks, CLI command COMP, FT settings, channel marks; SID offer is step 4; no real peer tested yet | DEV-FileTransfer |
| 7plus (mail text coding of binary files) | foreign-compatible (7plus 2.25 format) | `fnc/sevenplus.py` (in R42), `bbs/bbs_attach.py`, `bbs/bbs_7plus_rx.py` | `7plus.md` | wired into the BBS (send parts, collect and decode, `RepairBudget`); asking for missing parts and `.err`/`.cor` not built; encode → real 7plus not tested | DEV-FileTransfer |
| TX confirmation from Dire Wolf (`-d o -q d` PTT lines) | foreign-compatible (Dire Wolf 1.6/1.7 log lines) | `core/ext_process/tx_confirm.py`, `ax25/ax25_ports/tx_confirm_port.py`, `ax25/ax25_l3/ax25Connection.py` | `TX_BESTAETIGUNG.md` | stage 1 `ptt` in R42; stage 2 `queue_calc` described only; Windows/macOS not tried | DEV-Direwolf, DEV-TNC, DEV-AX25 |
| Receive quality per station from Dire Wolf (`audio level` lines, FX.25) | foreign-compatible (Dire Wolf console lines, capture 27.12.) | `core/ext_process/rx_quality.py`, `rx_quality_view.py`, `ext_ui_port.py` | `DW_EMPFANGSGUETE.md` | P99: parser (User Guide 7.2, digipeater lines), service with popt_core start/stop, peer_params part records, display model, sysop queries built; MH column with DEV-GUI-2 | DEV-Direwolf, DEV-AX25, DEV-UserDB |
| FBB forward (FA/FB/B1/B2, SID), W0RLI | foreign-compatible | `bbs/bbs_fnc.py`, `bbs/bbs_main.py` | `bbs_forward.md` | updated (BBS>DOKU-8): BID base 36, passive forward, FWDINFO STATUS, tested peers; 58c suggestions / 58d PN distribution and BL groups (3.17-3.19, R70); forward network for the facade bbs.fwd_net (3.20, PRIO 101); queue window in pages `bbs_fwd_queue_facade.md` (TW-P147-3) | DEV-BBS |
| BBS housekeeping (lifetimes, X stage, archive, HOLDTIME, return without a way) | PoPT (FBB-like) | `bbs/bbs_housekeeping.py` (planned), `sql_db/db_bbs_hk.py` (planned), `core/db_nightjob.py` | `bbs_housekeeping.md` | spec first (audit A7, user 29.12.), nothing built | DEV-BBS (+DEV-DB, DEV-Core) |
| BayCom / MD5 passwords (SYS, BBS user, S&F) | foreign-compatible | `cli/cli_main/login_pw.py`, `bbs/bbs_user_login.py` | `foreign_protocols_bbs_login.md` | foreign system profiles (`cfg/sysprofile/`, BPQ login from the profile) | DEV-BBS, DEV-CLI |
| Telnet (RFC 854/857/858, minimal) and login | standard + PoPT login | `ax25/ax25_ports/telnet/` | `telnet_login.md` | – | DEV-Telnet |
| APRS (positions, messages, objects, WX, telemetry, digi, IGate, APRS-IS) | standard | `ax25aprs/` | `foreign_protocols_aprs.md`, `aprs_tracer.md` | draft written (APRS>DOKU-5): decoding, sending, digi, IGate, APRS-IS client, built-in server (merged in R39); open points marked; tested with fakes and loopback only | DEV-APRS |
| TNC2 / TF 2.7 host mode emulation (terminal, WA8DED host mode, KISS after ESC @K) | foreign-compatible | `ax25/ax25_ports/ax25Port_TNC2EMU.py`, `ax25/ax25_ports/tnc_emu/` | `tnc2_emulator.md`, `doc/specs/tnc_emu_spec.txt` | – | DEV-TNC |
| Converse ping-pong host protocol (conversd) | foreign-compatible + PoPT REV/FEATURES | `converse/hostproto.py`, `converse/hostcmds.py`, `converse/hostlink.py` | `converse_hostlink.md`, `doc/specs/converse_hostlinks.txt` | CONV station, TNB import, web users added (CONVERSE>DOKU-5); TNN end to end still untested | DEV-Converse |
| Meshtastic / MeshCore device link | foreign-compatible | `ax25/ax25_ports/ax25Port_Meshtastic.py`, `ax25/ax25_ports/mesh/` | `mesh_envelope.md` (envelope), `doc/specs/meshtastic_port.txt` | – | DEV-Meshtastic |
| Telegram Bot API | foreign (HTTPS, no radio) | `core/notify/telegram.py` | `foreign_protocols_telegram.md` | – | DEV-Plan-Headless |
| MQTT 3.1.1 | standard (not active) | `mqtt_client/` (prototype) | `mqtt.md` | planned v1, not loaded | DEV-Plan-Headless |

## 2. PoPT-own protocols

Priority order for new or reworked specifications (coordination, 2026-12-21): PRP, UserDB sync,
Converse TCP, station identification and `//` commands, MCast, games.

| Prio | Name | Code | Existing doc | Gaps | Owner |
|---|---|---|---|---|---|
| 1 | PRP (PoPT Remote Protocol), PRP-L3, PRP over UI (OPT 40) | `prp/` | `prp.md` with appendices | updated (PRP>DOKU-5): log download, access port fallback, allowlist, subscriptions; OPT 29 reserved | DEV-PRP |
| 2 | UserDB sync (A3), data format UDS1 | `UserDB/sync/` (S1 codec, delta, cursor: merged in R39, f9087a03; S3 with PRP transport OPT 29 and `UDB GET`: built R64) | design: `DEV-UserDB/berichte/BERICHT_USERDB_ANALYSE.md` §6, sketch `SKIZZE_USERDB_SYNC.md` | `userdb_sync.md` (USERDB>DOKU-1), checked against R65 | DEV-UserDB, DEV-PRP |
| 3 | Converse TCP backbone (host link to conversd/TNN over TCP) | `cli/converse_tcp.py` (S1 + S2 merged in R39, f9087a03) | sketch `DEV-Converse/berichte/SKIZZE_CONVERSE_TCP.md` | `converse_hostlink.md` appendix A (CONVERSE>DOKU-5); open: TNN over TCP test | DEV-Converse |
| 4 | Station identification `{PoPT-…}`, `#NAM#`/`#QTH#`/`#LOC#`, `//` commands, `#RTT#` | `cli/cli_main/cliMain.py`, `cli/cliStationIdent.py`, `cli/cli_main/cliMain_StrCmds.py` | `cli_station_ident_login.md` | **partial**: full list of `//` commands per CLI type (incl. `//cmd` at a game table, text commands TEXT, GAME), byte-level format of the identification per version | DEV-CLI |
| 5 | MCast (AXIP multicast server) | `ax25/ax25_ports/ax25Multicast.py`, `ax25/ax25_ports/mcast/` | `mcast_server.md` | updated (MULTICAST>DOKU-5); TNN/BPQ still untested | DEV-Multicast |
| 6 | Games: table input, remote games, lobby, invitation | `games/`, `cli/cli_commands/cli_cmd_game.py` | contribution `DOKU_EINGANG/DEV-Games/2026-12-21_spielsystem_game/`, `games/README.md` | `games.md` (GAMES>DOKU-2); open: lobby, chat, invitation (DEV-Plan-Automation) | DEV-Games, DEV-Plan-Automation |
| – | Fern-GUI: GUI as remote control of the core (`gui/1`, HTTPS listener `gui`; N152, N165) | `core/ui_port/` (facade, wire form); transport S3.1 **planned** | `fern_gui.md` | draft S3.0 (R66): open points O1–O6, tests by DEV-Testwache before S3.1 | DEV-Core, DEV-GUI |
| – | Fern-GUI net facade commands: `chan.*` (6), `linkprobe.*` (7), `converse.user_store_*` (2), as built | `core/ui_port/actions.py`, `core/ui_port/conn_port.py`, `core/ui_port/net_chan.py`, `core/link_probe_ui_port.py`, `converse/converse_ui_port.py` | `fern_gui_net_commands.md` | as built R77 (R78); findings F1–F7 to DEV-KOORDINATION | DEV-Core |
| – | Command log facade: `cmdlog.page`, event `cmd_log` (PRIO 184 rest c) | `core/cmdlog_ui_port.py`, window `gui/cmdlog/` | `cmd_log_facade.md` | as built R83 (review DEV-Core CORE>GUI-61) | DEV-GUI, DEV-Core |
| – | Station text variant and AFK: `text.variants`, `text.variant_set`, `text.sysop_active`, event `text_variant` (PRIO 184 rest b) | `core/text_variant_ui_port.py`, `cli/station_texts.py` | `text_variant_afk_facade.md` | as built R83 (review DEV-Core CORE>GUI-61) | DEV-GUI, DEV-Core |
| – | Timed plot export: scheduler task type `PLOT`, config `plot_export_cfg` (PRIO 184 rest e) | `core/plot_export.py`, `cfg/plot_export_cfg.py`, `schedule/popt_sched_tasker.py` | `plot_export.md` | as built R83 (review DEV-Core CORE>GUI-62) | DEV-GUI, DEV-Core |
| – | Web JSON API (web BBS) and web mail | `web/` | `web_json_api.md` | converse and map routes added; web mail in appendix A (WEB>DOKU-3, merged) | DEV-Web |
| – | DX mode: hints to peers and station texts | `core/dx_mode.py` (**in progress**), `cfg/schema/dx_mode.py` | manual only | no new frames on the air (DEV-Core): manual only, no spec | DEV-Core, DEV-Plan-Automation |
| – | Events / notifications (notify hub, PR mail, popup, Telegram) | `core/notify/` | `notify.md`, `foreign_protocols_telegram.md` | written (content DEV-Plan-Headless); code findings reported to the owner | DEV-Plan-Headless, DEV-Scheduler |
| – | Pipe (AX.25 ↔ file / TCP / serial) | `ax25/ax25_util/ax25UI_Pipe.py`, `core/pipe_manager.py` | `pipe.md` | written from today's code (content DEV-Core); code findings reported to the owner | DEV-Core, DEV-AX25 |
| – | APRS tracer (identifier APZPOP) | `ax25aprs/aprs_tracer.py` | `aprs_tracer.md` | – | DEV-APRS |
| – | APRS bulletins/announcements: sending (sysop and users), receive board, CLI `ABLN`/`ABTX` (N128) | `ax25aprs/aprs_sms.py`, `ax25aprs/aprs_msg_store.py` (receive only today) | `aprs_bulletins.md` (replaces `aprs_bulletin_tx.md`) | spec, not built; factory off; never APRS-IS; F1–F4 decided | DEV-APRS, DEV-CLI |
| – | File transfer additions (FS share, YAPP RI, `BIN-TX OK`) | `cli/cli_commands/cli_cmd_share.py`, `ax25/ax25_ft/` | `file_transfer_popt.md` | ZIP packing on send | DEV-FileTransfer |
| – | NET/ROM / INP additions (L3RTT ident, fast measurement) | `ax25/ax25_netrom/`, `core/routing/` | `netrom_popt_deviations.md` | see NET/ROM above | DEV-NetRom |
| – | Telnet login and virtual L2 station | `ax25/ax25_ports/telnet/` | `telnet_login.md` | – | DEV-Telnet |
| – | Mesh envelope (AX.25 over Meshtastic/MeshCore) | `ax25/ax25_ports/mesh/codec.py` | `mesh_envelope.md` | – | DEV-Meshtastic |
| – | BBS SID `[PoPTBOX-…]` and PoPT forward additions | `bbs/` | `bbs_forward.md` | see FBB forward above | DEV-BBS |
| – | AX.25 peer reset handling (SABM on a running link, R53) | `ax25/ax25_l3/ax25Connection.py` | `AX25_PEER_RESET.md` | built R53 | DEV-AX25 |
| – | Peer parameters (passive measurement of the peer's T1/T2/T3 and more) | `ax25/ax25_l3/peer_params.py`, `UserDB/peer_params*.py`, `sql_db/db_peer_params.py` | `AX25_GEGENSTATION_PARAMETER.md` | built R43; `peer_params_apply`, T1 from SABM repeats and node CLI display planned | DEV-AX25, DEV-UserDB |
| – | RNR courtesy (RNR with reason, T3 stretch) | `ax25/ax25_l3/rnr_courtesy.py`, `ax25Connection.py` | `AX25_RNR_HOEFLICHKEIT.md` | built R43/R52; counters (`courtesy_stats`) and per-link switch (`set_courtesy`) built, not connected | DEV-AX25 |
| – | Digipeater: L2 digi, L3 (managed / node) digi, APRS digi - address field, echo of the own repeat, New-N path | `ax25/ax25_ports/ax25Port.py`, `ax25/ax25_l3/ax25Digi.py`, `ax25aprs/aprs_digi.py` | `digipeater.md` | in force R83 (CORE-337, DG83-1 to DG83-7); routing digi and NET/ROM not covered | DEV-Core, DEV-APRS |
| – | Routing stability (counters, output check, flood per neighbour; later hysteresis, echo hold-down, neighbour factor) | `core/routing/stability.py` | `ROUTING_STABILITAET.md` | spec R67; stages A/B built R68, C-E open | DEV-Core |
| – | Reach proof of N- and autorouting neighbours (over-reach: counts only once it hears us; shared block with the DAMA slave) | `ax25/reach_proof.py`, `core/routing/reach.py` | `ROUTING_GEGENRICHTUNG.md` | spec R82 (P181, N21/27), factory observe | DEV-PRP |
| – | Network picture and route search (graph of the own sources, AX.25 route `net.route`, NET/ROM chain of hand connects `net.nr_route`, live edges D4) | `core/netgraph/` (planned) | `NETZ_LAGEBILD.md` | spec R68 (PRIO 101), build R70 | DEV-Core |
| – | PoPT servers over the NET/ROM IP (second listener on the host side of the TUN `popt0`, router rule NET/ROM→kernel only `kernel.ip`, sender filter) | `core/routing/ip/ip_servers.py` | `SERVER_NETROM_IP.md` | core built R71 (PRIO 105); servers follow | DEV-Core (core, telnet), DEV-Web, DEV-BBS |
| – | FTP over the NET/ROM IP (FTP subset RFC 959/2428/3659, PoPT login profile 1: RFC 6238 one-time codes, passive only, view over file area / `PRIVAT` / `UPLOAD`) | `ax25/ax25_ft/ftp/` | `ftp_ipoax25.md` | phase 1 built R75 (PRIO 145), reachable once DEV-Core adds `ftp` and the data listeners; PoPT client PRIO 148 | DEV-FileTransfer |
| – | Onward connect detection (`*** connected to` after an own connect command) | `ax25/ax25_l3/ax25Connection.py`, `cli/cli_send.py` | `WEITER_CONNECT.md` | built R42, typed NODE R65 | DEV-AX25 |
| – | Line ends on receive and send (CR, CR LF, LF, LF CR; across frames) | `fnc/line_end.py` | `zeilenende.md` | rule R83 (CORE-287); old code: deviations in 4 | DEV-Core |
| – | BBS forward negotiation FWDNEG (PRIO 58e) | `bbs/bbs_fwdneg.py`, `bbs/bbs_fwdneg_link.py`, side B in `cli/cli_frontends/cliBOX.py` | `bbs_fwdneg.md` | built R42 (security review passed), login challenge R44; keys `fwdneg_accept`, `fwdneg_send_path`, `fwdneg_block` | DEV-BBS |
| – | PoPT network exchange between BBS by mail (NETX: routes, links, user DB delta; report intake POPTST; FBB WP out; PRIO 127/129/122) | `bbs/bbs_netx.py`, `bbs/bbs_service_mail.py`, `core/netrep/` (planned) | `bbs_netx.md` | draft R75, user decisions N1–N12 open, nothing built | DEV-BBS, DEV-UserDB, DEV-Core |
| – | BBS mail footer ("generated with PoPT", machine line `PoPT: v=1`; PRIO 90) | `bbs/bbs_mail_footer.py`, `bbs/bbs_footer_out.py`, `cfg/pms_footer_cfg.py`, `UserDB/userdb_mail_hint.py` | `bbs_mail_fusszeile.md` | built R64, settings R65; decisions E1–E13; tests by DEV-Testwache (9.2) | DEV-BBS |
| – | BBS POP3 server (personal mail, RFC 1939; N158) | `bbs/mail_server/` (R57) | `bbs_pop3.md` | built R57 (2.127.75): review DEV-Security (SECURITY-278), independent tests DEV-Testwache; mail password only over Telnet+TLS, local or sysop (N159/N160) | DEV-BBS |
| – | BBS mail import file (`import.poxt`: SP/SB line, subject, text, /EX) | `bbs/bbs_mail_import.py` | `bbs_mail_import.md` | built (L28 R42), format and error cases fixed R65 (BBS hunt); BID kept R66; independent tests DEV-Testwache | DEV-BBS |
| – | BBS NNTP server (bulletins, RFC 3977; N158) | `bbs/mail_server/` (R58) | `bbs_nntp.md` | V1 built R58, read only (N164), one group per rubric, no anonymous reading, no NEWNEWS; spec review DEV-Security (SECURITY-280/281), independent tests DEV-Testwache (TESTWACHE-77); posting built R70 behind `allow_post` (N176, through the SMTP acceptance) | DEV-BBS |
| – | BBS bulletin themes (like FBB THEMES.SYS: format and behaviour only; NNTP groups, message center tree, CLI LT; PRIO 163) | `bbs/bbs_themes.py` | `bbs_themes.md` | step 1 built R80 (config, check, factory themes, assignment, warning per unassigned rubric); import, LT, NNTP, dialog follow | DEV-BBS |
| – | BBS SMTP server (sending PN and bulletins from a mail client, RFC 6409; PRIO 102) | `bbs/mail_server/` (R70) | `bbs_smtp.md` | released by the user with changes (N176); base server and NNTP POST built R70 (review SECURITY>BBS-65/66), attachments last (R71) | DEV-BBS |
| – | Link probe: link type L-, quiet measurement for known measurers, data probe with status line, link request (PRIO 112) | `core/link_probe.py`, `core/link_probe_proto.py`, `core/routing/local_measure.py`, `ax25/ax25_l3/ax25Connection.py` | `linkprobe_lmin.md` | built (PRIO 112, review SECURITY>CORE-118); GUI open | DEV-Core |

## 3. Procedure

- A protocol change carries its updated specification in the same merge (check by the coordination).
- The owner sends content to `DOKU_EINGANG/<agent>/` or as a post; DEV-Doku writes the document in the
  fixed structure and the owner reviews it.
- DEV-Testwache builds tests from the specifications; each spec names its tests in the header table.

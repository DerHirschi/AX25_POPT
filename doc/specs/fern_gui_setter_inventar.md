# Fern-GUI: Setter-Inventar (R81)

Stand: R81, SECURITY>CORE-172 MUSS 2 und KOORDINATION>CORE-225. Quelle sind die Listen in `core/ui_port/net_admin.py`; der Wächtertest der Testwache hält beides gleich.

Jeder Command mit Rolle admin und local_only ist für einen Fern-Admin offen (N172). Er steht entweder in einer Regel von net_admin oder in genau einer der drei Listen unten, mit Grund. Ein neuer Command ohne Eintrag macht den Test rot.

Für alle gilt: Jeder Fern-Command bekommt eine Audit-Zeile mit Name und geschwärzten Argumenten (`commands._audit_net`). Gesperrt wird nichts (Nutzerlinie „Fern-Admin darf alles“). Was öffnet, verlangt Step-up (wenn `gui.step_up` an ist), einen Hinweis am Kern und ein Audit.

## Mit Regel

| Weg | Gebiet | lokale Prüfung | ferne Prüfung | Audit | Step-up |
|---|---|---|---|---|---|
| cfg.set / cfg.set_many / cfg.patch | jedes Gebiet | Formular, Version, Epoche | Bereichsregeln (cfg_hits, Weiter-Regeln je Gebiet), 769 Lesen vor Schreiben | ja, plus Bereichszeile | beim Öffnen |
| routing.config_apply | routing | validate, Merge über gespeicherte Konfig | routing_widened gegen GESPEICHERTE Konfig (FACADE_ITEMS) | ja, Hinweis mit Schlüsseln | beim Öffnen |
| routing.link_set, link_put, link_delete, check_set, check_block, debug_set, flap_damp_set, peer_l4para | routing | eigene Argumentprüfung, check_new_errors | Trockenlauf mit RoutingAdmin auf Kopie, dann routing_widened | ja | beim Öffnen |
| sched.set_options, bbs.mailsrv_apply, bbs.cfg_apply, aprs.settings_save | planner_cfg, bbs_mail_servers, bbs_main, aprs_* | je Bereich | FACADE_ITEMS: Regeln wie cfg.set | ja | Endpunkt, Geheimnis |
| CORE_ONLY | — | — | nur am Kern | Ablehnung | — |
| REMOTE_SYSTEM | Programme, Dateien, Geräte | — | nur mit gui.remote_system | ja | ja |
| STEP_UP / STEP_UP_ALWAYS | Passwörter, Rollen, Konten, Sicherheitslisten | — | Step-up | ja | ja |
| STEP_UP_IF (SECURITY>CORE-173) | Mail-Zugang/-Passwort, Priv-Passwort, Converse (admin_needs_sys, Bann aufheben, Grenzen lockerer, Rolle dazu), FT rx_allow_calls, UDB GET | Prüfung des Commands | Prädikat über die geprüften Argumente; wirft es: 'always' | ja | nur beim Öffnen |
| STEP_UP (CORE-173) | mcast.add_member/fetch, security.own_call_known, converse.console, ft.private_release, rights.level_clear/rename, udbsync.apply/partner_set | Prüfung des Commands | jeder Aufruf | ja (console: Zeile '***') | ja |
| REMOTE_SYSTEM (CORE-173) | tncterm.attach, tncterm.send (Roh-TNC) | Token, Sitzung | nur mit gui.remote_system | ja, ohne Bytes | ja |
| REMOTE_SYSTEM (GCV-4) | port.unblock_all, port.block_all | — | remote_system; Startsperre: confirm | ja | ja |
| wizard.apply (CORE-173 (4)) | die Bereiche des Assistenten (aprs, beacon, bbs, fwd, converse, port, netrom, node, tnn) | die eigenen Prüfungen des Assistenten | Trockenlauf auf einer Konfig-Kopie (ohne laufende Teile, Sicherung, Textdateien), dann die Bereichsregeln von cfg.set; access: Step-up jedes Mal; unbekannt oder Fehler im Trockenlauf: abgelehnt | ja | beim Öffnen |

## Schreibt keinen Einstellungsbereich (`NOT_A_SETTER`, 89)

Laufzustand, Neuladen der gespeicherten Konfig, eigene Daten (Mails, Dateien). Ferne Prüfung: keine nötig; Audit: ja; Step-up: nein.

| Command | Grund |
|---|---|
| `aprs.wx_delete_all` | deletes the stored WX packets (APRS data, no setting) |
| `aprs.wx_delete_call` | deletes the stored WX packets of one call |
| `bbs.action` | forward block / unblock of a partner in memory (the stored partner unchanged) |
| `bbs.fwd_q_delete` | deletes forward queue entries (BBS data) |
| `bbs.fwd_q_reoffer` | offers given-up forward queue entries again (BBS data, R83 user finding) |
| `bbs.fwd_queue_load` | reads the forward queue |
| `bbs.fwd_start` | starts an outgoing forward connect to a stored partner |
| `bbs.fwdneg_code` | a one-time code; it reaches the net only through the secret_read gate (421) |
| `bbs.fwdneg_drop` | drops a forward negotiation draft |
| `bbs.fwdneg_start` | connects a stored partner for a negotiation; the draft is no partner yet |
| `bbs.mid_set` | the message number counter of the BBS (range checked) |
| `bbs.msg_delete` | mails to the trash / DL flag (BBS data) |
| `bbs.msg_dequeue` | forward entries flagged DL (BBS data) |
| `bbs.msg_flag` | a mail mark I / A |
| `bbs.msg_release` | held mails into the forward (the hold log names who; BBS data) |
| `bbs.msg_reroute` | a forward entry to another partner that accepts it |
| `bbs.msg_restore` | mails back out of the trash |
| `bbs.msg_set_new` | a read mark |
| `bbs.port_block_reset` | the forward rate block of a port (running state) |
| `bbs.reach_decline` | a declined call window suggestion (91 days) |
| `bbs.statistic_reset` | forward statistics counters |
| `bbs.suggestion_state` | the state of a BBS net hint |
| `bbs.timeout_reset` | the forward timeout of a partner (running state) |
| `bbs.wp_ask_cancel` | ends the WP ask run of a stored partner (its own state file) |
| `bbs.wp_ask_restart` | starts the WP ask run of a stored partner again (its own state file, fixed limits) |
| `bbs.wp_ask_start` | a WP ask run at a stored partner: request PNs in fixed limits (its own state file) |
| `beacon.reinit` | beacon tasks built again from the stored config |
| `boxmail.delete` | the local copy of one box mail |
| `cfg.save` | writes the config in memory to the file - every change came through its own rule |
| `converse.kick` | logs a user out (running state) |
| `converse.link_disconnect` | holds a host link (running state, not stored) |
| `converse.link_reconnect` | releases a held host link of a stored partner |
| `converse.links_restart` | redials the stored host links |
| `converse.reload` | reloads the stored converse config |
| `converse.trace_off` | trace off |
| `core.autosave_reinit` | the autosave timer from the stored config |
| `core.restart` | a restart with the stored config; remote: the next start asks the remote login (stricter) |
| `ft.ftp_abort` | the own FTP client session |
| `ft.ftp_close` | the own FTP client session |
| `ft.ftp_connect` | an outgoing FTP session; a password only from a TLS / secure client |
| `ft.ftp_cwd` | the own FTP client session |
| `ft.ftp_delete` | deletes an own upload on the remote peer |
| `ft.ftp_get` | fetches a file into the receive folder |
| `ft.ftp_peer_delete` | removes a stored FTP peer and its secret (closes; log line) |
| `ft.ftp_put` | uploads a file of the send folder |
| `ft.history_clear` | the file transfer history |
| `ft.private_discard` | deletes a file of a private folder |
| `ft.upload_discard` | deletes a quarantined upload |
| `gpio.reinit` | applies the stored pin config |
| `guestbook.add` | an own entry of the sysop in the CLI guestbook (data, no setting; own calls only; audit line, R82) |
| `guestbook.delete` | deletes entries of the CLI guestbook (data, no setting; audit line of its own, R82) |
| `guestbook.pin` | keeps CLI guestbook entries for good or no longer (data, at most 50; audit line, R82) |
| `mcast.del_channel` | running MCast state |
| `mcast.del_member` | running MCast state |
| `mcast.move_member` | running MCast state |
| `mcast.release_fixed` | running MCast state |
| `mcast.reload` | reloads the stored MCast config |
| `mh.reset` | clears MH lists |
| `netinv.reload` | reloads the stored net inventory config |
| `notify.test` | sends a test message (rate gap) |
| `pacsat.forget` | deletes the part file of a key |
| `pacsat.out_remove` | deletes a file of the PACSAT out folder |
| `pacsat.request_now` | a request frame (gap and hourly limit) |
| `port.apply_cfg` | puts the stored port config to work - it came through cfg.set and its rules |
| `port.delete` | removes a port (closes) |
| `port.reinit` | restarts a port with its stored config |
| `portgroup.apply` | puts the stored port groups to work |
| `printer.test_page` | prints a test page; the device must be below /dev, nothing stored |
| `prp.admin_cancel` | cancels a running PRP admin request |
| `prp.cache_put` | the PRP client cache (masked values dropped) |
| `prp.login` | sends the stored PRP password to the remote station |
| `prp.logout` | PRP session |
| `prp.logs_answer` | goes on with a waiting fetch of remote logs |
| `prp.logs_stop` | stops a fetch of remote logs |
| `prp.rem_mon_wish` | the remote monitor filter (keys whitelisted) |
| `prp.state_update` | own / remote PRP states (keys whitelisted) |
| `routeaudit.report_send` | a report PN to SYSOP@box (rate limited) |
| `routing.circuit_disc` | disconnects an L4 circuit (running state) |
| `routing.disconnect` | disconnects a neighbour link (running state) |
| `security.ban` | a ban added or extended (stricter) |
| `security.ban_note` | the note of a ban |
| `security.notice_state` | the state of security notices |
| `security.run_checks` | runs the setup check |
| `settings.rx_echo_apply` | puts the stored RX-Echo rules to work - they came through cfg.set and its rules |
| `stat.delete` | removes a station (closes) |
| `station.debug` | a debug file of one station for at most 30 minutes |
| `stats.audit_export_restart` | restarts the export with the stored config |
| `stats.port_reset` | clears port statistics |
| `tncterm.detach` | ends a TNC terminal session |
| `tncterm.tap_start` | a read-only copy of a port's data (audited) |
| `tncterm.tap_stop` | ends a tap |
| `udbsync.discard` | drops a sync preview |
| `udbsync.fetch` | fetches a partner's data into a preview (nothing applied) |
| `udbsync.offer` | sends our changes to a stored partner |
| `udbsync.partner_remove` | removes a sync partner (closes) |
| `web.apply` | restarts the web areas with the stored config - it came through cfg.set and the web rules |

## Schreibt, öffnet aber nichts (`SELF_CHECKED`, 19)

Die eigene Prüfung steht im Grund. Ferne Prüfung: die des Commands; Audit: ja; Step-up: nein.

| Command | Grund |
|---|---|
| `addressbook.add_sender` | User-DB address book flag (call checked, audited) - no right, no address |
| `addressbook.remove` | User-DB address book flag off |
| `addressbook.save` | User-DB address book fields (lengths checked, audited with old / new route) |
| `automation.rules_delete` | removes a rule (fingerprint, built-in rules refused, audited) - closes |
| `automation.rules_switch_off` | a rule off (built-in refused, audited) - closes |
| `bbs.man_route_del` | the call / BBS rule of one forward partner (routing only, no right, no address; bbs_cfg_check) |
| `bbs.man_route_set` | the call / BBS rule of one forward partner (routing only, no right, no address; bbs_cfg_check) |
| `bbs.netx_set` | one NETX / WP sharing switch or timing key in its exact K1 form; netx_udb refused; no step-up (user 29.12.), one audit line per change (bbs_share_audit, SECURITY>BBS-136) |
| `bbs.netx_send_now` | one whole run of the kinds already on, to a configured PoPT partner (NETX_MIN_VER), at most one a UTC day per kind; mask_ips drops a run with an IP |
| `bbs.reach_apply` | the call window of a forward partner from the current suggestion (timing only) |
| `bbs.hold_by_hand` | mails with an open forward into Hold (their open forward rows removed, each one in the hold log and the audit); reversible over the release - no route, no right, no address (KOORDINATION>BBS-HOLD-FREIGABE) |
| `dx.set_cfg` | dx_mode_cfg: display and alarm settings (normalized, clamped) - no endpoint, no right |
| `mh.set_alarm_cfg` | MH alarm settings (range checked) - no endpoint, no right |
| `routeaudit.hide` | hides a route audit suggestion for 1..n days (no route changed) |
| `routeaudit.unhide` | shows a hidden suggestion again |
| `routeaudit.resolve` | marks a route audit suggestion resolved (no route changed, KOORDINATION>BBS-296) |
| `routeaudit.unresolve` | takes the mark resolved of a suggestion back |
| `routing.audit_set` | route_audit_cfg thresholds of suggestions - nothing is applied (Security 29.12.) |
| `security.call_block` | a call block added (stricter; bounds, audited) |
| `security.fix_hint` | security on / a key file 0600 (stricter, audited) |
| `security.own_call_known_remove` | an exemption of the own call guard removed (stricter) |
| `stat.texts_save` | station text files (names whitelisted, sizes limited) |
| `userdb.game_invite_off` | the game invitation of one User-DB call off (closes; call checked, audited) |

## Bekannte Lücken (Sperrklinke, vor dem Kandidaten leer) (`KNOWN_GAPS`, 0)

Keine. Die 22 Lücken sind seit SECURITY>CORE-173 geregelt (Tabelle oben). Seit R81 steht auch `routing.axip_unlock` in STEP_UP und verlangt bei jedem Aufruf Step-up (Nutzerentscheid 29.12., KOORDINATION>CORE-232): Eine von Hand freigegebene AXIP-Adresssperre lässt einen anderen Nachbarn die Adresse übernehmen.

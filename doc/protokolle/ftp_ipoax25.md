# PoPT FTP server over IP over AX.25 / NET/ROM (PRIO 145)

| | |
|---|---|
| Status | **draft, phase 1 built in R75 (off, not reachable yet)** on `fix/filetransfer-r75-145`: everything that does not wait for F1 / F5 (§12). Not reachable until DEV-Core adds the server name `ftp`, `ip_servers.DataListener` and the tasker hook (§11); no code login until DEV-UserDB has the secret field. Read by Security and Testwache pending |
| Version | FTP subset (RFC 959 / 2428 / 3659), PoPT login profile 1 (`USER` = base call, `PASS` = RFC 6238 one-time code, the welcome line, the view of §4) |
| Owner | DEV-FileTransfer (server, file view, login); DEV-Core (IP helper `ip_servers`, router rule, server name); DEV-Rechte / UserDB owner (the code secret per call); DEV-GUI-2 (settings page, secret shown once) |
| Code | `ax25/ax25_ft/ftp/ftp_server.py` (listener, one thread per session), `ftp_session.py` (pure command state machine), `ftp_view.py` (virtual tree over `share_area` / `share_upload` / `share_private`), `ftp_auth.py` (RFC 6238 codes, replay store, brake), `ftp_limits.py` (budgets), `ftp_client.py` (PoPT client, §13), `cfg/ft_cfg.py` and `cfg/schema/ft.py` (`ftp_*` keys), `cfg/cfg_transfer.py` / `core/ui_port/net_admin.py` (import and net rules, §7) |
| Layer | TCP over IPv4 over NET/ROM (PID 0x0C) and AX.25 (PID 0xCC), host TCP stack via the TUN `popt0` (`SERVER_NETROM_IP.md`) |
| Reference | RFC 959 (FTP), RFC 2428 (EPSV), RFC 3659 (SIZE, MDTM, REST STREAM, MLSD), RFC 2640 (UTF8), RFC 6238 / RFC 4226 (TOTP and its HOTP base), RFC 2577 (FTP security considerations) |
| Tests | `tests/test_ft_ftp_auth_r75.py` (RFC 6238 Appendix B vectors, replay, brake), `tests/test_ft_ftp_view_r75.py` (tree, budgets), `tests/test_ft_ftp_session_r75.py` (no sockets), `tests/test_ft_ftp_server_r75.py` (real sockets on 127.0.0.1, `ftplib` as the client, false listeners), `tests/test_ft_ftp_client_r75.py` (client against the PoPT server and a stdlib peer), `tests/test_ft_share_switches_r73.py` (import / net rules); later the PRIO 146 test setup for the real IPoAX25 path |

Placeholders: own IP `192.0.2.1/24`, host side of the TUN `192.0.2.2/32`, calls `MD1ABC`, `MD2DEF`, ports from 10093.

## Kurzfassung (Deutsch)

PoPT bietet den Dateibereich (FS) auf Wunsch auch per FTP an, auf drei Wegen: IP über AX.25, NET/ROM-IP (beide
als zweiter Listener auf der Host-Seite von `popt0`, wie Telnet, POP3 und die BBS-Webseite, PRIO 105) und im
Heimnetz (nur Absender aus privaten Netzen).

- Ab Werk aus, jeder Weg mit eigenem Schalter. Die Funk-Schalter stehen bei den Servern über NET/ROM-IP, der
  Heimnetz-Schalter in den FT-Einstellungen. Alle Listener erscheinen im Security Center. Anonym ist ein eigener
  Schalter, ab Werk aus, und nur lesend im öffentlichen Bereich.
- Kein Klartext-Passwort über Funk: Das Passwort-Feld des FTP-Programms nimmt nur einen **Einmal-Code**, also 6
  Ziffern aus einer Authenticator-App nach RFC 6238. Das Geheimnis dazu legt der Sysop an, am Kern-Rechner oder
  als Admin über die Fern-GUI (dort nur mit „Anzeigen“, also über TLS oder mit dem Schalter, und mit dem
  Step-up, wenn er eingeschaltet ist). Es
  geht nie über Funk. Jeder Code gilt nur einmal. Ein mitgehörter Code nützt also nichts.
- Für Stationen ohne gestellte Uhr gibt es eine Klartext-Option mit dem Telnet-Passwort (ab Werk aus, Warnung
  beim Einschalten, Audit-Zeile, Bremse). Die Begrüßung zeigt die Serverzeit in UTC.
- PRIVAT heißt „nur für dein Rufzeichen“, nicht vertraulich: über Funk wird nichts verschlüsselt.
- Ein Code-Login gilt als Nachweis des Rufzeichens. Damit gibt es `PRIVAT/` des eigenen Rufzeichens und den
  Upload in die Quarantäne (wenn eingeschaltet). Kein Sysop- oder Admin-Login über Funk; Freigeben und Löschen
  bleiben bei FS bzw. der GUI.
- Grenzen: dieselben wie FS (Dateigröße, Abrufe pro Stunde) plus ein Budget an Bytes pro Stunde (Luftzeit), eine
  Datenverbindung zur Zeit, nur passiv (EPSV/PASV), nie aktiv (PORT), keine Pfade vom Gegenüber.
- Der PoPT-eigene FTP-Client (PRIO 148, §13) meldet sich per Challenge an (§3.6): Der Server schickt eine
  Zufallszahl, der Client antwortet mit einem HMAC über das Geheimnis. Niemand tippt einen Code, und eine
  mitgehörte Antwort nützt nichts. Fremde FTP-Programme nehmen weiter den Einmal-Code.
- Der Client hat ein eigenes Fenster, das sich über den Reiter „Aktiv“ des FT-Managers öffnet (§13.6). Es zeigt
  Gegenstellen, Liste, Holen mit Fortsetzen, Hochladen und Abbrechen. Benutzer und Passwort gehen nur im
  Heimnetz hinaus, nie über Funk. Von der Fern-GUI geht das nur über TLS. Eine fremde Gegenstelle ohne
  Geheimnis wird anonym genutzt. Von der Fern-GUI lädt der Client nur aus dem FT-Sendeordner hoch.
- NET/ROM-IP und IP über AX.25 kommen beide über den Router von PoPT und `popt0` an denselben Server.
- Nur Standardbibliothek, eigener schlanker Server (kein pyftpdlib).

## 1. Purpose and scope

FTP is the file transfer every IP host has (command line `ftp`, file managers, `curl`, `lftp`). Over IP over AX.25 a
station reaches PoPT's file area without a PoPT client and without YAPP/DIDADIT. FTP joins the second listeners of
PRIO 105 (`SERVER_NETROM_IP.md` §6 point 7): same bind, sender filter, connection limits, router rule.

In scope (phase 1):

| Area | FTP path | Read | Write | Condition |
|---|---|---|---|---|
| file area (`share_area.SHARE_ROOT`) | `/` and below | yes | no | `share_enabled`; anonymous only with `ftp_anon_enabled` |
| own private folder (`share_private`) | `/PRIVAT/` | yes | no | `share_private_enabled`, code login of that base call |
| upload quarantine (`share_upload`) | `/UPLOAD/` | own uploads only (list, size) | `STOR` of new files, `DELE` of own uploads (as FS `UDEL`, F6) | `share_upload_enabled`, code login, upload limits of FS |

Out of scope (phase 1): the PACSAT store (phase 2 as `/PACSAT/` read only, F4), renaming and folders (`RNFR/RNTO`,
`MKD`, `RMD`), `DELE` outside `/UPLOAD/`, release of uploads (stays FS `RELEASE` / GUI), active mode, TLS (no encryption on radio, N184).

## 2. Transport

- Control listener: `ip_servers.SecondListener('ftp', …)`, bound only on `ip.kernel.ip`, port from
  `routing.ip.servers['ftp'].port` (DEV-Core adds `'ftp'` to `SERVER_NAMES`; import rule as the other servers:
  switch file AND local, port always local).
- Data listener: passive only. A small fixed range `ftp_pasv_ports` (default: control port + 1 and + 2, at most 4,
  1024–65535, local only). A data port is an `ip_servers.DataListener('ftp', port, …)` (DEV-Core, d0117ee58): on
  the control listener's address, only while that one listens; the router (rule 4, `data_ports_listening()`) passes
  it only while it listens.
- No standing pool (SECURITY>FILETRANSFER-32 SOLL 1): the range is only the free list. A port opens on `EPSV` /
  `PASV` for that session and closes (`stop(forget=True)`, so no tick opens it again) after its one connection,
  when the session ends, or when nobody connected within 60 s (`expire_data`, every core tick).
- GCV-116 (FTP field test R84): the listener of a data port closes at the accept; the router passes the accepted
  connection by its addresses and ports until the transfer ends (`ip_servers.data_conn_open`, SERVER_NETROM_IP.md
  §4), a new SYN to the port stays refused. `226` comes only when the client acknowledged every byte (Linux
  `SIOCOUTQ`, elsewhere the client's close after our end); no progress for 180 s: `426`.
- A data port takes exactly one connection, only while a session waits for it (`EPSV`/`PASV` sent, at most 60 s) and
  only from the control connection's peer address (RFC 2577 "port stealing"). On radio a sender address is not
  proven: who hears the channel can fake it and complete the handshake. So a connection from another address stops
  the transfer (`425`), goes into the audit (`data_foreign`) and to the sysop (notice); connections still queued on
  a port are dropped (and reported) before the port is handed to a session. At worst a thief gets one file that
  went over the air unencrypted anyway, and the session sees it.
- `EPSV ALL` (RFC 2428 §4): `200`, then `PASV` gets `503`.
- `EPSV` (RFC 2428) is the main form: `229 Entering Extended Passive Mode (|||10094|)`. `PASV` answers with
  `ip.kernel.ip` (never another address). `PORT` and `EPRT` are refused with `502` (no bounce, no outgoing
  connection from PoPT, RFC 2577).
- `ConnGate`: FTP needs control + data from one sender. The control listener keeps the default gate (2 sessions at
  once, 1 per sender, 6 per minute); data connections are counted per session (1 at a time), not by the gate.
- Radio tuning: `SO_SNDBUF` and `SO_RCVBUF` small (8 KiB) so `ABOR` and the budget react quickly; on Linux
  `TCP_WINDOW_CLAMP` about 4 MSS, so the AX.25 queue below does not fill (no RTO storms). The MTU comes from
  `popt0` (DEV-Core); the server does not set `TCP_MAXSEG`. The numbers are measured with the PRIO 146 setup.
- Idle: the idle clock starts only when `ip_servers.unsent_bytes()` is 0 (BBS>CORE-19) and runs again only after a
  transfer has ended - a `RETR` of 25 minutes is no idle time on the control connection. Idle timeout `ftp_idle_s`
  (default 300, at least 120); a `RETR` or `STOR` that makes no progress for 180 s is closed. `unsent_bytes` exists
  only on Linux (else `-1`: the idle clock then just runs); `popt0` is Linux only anyway.
- MSS 196 (MTU 236): an estimate of about 50–80 B/s of payload at 1200 Bd including the NET/ROM header, to be
  measured (PRIO 146); a 100 KB file needs about 25 minutes. `REST STREAM` (resume) is part of phase 1 for that
  reason.

### 2.1 The three ways (F5)

| Way | Listener | Switch (off by default) | Senders |
|---|---|---|---|
| NET/ROM IP | `SecondListener('ftp')` on `ip.kernel.ip` | `routing.ip.servers['ftp']` (DEV-Core) | `allowed_nets` (`peer_allowed`) |
| IP over AX.25 | the same socket: a datagram over an AX.25 port reaches `popt0` the same way | its own flag at `routing.ip.servers['ftp']` (DEV-Core: rule 4 gets the incoming interface) | as above |
| home network (LAN) | `ftp_lan.py` on `ftp_lan_bind:ftp_lan_port` (data ports + 1, + 2) | `ft_cfg ftp_lan_enabled` | private nets only (`private_source`, as N199), loopback included |

- On the host the NET/ROM IP and IP over AX.25 end in one socket; the host cannot tell them apart. PoPT's router
  can: it knows the interface a datagram came in on. The two switches therefore live in rule 4 (DEV-Core); the
  server needs nothing for it.
- The LAN way is a second `FtpServer` (`way='lan'`). Both servers share the login (`CodeAuth`: brake, used codes)
  and the budgets: the limits hold for all ways together.
- Every listener registers with the security system (`register_service('ftp', 'tcp', port_id, local)`, radio -1,
  LAN -2): it shows in the Security Center as the other services do and its reports carry `via` (`netrom_ip` or
  `lan`).
- The same login on every way: codes, the PoPT challenge (§3.6) and - only with `ftp_plain_enabled` - the telnet
  password (§3.7). The who rule (§3.4) holds on the LAN too.
- System schema: ONE node "FTP", the ways as its state (`ftp_server.service_state()`: per way state, port and
  sessions; no addresses). DEV-Plan-Wizard draws the box.

## 3. Login (no plain password over radio)

### 3.1 Why one-time codes

An FTP client sends `USER` and `PASS` in plain text; a challenge text in the `331` reply would need a PoPT-own
calculator. RFC 6238 codes need no PoPT software at the client: any authenticator app (phone, `oathtool`) shows
them. A code heard on air is worthless after its use (§3.3). The secret never goes over radio.

Rejected:
- the telnet or SYS password as `PASS`: plain text on air (`SERVER_NETROM_IP.md` §6 point 5 accepted that for
  telnet with a warning; the PRIO 145 rule forbids it for FTP);
- a BayCom-style position challenge with the SYS password: every login leaks 5 characters of the SYS password
  to listeners, and the SYS password is also the AX.25 proof;
- a PoPT-own HMAC challenge-response (`331 PoPT-H1 <nonce>`, the answer typed as `PASS`): strongest (no race, see
  §3.3), but every user needs a PoPT helper. Kept as a phase-2 option for a PoPT FTP client (§12 F2).

### 3.2 Codes

- Secret: 20 random bytes per **base call** (no SSID), made with `secrets.token_bytes`, stored in the user DB entry of
  the base call (field owner: DEV-Rechte / UserDB, §12 F3). Made, shown once (Base32 and an `otpauth://totp/…`
  line to type into the app) and deleted **only in the local GUI** at the core's computer; never in a remote
  snapshot, never in a config export, never over the net admin (local only like the routing section).
- Code: RFC 6238, HMAC-SHA1, 30 s steps, 6 digits (the defaults every app knows). The server takes the steps
  `T-1`, `T`, `T+1` (clock drift).
- `USER <call>`: a station call without SSID (an SSID is cut and the base call is used; the private folder belongs to
  the base call, as `share_private`). `331 Code from your authenticator app, NOT your password.`
- `PASS <code>`: anything that is not exactly 6 digits is refused **without** looking it up and is never logged (a
  user who types a real password by mistake: it went on air already, but PoPT stores it nowhere). The answer to a
  wrong code, an unknown call, a call without secret, a refused role and a brake is always the same
  `530 Login incorrect.` after the same delay (1 s), so a listener learns nothing.

### 3.3 Replay and race

- Every accepted code is used: the server stores per base call the last accepted step (`last_step`); a code of a
  step `<= last_step` is refused. A heard code can therefore not be used again, also not within its 30 s.
- The store survives a restart: `last_step` of all calls is written atomically to `ftp_code_steps.json` in the
  data folder (mode 0600) before `230` is sent. If it cannot be written, the login is refused (audit reason
  `store`). After every start no step up to `START_STEPS` (2) ahead of the start is taken - this also covers a lost
  or unreadable file (about 60–90 s without code logins).
- Clients with more than one connection (FileZilla and others open a second control connection with the same
  login) fail: the code is used, and `ConnGate` allows one session per sender. The help says: set the client to one
  connection (FileZilla: at most 1 transfer at once). After `QUIT` a new login waits for the next code (30 s).
- Race: a listener who hears `PASS 123456` and is faster at the server than the user could log in once with it. On
  a shared channel the user's frame reaches the server first in nearly all cases; the user then sees
  `530` and knows. PoPT notifies the sysop of a second use of an already used step (`ftp_code_reuse`, audit). The
  challenge variant (§3.1) closes the race; F2.
- Brake, per sender so a listener cannot lock a user out: 3 wrong codes for a call from one sender within 15
  minutes stop that pair for 15 minutes; 10 wrong codes for a call from all senders within an hour stop the call for
  an hour (the guess space). 6 wrong logins from one sender within an hour lead to the security system's normal
  ban path (`ip_servers.report(..., via='netrom_ip')`). The code space is 10^6 and three steps are valid at once:
  10 guesses an hour hit with about 10 × 3 / 10^6 = 3·10^-5 per hour, about 0.26 a year at the full rate - and
  every hour of it is in the audit and the sysop's notices.
- The clock: codes need a right clock (±1 step of 30 s). Many stations run on a computer without a real-time clock
  and without NTP. The welcome line (§6) and the status (§8) show the server time in UTC; the status warns when the
  system says its clock is not synchronised (read only; unknown: no warning); a clock before the build year
  (`BUILD_YEAR`) gives a log line at the start. No HOTP (F7). A station without a set clock uses the plain option
  (§3.7) or the PoPT client (§3.6).

### 3.7 The plain password option (F1)

- `ft_cfg ftp_plain_enabled`, off by default: `PASS` may also be the telnet password of the base call (UserDB
  `telnet_access` = `password`, the PBKDF2 hash of `telnet_auth`; the modes `call` and `off` never log in here).
- The settings ask before it goes on (the password goes readable over radio); switching it on or off gives an audit
  line `plain_on` / `plain_off`, on also a notice. A login with it has `method=plain` in its audit line. The `331`
  line says that the password goes in plain text.
- Six digits are tried as a code first, then as the password (counted once for the brake). Every other `PASS` is
  taken as the password: 6–128 characters, else refused without a look-up. The brake (§3.3), the same `530` and the
  who rule (§3.4) hold; a blocked call never logs in; a user DB error refuses (fail closed, with the same hashing
  work as a right password).
- Import never switches it on; from the net only with the step-up (§7).

### 3.4 Who may log in

A code login is refused (same `530`) when:
1. `ip_servers.radio_login_refused(call, cli_sysop=…)` says so (sysop / admin rights, own calls, SECURITY-454);
2. the call has no CLI right `FS` (`rights_manager.is_cli_right`; guests never);
3. the remote lock of the call is on (`UserDB.rights_manager.remote_control_locked`).

A code login counts as the proof of the base call for `/PRIVAT/` and `/UPLOAD/` (like `cli_cmd_share.proven_call`
on AX.25, but by the code, not by the SYS login).

### 3.5 Anonymous

`USER anonymous` or `USER ftp`, only with `ftp_anon_enabled` (off by default). `PASS` is taken and ignored (often an
e-mail address: never logged, never stored). Anonymous sees only `/` (file area), read only, no `/PRIVAT/`, no
`/UPLOAD/`, its own smaller budget (§5). Without `ftp_anon_enabled`: `530 Login incorrect.` as any wrong login.

### 3.6 The PoPT challenge PoPT-H1 (F2, phase 1)

For the PoPT client (§13): no code is typed and nothing heard can be used again.
- After `USER <call>` (not anonymous) the `331` line ends with `PoPT-H1 <nonce>`: 16 random bytes as 32 lower-case
  hex digits, new for every `USER`, good for one `PASS` and at most 120 s. A foreign client reads over the text
  and sends a code as before.
- The PoPT client sends `PASS H1:<32 hex>`: the first 16 bytes (lower-case hex) of
  `HMAC-SHA256(secret, "PoPT-H1|" nonce "|" BASECALL "|" server-ip)`. `secret` is the same secret as for the codes
  (one per base call); `server-ip` is the address the client connected to (the server takes the local address of the control connection, normally `ip.kernel.ip`).
- The server compares in constant time. A wrong or late answer counts like a wrong code (brake §3.3, same `530`,
  audit reason `code` or `code_form`); §3.4 holds the same way. Nothing goes into the step store: the nonce is
  never used twice.
- Without `PoPT-H1` in the `331` line (an older PoPT) the PoPT client computes the RFC 6238 code from the secret
  itself.

## 4. File view

- The FTP tree is a view, no file system path: `/` = `ShareArea(SHARE_ROOT)`, `/PRIVAT/` = `share_private.area(base
  call)`, `/UPLOAD/` = the quarantine folder of the base call. A name from the client is never joined to a path; it
  is only compared with the names of a listing (`ShareArea.cd`, `find_file`), as FS does (KOORDINATION>FILETRANSFER-11).
- `..`, `.`, empty parts, `//`, a leading `/` are path words of the view, resolved in the view; nothing leaves `/`.
- Same filters as FS: no hidden names, no links, no partial files, depth at most `MAX_DEPTH`, at most `MAX_ENTRIES`
  per listing (a longer directory: the first `MAX_ENTRIES` in the area's order; the rest is not listed).
- A switch turned off during a session holds at once: `share_enabled` off (or `ftp_anon_enabled` off for an
  anonymous session) ends the session with `421`; `/PRIVAT/` and `/UPLOAD/` go away with their switches, a
  position inside goes back to `/`.
- `RETR` opens with `ShareOpener` (dir_fd, `O_NOFOLLOW`, same inode as listed; TOCTOU rule of `share_area`).
- `STOR` into `/UPLOAD/` only: the name goes through the FS upload name rule; a taken name gets a suffix as for every
  received file (`name_1.txt`, the `226` names it); the file is written as a partial file and moved when complete (`share_upload` rules, quota per call and in total,
  `share_upload_max_file_kb`); after the upload the sysop gets the FS notice (`notify_waiting`). An upload that
  breaks or goes over a limit leaves no partial file (no resume for `STOR`: `REST` before it is `504`). `APPE`,
  `STOU` refused. `DELE` only of an own upload in `/UPLOAD/` (`share_upload.discard`).
- Charset: names in UTF-8 (`FEAT` lists `UTF8`, RFC 2640); a name that is no valid UTF-8 is refused.

## 5. Limits

| Key (`ft_cfg`) | Default | Meaning |
|---|---|---|
| `ftp_anon_enabled` | `False` | anonymous read only access to `/` |
| `ftp_idle_s` | 300 | idle time of a session (120–3600) |
| `ftp_pasv_ports` | `[]` = control port + 1, + 2 | data ports (1–4, local only) |
| `ftp_call_kb_per_hour` | 256 | bytes a logged-in call may get per hour (all sessions) |
| `ftp_anon_kb_per_hour` | 64 | bytes anonymous may get per hour (all senders together) |
| `ftp_total_kb_per_hour` | 512 | bytes the server sends per hour in all (airtime of the channel) |

| `ftp_plain_enabled` | `False` | the telnet password in plain text besides the codes (§3.7) |
| `ftp_dele_enabled` | `True` | `DELE` of own uploads (§6) |
| `ftp_lan_enabled`, `ftp_lan_bind`, `ftp_lan_port` | `False`, `127.0.0.1`, 0 | the LAN way (§2.1) |
| `ftp_call_up_kb_per_hour` | 128 | bytes a call may upload per hour; counted into the total too |

Plus the FS limits that already exist: `share_max_file_kb` (largest file for `RETR`), `share_gets_per_hour` (`RETR`
per call), the upload limits for `STOR`.

- The hour is a sliding window of the last 60 minutes.
- A `RETR` books the part of the file that fits the budget when it starts; when it ends, what was not sent goes
  back. Two sessions can therefore not both start with the same rest.
- A file bigger than the rest (or than the whole hourly budget) starts with the rest and ends at the budget with
  `426 Budget for this hour reached after … bytes; go on later with REST …`; the client goes on with `REST` later.
  With less than 1 KB left a `RETR` does not start: `450 Budget for this hour used up (… KB left), try again later.`
- `STOR` books the upload budget the same way; an upload that goes past it is dropped (`552`).
- `REST` counts only the rest.

## 6. Commands

| Command | Answer |
|---|---|
| `USER`, `PASS`, `QUIT`, `NOOP` | §3 |
| `SYST` | `215 UNIX Type: L8` |
| `FEAT` | `EPSV`, `PASV`, `SIZE`, `MDTM`, `REST STREAM`, `MLSD`, `UTF8` |
| `OPTS UTF8 ON` | `200` |
| `PWD`, `CWD`, `CDUP` | in the view (§4) |
| `TYPE A`/`I`, `MODE S`, `STRU F` | others `504`. `TYPE A` converts nothing: files go as in `TYPE I` |
| `EPSV`, `EPSV ALL`, `PASV` | §2 |
| `LIST`, `NLST`, `MLSD` | `LIST` in the usual `ls -l` form, sizes and times only, owner and group fixed `popt popt` |
| `SIZE`, `MDTM`, `REST <n>` | RFC 3659; `SIZE` and `REST` count bytes of the file (no conversion in any type); `REST` is for `RETR` only, `STOR` after `REST` gets `504`. `MDTM` and `MLSD modify=` in UTC (`YYYYMMDDHHMMSS`) |
| `RETR` | §4, §5 |
| `STOR` | only in `/UPLOAD/` (§4) |
| `ABOR`, `STAT`, `HELP` | `ABOR` is read as a plain line also during a transfer (the control connection is read on); Telnet IP/Synch bytes before it are skipped. During a transfer: `426` for it, then `226`; without one only `226`. `HELP` before the login lists only the commands before the login |
| `DELE` | only own uploads in `/UPLOAD/` (§4), only with `ftp_dele_enabled` (on by default), at most 20 per session (then `550` and audit `dele_brake`) |
| `PORT`, `EPRT`, `SITE`, `MKD`, `RMD`, `RNFR`, `RNTO`, `APPE`, `STOU`, `ACCT`, `SMNT`, `REIN` | `502` |

Before the login only `USER`, `PASS`, `QUIT`, `NOOP`, `SYST`, `FEAT`, `OPTS`, `HELP` (`530` else). The welcome line is
`220 PoPT FTP: no encryption, everything is readable on radio; PRIVAT means only for your call, not confidential.
Password field: one-time code. Server time <YYYY-MM-DD HH:MM> UTC.` (one line) and no version (F7, F8).

## 7. Security and audit

- Remaining risks on radio, said plainly: without encryption everyone hears the TCP sequence numbers. After a valid
  login a listener can inject segments into the control connection (`RETR` from `/PRIVAT/`, `STOR` into
  `/UPLOAD/`); the one-time code protects the login, not the session (Telnet has the same risk,
  `SERVER_NETROM_IP.md` §6). Contents of `/PRIVAT/` are not confidential on radio (the welcome line says so, and so
  does `CWD /PRIVAT`). Writing therefore stays in the quarantine `/UPLOAD/`: nothing written over FTP is released or
  run without the sysop. `DELE` there (F6) can be misused by such an injection to delete the own uploads of that
  session's call - never those of other calls (see §12 F6).
- Rules of `SERVER_NETROM_IP.md` §6 apply in full: bind only on `ip.kernel.ip`, `peer_allowed` and the gate before
  any byte, never local, no protect list, every report through `ip_servers.report(..., via='netrom_ip')`.
- Audit (`get_security().audit('ftp', action, call, ip, …)`): `login` (call or `anonymous`), `login_refused`
  (reason: `code`, `code_form`, `no_secret`, `code_reuse`, `brake`, `who`, `store`, `share_off`, `anon_off` – the reason only in the audit, never to the
  client), `retr` (path in the view, size), `stor` (name, size), `dele` (name), `code_reuse` (also a notice), `data_foreign` (also a notice), `budget`, `budget_up`.
- `ftp_code_secret` is a key of `leaks.redact` (DEV-Security / DEV-UserDB), so it never reaches a log line, also not
  in a logged dict.
- No password, code, secret or `PASS` text in any log or audit line.
- Config import (B-0578, built): `ftp_anon_enabled` joins `IMPORT_NEVER_SWITCHED_ON['ft_cfg']` (a file may only
  switch it off); `ftp_pasv_ports` joins `IMPORT_LOCAL_PATHS['ft_cfg']` (ports of this computer, as the server
  ports); the code secrets are never part of an export. Net admin: `ftp_anon_enabled` and `ftp_pasv_ports` join
  `NET_EXTRA_FIELDS['ft_cfg']` (step-up and notice), `ftp_anon_enabled` joins `CLOSE_ALWAYS`, `ftp_pasv_ports`
  joins `CLOSE_SUBSET` (fewer ports are free); the limits are free.
- F1 / F5 / F6 (B-0580, built): `ftp_plain_enabled` and `ftp_lan_enabled` join `IMPORT_NEVER_SWITCHED_ON`,
  `ftp_lan_bind` and `ftp_lan_port` join `IMPORT_LOCAL_PATHS`; from the net `ftp_plain_enabled`,
  `ftp_dele_enabled`, `ftp_lan_enabled`, `ftp_lan_bind`, `ftp_lan_port` need the step-up (`NET_EXTRA_FIELDS`),
  the three switches may always go off (`CLOSE_ALWAYS`).

## 8. Status and GUI

- FT manager tab "File area": one line `FTP over NET/ROM IP: off / waiting / listening (port …)`, the server time in
  UTC (with a warning when the clock is not synchronised, §3.3) and the sessions now (call or `anonymous`, bytes
  this hour), without addresses in a remote snapshot. Source: `FtpServer.state()`.
- Settings › File transfer: `ftp_anon_enabled`, the budgets, idle time, with the radio warning. The server switch
  and port stay in Routing › Configuration › IP (as the other second listeners).
- User DB entry (local GUI only): "FTP code: make / show once / delete" (§3.2).

## 9. Error handling

- A session thread error closes that session (`421`), never the listener; logged with traceback.
- A broken data connection during `RETR`: `426`, the bytes sent count to the budget; the client may resume with
  `REST`.
- `popt0` gone: the listeners go to `waiting` (helper), open sessions end.

## 10. Tests

1. Auth: RFC 6238 Appendix B vectors (SHA1, 8 digits there, then 6), drift ±1 step, replay of the same step refused,
   older step refused, brake after 3, same answer and delay for every refusal, non-digit `PASS` not looked up.
2. Who: sysop, admin, own call, without `FS`, remote lock, guest – each `530`; counter-check a normal user logs in.
3. View: no way out of `/` (`..`, `/../`, encoded names, a symlink and a hard link in the area, a swap between
   `LIST` and `RETR`), `/PRIVAT/` only of the own base call, anonymous without `/PRIVAT/` and `/UPLOAD/`.
4. Data: `PORT`/`EPRT` refused, a data connection from another address closed, no `EPSV` waiting – closed,
   `PASV` names only `ip.kernel.ip`.
5. Limits: budget per call, anonymous and total; `share_max_file_kb`; `REST` counts the rest; idle after the send
   queue is empty.
6. Upload: only `/UPLOAD/`, quota, existing name, partial file not listed, sysop notice.
7. Config: off by default, import never switches `ftp_anon_enabled` on, net admin needs step-up.
8. PRIO 147: `LIST` of a folder with 5000 pseudo entries (only the first `MAX_ENTRIES`, time limit), many calls in
   the replay store.
9. PRIO 146: a real login and `RETR` over the IPoAX25 test setup (TEST02/03, never TEST01 or the live net).

Every fix-test pair with a counter-check (the test red without the fix).

## 11. Interfaces to others

| Who | What |
|---|---|
| DEV-Core | `'ftp'` in `SERVER_NAMES`, the import rule for it, the data listeners as `SecondListener` (or a helper `extra_ports`), status line |
| DEV-Rechte / UserDB | field for the code secret per base call (local only, never exported, never in a snapshot); `radio_login_refused` as for the others |
| DEV-Security | review of §3 and §7; audit names; ban path |
| DEV-GUI-2 | settings, the status line, the code dialog in the user DB |
| Testwache | §10, PRIO 146 setup |

## 12. Decisions

Decided (KOORDINATION, 2026-12-28):
- F2: the HMAC challenge comes in phase 1 together with the PoPT client (KOORDINATION 2026-12-28, PRIO 148;
  replaces "phase 2"); one-time codes stay for foreign clients (§3.6).
- F3: the secret lives in a user DB field of the base call; DEV-UserDB builds it, DEV-Rechte checks the rights
  (field description sent: `ftp_code_secret`, `ftp_code_set`, reader `ftp_code_secret_of(base) -> bytes | None`).
- F3 facade (built, `ax25/ax25_ft/ftp/ftp_ui_port.py`): `userdb.ftp_code_make(call)` -> `{call, secret}` once
  (`secret_result`), `userdb.ftp_code_delete(call)`, `userdb.ftp_code_state(call)` -> `{call, set, ready}`; admin,
  local_only. R80 (SECURITY>KOORDINATION-781): open for a remote admin - `state` holds no secret (no
  `secret_result`), `delete` needs the step-up (`STEP_UP`), `make` runs from the net only with a granted reveal
  (`secret_gate.open_gate`: TLS / loopback / `secrets_plain`, step-up, brake, audit), is refused before anything is
  made (`SECRET_REFUSED`) and needs the step-up like the passwords (`STEP_UP`, while `gui.step_up` is on); the secret goes once to that admin (`job_done` `secret=True`),
  never into an audit line or a log. The audit line names the actor (`core.ui_port.actor`: `MD1ADM (admin)` for a remote admin). Until the user DB has `ftp_code_make` / `ftp_code_delete` /
  `ftp_code_secret_of` the commands answer `ftp_code_not_ready`.
- F4: the PACSAT store comes in phase 2 as `/PACSAT/`, read only.
- F6: `DELE` of own uploads in `/UPLOAD/` stays in phase 1, with an audit line; besides a switch
  `ftp_dele_enabled` (on by default) and at most 20 `DELE` per session. DEV-Plan-Protokoll withdrew M1 (c).
- F1 (the user): one-time codes (RFC 6238, standard library only), and besides a plain option with the telnet
  password - off by default, own switch, a clear warning when it goes on, an audit line, the brake (§3.7).
- F5 (the user): three ways - IP over AX.25, NET/ROM IP and the home network, each with its own switch, off by
  default, listed by the security system like the other services; the LAN takes the same login (§2.1).
- F7: no HOTP. ±1 step; the welcome line shows the server time in UTC; a clock plainly wrong (before the build
  year) gives a log line.
- F8: the folder stays `PRIVAT`; the welcome line, `CWD /PRIVAT`, the help and this document say that nothing is
  encrypted on radio and PRIVAT means only for your call, not confidential.

Open (with the user):
- F9: foreign FTP servers from the PoPT client: anonymous only (proposal), or a plain password over radio with a
  warning?
- F10: client GUI as a dialog from the "Active" tab (proposal), or a tab of its own?
- F11: uploads from the remote GUI: only files of the core computer's FT send folder (proposal), or none?

Notes of the build: the fetches per hour (`share_gets_per_hour`) are counted by FTP on its own, not together with
FS; the replay store is a file (§3.3), and after a start no code is taken for about 60 s (`START_STEPS`).
Review DEV-Plan-Protokoll 2026-12-28 (`REVIEW_PRIO145_FTP.md`): M2, M3, M4 (a, b), S1–S13, K1–K5 and both NITs
taken over; M1 (a, b) taken over, M1 (c) withdrawn (F6 above); M4 (c) is F7 (no HOTP).

## 13. PoPT FTP client (PRIO 148)

Sketch: `SKIZZE_PRIO148_FTP_CLIENT.md` (KOORDINATION notes). Built: the server side of §3.6, the client core
`ax25/ax25_ft/ftp/ftp_client.py`, the key ring `ftp_peers.py`, the core's session `ftp_client_session.py`, the
facade `ftp_client_ui_port.py` and the window `gui/ft/ftp_client_win.py`. Tests: `tests/test_ft_ftp_client_r75.py`
(against the PoPT server and a foreign peer of the standard library), `tests/test_ft_ftp_client_session_p148.py`
(key ring, session, F9, facade rules), `tests/test_gui_ft_ftp_client_p148.py` (window). The client ports of §13.2
are DEV-Core's (CORE-5).

### 13.1 How both ways arrive

NET/ROM (IP in PID 0xCF) and IP over AX.25 (PID 0xCC on an AX.25 port) both go through PoPT's `IpRouter`. A
route to `KERNEL` hands them over the TUN `popt0` to the host's TCP stack. The server (§2) therefore serves both
without code of its own, and rule 4 (`SERVER_NETROM_IP.md` §4) holds for both. Outgoing, the client uses a normal
host socket; the host needs a route into the radio net over `popt0` (with a `/32` host side for example
`ip route add 192.0.2.0/24 dev popt0`, a point for the setup check of DEV-Core), and PoPT's router sends the
datagram over NET/ROM or AX.25 as its own route says.

### 13.2 Client ports (DEV-Core, built: CORE-5)

While a server is on, rule 4 passes TCP to `kernel.ip` only to listening server ports, so the answers to a client
socket on a free port are dropped (`kernel_port_shut`). DEV-Core's `ip_servers.client_port(owner, remote_ip,
remote_port)` (CORE>FILETRANSFER-4) reserves a port of `CLIENT_PORTS` (30400-30415) and lets TCP pass to it only
from exactly that `remote_ip:remote_port`, on both ways; `release()` gives it back (a forgotten one after 6 h). The
client binds control and data connections to `kernel.ip:<reserved port>`; without the helper it takes a free port
and its status says that it works only while no server is on.

- The ports are few and fixed, so the connection before on the same port often still sits in TIME_WAIT: every
  socket bound to one sets `SO_REUSEADDR` (`set_listen_reuse`, Windows `SO_EXCLUSIVEADDRUSE`). When the whole
  address pair is still in TIME_WAIT (the server lends its data ports from a small range; `EADDRNOTAVAIL` /
  `EADDRINUSE`), the client keeps that port aside, takes the next one (at most `PORT_TRIES` = 4) and then gives the
  spoiled ones back.
- IP over AX.25 has its own switch per server (`routing.ip.servers[name]['ax25']`, for `ftp` off by default);
  rule 4 drops the way with `kernel_way_off`, and the data ports follow their owner's switch.

### 13.3 Client

- Runs in the core (one thread per session), the GUI uses facade commands; one control connection per remote
  station (§3.3), one transfer at a time; passive only (`EPSV`, else `PASV` with the address of the control
  connection only, never the one named - no bounce).
- Login: with a stored secret `PoPT-H1` (§3.6) only. A server without the challenge gets no `PASS` at all
  (`ftp_no_challenge`): a false server on the channel could strip H1, take the code and use it at the real one
  within the step (SECURITY>FILETRANSFER-33 SOLL 1). Only a per-peer setting, off by default ("peer without the
  PoPT challenge: send a one-time code", `code_without_challenge`), sends the RFC 6238 code. Without a secret:
  anonymous.
- For the GUI (PRIO 148, SECURITY>FILETRANSFER-33 KANN 3): a default `max_kb` (the FT receive limit) and a free
  disk check before `RETR`; MLSD names shown without control or bidi characters.
- Replies over several lines (RFC 959 §4.2), lines at most 2048 bytes; no line break ever goes into a command.
- `REST` is sent right before `RETR`, after the data connection (RFC 3659 §5.3); a server that refuses it gets
  the whole file again (the old `.part` is dropped, never continued wrongly).
- `ABOR` is followed by `NOOP`, and the replies are read up to its `200`: the control connection stays in step
  whether the transfer was running (`426`, `226`), had just ended (`226`, `226`) or none was there (`226`). The
  server answers other commands sent during a transfer after it (it takes only `ABOR`/`QUIT` from the line).
- Remote names become local names of `[A-Za-z0-9._-]` only, without a folder part or a leading dot; an existing
  name is never overwritten (`name_1`).
- `LIST`/`MLSD`, `CWD`, `RETR` with `REST` (resume of a `.part` file in the FT receive folder; `426` of the budget
  keeps it), `STOR` into `/UPLOAD/`, `ABOR`, `QUIT`. Own limits: largest file, stall 180 s, small buffers.
- Upload: the file is opened once with `O_NOFOLLOW` and only that open file is sent (`fstat` regular, else
  `ftp_not_regular`): a name swapped for a link between the check and the open sends nothing
  (SECURITY>FILETRANSFER-35 KANN 1). A `.part` that is a link is dropped, never continued (RECHTE SOLL 3).

### 13.4 Key ring and ways (F9)

- `ftp_client_peers.json` in the data folder (0600, atomic, `O_NOFOLLOW`), at most 50 peers: name, IPv4 address,
  port, own login call (base call, empty = anonymous), secret (Base32, 10-64 bytes), `code_without_challenge`.
  Local only: never exported, never in an answer (`public()` gives only `secret_set`), never logged. A new
  address or call drops the secret.
- Way of a peer: `lan` only for a private source address that is not a NET/ROM IP peer
  (`ip_servers.is_netrom_ip_peer`), everything else and every error `radio` (fail closed).
- Login: with a secret PoPT-H1 (§13.3); without one anonymous. User and password (a foreign server in the home
  network) only on the `lan` way: on `radio` the session refuses before any socket (`plain_radio`), and the
  client itself has `password_allowed` as a second lock. Password and secret together are refused (`both`).

### 13.5 Session and facade

- One session in the core (`ftp_client_session.SESSION`), one job at a time in a worker thread; phases off,
  connecting, ready, busy. A `421` or a broken line drops the client.
- Downloads go to the FT receive folder (`rx_root`) with the FT limits `rx_max_size_kb` and `rx_min_free_mb`
  (`ftp_disk_full` before `RETR`). Remote names: base names only (no `/`, `\`, `.`, `..`).
- Uploads: `ft.ftp_put` takes a name of the FT send folder `CFG_data_path/ft_send` only (F11; regular files, no
  links or dot files, at most 500, `realpath` still in the folder); `ft.ftp_put_path` (any local path) is CORE_ONLY.
- Facade `ft.ftp_*`, all role admin and `local_only`. Rights classes (RECHTE>FILETRANSFER-4):

| Name | Class |
|---|---|
| `ft.ftp_peers`, `ft.ftp_state`, `ft.ftp_send_files` | query, admin (a remote admin may, N172) |
| `ft.ftp_connect`, `ft.ftp_close`, `ft.ftp_abort`, `ft.ftp_cwd`, `ft.ftp_get`, `ft.ftp_put`, `ft.ftp_delete`, `ft.ftp_peer_delete` | command, admin |
| `ft.ftp_peer_set`, `ft.ftp_key_set`, `ft.ftp_key_delete`, `ft.ftp_put_path` | command, CORE_ONLY (the core's target, the secret, any local path) |

- `ft.ftp_connect` with a password from a net client is refused unless the client's connection may carry a secret
  (`rec.plain` of PRIO 137: TLS, loopback or the local switch N201, re-read at each call; `ft_ftpc_err_plain_net`,
  N199, SECURITY>FILETRANSFER-35 SOLL 1 / -36). The argument `password` is masked in every audit line. The peer
  setting is called `without_challenge` in the facade (a bool, no secret; no name the secret guards flag). `ft.ftp_cwd` and `ft.ftp_send_files`
  are in `net_admin.SAFE_REMOTE`: the path is a folder of the peer; the list has names and sizes of the send folder
  only. Errors come as `JobFailed('ft_ftpc_err_<key>')`, the GUI translates them.

### 13.6 Window (F10)

- `gui/ft/ftp_client_win.py`, opened with "FTP client …" at the top of the FT manager's "Active" tab, once (a
  second click raises it), closed with the manager. 900×560, fits 1280×720 without scrolling.
- Peer list, connect/close, login kind, password field (only for a `lan` peer without a secret), folder and up,
  list (name, size, time; names without control or bidi characters), get, resume, put, delete, abort, progress,
  result. It asks `ft.ftp_state` once a second.
- "Peers …" edits the key ring in the local GUI; a remote GUI shows it read-only with the hint that only the
  core's computer may change it. Turning on `code_without_challenge` warns first (KANN 1).
- Put in a remote GUI: a pick list of the FT send folder (`ft.ftp_send_files`), never a path of the GUI computer.

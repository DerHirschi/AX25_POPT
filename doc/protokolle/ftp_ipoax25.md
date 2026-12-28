# PoPT FTP server over IP over AX.25 / NET/ROM (PRIO 145)

| | |
|---|---|
| Status | **draft, phase 1 built in R75 (off, not reachable yet)** on `fix/filetransfer-r75-145`: everything that does not wait for F1 / F5 (§12). Not reachable until DEV-Core adds the server name `ftp`, `ip_servers.DataListener` and the tasker hook (§11); no code login until DEV-UserDB has the secret field. Read by Security and Testwache pending |
| Version | – (FTP, RFC 959 / 2428 / 3659 subset; login by RFC 6238 one-time codes; no PoPT-own wire format) |
| Owner | DEV-FileTransfer (server, file view, login); DEV-Core (IP helper `ip_servers`, router rule, server name); DEV-Rechte / UserDB owner (the code secret per call); DEV-GUI-2 (settings page, secret shown once) |
| Code | `ax25/ax25_ft/ftp/ftp_server.py` (listener, one thread per session), `ftp_session.py` (pure command state machine), `ftp_view.py` (virtual tree over `share_area` / `share_upload` / `share_private`), `ftp_auth.py` (RFC 6238 codes, replay store, brake), `ftp_limits.py` (budgets), `cfg/ft_cfg.py` and `cfg/schema/ft.py` (`ftp_*` keys), `cfg/cfg_transfer.py` / `core/ui_port/net_admin.py` (import and net rules, §7) |
| Layer | TCP over IPv4 over NET/ROM (PID 0x0C) and AX.25 (PID 0xCC), host TCP stack via the TUN `popt0` (`SERVER_NETROM_IP.md`) |
| Reference | RFC 959 (FTP), RFC 2428 (EPSV), RFC 3659 (SIZE, MDTM, REST STREAM, MLSD), RFC 2640 (UTF8), RFC 6238 / RFC 4226 (TOTP / HOTP), RFC 2577 (FTP security considerations) |
| Tests | `tests/test_ft_ftp_auth_r75.py` (RFC 6238 Appendix B vectors, replay, brake), `tests/test_ft_ftp_view_r75.py` (tree, budgets), `tests/test_ft_ftp_session_r75.py` (no sockets), `tests/test_ft_ftp_server_r75.py` (real sockets on 127.0.0.1, `ftplib` as the client, false listeners), `tests/test_ft_share_switches_r73.py` (import / net rules); later the PRIO 146 test setup for the real IPoAX25 path |

Placeholders: own IP `10.0.0.1/24`, host side of the TUN `10.0.0.2/32`, calls `MD1ABC`, `MD2DEF`, ports from 10093.

## Kurzfassung (Deutsch)

PoPT bietet den Dateibereich (FS) auf Wunsch auch per FTP an, aber nur über IP über AX.25 bzw. NET/ROM, als
zweiter Listener auf der Host-Seite von `popt0`, genau wie Telnet, POP3 und die BBS-Webseite (PRIO 105).

- Ab Werk aus. Der Schalter `ftp` steht bei den Servern über NET/ROM-IP. Anonym ist ein eigener Schalter, ab Werk
  aus, und nur lesend im öffentlichen Bereich.
- Kein Klartext-Passwort über Funk: Das Passwort-Feld des FTP-Programms nimmt nur einen **Einmal-Code**, also 6
  Ziffern aus einer Authenticator-App nach RFC 6238. Das Geheimnis dazu legt nur der Sysop am Kern-Rechner an; es
  geht nie über Funk. Jeder Code gilt nur einmal. Ein mitgehörter Code nützt also nichts.
- Ein Code-Login gilt als Nachweis des Rufzeichens. Damit gibt es `PRIVAT/` des eigenen Rufzeichens und den
  Upload in die Quarantäne (wenn eingeschaltet). Kein Sysop- oder Admin-Login über Funk; Freigeben und Löschen
  bleiben bei FS bzw. der GUI.
- Grenzen: dieselben wie FS (Dateigröße, Abrufe pro Stunde) plus ein Budget an Bytes pro Stunde (Luftzeit), eine
  Datenverbindung zur Zeit, nur passiv (EPSV/PASV), nie aktiv (PORT), keine Pfade vom Gegenüber.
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
`MKD`, `RMD`), `DELE` outside `/UPLOAD/`, release of uploads (stays FS `RELEASE` / GUI), active mode, TLS (no encryption on radio, N184), a
listener on the LAN or loopback (§12 F5), a PoPT FTP client.

## 2. Transport

- Control listener: `ip_servers.SecondListener('ftp', …)`, bound only on `ip.kernel.ip`, port from
  `routing.ip.servers['ftp'].port` (DEV-Core adds `'ftp'` to `SERVER_NAMES`; import rule as the other servers:
  switch file AND local, port always local).
- Data listener: passive only. A small fixed range `ftp_pasv_ports` (default: control port + 1 and + 2, at most 4,
  local only). Each data port is its own `SecondListener('ftp.data.<n>', …)`, so it is in
  `ip_servers.listening_ports()` and the router rule (`SERVER_NETROM_IP.md` §4) passes it without a new rule.
- A data port takes a connection only while a session waits for it (`EPSV`/`PASV` sent, at most 60 s) and only
  from the control connection's peer address (RFC 2577 "port stealing"); anything else is closed at once and
  counted (`ftp_data_foreign`).
- `EPSV` (RFC 2428) is the main form: `229 Entering Extended Passive Mode (|||10094|)`. `PASV` answers with
  `ip.kernel.ip` (never another address). `PORT` and `EPRT` are refused with `502` (no bounce, no outgoing
  connection from PoPT, RFC 2577).
- `ConnGate`: FTP needs control + data from one sender. The control listener keeps the default gate (2 sessions at
  once, 1 per sender, 6 per minute); data connections are counted per session (1 at a time), not by the gate.
- Radio tuning: `SO_SNDBUF` small (8 KiB) so `ABOR` and the budget react quickly; the idle clock starts only when
  `ip_servers.unsent_bytes()` is 0 (BBS>CORE-19); idle timeout `ftp_idle_s` (default 300, at least 120); a `RETR`
  that makes no progress for 180 s is closed. MSS 196 (MTU 236): about 50–80 B/s at 1200 Bd, a 100 KB file needs
  about 25 minutes. `REST STREAM` (resume) is part of phase 1 for that reason.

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
- Race: a listener who hears `PASS 123456` and is faster at the server than the user could log in once with it. On
  a shared channel the user's frame reaches the server first in nearly all cases; the user then sees
  `530` and knows. PoPT notifies the sysop of a second use of an already used step (`ftp_code_reuse`, audit). The
  challenge variant (§3.1) closes the race; F2.
- Brake: 3 wrong codes for a call within 15 minutes stop code logins of that call for 15 minutes (all senders);
  6 wrong codes from one sender within an hour lead to the security system's normal ban path
  (`ip_servers.report(..., via='netrom_ip')`). The code space is 10^6 and three steps are valid at once; with the brake
  an online guess has about 10^-5 per 15 minutes.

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

Plus the FS limits that already exist: `share_max_file_kb` (largest file for `RETR`), `share_gets_per_hour` (`RETR`
per call), the upload limits for `STOR`. A `RETR` whose file does not fit the remaining budget is refused before it
starts (`452 Budget for this hour used up (… KB left)`); a running one is not cut. `REST` counts only the rest.

## 6. Commands

| Command | Answer |
|---|---|
| `USER`, `PASS`, `QUIT`, `NOOP` | §3 |
| `SYST` | `215 UNIX Type: L8` |
| `FEAT` | `EPSV`, `PASV`, `SIZE`, `MDTM`, `REST STREAM`, `MLSD`, `UTF8` |
| `OPTS UTF8 ON` | `200` |
| `PWD`, `CWD`, `CDUP` | in the view (§4) |
| `TYPE A`/`I`, `MODE S`, `STRU F` | others `504` |
| `EPSV`, `PASV` | §2 |
| `LIST`, `NLST`, `MLSD` | `LIST` in the usual `ls -l` form, sizes and times only |
| `SIZE`, `MDTM`, `REST <n>` | RFC 3659 |
| `RETR` | §4, §5 |
| `STOR` | only in `/UPLOAD/` (§4) |
| `ABOR`, `STAT`, `HELP` | |
| `DELE` | only in `/UPLOAD/` (§4) |
| `PORT`, `EPRT`, `SITE`, `MKD`, `RMD`, `RNFR`, `RNTO`, `APPE`, `STOU`, `ACCT`, `SMNT`, `REIN` | `502` |

Before the login only `USER`, `PASS`, `QUIT`, `NOOP`, `SYST`, `FEAT`, `OPTS`, `HELP` (`530` else). The welcome line is
`220 PoPT FTP over radio: no encryption, readable by anyone. Password field: one-time code.` and no version.

## 7. Security and audit

- Rules of `SERVER_NETROM_IP.md` §6 apply in full: bind only on `ip.kernel.ip`, `peer_allowed` and the gate before
  any byte, never local, no protect list, every report through `ip_servers.report(..., via='netrom_ip')`.
- Audit (`get_security().audit('ftp', action, call, ip, …)`): `login` (call or `anonymous`), `login_refused`
  (reason: `code`, `code_form`, `no_secret`, `code_reuse`, `brake`, `who`, `share_off`, `anon_off` – the reason only in the audit, never to the
  client), `retr` (path in the view, size), `stor` (name, size), `dele` (name), `code_reuse` (also a notice), `data_foreign`, `budget`.
- No password, code, secret or `PASS` text in any log or audit line.
- Config import (B-0578, built): `ftp_anon_enabled` joins `IMPORT_NEVER_SWITCHED_ON['ft_cfg']` (a file may only
  switch it off); `ftp_pasv_ports` joins `IMPORT_LOCAL_PATHS['ft_cfg']` (ports of this computer, as the server
  ports); the code secrets are never part of an export. Net admin: `ftp_anon_enabled` and `ftp_pasv_ports` join
  `NET_EXTRA_FIELDS['ft_cfg']` (step-up and notice), `ftp_anon_enabled` joins `CLOSE_ALWAYS`, `ftp_pasv_ports`
  joins `CLOSE_SUBSET` (fewer ports are free); the limits are free.

## 8. Status and GUI

- FT manager tab "File area": one line `FTP over NET/ROM IP: off / waiting / listening (port …)` and the sessions now
  (call or `anonymous`, bytes this hour), without addresses in a remote snapshot.
- Settings › File transfer: `ftp_anon_enabled`, the budgets, idle time, with the radio warning. The server switch
  and port stay in Routing › Configuration › IP (as the other second listeners).
- User DB entry (local GUI only): "FTP code: make / show once / delete" (§3.2).

## 9. Error handling

- A session thread error closes that session (`421`), never the listener; logged with traceback.
- A broken data connection during `RETR`: `426`, the bytes sent count to the budget; the client may resume with
  `REST`.
- `popt0` gone: the listeners go to `waiting` (helper), open sessions end.

## 10. Tests (planned)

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
- F2: the HMAC challenge comes in phase 2, with a later PoPT FTP client - not now.
- F3: the secret lives in a user DB field of the base call; DEV-UserDB builds it, DEV-Rechte checks the rights
  (field description sent: `ftp_code_secret`, `ftp_code_set`, reader `ftp_code_secret_of(base) -> bytes | None`).
- F4: the PACSAT store comes in phase 2 as `/PACSAT/`, read only.
- F6: `DELE` of own uploads in `/UPLOAD/` is part of phase 1 (built).

Open (with the user):
- F1: one-time codes (RFC 6238) as the only login (proposal; built so) - or something besides?
- F5: only the radio listener (proposal; built so) - or also a LAN listener (then with the same code login)?

Notes of the build: the fetches per hour (`share_gets_per_hour`) are counted by FTP on its own, not together with
FS; the replay store is in memory, so after a start no code is taken for about 60 s (§3.3, `START_STEPS`).

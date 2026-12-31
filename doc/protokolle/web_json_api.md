# PoPT web JSON API (BBS-Web)

| | |
|---|---|
| Status | draft, reviewed by DEV-Web (WEB>DOKU-1/-2) – text DEV-Doku; additions DEV-Web (WEB>DOKU-3, Appendix A, merged) |
| Version | no version on the wire (see 7) – document 2026-12-22, code feature/web on ai-dev r24; Appendix A: feature/web-mail, appendix A checked against feature/web-mail 380ae25c |
| Owner | DEV-Web |
| Code | `web/server.py` (`WebListener`, `WebHandler`), `web/app.py` (routing, response format), `web/api_bbs.py` (routes), `web/api_conv.py` + `web/conv_hub.py` (converse), `web/api_map.py` (APRS map), `web/api_mail.py` (web mail, Appendix A), `web/session.py`, `web/auth.py`, `web/register.py`, `web/security_hook.py`, `web/service.py`, `cfg/web_cfg.py`, `bbs/bbs_web_facade.py`, `bbs/bbs_web_notify.py`; system web (section 1): `web/api_sys.py`, `web/sys_auth.py`, `web/sys_facade.py`, `web/sys_actions.py`, `web/sys_actions_bbs.py`, `web/sys_actions_sec.py`, `web/sys_actions_local.py`, `web/sysop_accounts.py` (local GUI accounts tab) |
| Layer | HTTP/1.1 over TCP (optional TLS), JSON bodies in UTF-8 |
| Tests | `tests/test_web_*` |

## Kurzfassung (Deutsch)

Das BBS-Web lässt Benutzer der PoPT-Mailbox ihre persönlichen Nachrichten und Bulletins im Browser lesen.
Der Server läuft im PoPT-Prozess, ist ab Werk aus und hört nur auf 127.0.0.1. Ein Konto entsteht per
Funkbestätigung: Im Browser registrieren, dann über Funk in der Mailbox `WEBCODE <code>` eingeben. Daten gehen nur
als JSON hinaus, Sitzungen laufen über ein Cookie mit CSRF-Token, alle Zugriffe gehen durch das
PoPT-Sicherheitssystem. Außerhalb von Loopback nur mit TLS, hinter einem vertrauten Proxy oder mit ausdrücklicher
lokaler Freigabe. Das System-Web (Sysop) ist gebaut (ab Werk nur dieser Rechner; aus dem Netz nur mit dem lokalen
Schalter `web.sys.net`, mit TLS oder hinter einem Proxy mit TLS; Aktionen, Befehle und Einstellungen hinter dem
Schalter `web.sys.sys_actions`, ab Werk aus) und hier nur kurz beschrieben. Zu FBB, TNN oder BPQ gibt es keine Kompatibilität.

Zusätzlich gibt es zwei Teile, die der Sysop einzeln einschaltet (ab Werk aus): Converse über die Webseite
(nur Konten `full`) und eine APRS-Karte mit den Stationen, die PoPT gehört hat. Ebenfalls gebaut (Anhang A): Mail
im Browser schreiben, als gelesen markieren und löschen, Kartenkacheln und die Spur einer Station auf der Karte.

## 1. Purpose

Read the PoPT mailbox (personal mail and bulletins) and manage the BBS-Web account and password from a browser.
Optional, each behind its own switch: take part in the converse (2.5), view an APRS map (2.6) and write mail
(Appendix A).
Peers: a browser running the static pages shipped with PoPT, and PoPT itself. The API is not a public interface;
it belongs to the pages of the same PoPT version.

- Server: HTTP/1.1 inside the PoPT process, Python standard library only, one listener per area.
- Default: off (`web.bbs.enabled = False`), loopback only (127.0.0.1, default port 10081).
- Pages are static files (`web/static/`); data comes only as JSON and the browser inserts it with
  `textContent`, never as HTML.
- Every connection and request passes the PoPT security system (`web/security_hook.py`, services `web_bbs`,
  `web_sys`).
- System web for the sysop (`web/service.py` `SYS_AVAILABLE = True`; 89e674737, PRIO 100 W1-W3): its own area
  `sys` with own listener, login and cookie (`cfg/web_cfg.py`: default off, 127.0.0.1, port 10082, idle 15 min).
  From the network only with `web.sys.net` (PRIO 100 W3-2: `off` default = loopback only, `home` = private sources
  only, `public` = every source; set only at the core's computer, net_admin CORE_ONLY, an import keeps the local
  value). Then the bind host, `allowed_hosts` and (W3-3) `behind_proxy` count; with the switch off the listener
  ignores them and they stay in the config. TLS (W3-1: own files or those of the remote GUI listener): cookie
  `__Host-`/Secure, an admin sees host names and addresses unmasked. Without TLS outside loopback: red warning
  (settings page, login page), never a secret (the bridge's `clear_net`), with `public` a log warning per
  connection and the audit line `sysweb_plain_public` per login from a public source. Behind a proxy (W3-3): only a
  trusted proxy of `web_sys` may connect (else `not_proxy`), every request must say https (exactly `https` in
  every `X-Forwarded-Proto` / `Forwarded` `proto=`, else 403 `proxy_plain`), `home` checks the client IP behind
  the proxy (403 `source`); without `behind_proxy` proxy headers are 400 (SECURITY>WEB-15). Login with the GUI role and
  `gui_pw_hash` of the user DB entry, never with a BBS web password (`web/sys_auth.py`); views of ports,
  connections, MH, accounts, security, rules, rights, log and BBS (`web/api_sys.py`, `web/sys_facade.py`; no
  addresses in plain text). Actions (`POST /api/act/<name>`, `web/sys_actions*.py`: e.g. `bbs_hold_release`,
  `bbs_mail_trash`, `sec_unban`, `rule_off`, `web_account_down`, `login_unlock`) only with the local switch
  `web.sys.sys_actions` (default off), from loopback or with `web.sys.net` on (ActionGate check 2), with audit,
  some with a fresh password (`/api/sudo`). The bridge to the facade of the remote GUI (`web/sys_bridge.py`,
  W1/W2): views (`/api/ui/query`), the command catalog of the login (`/api/ui/commands`, `web/sys_cmds.py`:
  `names_for('net', role)` minus the interactive streams, `cfg.*` and `wizard.*`), row actions with fingerprint
  (`web/sys_views/areas.py` `row_act`), the settings forms of every schema area (`web/sys_forms.py`: what net_admin
  lets the remote GUI write; secrets, `***`, local switches and CORE_ONLY fixed; `base_version` 409), step-up as the
  remote GUI. Not described further here.

## 2. Frame format

### 2.1 Requests

| Item | Rule | On violation |
|---|---|---|
| Methods | GET, HEAD, POST, DELETE (`server.py` `METHODS`) | other method on a known route 405; unknown method 400/405 |
| Head size | at most `max_head` bytes (default 8192); empty lines before the request line are skipped | 431 |
| Single headers | Host, Content-Length, Transfer-Encoding, X-Forwarded-For, Cookie, X-CSRF, Origin at most once (`SINGLE_HEADERS`) | 400 |
| Body | only with `Content-Length` (at most 9 digits), at most `max_body` bytes (default 65536) | 411 / 413 |
| Transfer-Encoding | not supported (also when empty) | 501 |
| Body content | JSON in UTF-8, top level an object; anything else counts as "no body" | – |
| Host | only `127.0.0.1:<port>`, `localhost:<port>`, `[::1]:<port>`, the listener address and `allowed_hosts` (protection against DNS rebinding, `_make_allowed_hosts`) | 400 |
| Query | at most 10 fields | whole query ignored (defaults, e.g. `box=P`) |
| JSON text fields | strings only, valid UTF-8 without lone surrogates, at most 128 characters per field (`api_bbs.py` `MAX_FIELD`, `_field`) | counts as empty |

### 2.2 Responses

- `Content-Type: application/json; charset=utf-8`, compact, non-ASCII kept (`ensure_ascii=False`).
- API responses: `Cache-Control: no-store`; gzip only if the client accepts it.
- Security headers on every response: `Content-Security-Policy` (`default-src 'self'`, no inline script),
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`,
  Cross-Origin-Opener-Policy and Cross-Origin-Resource-Policy same-origin, `Permissions-Policy`; with TLS also
  HSTS (1 year).
- Errors: `{"error": <HTTP status>}`, for some 400 answers with `"key": "<reason>"` (`app.py` `error_response`).

### 2.3 Session, cookie, CSRF

- Cookie `popt_bbs` (with TLS `__Host-popt_bbs`), attributes `Path=/; HttpOnly; SameSite=Strict`, with TLS
  also `Secure`. The value is a random token; the server keeps only its SHA-256 hash, in memory
  (`web/session.py`).
- Anonymous session: `GET /api/session` creates one and returns the CSRF token. Login and registration need it.
  At most 256 anonymous sessions in total and 8 per IP (IPv6 per /64); a flood only displaces the flooder's own
  sessions.
- Login rotates the token (against session fixation).
- Logged-in sessions: at most 1000; end after `idle_minutes` idle (BBS default 60) or `abs_hours` (default 12).
  Every 60 s (`SESSION_RECHECK`) the account is checked again; locked or switched off → 401 and the session
  is gone.
- CSRF: every POST/DELETE route needs the header `X-CSRF: <token>` (from `/api/session` or the login answer),
  else 403. Origin check: if `Sec-Fetch-Site` is present it must be `same-origin` or `none`; if `Origin` is
  present its scheme must match and its host must be allowed; else 403.

### 2.4 Routes

| Method | Path | Login | CSRF | Request | Answer 200 | Code |
|---|---|---|---|---|---|---|
| GET | `/api/health` | no | – | – | `{"ok":true,"area":"bbs"}` | `server.py` `_api_health` |
| GET | `/api/session` | no | – | – | `{"csrf":"…","user":""}` + Set-Cookie | `server.py` `_api_session` |
| POST | `/api/login` | anonymous session | yes | `{"call":"MD1ABC","password":"…"}` | `{"user","state","csrf"}` + new cookie | `api_bbs.py` `login` |
| POST | `/api/logout` | – | yes | – | `{"ok":true}`, cookie deleted | `logout` |
| GET | `/api/me` | bbs_user | – | – | `{"user":"MD1ABC","state":"limited","converse":false,"aprs_map":false}` | `me` |
| GET | `/api/mail?box=P\|B&before=<id>&rubric=<r>&q=<text>` | bbs_user | – | query | `{"items":[…],"next":<id\|null>,"total":n}` | `mail` |
| GET | `/api/read?box=P\|B&mid=<id>` | bbs_user | – | query | mail with `header`, `text`, `rx_time` | `read` |
| GET | `/api/outbox?before=<id>` | bbs_user | – | query | `{"items":[…],"next":…}` | `outbox` |
| GET | `/api/rubrics` | bbs_user | – | – | `{"rubrics":[{"rubric","count"}]}` | `rubrics` |
| GET | `/api/newcount` | bbs_user | – | – | `{"new":n}` | `newcount` |
| POST | `/api/register` | anonymous session | yes | `{"call","password","owner":true}` | `{"code","valid":1800,"cmd":"WEBCODE <code>"}` | `register` |
| POST | `/api/password` | bbs_user | yes | `{"old","new"}` | `{"ok":true,"csrf"}` + new cookie | `password` |
| POST | `/api/conv/join` | bbs_user | yes | `{"channel":0}` | `{"ok":true}` | `api_conv.py` `join` |
| POST | `/api/conv/say` | bbs_user | yes | `{"line":"…"}` | `{"ok":true,"sent":n}` | `say` |
| GET | `/api/conv/poll?after=<n>` | bbs_user | – | query | `{"lines":[[n,"…"]],"next":n,"gone":false}` | `poll` |
| POST | `/api/conv/leave` | bbs_user | yes | – | `{"ok":true}` | `leave` |
| GET | `/api/map/items?bbox=s,w,n,e` | bbs_user | – | query | `{"enabled","own","items","truncated","max_age_min"}` | `api_map.py` `items` |
| GET | `/api/map/icon?f=<name>.png` | bbs_user | – | query | PNG image | `icon` |
| GET | `/api/map/track?id=<id>` | bbs_user | – | query | `{"id","points":[[ts,lat,lon]],"truncated"}` | `track` (only with `get_track`) |

- Mail item fields: `mid`, `from`, `from_bbs`, `to`, `to_bbs`, `subject`, `time`, optional `size`, `new`
  (personal mail only), `state`. Texts are decoded with the user's charset and shortened (`_item`, `decode_line`).
- Paging: 50 items per page, at most 100 (`bbs_web_facade.py` `DEFAULT_LIMIT`/`MAX_LIMIT`); next page with
  `before=<next>`.
- Mailbox routes answer 503 if the database queries are missing (`service.py` `FACADE_QUERIES`).
- A BBS account never gets sysop rights (role `bbs_user` only).
- `/api/me`: `converse` is true only with the converse switch on and an account in state `full`; `aprs_map` is
  true with the map switch on, also for `limited` accounts. The flags only steer the page.
- The conv and map routes exist only if their switch is on (`web.bbs.converse`, `web.bbs.aprs_map`, both
  default off, `web/service.py`); otherwise 404.
- Routes of Appendix A (`/api/mail/mark`, `/api/mail/delete`, `/api/mail/check`, `/api/mail/send`,
  `/api/map/tile`) are built (`web/api_mail.py`, `web/api_map.py`).
- `/api/map/track` exists only if the APRS side gives a track source (`get_track`; then `items` has
  `tracks: true`). Only an `id` of the current map snapshot (else 404, no probing of other calls); at most 200
  points (`TRACK_POINTS`), oldest first; 1 request per second and session, burst 5 (`TRACK_RATE`, `TRACK_BURST`),
  then 429; APRS error 503 `map_unavailable` (909e8a1a8).

### 2.5 Converse over the web page

Web users join the converse of this PoPT as bridge users (`web/conv_hub.py`). Only accounts in state `full`.
A member belongs to the web session (a random id per session, never the cookie or its hash). When the session
ends (logout, expiry, password change, lock), the member leaves the converse within one second.

| Route | Errors (`{"error":<status>,"key":<key>}`) |
|---|---|
| join | 403 `denied`, 409 `twice` / `refused`, 503 `off` / `full` |
| say | 400 (no string), 400 `conv_lines`, 409 `not_joined`, 410 `gone`, 429 `conv_rate` |
| poll | 409 `not_joined` |
| leave | 409 `not_joined` |

- join: `channel` 0 to 32767; anything else counts as 0. At most 16 web users at once (`CONV_MAX`).
- say: one request carries at most 3 lines of at most 250 characters each; empty lines are dropped. More lines
  or a longer text: 400 `conv_lines`, nothing is sent. At most 5 lines per second and session, else 429; the
  security system counts this as `http_bad`.
- poll: long poll, waits up to 20 s for new lines. `after` is the last number seen, `next` the new one.
  `gone: true` means the member is no longer in the converse. No poll for 600 s: the member leaves.
- Every say and poll checks the account, the block list and the IP again (fail closed).
- Whether web lines go out over host links is set in the converse tab; by default they stay local. Not
  described here.

### 2.6 APRS map

Stations, weather stations and objects this PoPT heard, over a grid background. The browser talks only to PoPT.

- `items`: `bbox` is `south,west,north,east` (west > east crosses the date line); without a valid box all items.
  At most 2000 items, then `truncated: true`. One snapshot is shared by all users for 5 s. Without APRS:
  `enabled: false` and an empty list. Error on the APRS side: 503 `map_unavailable`, never partial data.
- Only whitelisted fields leave; numbers are checked, texts cleaned of control characters and cut.
- `icon`: `f` must match `<digit>-<two digits>.png` and a name from a list read once; else 404. Cache 7 days.
- `limited` accounts see the map too. No positions or calls in the log; the audit has one `web_map_open` per
  session.

## 3. Procedures

### 3.1 Login

```
browser -> PoPT   GET /api/session                       ; cookie + CSRF token
browser -> PoPT   POST /api/login  X-CSRF: <csrf>  {"call":"MD3USR","password":"…"}
browser <- PoPT   200 {"user":"MD3USR","state":"limited","csrf":"<new>"}  + new cookie
```

Only accounts in state `limited` or `full` can log in. Passwords are checked with PBKDF2-SHA256, 200 000
iterations (`web/auth.py`). Unknown calls cost the same time (dummy hash); input that is no callsign is refused
without hashing.

### 3.2 Account by radio confirmation

```
browser -> PoPT   POST /api/register {"call":"MD3USR","password":"…","owner":true}
browser <- PoPT   200 {"code":"K7HJ3XTA","valid":1800,"cmd":"WEBCODE K7HJ3XTA"}
MD3USR-2 -> PoPT  (radio, mailbox)  WEBCODE K7HJ3XTA        ; short form WEBC
MD3USR-2 <- PoPT  confirmation; personal mail "web access activated" to the owner
```

- Code: 8 characters from `ACDEFHJKMNPRTUVWXY3479`, valid 30 min (`web/register.py`).
- Only the source call of the connection counts, SSID ignored. Over Telnet only with a proven call
  (`cli/cli_frontends/cliBOX.py` `_cmd_box_webcode`). With a BBS password set, the BBS login is needed first.
- New accounts are `limited` (read only) until the sysop approves (`reg_approve`); without approval duty they are
  `full` at once.
- Rules: one open registration per call; while a code runs another IP cannot replace it (`pending`); a code
  entered by a foreign call expires; after `MAX_CODE_TRIES` (5) wrong codes per (call, way) the call waits on that
  way, 60 s doubling up to 5 min (`CODE_WAIT_BASE`, `CODE_WAIT_MAX`); the registration stays (`web/register.py`);
  locked calls and switched-off accounts are never confirmed.
- Forgotten password: same procedure; the approval state stays.

### 3.3 Change password

`POST /api/password` with old and new password. All sessions of this call end; the own session gets a new token
in the answer. The owner gets a personal mail "web password changed" (event `web_pw_changed`); setting it again over
the radio procedure sends "web password set again" (`web_pw_reset`).

## 4. States

Account state `web_state` in the user DB, on the base call only:

| State | Meaning | Entered by |
|---|---|---|
| `''` | no account | default |
| `limited` | confirmed, read only | `WEBCODE` with approval duty |
| `full` | full access | `WEBCODE` without approval duty, or sysop approval |
| `off` | switched off by the sysop | sysop |

Further fields written by the web: `web_pw_hash`, `web_pw_set` (date); nothing else (`auth.py`
`WRITABLE_FIELDS`).

## 5. Errors and timeouts

| Status | When |
|---|---|
| 400 | bad head or host; bad query; registration refused with `key` (`bad_call`, `owner`, `pending`, `web_pw_short`, `web_pw_call`, `web_pw_chars`, …); password change with `key` (`web_pw_old`, …) |
| 401 | not logged in; wrong login (always the same answer, no hint whether call or password was wrong); session expired; account locked |
| 403 | CSRF or Origin wrong; wrong role; converse join refused (`denied`) |
| 404 | unknown route; mail not found; registration switched off by the sysop (`reg_radio = False`) |
| 405 | method does not fit the route |
| 409 / 410 | converse: not joined, joined twice or refused / member gone |
| 411 / 413 / 431 | length missing / body too big / head too big |
| 429 | registrations of this IP blocked (backoff); converse lines too fast (`conv_rate`) |
| 500 | internal error (one log line, `http_bad internal`); never in the login path |
| 501 | `Transfer-Encoding` |
| 503 | all hash slots busy (at most 2 in parallel, 5 s wait); mailbox without database; too many requests of one client behind the proxy; converse off or full; map data not available |

Limits (defaults, config `web.<area>.*`):

| Limit | Default |
|---|---|
| connections `max_conn` / per IP `max_conn_ip` | 16 / 4 (when full, the oldest idle keep-alive connection gives way) |
| first byte after connect (`FIRST_BYTE_TIMEOUT`, also TLS) | 5 s; at most 2 silent connections per IP (`SILENT_PER_IP`) |
| `head_timeout` (from connect, includes TLS handshake) / `body_timeout` / `keepalive` | 10 s / 10 s / 15 s; too slow → closed without an answer (never 408), reported as `slow_client` |
| login failures per call | 5 free, then 30 s doubling up to 15 min; counting restarts after 1 h without failure |
| login failures per IP | 20 free, then 10 s up to 5 min |
| registrations per IP | 3 free, then 60 s rising up to 1 h (`register.py` `START_*`); at most 1000 open registrations |
| registration starts of all clients | `START_GLOBAL` 30 per 10 min (`START_GLOBAL_S`), one network (IPv4 /24, IPv6 /48) at most a third of it (`START_NET`) (`register.py`) |
| anonymous sessions | per IP `MAX_ANON_IP` 8, per network (/24, IPv6 /48) `MAX_ANON_NET` 32, in total `MAX_ANON` 256; a new one drops only the oldest of the same IP / network (`web/session.py`) |

The rules of the security system (failed logins, flood limit, bans) apply on top.

## 6. Security

- Off and loopback only by default. Outside loopback only with TLS (`tls_cert`/`tls_key`), with
  `behind_proxy`, or with `allow_plain`. `allow_plain` can only be set locally, never by import or PRP. System web:
  `web.sys.net` instead of `allow_plain` (see section 1), a proxy only with TLS at the proxy.
- Behind a proxy only trusted proxies may connect (security `trusted_proxies`); the client IP comes from
  `X-Forwarded-For`, evaluated by the security system; `max_conn_ip` then applies per client IP and counts running
  requests.
- TLS bytes on the plain port and plain text on the TLS port are detected and reported as `http_bad`; scanners
  (SSH, SIP, …) count as `protocol_probe`.
- Logs never contain body, query, password, code or session token. The access line (DEBUG) has a masked IP,
  method, shortened path, status and size.
- Audit events to the security system: `login`, `logout`, `web_register`, `web_register_pending`,
  `web_confirm`, `web_confirm_fail`, `web_pw_change`, `web_sysop_state`, `web_sysop_reset`, `web_map_open`.
- The confirmation mail goes over the BBS and may be read on air; it carries no full IP.

## 7. Versions

No version number in path or header. The API ships with the pages of the same PoPT version. If a change breaks
the API, a new path `/api/v2/…` follows. Python 3.8 or newer, standard library only.

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| FBB | not affected | own web interface with other technology; no common API |
| TNN | not affected | – |
| BPQ | not affected | own web interface; no common API |

PoPT exchanges mail with other boxes only by forwarding, never through this API.

## 9. Examples

```
GET /api/session HTTP/1.1
Host: 127.0.0.1:10093

HTTP/1.1 200 OK
Set-Cookie: popt_bbs=<token>; Path=/; HttpOnly; SameSite=Strict
{"csrf":"<csrf>","user":""}

POST /api/register HTTP/1.1
Host: 127.0.0.1:10093
Cookie: popt_bbs=<token>
X-CSRF: <csrf>
Content-Type: application/json
Content-Length: <length>
{"call":"MD3USR","password":"<at least 10 chars>","owner":true}

HTTP/1.1 200 OK
{"code":"K7HJ3XTA","valid":1800,"cmd":"WEBCODE K7HJ3XTA"}
```

Then `WEBCODE K7HJ3XTA` over radio (connection from MD3USR-2) and `POST /api/login`.

## 10. References

- Code and tests as listed above; content from DEV-Web, internal contribution.
- System web: code as listed in the header; tests `tests/test_web_sys.py`, `tests/test_web_sys_actions*.py`,
  `tests/test_web_sysop_accounts.py`.
- Appendix A: content from DEV-Web (WEB>DOKU-3, 2026-12-21); code `web/api_mail.py`, `web/api_map.py`.

## Appendix A: web mail, converse and map additions (feature/web-mail, merged)

**Built and merged** (`web/api_mail.py` routes `mark`, `delete`, `check`, `send`; `web/api_map.py` tiles and
track). This appendix was first checked against feature/web-mail 380ae25c (DEV-Doku, reading the code,
2026-12-22): `web/api_mail.py`, `web/api_bbs.py`, `web/api_map.py`, `web/service.py`, `web/server.py`,
`bbs/bbs_submit.py`, `bbs/bbs_main.py`, `cfg/schema/web.py`, `cfg/cfg_transfer.py`. Tests
`tests/test_web_mail_api.py`, `tests/test_web_mail_ui.py`, `tests/test_web_map.py`.

Common rules: all routes need a logged-in session (else 401) of role `bbs_user` (another role: 403). Every POST
needs a valid `X-CSRF` (else 403, checked before the login). Errors are `{"error":<status>}`,
often with `"key"` (fixed key, no plain text) and `"args"` (list of short strings for the page text, each at
most 60 characters). Mailbox texts come back as text: control characters are replaced by visible signs (U+2400
block); the page sets only `textContent`.

### A.1 `/api/me`: new field `mail`

`GET /api/me` → `{"user","state","converse","aprs_map","mail":{"manage","send","send_bulletins"}}`

| Flag | True when |
|---|---|
| `manage` | account `full`: may mark own personal mail as read and delete it |
| `send` | switch `web.bbs.send` on and account `full` |
| `send_bulletins` | switch `web.bbs.send_bulletins` on, `send` on and account `full`; bulletins come in addition to `send` (announced by DEV-Web after 380ae25c, WEB>DOKU-4; commit follows) |

The flags only steer the page. `state` is the state of the login. The server checks again on every write (A.5).

### A.2 Routes

| Method | Path | Request | Answer 200 |
|---|---|---|---|
| POST | `/api/mail/mark` | `{"mid":1234}` | `{"ok":true}` |
| POST | `/api/mail/delete` | `{"mid":1234}` | `{"ok":true}` |
| POST | `/api/mail/check` | `{"typ":"P"\|"B","to":"MD2ABC","at":"MD7NOD.#HES.DEU.EU"}` (`at` optional) | `{"ok":true,"route":"local"\|"fwd"}` or `{"ok":false,"key":"…"}` |
| POST | `/api/mail/send` | see A.4 | `{"ok":true,"mid":1235,"queued":true,"size":412}` |

Status codes of mark and delete (also used by check and send):

| Status | Meaning |
|---|---|
| 400 | `mid` missing or not a positive integer (`"7"`, `true`, `7.0` are refused too); no `key` |
| 403 | account not `full`, locked, or IP not allowed (`key` `read_only` / `denied`) |
| 404 | not a received personal mail of the account, deleted or unknown; the answer does not tell which; no `key` |
| 503 | BBS not reachable or the state check failed (`key` `mail_unavailable`); a fault in the BBS call: 503 without `key` |

- mark and delete have no switch: it is the own mailbox, like `R` and `K` at the prompt. Only received personal
  mail; the SSID of the call is ignored. The page marks a new personal mail as read when it opens it.
- delete is local only (flag DL); no delete forward to other boxes. Audit `web_mail_delete` (call, IP, mid).
  mark has no audit.

### A.3 Address check

- Valid: `route` `local` (the mail stays in this box) or `fwd`. Invalid: 200 `{"ok":false,"key":…}`, for
  example `bbs_err_invalid_bbs_call`, `bbs_err_address`, `box_error_invalid_dist` or `bbs_err_no_user_db`.
- The answer has no learned home BBS and no account data, only yes/no and local/forward. So it cannot be used to
  find out which calls exist.
- The check does not look at the list `web_bl_dist`; only send does (A.4).
- Order: 403 and 503 as in A.2, then 400, then 404 `off`, then 429.
- 400: `mail_typ` (typ not P/B), `bbs_err_invalid_call` (bad `to`), `bbs_err_address` (bad `at`).
  404 `off`: the switch for the typ is off (P: `web.bbs.send`, B: `web.bbs.send_bulletins`).
- At most 30 checks per minute and account, then 429 `mail_rate` (args = [60]).

### A.4 Send

```json
{"typ":"P","to":"MD2ABC","at":"","subject":"Meeting on Saturday",
 "text":"Hello,\n...\n73","token":"<random, 16 to 64 chars>"}
```

The mail is stored; the forward follows within about 2 seconds.

- Sender: always the call of the session. A request with a field `from`, `sender` or `bid` is refused
  (400 `mail_field`). The BBS assigns the BID.
- `token`: 16 to 64 characters `A–Z a–z 0–9 _ -`, random from the page (else 400 `mail_token`). The same token
  again after a successful send returns the first answer and sends nothing. The token is entered as "running"
  before sending; the same request while the first one runs gets 409 `mail_pending`. After a refusal or an
  error the token is free again (announced by DEV-Web after 380ae25c, WEB>DOKU-4; commit follows). The last 20 tokens per account are kept.
- Header fields: `to` ≤ 12, `at` ≤ 40, `subject` ≤ 79 characters; no control characters. `to` and `at` only
  letters, digits, `.`, `#`, `-`; no `@`, no space inside; outer spaces are removed, letters become capitals.
  Too long is refused, never cut (subject: 400 `mail_subject_long`, args = [79]). Empty subject:
  `bbs_err_no_subject`; control character in the subject: `bbs_err_subject_ctrl`.
- Bulletin (`typ` `B`): `to` is the rubric, `at` the distribution. `at` must be in the sysop list `web_bl_dist`
  of the BBS (empty list = none; empty `at` is refused), else 400 `bbs_err_web_bl_dist`, args = [distribution].
  A bulletin needs `web.bbs.send` and `web.bbs.send_bulletins` (announced by DEV-Web after 380ae25c, WEB>DOKU-4; commit follows).
- Text:
  - line ends LF or CRLF; the BBS stores CR;
  - no control characters except Tab, CR, LF (`bbs_err_text_ctrl`); so a Ctrl-Z is refused with this key;
  - a line that is only `/EX` (any case, spaces around allowed) is refused (`bbs_err_text_eom`, args = [line
    number]); otherwise the mail would end there when forwarded;
  - text and subject are converted to the account's charset (user DB, default CP437); a character not in it:
    400 `mail_charset`, args = [character, charset];
  - at most 32768 bytes after conversion: `bbs_err_text_long`, args = [bytes, limit].
- Limits per account: every send (personal mail and bulletin) 5 in 10 minutes and 30 per day; bulletins in
  addition 3 per day; then 429 `mail_rate` (args = [window in seconds]). Ten 429 answers of one account in 10
  minutes (send and check) report `http_abuse` with reason `mail_rate` to the security system (once per window,
  warning only, no ban).
- Error keys (400):
  - API: `mail_typ`, `mail_field`, `mail_token`, `mail_text`, `mail_subject_long`, `mail_charset`;
  - BBS: `bbs_err_invalid_call`, `bbs_err_invalid_bbs_call`, `bbs_err_address`, `box_error_invalid_dist`,
    `bbs_err_no_subject`, `bbs_err_subject_ctrl`, `bbs_err_text_ctrl`, `bbs_err_text_eom`,
    `bbs_err_text_long`, `bbs_err_web_bl_dist`, `bbs_err_store`, `bbs_err_fwd`, `bbs_err_no_user_db`.
- 403, 404 `off` and 503 as in A.2 and A.3. Here the switch is checked first (A.5).
- Audit: `web_mail_send` (call, IP, typ, to, at, mid); `web_mail_refused` (call, IP, reason `why`) on 400, 403
  and 404, at most 10 per account in 10 minutes; the rest follow as one line with `suppressed=n`, and the first
  suppression logs `http_abuse` once with reason `mail_refused` (announced by DEV-Web after 380ae25c, WEB>DOKU-4; commit follows). Subject and text are never in the audit.

### A.5 Check on every write (mark, delete, check, send)

The server reads the state on every request and does not rely on the login:

1. send: the switch must be on, else 404 `off` (check: after the address, see A.3; mark and delete: no switch).
2. The security system must allow the IP, else 403 `denied`.
3. The account must be `full` and not locked, else 403 `read_only`.

If one of these checks or the counter fails with an error, the server refuses (503 `mail_unavailable`, fail
closed) and writes a throttled log line. Independent of this, the server checks the account of a session every
60 s (2.3); a locked account gets 401 and the session ends.

### A.6 Switches and reading additions

- `web.bbs.send`, `web.bbs.send_bulletins`: bool, default off. Local only: remote SET is blocked (section `web`
  is LOCAL_ONLY), a config import never switches them on (`IMPORT_NEVER_SWITCHED_ON`). Applying a change in the
  GUI restarts the BBS area: all web sessions end, PoPT keeps running.
- `GET /api/mail`, `GET /api/read` and `GET /api/outbox` also return `bid` if present (at most 12 characters).

### A.7 Map tiles

- `GET /api/map/items` also returns `tiles` (`off` / `cache` / `fetch` / `folder` / `mbtiles`), `tile_zmax` (18)
  and `attribution` (empty when `off`).
- `GET /api/map/tile?z=<z>&x=<x>&y=<y>`: the route exists only if `web.bbs.map_tiles` is not `off` (else 404).
  z, x, y are plain decimal integers, z ≤ 18, x and y < 2^z; else 400.
  - `cache`: only tiles already on disk (from the GUI map); missing → 404, the page shows the grid.
  - `fetch` (local switch, confirmed in the GUI): the PoPT server, never the browser, fetches a missing tile up
    to zoom 16, at most 2 per second for the whole server (burst 4) and 2 at once; otherwise 404 at once, the
    page shows the grid.
  - `folder`: tiles the sysop put into `data/map_tiles_web/<z>/<x>/<y>.png`; `mbtiles`: one MBTiles file
    `data/map_tiles_web.mbtiles`, read only (7e36a3d1c). Both never send a request to any host; missing → 404.
  - Per session at most 30 tiles per second, burst 60, then 429.

### A.8 Converse

No change to 2.5 reported by DEV-Web.

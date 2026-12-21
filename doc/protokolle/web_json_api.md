# PoPT web JSON API (BBS-Web)

| | |
|---|---|
| Status | draft, reviewed by DEV-Web (WEB>DOKU-1/-2) – text DEV-Doku |
| Version | no version on the wire (see 7) – document 2026-12-21, code feature/web on ai-dev r24 |
| Owner | DEV-Web |
| Code | `web/server.py` (`WebListener`, `WebHandler`), `web/app.py` (routing, response format), `web/api_bbs.py` (routes), `web/session.py`, `web/auth.py`, `web/register.py`, `web/security_hook.py`, `bbs/bbs_web_facade.py`, `bbs/bbs_web_notify.py` |
| Layer | HTTP/1.1 over TCP (optional TLS), JSON bodies in UTF-8 |
| Tests | `tests/test_web_*` |

## Kurzfassung (Deutsch)

Das BBS-Web lässt Benutzer der PoPT-Mailbox ihre persönlichen Nachrichten und Bulletins im Browser lesen.
Der Server läuft im PoPT-Prozess, ist ab Werk aus und hört nur auf 127.0.0.1. Ein Konto entsteht per
Funkbestätigung: Im Browser registrieren, dann über Funk in der Mailbox `WEBCODE <code>` eingeben. Daten gehen nur
als JSON hinaus, Sitzungen laufen über ein Cookie mit CSRF-Token, alle Zugriffe gehen durch das
PoPT-Sicherheitssystem. Außerhalb von Loopback nur mit TLS, hinter einem vertrauten Proxy oder mit ausdrücklicher
lokaler Freigabe. Das System-Web (Sysop) ist noch nicht gebaut und hier nicht beschrieben. Zu FBB, TNN oder BPQ
gibt es keine Kompatibilität.

## 1. Purpose

Read the PoPT mailbox (personal mail and bulletins) and manage the BBS-Web account and password from a browser.
Peers: a browser running the static pages shipped with PoPT, and PoPT itself. The API is not a public interface;
it belongs to the pages of the same PoPT version.

- Server: HTTP/1.1 inside the PoPT process, Python standard library only, one listener per area.
- Default: off (`web.bbs.enabled = False`), loopback only (127.0.0.1, default port 10081).
- Pages are static files (`web/static/`); data comes only as JSON and the browser inserts it with
  `textContent`, never as HTML.
- Every connection and request passes the PoPT security system (`web/security_hook.py`, services `web_bbs`,
  `web_sys`).
- The system web for the sysop (stage W4) does not exist yet (`web/service.py` `SYS_AVAILABLE = False`).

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
| GET | `/api/me` | bbs_user | – | – | `{"user":"MD1ABC","state":"limited"}` | `me` |
| GET | `/api/mail?box=P\|B&before=<id>&rubric=<r>&q=<text>` | bbs_user | – | query | `{"items":[…],"next":<id\|null>,"total":n}` | `mail` |
| GET | `/api/read?box=P\|B&mid=<id>` | bbs_user | – | query | mail with `header`, `text`, `rx_time` | `read` |
| GET | `/api/outbox?before=<id>` | bbs_user | – | query | `{"items":[…],"next":…}` | `outbox` |
| GET | `/api/rubrics` | bbs_user | – | – | `{"rubrics":[{"rubric","count"}]}` | `rubrics` |
| GET | `/api/newcount` | bbs_user | – | – | `{"new":n}` | `newcount` |
| POST | `/api/register` | anonymous session | yes | `{"call","password","owner":true}` | `{"code","valid":1800,"cmd":"WEBCODE <code>"}` | `register` |
| POST | `/api/password` | bbs_user | yes | `{"old","new"}` | `{"ok":true,"csrf"}` + new cookie | `password` |

- Mail item fields: `mid`, `from`, `from_bbs`, `to`, `to_bbs`, `subject`, `time`, optional `size`, `new`
  (personal mail only), `state`. Texts are decoded with the user's charset and shortened (`_item`, `decode_line`).
- Paging: 50 items per page, at most 100 (`bbs_web_facade.py` `DEFAULT_LIMIT`/`MAX_LIMIT`); next page with
  `before=<next>`.
- Mailbox routes answer 503 if the database queries are missing (`service.py` `FACADE_QUERIES`).
- A BBS account never gets sysop rights (role `bbs_user` only).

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
  entered by a foreign call expires; 5 wrong codes expire it; locked calls and switched-off accounts are never
  confirmed.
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
| 403 | CSRF or Origin wrong; wrong role |
| 404 | unknown route; mail not found; registration switched off by the sysop (`reg_radio = False`) |
| 405 | method does not fit the route |
| 411 / 413 / 431 | length missing / body too big / head too big |
| 429 | registrations of this IP blocked (backoff) |
| 500 | internal error (one log line, `http_bad internal`); never in the login path |
| 501 | `Transfer-Encoding` |
| 503 | all hash slots busy (at most 2 in parallel, 5 s wait); mailbox without database; too many requests of one client behind the proxy |

Limits (defaults, config `web.<area>.*`):

| Limit | Default |
|---|---|
| connections `max_conn` / per IP `max_conn_ip` | 16 / 4 (when full, the oldest idle keep-alive connection gives way) |
| first byte after connect (`FIRST_BYTE_TIMEOUT`, also TLS) | 5 s; at most 2 silent connections per IP (`SILENT_PER_IP`) |
| `head_timeout` (from connect, includes TLS handshake) / `body_timeout` / `keepalive` | 10 s / 10 s / 15 s; too slow → closed without an answer (never 408), reported as `slow_client` |
| login failures per call | 5 free, then 30 s doubling up to 15 min; counting restarts after 1 h without failure |
| login failures per IP | 20 free, then 10 s up to 5 min |
| registrations per IP | 3 free, then 60 s rising up to 1 h (`register.py` `START_*`); at most 1000 open registrations |

The rules of the security system (failed logins, flood limit, bans) apply on top.

## 6. Security

- Off and loopback only by default. Outside loopback only with TLS (`tls_cert`/`tls_key`), with
  `behind_proxy`, or with `allow_plain`. `allow_plain` can only be set locally, never by import or PRP.
- Behind a proxy only trusted proxies may connect (security `trusted_proxies`); the client IP comes from
  `X-Forwarded-For`, evaluated by the security system; `max_conn_ip` then applies per client IP and counts running
  requests.
- TLS bytes on the plain port and plain text on the TLS port are detected and reported as `http_bad`; scanners
  (SSH, SIP, …) count as `protocol_probe`.
- Logs never contain body, query, password, code or session token. The access line (DEBUG) has a masked IP,
  method, shortened path, status and size.
- Audit events to the security system: `login`, `logout`, `web_register`, `web_register_pending`,
  `web_confirm`, `web_confirm_fail`, `web_pw_change`, `web_sysop_state`, `web_sysop_reset`.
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
- To be added when built: system web (W4).

# Fern-GUI protocol (GUI as remote control of the core), version gui/1

| | |
|---|---|
| Status | **S3.1 built** (R66): listener, login, token, ticket, events on the core side; settings page, core command `web.apply` and query `web.status` (R67); the client `NetClient` (R71, §6.7) |
| Version | protocol `gui/1` |
| Owner | DEV-Core (core side, wire form, events), DEV-GUI (client side, `NetClient`), DEV-Security (MUSS) |
| Code today | `core/ui_port/` (facade: `queries`, `commands`, `events`, `roles`, `clients`, `client.NetSession`, `wire`, `streams`) |
| Code S3.1 | `core/ui_port/net/` (`tokens`, `stream`, `api`, `errors`), `web/gui_listener.py`, config `web.gui` (`cfg/web_cfg.py`), started by `web/service.py`; Security service `gui` |
| Code R67 | settings page `gui/settings/guiRemoteGuiSettings.py` (logic Tk-free in `gui/settings/remote_gui_model.py`, written and applied over `gui/settings/web_apply.py`), core command `web.apply` and query `web.status` (`core/ui_port/settings_port.py`); `status()` of `web/service.py` with the area `gui` |
| Code R71 | client `core/ui_port/net/client.py` (`NetClient`, §6.7); the remote GUI `gui/remote_connect/` - `PoPT.py --remote` (`remote_start.py`), the menu item "Connect to a remote PoPT …" of a local PoPT starts it as a second process (`remote_launch.py`) |
| Tests | DEV-Testwache writes them from §13 before the merge of S3.1 |
| Sources | `DEV-Plan-Headless/berichte/SKIZZE_FERN_GUI.md` (§4, §9.1 Security MUSS, §9.2 Core), `DEV-GUI/berichte/SKIZZE_S3_FERN_GUI_NETZ.md`, user decisions N152, N165 |

## Kurzfassung (Deutsch)

Der Kern läuft rund um die Uhr auf einem Server, die GUI bedient ihn über das Netz. Gesprochen wird HTTPS auf einem
eigenen Listener `gui` (Weg B: der geprüfte Web-Stapel), ab Werk aus, nur 127.0.0.1; jede andere Adresse nur mit TLS.
Vier Wege: `login`, `query`, `call` und `events` (Long-Poll, Bündel alle 250 ms, Folgenummer je Abo); dazu
`ticket`, `logout` und `step_up` (R69, §4.5). Die Nutzdaten
sind die JSON-Drahtform aus `core/ui_port/wire.py`; Fehler kommen als `{"error": <Klasse>, "msg": <Text>}`.

- Anmeldung mit Rufzeichen und GUI-Passwort (`check_gui_login`); Rolle admin, operator oder viewer aus der UserDB.
- Höchstens eine Anmeldung je Rufzeichen (R68, Security S4): eine neue Anmeldung desselben Rufzeichens beendet die
  alte (`replaced`). Ein Konto belegt so nie mehr als einen der `max_gui`-Plätze.
- Das Token (256 Bit) gilt nur auf der Verbindung, auf der es ausgegeben wurde; die Ereignis-Verbindung bindet sich
  mit einem Einmal-Ticket. Nie in einer URL, nie im Log, nie auf der Platte der GUI.
- Über das Netz gilt nie „lokal“, auch nicht über Loopback oder einen SSH-Tunnel. Was nur lokal ist, steht in einer
  Tabelle im Kern; Unbekanntes wird abgelehnt. Wirft eine Prüfung, wird abgelehnt.
- Geheimnisse in Antworten (R69, SECURITY>KOORDINATION-421): Jede Antwort an einen Netz-Client läuft durch
  `leaks.redact_result`, ob Befehlsergebnis, Query oder Momentaufnahme. Werte unter Geheimnis- und Adressschlüsseln
  werden zu `***`; ja/nein und leer bleiben stehen.
- Ist die Antwort selbst das Geheimnis, trägt der Name `secret_result` und wird vom Netz abgelehnt, bevor er läuft:
  `udbsync.key_new`, `bbs.fwdneg_code`, `converse.console`, `userdb.access`.
- `cfg.get` (CORE-158, WEB>CORE-20) wird aus dem Netz nicht mehr abgelehnt: Ohne reveal kommen Geheimnisse und
  Adressen als `***`. Ein admin über TLS/Loopback (P137) sieht die Adressen, Geheimnisse nur mit reveal.
- `cfg.patch(area, changes, base_version)` (WEB>CORE-21) schreibt nur die genannten Pfade (`'gui.max_gui'`, eine
  Zahl wählt ein Listenelement, in einem dict mit int-Schlüsseln wie `port_cfgs` den Schlüssel: `'0.parm_T2'`,
  CORE-181); `***` ist kein Wert. Die Regeln aus dem Netz sehen den echten alten und neuen
  Bereich; auch bei `cfg.set` werden `***` vorher aufgelöst. Ein Formular, das geschwärzt liest und unverändert
  zurückschickt, weitet also nichts.
- `web.sys`, `web.bbs`, `web.gui` aus dem Netz weiter öffnen (an, Host nicht mehr Loopback, Port, erlaubte Hosts,
  Grenzen hoch, `allow_plain`, `behind_proxy`, `sys_actions`): erlaubt mit Step-up, Hinweis „öffnet einen Listener“
  (`remote_listener`) und Audit mit den Schlüsseln. Nur `gui.remote_system` an, `gui.step_up` aus und
  `gui.secrets_plain` bleiben am PoPT-Rechner, dazu jede Änderung von `web.sys.net` (welche Quellen das System-Web
  erreichen, P100; auch kein Import). Kommt `sys_actions` aus dem Netz an, sagt der Hinweis zusätzlich „System-Web
  actions are ON“; der Kern schreibt eine Log-Warnung und ein eigenes Audit `web sys_actions_on` (R83).
- `secret_read` (S4, §8): Ein Fern-admin sieht, was die lokale GUI zeigt, aber nur, wenn der Nutzer „anzeigen“
  wählt (`reveal`). Dann prüft der Kern Step-up (Schalter `gui.step_up`, ab Werk aus) und die Bremse (30 je Konto und
  Stunde) und schreibt das Audit `secret_read` mit den Feldnamen, nie den Werten. Hashes und Schlüssel bleiben `***`.
  Die Antwort trägt `secret: true`; der Client cacht und loggt sie nie.
- Die Login-Antwort trägt `queries` (R71, §4.1): die Namen der Queries, die diese Anmeldung fragen darf. Die
  Fern-GUI schaltet ihre Menüpunkte damit frei. Fehler beim Bauen: leere Liste, dann ist alles ausgegraut.
  Ein älterer Kern ohne das Feld: die GUI nimmt ihre eigene Tabelle wie bisher.
- Am Draht (R69): Feld `"reveal": true` bei `query` und `call` (§5.1, §5.2). Fehlt der Step-up, kommt der
  Fehler `StepUpRequired` (403). Den Step-up macht der Weg `step_up` mit dem GUI-Passwort (§4.5): nur admin, mit
  Login-Bremse, gilt 10 Minuten je Anmeldung.
- Ohne Warten (R68): `snapshot_versions(names)` liest die Versionen mehrerer Momentaufnahmen auf einmal (§5.1b),
  `call_async` sendet Befehle wie `query_async` mit Ticket und `done` im `poll()` (§5.2b). Keine neue Drahtform,
  keine neuen Rechte.
- Reißt die Verbindung ab, bevor ein gesendeter Befehl sein Ende gemeldet hat, liefert der Client ein drittes
  Ergebnis „Verbindung weg – Ergebnis unbekannt“ (§5.2a): weder Erfolg noch Fehler. Der Aufrufer lädt neu; der
  Client wiederholt den Befehl nie von selbst.
- Große Ergebnisse (R75, §5.3): Ergebnisse, deren Drahtform über 128 KiB liegt, gehen in nummerierten Teilen:
  Die erste Antwort trägt Teil 0 und `transfer` (id, Zahl der Teile, Bytes, sha256), den Rest holt der Client mit
  `POST /gui/v1/part` einzeln, dazwischen laufen seine anderen Anfragen. Zeitgrenze je Teil; der Kern verwirft eine
  Übertragung bei Logout, Anmeldeende, Verbindungsende, Resume, Abbruch, 30 s ohne Abruf (gezählt erst, wenn die
  Antwort fertig gesendet ist) oder nach 10 min, ein
  geheimes Ergebnis nach 60 s. Vor jedem Teil prüft er Anmeldung und Rolle neu; unbekannt oder weg: 410 `Gone`. Der
  Client prüft jede Teilantwort, bevor er etwas behält. Obergrenze `web.gui.result_max` (16 MiB, höchstens 64 MiB,
  nur am Kern-Rechner einstellbar), darüber `result too large`, die Verbindung bleibt. Ein Befehl, dessen Ergebnis
  nicht ankommt, bleibt `ok` (mit `result_lost`), damit niemand ihn erneut sendet. Nur Clients mit `caps: ["parts"]`
  bekommen Teile; ältere bekommen eine klare Fehlermeldung.
- Die Protokollversion muss passen; eine andere PoPT-Version ergibt nur eine Warnung (N165).
- Versionen der Momentaufnahmen kommen mit dem Ereignisstrom; die GUI fragt sie nicht je Takt ab.
- Bedienbar bis 200 ms Laufzeit (N165): im Tk-Thread nur Momentaufnahmen und asynchrone Aufrufe.
- GUI-Einstellungen und Kartenkacheln liegen auf dem GUI-Rechner (N165).
- Eingestellt wird der Listener am PoPT-Rechner: Einstellungen › Dienste › „Fern-GUI“ (R67). Die Seite schreibt den
  Abschnitt `web` über den Kern und startet die Web-Bereiche mit dem Kern-Befehl `web.apply` neu. Ist er
  eingeschaltet, zeigt sie, ob er läuft (mit Adresse) oder warum nicht; sie fragt dazu beim Kern `web.status` ab
  (R67), ohne im Tk-Thread zu warten.
- `idle_minutes` hat beim Listener `gui` keine Wirkung. Eine Anmeldung endet nach `idle_s` ohne Anfrage, spätestens
  nach `max_s`. Nur in der Konfigurationsdatei, nicht auf der Seite: `login_deadline_s` (Standardwert 10 s),
  `max_body` (256 KiB), `keepalive` (960 s) und `idle_minutes` (15, ohne Wirkung, `idle_s` gilt).
- Kanalwechsel (P151, §6.6a): Kanalzeilen, QSO-Einträge und „*** Disconnected“ tragen `uid` und `gen` der
  Verbindung. Eine QSO-Zeile bleibt auf dem Kanal, auf dem sie geschrieben wurde. `chan.send` und
  `chan.disconnect` mit `uid`/`gen` lehnt der Kern ab, wenn inzwischen eine andere Verbindung auf dem Kanal ist.

Structure (INDEX.md fixed structure): 1 purpose §1; 2 format §2 (transport) and §4–§6 (messages); 3 procedures
§4–§6; 4 states §4.2 (token), §6.2 (sequence numbers), §6.5 (start); 5 errors and limits §2, §7; 6 security §8,
§9; 7 versions §3; 8 FBB/TNN/BPQ: none, the protocol runs between PoPT GUI and PoPT core over IP only; 9 examples
in §4–§6; 10 references in the header table. §10–§13: run time, GUI side, open points, tests.

---

## 1. Purpose and scope

The core (`PoPT.py --nogui`) runs on a server; a GUI (`PoPT.py --remote`, R71: the connect dialog asks host,
port, TLS, call and password, then the main window runs on the network client without a core of its own; it may run
next to a local PoPT) drives it over IP.
The GUI already reaches the core only through the facade `core/ui_port` (S2): queries, commands, snapshots, events,
the config mirror. This protocol carries that facade over the network, unchanged in meaning:

- the same names, arguments, roles and `local_only` rules as for a `LocalClient`;
- the same answers and errors (contract test, §13: the same test row against `LocalClient` and `NetClient`);
- no live object ever crosses (plain data only, `core/ui_port/plain.py`).

Not part of this protocol: radio. The interface runs over IP only and is never carried over AX.25; PRP stays the
remote way over radio. Files (config import/export, FT send file, BBS attachments, debug bundle) come with S4 as
their own ways (§12).

## 2. Transport

- **Listener `gui`**: its own port and its own Security service `gui`, on the web stack (`web/server.py`), not part
  of the system web. Off by default. When on, it binds to 127.0.0.1. Any other address only with TLS (TLS ≥ 1.2,
  the sysop's certificate, key file not readable by others: else it does not start). Without a certificate the way
  from outside is an SSH tunnel to 127.0.0.1.
- **"Remote off"** (`remote_lock`) closes the `gui` listener too: new connections get 503, open sessions end.
- **HTTP/1.1, keep-alive.** A client holds two connections: the control connection (`login`, `query`, `call`) and
  the event connection (`events`). Each request carries `Authorization: Bearer <token>` (except `login`;
  `events/attach` carries token and ticket, §4.3).
- **Host list** (MUSS 3): the `Host` header must be on the listener's list, also on 127.0.0.1 (DNS rebinding).
  Default list: `127.0.0.1:<port>`, `localhost:<port>`, `[::1]:<port>`, plus the bind address. Else 403.
- **No browser** (MUSS 3): a request with an `Origin` header is refused (403). That is why there is no cookie and
  no CSRF token. Content type `application/json; charset=utf-8` only; anything else 415.
- **Limits**:
  - every message at most `wire.MAX_TEXT_BYTES` (256 KiB): a larger answer goes in parts (§5.3) or is refused
    with `result too large` (connection open); an events bundle is cut by bytes (§6.1);
  - request body at most `wire.MAX_TEXT_BYTES` (256 KiB), refused before it is read (413); a body needs
    `Content-Length` (411 without), `Transfer-Encoding: chunked` is refused (411); header lines and their total
    size limited as in the web stack; nesting at most
    `wire.MAX_DEPTH` (32); arguments of a query or command again by the facade (`commands.NET_MAX_*`: text 4096,
    1000 items, depth 8, 64 KiB);
  - at most 3 logged-in GUIs (setting, Q8); unauthenticated connections have their own small limit (proposal: 2) and 10 s
    to log in, then they are closed;
  - per client (over the net per account, shared by its logins: a new login gets no fresh burst; R67)
    `clients.RATE_PER_S` 20 queries and commands per second (burst 40) and `MAX_OPEN_QUERIES` 2 waiting
    job queries (`clients.py`); more is refused (429);
  - a slow reader never blocks the core: bounded queue per subscription (`events.QUEUE_MAX` 2000), then drop and
    `resync` (§6.4).
- **No reverse proxy** (Security MUSS 2 to S3.0): binding the token to the connection and pinning the certificate
  do not work behind a proxy. `gui/1` never reads `X-Forwarded-For` (nor similar headers): audit, ban and binding
  always use the address of the TCP connection. The way from outside is TLS directly or an SSH tunnel.
  A request with one of the proxy headers `X-Forwarded-For`, `Forwarded`, `X-Real-IP`, `X-Forwarded-Host`,
  `X-Forwarded-Proto` or `Via` (any value, also empty; `web/server.PROXY_HEADERS`) is refused before the body is
  read: 400 `WireError` (§7), the connection is closed. It goes to Security as `report(..., 'http_bad')` with the
  reason `proxy_header` (counts for the ban rule like every malformed request), no audit entry. A login on that
  request never runs.

- **Config** (section `web`, key `gui`, local only like the whole section): `enabled` (False), `host`
  (127.0.0.1), `port` (10083), `tls_cert`/`tls_key`, `allowed_hosts`, `max_gui` (3), `max_unauth` (2),
  `login_deadline_s` (10), `idle_s` (900), `max_s` (43200), `max_conn` 8, `max_conn_ip` 8, `max_body` 256 KiB,
  `keepalive` 960 s (a control connection may idle as long as its token). `allow_plain` and `behind_proxy` are
  always False for `gui`. `idle_minutes` (in the defaults of every web area) has no effect for `gui`: only the cookie
  session store of `bbs`/`sys` reads it; a remote GUI login ends after `idle_s` without a request, after `max_s` in
  any case (`cfg/web_cfg.py`, cb28ccf45). Four keys are in the configuration file only, not on the settings page
  (DEV-GUI gap audit R67): `login_deadline_s` (default 10 s, range 1-60: time a new connection has to log in or to
  attach as event connection), `max_body` (default 256 KiB, range 1 KiB-256 KiB), `keepalive` (default 960 s, range
  1 s-24 h) and `idle_minutes` (default 15, no effect, `idle_s` counts). Transport refusals of the web stack answer here in the wire form too.

- **Settings page** (R67, DEV-GUI): Settings › Settings …, group "Services" (`settings_nav` group `services`), page
  "Remote GUI" (`remote_gui_settings`, DE "Fern-GUI", NL "Externe GUI"); GUI module `web` (N131 M2), local only like
  the section. It shows `enabled`, `host`, `port`, `tls_cert`/`tls_key` (paths, never their content),
  `allowed_hosts`, `max_gui`, `max_unauth`, `idle_s` and `max_s`; never `allow_plain` or `behind_proxy`
  (SECURITY>GUI-29 b). A missing key `gui` is shown as off with the defaults; nothing is written while nothing
  changed. An address outside this computer without both TLS files is an error before saving (GUI-29 c). Switching on
  asks first, naming the address. `allowed_hosts` names the host names the station is reached by; it does not decide
  who connects: on the network anyone can connect, login and throttle protect it (SECURITY>GUI-31). Role and own
  password stay in the UserDB (button to the user DB, §4.1).
- **Core ways of the page:** it writes only with `set_web_cfg` in one config transaction (`cfg.set` / `cfg.set_many`,
  GUI-29 a). Only after the core took the section `web` over, it sends `web.apply` (admin, `local_only`, slow job;
  restarts the changed web areas without a PoPT restart; `JobFailed` when the web service is not running or could not
  apply). A refused `cfg.set` sends no `web.apply`. The web page and this page share one `web.apply` per save.
- **Run state** (R67): `status()` of the web service has an entry `gui` once the area is in the configuration or its
  listener runs (`running`, `address`, `sessions` = logged-in remote GUIs, `problem`, `tls`, `loopback`, `proxy`);
  `area_problems` sees it too. The query `web.status` (admin, `local_only`, answer `status()` or None without the
  web service) gives it to a local client; the whole area `web.` stays local (`LOCAL_ONLY_PREFIXES`,
  KOORDINATION>CORE-117), never over the remote GUI's own listener. The page (and the web page) ask the core's
  `web.status` over `query_async` (`query_then` as fall-back; no wait in the Tk thread, PRIO 98,
  `gui/settings/web_apply.read_status`) and show "running on <address>" or the problem. Only a window without a
  client to the core reads `status()` of its own process. "State unknown" is left for a switched-on access when the
  core has no web service or refuses the query (role, origin).

Example values in this file: server 192.0.2.10 port 10093, calls MD1xxx.

## 3. Protocol version

- The protocol has its own number, `gui/1` (Q13). The core speaks the current version and the one before (from
  `gui/2` on).
- `login` sends `proto` (the versions the client speaks, newest first) and `popt_ver` (the PoPT version of the
  client). The core answers with the version it chose and its own `popt_ver`.
- **No common protocol version: refused** (`ProtocolMismatch`, 409, no token). **Same protocol, other PoPT version:
  accepted, with `warn: "popt_version"`**; the GUI shows the warning once (N165). Texts, help, images and sounds come
  from the GUI's own source tree.
- A new version is needed for: a changed meaning of a way, a field or an error; a removed field. Not for: a new
  query, command, event kind or an added optional field (the client ignores unknown fields and kinds).

## 4. Login and token

### 4.1 `POST /gui/v1/login`

```
-> {"call": "MD1ABC", "password": "<gui password>", "proto": ["gui/1"], "popt_ver": "2.128.0",
    "client": "PoPT-GUI"}
<- {"token": "<43 characters base64url>", "role": "operator", "client_id": "net3", "proto": "gui/1",
    "popt_ver": "2.128.0", "warn": [], "idle_s": 900, "max_s": 43200, "ticket": "<one-time ticket, §4.3>",
    "remote_system": false, "queries": ["channel", "channels", "net.graph", "..."]}
```

- `queries` (R71, KOORDINATION): the names of the queries and snapshots this login may ask, sorted
  (`core/ui_port/queries.names_for('net', role)`): every registered name whose role this login has and that
  `local_only` / the `net_admin` table do not shut for it - the checks of §5.1 that need no arguments. A name
  in the list can still be refused by its arguments, a reveal or the step-up (§5.1, §8); a name not in it is
  refused by the core all the same. Only names, never values. The GUI enables its menu entries with it
  (`gui/guiMain/ui_access.has_query`): the remote GUI's own process loads no area module and knows only the base
  queries. The list is built at login only; area modules loaded later do not show until the next login.
  - Building the list fails: `[]` and a warning in the core's log; the login itself goes on. Fail-closed: the
    remote GUI then greys every entry enabled by `has_query` until the next login (the core checks each query
    by itself anyway).
  - A snapshot of the login: a change of `web.gui.remote_system` during the login (§6.1) shows in the list only
    at the next login. Display only - the core decides every request by the switch of now.
  - An older core without the field (or a value that is no list): the NetClient keeps `query_names = None`, and
    `has_query` falls back to the GUI process's own table, as before R71. Entries that are no strings are dropped.

- `commands` (PRIO 137, R75, 84205622c): the command names the login may send, built like `queries`
  (`commands.names_for`: role, `local_only`, `CORE_ONLY`). The remote GUI's own process knows only the base command
  table; `NetClient.call_async` / `query_async` take a name of these lists, and `ui_access` / `core_link` send no
  command the login does not offer (no locally refused `'(unregistered)'` call, no repeated refused sending such as
  `notify.popup_take` every second). An older core without the field: as for `queries`.

- `remote_system` (R71, KOORDINATION>WEB-32): the switch `web.gui.remote_system` of the station now (exactly
  `true` or `false`; an error reads as `false`). Each events answer carries it again (§6.1): the switch is set
  only at the core's computer and may change during a login.

- Checked with `check_gui_login` against the account's own GUI password (`gui_pw_hash`), never the SYS or PRP
  password; PBKDF2 with the same run time for an unknown call, run in a worker thread, never in the core round
  (many logins must not slow it). The role comes from the user DB
  (`gui_role`), never from the request. A call without a GUI role or with the account switched off: refused like a
  wrong password.
- A failed login goes to Security as `login_fail`, service `gui`: ban from 3 per hour, a wait per account
  (`login_waits`), as for web_sys and PRP; no warning before. Over an SSH tunnel every login comes from
  127.0.0.1, which is on the protected list (N47) and never banned: there the brake is the account alone, at most
  3 failures per account and hour, then the account waits whatever the address, with a Security notice the first
  time. The answer to a failed login is always the same
  (`AuthFailed`, 401), whatever the reason.
- At most one login per call (R68, SECURITY>KOORDINATION-405 S4, decided by DEV-Koordination): a successful login
  of a call that is logged in already ends the old login (`session_end`, why `replaced`; its control connection is
  then closed like after a logout, without a `slow_client` report). `max_gui` counts the other calls only, so one
  account, also with a stolen viewer password, never holds more than one place. The old login ends only when the
  new one is in place (password, role, account and lock checked); a failed login never ends it.
- The core registers the client (`clients.registry(core).register('net', role)`); `client_id` is issued by the
  core, never chosen by the client (M2). One `NetSession` per login.
- The password is never written to a log, never kept by the core after the check and never stored by the GUI
  (the connect dialog asks every time or takes it from the system's password store).

### 4.2 Token (MUSS 2)

- At least 256 bit from `secrets.token_urlsafe(32)`; the core keeps only its hash; compared with
  `hmac.compare_digest`.
- Never in a URL, never in a log line (log scan test), never on the disk of either side.
- **Bound to the TCP connection** on which `login` ran (the control connection), also under TLS; never to a TLS
  session, which session resumption could hand to a second connection. The same token
  on another connection is refused (401), and the attempt is logged throttled. The event connection binds itself
  with a ticket (§4.3).
- Lifetime: invalid after `idle_s` (900 s) without a request, after `max_s` (12 h) in any case, and at once on
  `logout`, when the **control** connection closes (a broken event connection does not end it: a new ticket, §4.3), on a password or role change of the account, when the account is switched
  off, when the same call logs in again (`replaced`, §4.1), when "remote off" is set and when the core restarts (tokens live in memory only). A client then logs in again
  (§6.5).
- TB-FG-2 (R75): when the control connection closes, a login with a resume secret is not ended at once but
  waits for its client (§4.2a); only after `resume_s` without a resume it ends (`connection_closed`).

### 4.2a Resume after a stall: `POST /gui/v1/resume` (TB-FG-2, SECURITY>WEB-81)

A data stall of about 10 s (the client gives a request up after `REQUEST_TIMEOUT_S` and closes the connection)
must not cost the password. The login answer (§4.1) carries:

- `resume`: a single-use resume secret, `secrets.token_urlsafe(32)`; the core keeps only its SHA-256, compared with
  `hmac.compare_digest`. Treated like the token: never in a URL, a log, a file, a cache or a crash report; the client
  keeps it in memory only and drops it on logout and when the window closes.
- `resume_s`: how long the core keeps a detached login: 60 s by default, clamped to 10..120 s (`RESUME_S`,
  `RESUME_MIN_S`, `RESUME_MAX_S`); 0 (and `resume` = `''`): resume is off, the login ends with its connection as
  before.

Detached: the control connection closed. The login takes no request and no events (its event connection is
unbound and closed); `idle_s` and `max_s` go on - a resume is no request and never resets them.

`POST /gui/v1/resume` on a new connection, without a token and without a password:

    {"proto": ["gui/1"], "resume": "<secret>"}
    -> {"token", "ticket", "resume", "resume_s", "role", "client_id", "proto", "resync": true,
        "idle_s", "max_s", "remote_system", "queries", "commands"}

- Single use: the answer carries a new token, ticket and secret; the old ones are void. The client attaches its
  event connection with the new ticket (§4.3) and resyncs (`resync`: the event stream is new; what waited for the
  old connections - job_done, partial answers §5.3 - is gone; a command in flight is "result unknown", §5.2a).
- One control connection (SOLL 1): if the old control or event connection is still (half) open, the core closes it
  at once, as for `replaced`.
- The rules of the **new** connection count (MUSS 1): a login made over TLS resumes only over TLS (else refused: a
  new login is needed); without TLS only from the same address group (IPv4: the address, IPv6: its /64); with TLS
  another address is allowed, with audit `resume_ok` `ip_changed` and a Security Center notice. N199 (home network
  without TLS) is checked at accept as for every connection, P137 at each answer.
- The step-up is not taken over (MUSS 2): after a resume a command or reveal that needs it answers `StepUpRequired`
  until `step_up` (§4.5) ran again.
- Rights fresh (SOLL 2): the account is checked again (role, GUI password, switched off); a changed account ends the
  login (`account_changed`) - no resume, a new login gives the new role.
- Never after `logout`, `replaced`, "remote off", a password or account change, `max_s`, `idle_s` or a core restart:
  these end the login for good.
- The answer to a wrong, foreign, used or expired secret is always the same: 401 `AuthFailed`
  "resume not possible, log in again" - the client then logs in again. While the address waits in the login brake a
  resume is refused the same way; an unknown secret counts into the brake as `login_fail` (a secret of a login that
  ended in the last 120 s does not). Audit `resume_ok` / `resume_fail` (why from a fixed list) with `tls`.
- The client shows "reconnecting" instead of "lost" while it tries; a resume answer that refuses: lost as before.
- A stolen secret (CORE>WEB-12 SOLL 1, SECURITY>WEB-83 KANN 1): a used secret shown again within 120 s (a copy of
  it is around), or the right secret on the wrong way (without TLS from another address group, or without TLS for a
  TLS login) ends the login at once (`resume_misuse`), with audit `resume_fail` (why `reused`, `ip`, `tls`) and a
  Security Center notice; a replay is reported as `token_reuse`. None of these counts into the login brake. The
  real client then logs in again (a resume answer lost on the way ends the same way: the retry shows a used secret).

### 4.3 The event connection: `POST /gui/v1/events/attach`

```
-> {"ticket": "<the ticket of the login answer>"}
<- {"ok": true, "seq": 0}
```

- The request carries `Authorization: Bearer <token>` **and** the ticket (Security MUSS 1 to S3.0); both belong to
  the same login, and the source address is that of the control connection. A ticket without its token, with
  another token or from another address is refused (`AuthFailed`). The ticket (256 bit) is single use and valid
  10 s.
- From then on the connection is the event connection of that login: it takes only `GET /gui/v1/events`. A new
  ticket comes from `POST /gui/v1/ticket` on the control connection (after an event connection broke).
- Decided (O1, Security and DEV-GUI): two connections with a ticket, no second password check. One connection only
  would put every `call` behind the long-poll and miss the 200 ms target.

### 4.4 `POST /gui/v1/logout`

Ends the token, the event subscription and the `NetSession`; open jobs run to their end, their `job_done` is
dropped. Answer `{"ok": true}`.

### 4.5 `POST /gui/v1/step_up` (S4, R69, SKIZZE_FERN_ADMIN_TRANSPORT §5)

```
-> {"password": "..."}                 (Authorization: Bearer <token>, on the control connection)
<- {"ok": true, "valid_s": 600}
```

- The admin of the login enters the GUI password again, after the core answered a reveal with `StepUpRequired`
  (§7, O9) while `web.gui.step_up` is on (default off, N173 F4; set only at the core's computer: Settings ›
  Services › "Remote GUI", or `PoPT.py --web gui on|off --web-step-up on|off`, audited).
- Only an admin login (else `Refused`). Checked like a login: `check_gui_login` for the login's call; the role
  must be the login's. Braked like one: `login_wait` for call and address; a refusal or a raising brake
  refuses without checking the password. A wrong password reports `login_fail` (counts into the login brake).
- Ok: `ClientRecord.mark_step_up()` - it holds `clients.STEP_UP_S` (600 s) for this login, a new login has none.
  Audit `step_up` (call, address, login); a failure `step_up_fail` with why `bad_pw` or `waiting`.
- A failure answers 403 `Refused` (`step-up failed`), never 401: the login itself stays. The password is never
  kept, never logged, never in an audit line.
- The client asks the user each time, never keeps the password, and then sends the refused request again, as a new
  request (O9).
- The listener hands the peer address of each login to the core (`ClientRecord.peer`): the core's `secret_read`
  audit line names it (SKIZZE §3).

## 5. Queries and commands

### 5.1 `POST /gui/v1/query`

```
-> {"name": "channel_detail", "args": {"ch_id": 3}}
<- {"ok": true, "value": {...}}
-> {"name": "channels"}                               (a snapshot)
<- {"ok": true, "value": [...], "version": 17}
```

- `name` and `args` exactly as `UiClient.query(name, **args)`. The core runs `queries.run_query(core, 'net',
  role, name, args, client=client_id)`: unknown name, role too low, `local_only`, wrong arguments, too many open or
  too many queries are refused before anything runs (`QueryRefused`).
- A snapshot answers at once with its frozen value and `version` (0 before the first build).
- A job query: the request waits at most `JOB_WAIT_S` (0.5 s) in the core, then `QueryTimeout`. A query marked
  `slow` answers `{"ok": true, "job_id": n}` at once; its result comes as `job_done` with `result` to this client
  only (CORE-94, at most `RESULT_MAX_BYTES` 192 KiB, at most 2 unread results).
- **Secrets** (R69, §8): the answer is redacted (`leaks.redact_result`, values under secret and address keys
  `'***'`); an entry marked `secret_result` is refused (403). With `"reveal": true` (a bool, else `WireError`;
  also with `"async": true`) the client asks for the unredacted answer, after the user chose "show":

  ```
  -> {"name": "userdb.access", "args": {"call": "MD2ABC"}, "reveal": true}
  <- {"ok": true, "value": {...}, "secret": true}
  ```

  The core's gate decides before anything runs (§8 `secret_read`): below admin 403 `QueryRefused`, without a fresh
  step-up while `web.gui.step_up` is on 403 `StepUpRequired` (§4.5), over 30 reveals of the account in an hour
  429 `QueryRefused`. A granted synchronous answer (job query, snapshot) carries `"secret": true` in the envelope;
  a slow or async one carries it in `job_done`. Hashes and key material stay `'***'` also then. The client keeps
  a `secret` answer in no cache (`ui_query_cache`), writes it into no log or file and shows it masked.
- **Rule for the GUI (§10):** in the Tk thread only snapshots and asynchronous calls; a synchronous job query from
  the Tk thread is a fault (ratchet S3.4b).

### 5.1a Asynchronous queries: `query_async` (S3.4c)

```
ticket = client.query_async(name, args, done, owner=None)   # int > 0, or 0: refused at once (no done)
client.cancel(ticket); client.cancel_owner(owner)           # no done after that
client.poll()                                               # the GUI's fetch tick (Tk thread): due done calls
```

- `done(ok, error, value)` runs only inside `poll()` (the thread that calls it, the Tk thread), never in a network
  or core thread. Every ticket gets exactly one `done` unless it was cancelled before. Refusal, timeout,
  `JobFailed` and transport errors all come as `done(False, short text, None)`, never as an exception. Refusals
  that are known without a round trip (unknown name, arguments by the registry, limit full) give ticket 0 and no
  `done`.
- Order **per name**, head of the queue: a newer answer of a name is held until the older tickets of that name are
  done (or ended by their deadline), so an older answer never overwrites a newer one. Different names do not wait
  for each other.
- `owner` is a key (str or int), never a window object: the client holds no window.
- **Wire:** no new way and no new message kind. `POST /gui/v1/query` takes an optional `"async": true`; the answer
  comes at once: `{"ok": true, "job_id": n}` or a refusal as for a query (`QueryRefused` 403/400/429). The result
  comes as `job_done(name, ok, error, id, tag, result)`, the event of the `slow` queries, to the asking login only
  (`tag` = its `client_id`). A snapshot is answered by the client itself (it has the snapshot) in the next `poll`.
  `cancel` is on the client side only (nothing on the wire; a query has no side effect, the job runs to its end).
- **Connection lost, `resync` or logout:** every open ticket ends with `done(False, 'no connection to the core')`;
  a `job_done` after that finds no ticket and is dropped.
- **The client closes (`LocalClient.close()`, R67 CORE-120):** the same - every open ticket gets `done(False, 'no connection to the core')` once, inside `close()` in the closing thread; after that the book is empty and a late answer is dropped.
- **Limits:** open asynchronous queries per client `MAX_OPEN_ASYNC`: net 8, local 32 (opening many windows at
  once); beyond that ticket 0 (net: 429), logged throttled with the name of the query (`ui_async_full`, once per
  minute and name). The rate `RATE_PER_S` counts them like queries. A result is at most `RESULT_MAX_BYTES`
  (192 KiB) in the wire form, else `done(False, 'result too large', None)`. Client-side deadlines (then
  `done(False, 'timeout', None)`, a later answer is dropped): job `JOB_WAIT_S` + 10 s over the net, `JOB_WAIT_S`
  locally; `slow` 60 s.
- **Rights:** the same check as `query` (origin, role of the login, `local_only` fail-closed, argument types);
  async is another way back, no new right. A `local_only` name is refused over the net also with `"async": true`.
- **What the server enforces (SECURITY>CORE-48), whatever the client does:**
  - The limits are counted by the server from the origin it issued (`clients.MAX_OPEN_QUERIES_BY_ORIGIN` local 4,
    net 2 for waiting queries; `MAX_OPEN_ASYNC` local 32, net 8), over the net **per account**: all logins of one
    call share them, and a job stays counted until it ended in the core, also after logout and a new login.
  - A synchronous query that gave up (`QueryTimeout`) frees its place at once, and its waiting job leaves the
    queue at once (`JobRunner.discard`, CORE-109/CORE-112): it counts nowhere any more. The rate is shared per
    account as well.
  - `job_done` of an asynchronous job goes to the event stream of the login that started it: the server keeps
    its `client_id` (issued by the core, never sent by the client) as the address; a second login, also of the same
    account, never sees it.
  - At the delivery the server checks again: the login must still be there (logout, account off, role change end
    it) and its role must still cover the name; else `job_done` comes `ok: false` without a result.
  - The size (`RESULT_MAX_BYTES`) is checked on the server before the result goes into the stream; the result is
    built by the same query function as `query`, so the same masking by role applies.
  - `ui_async_full` logs only a registered name, throttled per account and name.
- **LocalClient:** never waits; snapshot read at the call, job and `slow` queued (`notify=False`, the answer kept
  in the client's list), all delivered in `poll`. The test stand counts `query_async` as "does not wait".

### 5.1b Versions of several snapshots at once: `snapshot_versions` (R68, GUI waiting points)

```
client.snapshot_versions(['channels', 'ports', 'core_state'])   # -> {'channels': 18, 'ports': 5, 'core_state': 3}
```

- One call instead of one `snapshot_version(name)` per name (the GUI's round at login, after `resync` and its
  safety round every `MAX_AGE_S`). The answer has exactly the names the client may read now; a name that is
  unknown, not a snapshot, `local_only` for this origin or above the role **is missing** from the dict (no error,
  no hint which of the reasons). 0 = known, not built yet (as `snapshot_version`).
- **Rights:** the same check as reading the snapshot with `query` (origin, role, `local_only` fail-closed); a
  check that raises leaves the name out. Never more than `snapshot_version` gives.
- **Wire:** none. Over the net the client reads the `versions` table of its last bundle (§6.3), which the server
  already built by the login's role; nothing is asked per call. Locally the client reads the core's version table.
- **Limits:** at most `queries.SNAP_NAMES_MAX` (64) names per call; more, or not a list/tuple of str: `ValueError`
  at once (a programming error of the caller, no partial answer). Never waits, never takes the rate (it is no
  request).


### 5.2 `POST /gui/v1/call`

```
-> {"name": "chan.set_rnr", "args": {"ch_id": 3, "on": true}}
<- {"ok": true, "job_id": 4711}
```

- As `UiClient.call(name, **args)`: `commands.dispatch(core, 'net', role, name, args, client=client_id)`. The
  answer only says that the command was queued; its end comes as `job_done(id, ok, error[, result])` over the
  events, to the sender's subscription only (M3).
- `"reveal": true` as in §5.1 (a bool, else `WireError`): only for a command with a result; its `job_done` then
  carries `secret: true`. A `secret_result` command (`udbsync.key_new`, `bbs.fwdneg_code`, `converse.console`)
  runs from the net only with a granted reveal - never run and the result dropped.
- Refused before it is queued (`CommandRefused`, 403 or 400, §7): unknown name, role too low, `local_only`,
  arguments, `choices`, rate, a full job queue (`jobs.NET_JOBS_MAX` 24 per queue, so two accounts at 2 + 8 each leave room for a third; the local sysop keeps room).
- Job names carry the source (`net3:chan.set_rnr:3`), so one GUI does not block another; a second command with the
  same job name while the first waits is refused (the GUI queues frequent commands itself, e.g. `sound_access`).
- **viewer never writes** (Security SOLL 5): in the core, not in the GUI. Every command has its own role in the
  table; a command without one counts as admin (fail-closed).
- **Audit** (SOLL): every writing command with account, role, command, target and source IP. A command that sends
  over radio names the account in the log (call responsibility). **viewer never sends.**

### 5.2a Connection lost before the answer: result unknown (PRIO 98, R68)

A writing command (every `call`: `cfg.set`, `routing.audit_set`, `chan.set_courtesy` ...) that was sent over the
net and whose end the client did not learn has a **third outcome: "connection lost - result unknown"**. It is
neither success nor error: the command may have run, run in part or not at all.

```
job = client.call('cfg.set', area='routing', value=..., base_version=7)
#  > 0  the core queued it (job_id); its end comes as job_done
#  < 0  sent, but no answer came: a local id, its job_done (unknown) follows in the client's next delivery
#    0  refused (an error answer, §7, or nothing was sent): no job_done
```

- **When unknown** (the client decides it; the server sends nothing new):
  - the `POST /gui/v1/call` was sent (also in part) and no complete answer came: connection closed or reset,
    read timeout, a short or broken body (not wire data);
  - the answer `{"ok": true, "job_id": n}` came, then the event connection ended, a `resync` came or the login
    ended (logout, `AuthFailed`, the client closes) before its `job_done`: the `job_done` may have been in the
    lost part of the stream.
- **Not unknown:** an error answer of §7 (`CommandRefused`, `AuthFailed`, `Unavailable`, `WireError`, `TooLarge`,
  `Refused`, `ProtocolMismatch`) means the command was not queued: `call` gives 0 as before. A connection that
  could not be opened (nothing sent) is the same: 0. A `job_done` with `ok: false` is `JobFailed` as before.
- **Form:** the client delivers one `job_done` per such command to its own subscriptions, as if it came from the
  core: `{"id": <job_id or local id>, "name": <command>, "ok": false, "error": "connection lost - result unknown",
  "unknown": true}`. `ok` stays false, so code that reads only `ok` never shows a success; the third state is the
  field `unknown` (`call_book.is_unknown(fields)`). The text is the constant `call_book.RESULT_UNKNOWN`, never a
  server text, never a path or a token.
- **Exactly once:** every command the client sent gets exactly one end: its real `job_done`, or the unknown one.
  A real `job_done` that arrives after the unknown one (the same login after a `resync`) is dropped, logged at
  debug only. Limit: the client remembers an id that ended as unknown for `call_book.ENDED_KEEP_S` (1 h)
  and at most `call_book.ENDED_MAX` (4096) ids; a real `job_done` later than that would end it a second time
  (a login lasts at most `MAX_S`, a stream that late is not expected).
- **The caller reloads:** after an unknown result the caller reads the affected state again (snapshot, `cfg.get`,
  the list of the window) before it shows a value or lets the user change it again; a config write that comes back
  `StaleVersion` then is the normal case. The GUI shows the third state itself (DEV-GUI, on this field).
- **Never repeated by the client:** the client never sends an unknown command again by itself (it could run twice:
  a second radio transmission, a second link). Only the user decides that, after the reload.
- **Limits:** at most `call_book.MAX_OPEN` (64) open commands per client (sent, or waiting for `job_done`); beyond
  that the oldest waiting one ends as unknown at once (its `job_done` would no longer find a waiter,
  `ui_access.JOB_WAITERS_MAX` 64). Are all 64 still being sent (no answer yet), a further `call` is refused with 0
  and not sent. No deadline of its own
  while the connection stands: a command can wait in the job queue.
- **Rights and audit:** unchanged. The server audits every command it queued (§5.2), also when its answer got lost
  on the way back; nothing of this travels on the wire.
- **LocalClient:** unchanged. It has no transport; its `close()` ends the GUI's waiters as before
  (`ui_events_tk.lost_client`).
- **Build:** the book `core/ui_port/call_book.py` (`PendingCalls`, Tk-free, any thread) is the client side the
  NetClient (S4, DEV-GUI) uses: `sending(name)` before the POST, `accepted` / `refused` / `no_answer` with its
  answer, `done(job_id)` for each `job_done` of the stream, `lost()` on connection loss, `resync`, logout and
  `close()`.

### 5.2b Commands without waiting: `call_async` (R68, GUI waiting points)

```
ticket = client.call_async(name, args, done=None, owner=None)   # int > 0, or 0: refused at once (no done)
client.cancel(ticket); client.cancel_owner(owner)               # the same book as query_async (§5.1a)
client.poll()                                                   # done(ok, error, result) of due tickets
```

- For commands the GUI sends often or from the Tk thread (`notify.popup_take`, `alarm.reset`, `chan.bell_ack`,
  `sound.speak`, `ft.ask_available`, `cfg.set`): `call` waits over the net for the job id (one round trip);
  `call_async` never waits. The client sends in the background and binds the job id when its answer comes.
- `done(ok, error, result)` runs only inside `poll()` (the Tk thread), exactly once per ticket unless cancelled:
  - the command ran: `done(True, '', result)` (`result` only for `command(result=True)`, else None);
  - it failed (`JobFailed`): `done(False, text, None)`, over the net the general `NET_ERROR` text (§7);
  - refused after sending (an error answer of §7, e.g. rate or a full job queue): `done(False, short text, None)`,
    the short text is the error class of §7 with its `msg` through `safe_text`, never a raw server answer
    (SECURITY>CORE-63);
  - **connection lost, `resync`, logout or `close()` before its end: `done(False, call_book.RESULT_UNKNOWN,
    None)`** - the third result of §5.2a (`call_book.is_unknown(error)`); the caller reloads, the client never sends
    it again.
- Refusals known without a round trip (unknown name, arguments, `choices`, role or `local_only` by the registry,
  the client's limit full) give ticket 0 and no `done`, logged throttled (`ui_call_async_refused`, registered names
  only).
- **`done=None`:** fire and forget - the ticket counts against the limit and ends as any other, no callback.
  Only for commands whose failure the user need not see (`alarm.reset`, `chan.bell_ack`, `notify.popup_take`);
  never for writing config, rights or security commands (`cfg.set`, `userdb.*`, `security.*` ...): the user would
  see neither `JobFailed` nor `RESULT_UNKNOWN` and take a value not written for saved (SECURITY KANN).
- **The job-name rule holds as for `call` (§5.2):** a second command with the same job name (the same command and
  key, e.g. `notify.popup_take` twice) while the first still waits is refused: ticket 0, no `done`. That is the
  core's rule against flooding one job queue, not a limit of `call_async`; the GUI queues such frequent commands
  itself (O6) and sends the next after the `done` of the one before.
- **Order:** the client sends the `call_async` of one client in the order they were made (one sender, FIFO), so two
  `cfg.set` of different areas arrive in their order; the core runs them in its job queues as for `call`. `done` comes per ticket when
  its end is known (no hold-back by name: a command has its effect in the core, not in the window).
- **cancel** ends only the waiting for the answer (no `done`); it never withdraws the command, which may already
  run. A late end is dropped.
- **Wire:** none new. The client sends `POST /gui/v1/call` as for `call` and binds the `job_id`; the end comes as
  `job_done` (§5.2) to the sending login only.
- **Rights and limits:** the same check as `call` on the server (origin, role of the login, `local_only`
  fail-closed, arguments, `choices`, the rate and the job queues per account, SECURITY>CORE-48); `call_async` is
  another way to wait, no new right, no new limit on the server. On the client at most `MAX_OPEN_CALLS` open
  tickets: net 8 (the job room of one account), local 64; beyond: ticket 0. No deadline of its own while the
  connection stands (a command can wait in the job queue); locally `close()` ends every open ticket with
  `done(False, 'no connection to the core', None)` as for query_async.
- **Audit:** unchanged: the server audits every net command it queued (§5.2), the core's own audit (e.g. `cfg`
  `area_set`) names the user as for `call`.
- **LocalClient:** queues at once (`commands.dispatch`), never waits; the end goes into the book from the job
  thread, `done` in the next `poll()`.


### 5.3 Large results in parts (TW-P147, R75)

A wire message is at most `wire.MAX_TEXT_BYTES` (256 KiB, §2). Many answers are larger at live size: the MH list,
the User-DB overview, the BBS forward queue (`bbs.fwd_queue` 1.2 MB with 7000 entries), `routing.snapshot`.
Before R75 such an answer went out as it was, the client could not read it and closed the connection. Since
8470e313a it is refused (`result too large`, connection open). With this section it travels **in parts**: an
answer of any size up to `result_max` reaches the client whole, and nothing breaks the connection. The pages of
single queries (`mh.list` `next`, User-DB, slim routing) stay: they keep the GUI fast, the parts keep it working.

**Capability, not a new protocol version** (§3: a new way and an optional field). The client announces it at
`login` with `"caps": ["parts"]`; the core answers with `"caps": ["parts"]` and `"parts": {"part_bytes": 131072,
"result_max": 16777216}` when it speaks it. Only a login that announced `parts` gets parts.

**Which answers.** Every answer of the core that carries a result: `query` (job query and snapshot), the result of
a `slow` or `async` query and of a command with a result in `job_done.result` (§5.1, §5.1a, §5.2). Not: `login`,
`events` bundles (they are cut by bytes, §6.1), `ticket`, `logout`, `step_up`, errors.

**The first answer.** When the wire form of the result (`wire.dumps(value)`, UTF-8) is at most `part_bytes`
(128 KiB) nothing changes. Above it the core builds a **transfer** and answers in place of `value` (or of
`job_done.result`):

```
<- {"ok": true, "transfer": {"id": "t7Qa...", "parts": 9, "bytes": 1153024, "sha256": "<hex>"},
    "part": {"n": 0, "data": "<base64>"}, "version": 17}
```

- `id`: 128 bit random (base64url), valid only for this login and this result. The core keeps it under the
  login's client id (not the token, which a resume changes); it never goes into a log or an audit line (K1).
- `parts`: their count N; `bytes`: the length of the whole UTF-8 text; `sha256` over it.
- Part `n` is the base64 (RFC 4648, no line breaks) of bytes `n*part_bytes .. (n+1)*part_bytes - 1` of the text.
  Base64 keeps a part at a fixed size (128 KiB -> 171 KiB in the message), whatever the text holds.
- Part 0 comes with the first answer. `version`, `secret`, `job_id` of the envelope stay as they were.
- In `job_done` the event carries `"transfer": {...}` and no `result` and **no part** (an event bundle stays small);
  the client fetches part 0 too, in a thread of its own (never in the events thread).
- A `secret` result carries `"secret": true` in `transfer` too; it is fixed for the whole transfer.
- The transfer is a frozen copy of the result at its time (`version` of the envelope). A `snapshot_changed` during
  the fetch does not change it; the client reads anew after the end as for any answer (PLAN-PROTOKOLL>CORE-2 S2).

**The other parts: `POST /gui/v1/part`** (control connection, token as for `query`):

```
-> {"transfer": "t7Qa...", "n": 1}
<- {"ok": true, "transfer": "t7Qa...", "n": 1, "of": 9, "data": "<base64>"}
-> {"transfer": "t7Qa...", "cancel": true}
<- {"ok": true}
```

- The core answers the parts in any order and again (a lost answer: the same bytes), also two at once on two
  connections of the login (S3): nothing is refused, each answer keeps the transfer from its idle end while it is
  on its way, and `part_max_s` bounds the whole - parallel requests cannot stretch it. The PoPT client asks them in
  order, one request at a time, `n` from 1 (from 0 for a `job_done`) to N-1, and sends `cancel` when the result is
  whole or broken (`cancel` is idempotent: `{"ok": true}` also for a transfer that is gone). A part outside 0..N-1,
  a transfer of another login or one that is gone: 410 `Gone` ("transfer gone"; 410 so that it differs from an
  unknown way, which the listener refuses 403 `Refused` 'unknown way', KOORDINATION>CORE-164). The client then
  ends the call with `JobFailed` 'transfer gone' and **never asks again by itself**
  (PLAN-PROTOKOLL>CORE-3 N1: with S1 a third large query would drop the oldest transfer, which would ask again and
  drop the next - a loop); the caller (the GUI) loads anew when it wants to. It never mixes parts of two transfers.
- **Checks of the client, before it keeps anything** (SECURITY>CORE-122 SOLL 1; `core/ui_port/net/assemble.py`):
  (a) `bytes` at most its own limit and `parts == ceil(bytes / part_bytes)` of the login answer - checked before a
  buffer is made, else `cancel` and 'transfer broken'; (b) each part answer: the same `transfer`, exactly the `n`
  asked, `of == parts`, the length `part_bytes` (the last: the rest); (c) base64 decoded strictly
  (`validate=True`), more bytes than announced: broken; (d) `secret` of each part equal to that of the transfer,
  else broken (a mixed result never reaches a cache). At the end the length and `sha256`, then
  `wire.loads(text, limit=bytes)`.
- **Interleaving:** a part is an ordinary request. Between two parts the client sends its other queries and
  commands; a large result never holds the control connection longer than one part. The event connection is not
  touched.
- **Time:** each part request has the request timeout of the client (`REQUEST_TIMEOUT_S`), not the whole transfer.
  The core drops a transfer `part_idle_s` (30 s) after its last **delivery** (PLAN-PROTOKOLL>CORE-2 M2): the idle
  clock starts only once an answer naming the transfer is written to the client - the query answer with part 0,
  a part answer, the events answer carrying the `job_done` (`Response.sent`, called by `web/server.py` after the
  write; `GuiApi.delivery_hook`, `TransferStore.delivered`). While a part answer is on its way there is no idle
  time; before the `job_done` is delivered (a full events queue, a late long poll, a reconnect of the event
  connection) only `part_max_s` holds. In any case it goes `part_max_s` (600 s) after it was built, a `secret`
  one after 60 s (SECURITY>CORE-122 SOLL 2).
- **Rights:** the result is built and redacted (`leaks.redact_result`, §8 `secret_read`) once, with the rights at
  the time of the request, as before. Before each part the core checks again that the login is valid and that its
  role still covers the name (as for `job_done`, SECURITY>CORE-48; for a query also `local_only` with `net_admin`);
  else the transfer is dropped and the part answers 410 `Gone`. A `secret` transfer is marked `"secret": true` in each part answer; the client handles it as a
  `secret` answer (no cache, no log, masked).
- **End of a transfer:** `cancel` (the client sends it when the result is whole), logout, end of the login (any `ended` reason, §6.1),
  closed control connection, "remote off", `part_idle_s`, `part_max_s`. The core then frees its bytes at once and
  sends nothing more of it: the core never pushes parts, the client pulls.
- **A command's result** (PLAN-PROTOKOLL>CORE-2 M1): the command ran when its `job_done` comes. When its result
  cannot reach the client (too large for `result_max` - already in the core, `jobs.ResultLost` -, busy, `Gone`,
  'transfer broken', no connection while fetching, or the stand-in of §6.1) the `job_done` keeps `ok` and `error`
  as they were, `result` is `null` and `"result_lost": "<why>"` says why - never `ok: false`, which would invite
  sending the command again (§5.2a). The caller's `done` gets `(True, 'ran, result not received: <why>', None)`
  (`NetClient` and `LocalClient` alike, TW-R77-2/-3). A query (job name `<client>:?<query>:<n>`) fails with
  `ok: false` and the reason: asking again is harmless.
- **Reconnect:** a new login has no transfers of the old one; the caller loads anew (an open `query_async` ends with
  `done(False, 'no connection to the core')` as before, §5.1a).
- **Resume** (TB-FG-2, §4.2a): the login goes on, its open transfers do not - the client resyncs, a part asked
  again is 410 `Gone` and the call ends with 'transfer gone' (a command's result: `result_lost`, above). The new
  event stream shapes `job_done` as the old one; the resume answer carries `caps`/`parts` again when the login had
  them.

**Limits.**
- `result_max`: the largest result in parts, setting `web.gui.result_max` (bytes, default 16 MiB, at most 64 MiB,
  a higher value becomes 64 MiB, below 256 KiB the default). Changed only at the core's computer: from the net any
  change of it is refused (`net_admin.gui_change`, SECURITY>CORE-122 KANN 1). For a login with `parts` it is also
  the bound of slow and async results and of command results (`queries._limit_of`, the login's client record);
  every other client keeps `queries.RESULT_MAX_BYTES` (192 KiB) for them. Above it, or above `part_bytes` for a login without `parts`: `JobFailed` "<name>: result too large
  (<n> bytes, at most <max>)": a synchronous query gets the error answer of §7, a `job_done` of a query comes `ok: false` with
  that text, one of a command keeps `ok` with `result_lost` (above). The connection stays. One WARNING per minute and name with way, name
  and size, never content (`size_guard.note`).
- For a login without `parts` the text says why: "<name>: result too large for this client (<n> bytes, at most
  262144; a newer PoPT GUI fetches it in parts)".
- Core memory: open transfers per login at most `TRANSFERS_PER_LOGIN` 2 (as the 2 assemblies of the client) and
  the larger of `result_max` and `TRANSFER_BYTES_MAX` / 4 bytes together (so one login holds a quarter, but always
  room for one result of `result_max`); a new one beyond that drops the login's own oldest (`Gone` for it,
  PLAN-PROTOKOLL>CORE-2 S1). For all logins together `TRANSFER_BYTES_MAX` 64 MiB: a new transfer beyond it is
  `JobFailed` "<name>: busy,
  too many large results open" (429); nothing of another login is dropped, and the client does not ask again by
  itself (S5).
- Client memory: the client takes a transfer only up to its own limit (`NetClient.result_limit`, default 16 MiB,
  at most 64 MiB) and keeps at most 2 assemblies open at once (more wait up to the request timeout); above: it
  cancels the transfer, the call gets `JobFailed` 'transfer broken: ... this client takes at most ...'. Parts are joined into one buffer of the announced length; a part of other
  length or a wrong `sha256` ends the transfer with `JobFailed` 'transfer broken'.
- The text is read with `wire.loads(text, limit=result_max)`; the depth limit (`MAX_DEPTH`) holds as for every
  message.

**Older and newer sides.**
- Older client (no `caps`), new core: a result over 256 KiB answers `JobFailed` "... too large for this client ...",
  connection open (since 8470e313a). A result up to 256 KiB as before.
- New client, older core (no `caps` in the login answer): the client asks no parts; a too large answer of that core
  comes as `JobFailed` (8470e313a) or, from a core before it, as an oversized body: the client reads it whole and
  reports `JobFailed` 'result too large', the connection stays (§6.7). An answer whose `Content-Length` is over
  16 MiB (`client.ANSWER_MAX`) is not read: the connection is built anew (PLAN-PROTOKOLL>CORE-2 S4).
- Same PoPT version on both sides: parts.

**Errors (§7):** new class `Gone` (410): transfer unknown, gone or of another login. Status per case (S5):

| Case | Status | Answer |
|---|---|---|
| a part of a transfer that is gone, unknown, of another login, `n` outside 0..N-1 | 410 | `Gone` "transfer gone" |
| `result too large` (over `result_max`) | 400 | `JobFailed` (as every failed job, §7) |
| `result too large for this client` (no `parts`, over 256 KiB) | 400 | `JobFailed` |
| `busy, too many large results open` (first answer or a `job_done`) | 429 | `JobFailed` |
| a part request of a login that ended | 401 | as every request |

On `busy` the client never asks again by itself - neither the first answer nor a part (as for every 429, §6); the
user loads anew. `cancel` of a transfer that is already gone answers `{"ok": true}` (idempotent, K2).

**Logging:** one WARNING per minute and name with way, name and size; never a transfer id, never content.

**Code:** `core/ui_port/net/transfers.py` (the core's store), `core/ui_port/net/assemble.py` (the client's checks),
`GuiApi._sized_answer` / `_shape_event` / `_part`, `NetClient._pull` / `_pull_job`. Tests:
`tests/test_gui_parts_p147.py`.

## 6. Events

### 6.1 `GET /gui/v1/events?seq=N&wait=S`

```
<- {"seq": 1043, "events": [{"seq": 1041, "kind": "channel_changed", "f": {"what": "status"}},
                            {"seq": 1042, "kind": "snapshot_changed", "f": {"name": "channels", "version": 18}},
                            {"seq": 1043, "kind": "job_done", "f": {"name": "chan.set_rnr", "ok": true,
                                                                  "error": "", "id": 4711, "tag": "net3"}}],
    "versions": {"channels": 18, "ports": 5}, "remote_system": false}
```

- `remote_system` as in the login answer (§4.1), in every answer but `resync`. When the login ended while the request waited, the answer also
  carries `"ended": <why>` (R71): `logout`, `replaced`, `idle`, `max_age`, `account_changed`, `password_changed`,
  `remote_off`, `connection_closed`, `check_failed`, `listener_stop`, anything else as `ended`; the client shows
  why and asks for the password again. An events request with the token of a login that ended in the last
  120 s (`tokens.GONE_KEEP_S`, at most 64) answers `{"seq": 0, "events": [], "ended": <why>}` instead of 401: only
  the holder of the token learns it. Nothing else of the login travels with it.

- `seq=N`: the last sequence number the client has (0 at the start). The answer has every event after it, in order.
  `wait` (1–25 s, default 25): how long the core holds the request when nothing is there.
- **Bundles every 250 ms**: the core answers at the latest 250 ms after the first new event, with everything that
  came in that time (Q10). **`job_done` and `resync` end the bundle at once** (GUI SOLL): with 200 ms round trip a
  button answers its command without the extra 250 ms.
- `f` are the fields of `events.KINDS[kind]`, plain data in the wire form. A client ignores kinds it does not know.
- **Bytes** (TW-P147-1, R75): the events of one answer are at most `size_guard.EVENTS_BYTES` (224 KiB); the rest
  comes with the next request. One event over it alone is replaced: a `job_done` of a query by `ok: false` with
  `result too large`, one of a command by `result_lost` with that text (`ok` stays, §5.3), any other by `resync` (`{"dropped": 1}`). A `job_done` with a large result carries `transfer`
  instead (§5.3).
- What reaches a client: `roles.KIND_ROLE` (allow-list by role), never `LOCAL_KINDS` over the net, `job_done` only of
  its own jobs, `snapshot_changed` only for snapshots that are not `local_only` and whose query role the client has
  (`events.Subscription._may_see_snapshot`, R66).

### 6.2 Sequence numbers and the 30 s tail (Core SOLL S3)

- One counter per subscription, from 1, without gaps, never reset while the token lives.
- The core keeps the events of the last 30 s (at most `QUEUE_MAX`) after their delivery. A request with an older
  `seq` gets them again (lost answer, reconnect of the event connection within the token's life).
- `seq` older than the tail, or larger than the last one given: answer `{"resync": true, "seq": <last>}` without
  events (§6.4).

### 6.3 Versions in the stream (S3.4a)

- Each new version of a snapshot comes as `snapshot_changed(name, version)`; versions count up without gaps per
  name.
- Each bundle also carries `versions`: the current version of every snapshot the client may see. The client's
  `snapshot_version(name)` reads this table; it never asks per tick (GUI sketch §5 point 3).
- The version is a hint: on a change the GUI reads the snapshot again and takes what it gets (it may already be
  newer). Within one bundle the core may combine several `snapshot_changed` of the same name to the newest version
  (open point O3).

### 6.4 `resync`

- When the subscription's queue overflowed (`resync(dropped)` of the bus) or the requested `seq` is no longer in the
  tail.
- The client then reads all snapshots it shows again, the config areas it mirrors (`cfg.get`), and the streams from
  their own `since` (QSO and monitor have their own sequence numbers, §6.6); then it goes on with the new `seq`.

### 6.5 Order at the start and after a reconnect (GUI sketch §5 point 4)

1. `login` (control connection), 2. `events/attach` (event connection), 3. the first `events?seq=0` (subscription
   runs), 4. read the snapshots and config areas, 5. only then build the windows and send commands. Commands before
   step 3 could lose their `job_done` (R65 F2).

After a broken connection: within the token's life a new connection logs in again (§4.2: a token never moves to
another connection), then steps 2–5; with `seq` of the tail no event is lost, else `resync`.

### 6.6 Streams (QSO, monitor)

- Not over the event queue (Core SOLL S5): the events `qso_new(ch_id, seq)` and `mon_new(seq)` only wake the
  reader (coalesced per core round); the data come with the queries `qso(ch_id, since)` and `monitor(since)`
  (`streams.py`: `{seq, entries, dropped, more}`, ring of 2000 per channel / monitor).
- QSO without loss and in exact order (RX, TX, SYS, PRP); the monitor throttled and filtered at the source (50
  frames/s per GUI, Q10) with "N dropped".
- **Today both queries are `local_only`** (streams.py). Decided for the build (O2, Security):
  - `qso` from role viewer (user question 5). MUSS: own login answers never travel in clear over the net (SYS,
    BayCom and PRP answers and password lines PoPT or the sysop sends): masked in the stream.
  - `monitor` from role operator (it shows AXIP, Telnet and TCP traffic that is not public); entries of ports
    that are not radio only from admin.
  - Both with the throttle above.

### 6.6a Which connection a line, a channel row or a command belongs to (P151, R75)

A channel can change its connection between two reads (twin repair, channel move, a reconnect). The GUI files
by the connection, not by the channel number alone:

- `uid`: the AX.25 call chain (`from:to[:via]`, the key frames find their connection by) or the L4 session id.
  The same pair on a reconnect, or on two ports, has the same uid.
- `gen` (int > 0): this connection object, unique for the life of the core process (`core/ui_port/conn_gen.py`).
  A reconnect of the same pair gets a new gen. 0 = unknown.
- The `channels` snapshot rows carry `uid` and `gen`; every `qso` entry carries `uid` and `gen`; the `qso`
  answer carries `uid` / `gen` of the connection on the channel now (a new one: the window starts again).
- A QSO line is filed on the channel it was written on (the connection stores its channel with each line):
  lines of a connection that moved stay on the old channel, the next lines go to the new one. The core logs a
  WARNING when it files lines on another channel than the one the connection sits on now.
- `chan.send` and `chan.disconnect` take optional `uid` (str) and `gen` (int) - the connection the user typed
  for. Another connection on the channel by now: refused with `the connection on this channel changed (channel
  N)` and a WARNING; nothing is sent, nothing ends. Without them as before.
- `sysmsg` (`*** Disconnected ...`) and `livepath` with `reset` carry `uid` and `gen` of the connection that
  ended: the event can come after the channel holds the next connection (the core logs a WARNING then).

### 6.6b Histories in the core (A12 / PRIO 169, R83, `core/ui_port/history.py`)

User decision 30.12. (KOORDINATION>CORE-267): every GUI, the local one as the remote one, starts empty and takes
the QSO of each channel, the monitor and the pre-write text from the core it is connected to; both show the same.

- Both streams are on from the core's start (not from the first read): the rings hold what came before any window.
- Every QSO entry carries `call` (the other station), `my_call` (the own one: the QSO colours) and `enc` (its text
  encoding, `''` = UTF-8), live and restored alike; an ended connection's lines look as they did live.
- `qso.history_index()` -> `[{ch_id, uid, gen, call, my_call, enc, last, dropped}]`: every ended QSO in the rings
  (not the connection on its channel now), also on channels without a connection. `last`: UTC epoch seconds of its
  last entry; `dropped`: what the ring of the channel lost (per channel). From the net only admin (F2), refused
  below; `qso` gives a net client below admin only the connection there now (PRIO 108).
- Audit: the first read of an ended QSO by a net login (`qso.history_index`, or `qso` with entries of an ended
  connection) writes one line `gui history_read` (`by`, `login`, channels, count; no content) - once per login.
- Net answers of `qso` mask host names and addresses in the text lines (SYS, PRP) with `leaks.mask_addresses`;
  plain only for an admin on a safe transport (`secret_gate.standing`: TLS or loopback). The QSO bytes stay.
- `pre.get(ch_id)` -> `{text, sent, rev, by}`; `pre.set(ch_id, text, base_rev=0, sent=0)` -> `{rev, overwrote}`
  (a command with result). The last writer wins; `overwrote`: `base_rev` was not the current rev. `sent`: the
  characters at the start that went out already (outside 0..len(text): len(text)). `text` at most
  `PARAM_MAX_PRE_LEN` characters, no control character but line end and tab (refused otherwise). An unchanged
  text and `sent` give no new rev. Event `pre_changed {ch_id, rev, by, sent}` (role operator, net_chan gate, not
  coalesced); `by`: the facade's client id of the writer, `'local'` for the local GUI, never a token. Channel 0 is
  not shared (refused), channels 1..999. Rights: local and net admin; a net operator only on his channels
  (net_chan), and he gets the text only while the connection it was written with (uid, gen) is still there -
  else `text ''` (the rev stays): never the draft of an ended connection. From the net at most 60 `pre.set` per
  minute and account (its own bucket, `chan.send` keeps its budget; refused: "pre.set: too many changes").
  Audit: never the text (`AUDIT_REDACT`, its length only); its own line `gui pre_set` (channel, length,
  `repeated`) at most once per login, channel and minute instead of one line per command.
- Files `data/history/` (folder 0700, files 0600, `O_NOFOLLOW`): `qso.jsonl` (one journal, a line
  `{"v": 1, "ch", "seq", "e": entry}`), `mon.jsonl` (the last 500 frames, only at a clean stop, `axip` removed),
  `pre.json`. The entries are masked before they reach the ring (`core/qso_secret.py`), so the files hold no
  password line in clear. Never in `cfg.export` / GET_CONFIG or a backup (not config).
- Writes (PRIO 164): a checkpoint every 15 min only when something changed, the new entries appended in one write
  without fsync; `pre.json` whole (temp + fsync + rename) when a text changed; the journal is written anew from the
  rings (temp + fsync + rename) only when it holds more than twice the lines the rings hold and at least 1 MiB. A
  clean stop (also a restart from the menu, PRP or the service) is a last checkpoint plus the monitor;
  `close_popt(save=False)` writes nothing. Measured on Pi 2 (one simulated hour): idle 0 bytes; 3 QSOs with a
  60-byte line every 20 s 0.15 MB/h; 10 QSOs with a 120-byte line every 5 s 2.85 MB/h.
- Loading is foreign input: at most 32 MiB (the end of a larger file), lines up to 64 KiB, a schema per line,
  a broken or half last line skipped and counted (the log names the count, never content); per channel at most
  2000 entries and 1 MiB, 16 MiB together; entries come back with `restored: true` and their old `seq` (a delta
  read of before the restart stays valid, nothing twice); `conn_gen` numbers go on above the restored ones. A
  journal that could not be loaded at all becomes `qso.jsonl.bad` (old and new seq never mix). A failed audit
  write of `history_read` is tried again at the next read.
- Release note: the QSO text a GUI kept itself (`gui_channel_vars`) is not taken over once at the change.

### 6.7 The client: `NetClient` (R71, `core/ui_port/net/client.py`, GUI>WEB-11 / WEB>GUI-9)

```
client = NetClient('192.0.2.10', 10093, tls=True, pin='<64 hex characters>')
client.login_async('MD1ABC', password, done)     # done(ok, error, info) in a later poll()
client.relogin_async(password, done)             # after state 'lost'
client.step_up_async(password, done)             # done(True, '', valid_s) / done(False, 'Refused: step-up failed', None)
client.close()                                   # logout
```

- The `UiClient` of §5 (`query`, `call`, `query_async` / `call_async` with `reveal`, `snapshot_version(s)`,
  `subscribe`, `cancel`, `cancel_owner`, `poll`, `close`), `origin` `'net'`, `role` from the login. Tk-free.
- **Certificate first** (SECURITY>KOORDINATION-448): each connection (control and events, at login, relogin and
  after a broken event connection) is opened and its certificate compared with the pin - SHA-256 of the DER form,
  64 lowercase hex characters, `hmac.compare_digest` - **before a byte is sent on it**. No pin: `CertUnknown`, a
  different certificate: `CertChanged`, both with `info.fingerprint` (the certificate the station showed); the
  connection is closed, no credential leaves. The pin replaces the CA check (a station's own certificate).
  Without TLS only to this computer (loopback, an SSH tunnel), else `Refused` before connecting: a name is
  resolved first and used only when every address is loopback, the connection goes to that address
  (SECURITY>WEB-50 KANN 1).
- `done` and the events run only inside `poll()`; network errors always come through `done` (texts with the class
  in front: `AuthFailed`, `ProtocolMismatch`, `Unavailable`, `Refused`, `NoConnection`, `CertUnknown`,
  `CertChanged`). Only wrong argument types raise at once. `info` of a login: `role`, `remote_system`, `proto`,
  `popt_ver`, `warn`, `fingerprint`. The field `queries` of the login answer (§4.1) is kept as `query_names`
  (frozenset of str, `None` without the field); `ui_access.has_query` asks it of the main window's client.
- The password goes out once in the request and is kept nowhere, never logged.
- `state`: `connecting`, `connected`, `events_lost`, `lost`, `closed`; event `client_state {state, why, since,
  remote_system}` on each change, after a login or relogin (why `login` / `relogin`) in the same `poll()` right
  after its `done`, and when `remote_system` changes (why `remote_system`). A broken event connection heals itself
  with a new ticket (`events_lost`, then `connected` with why `events`, no password). A broken control connection,
  401 or `ended` end the login (`lost`, why from §6.1, `max_age` as `max`): the password is needed again (§4.2).
- On `lost`, `resync` and `close()` every open `query_async` ticket ends with `no connection to the core`, every
  open command as result unknown (§5.2a/§5.2b); `resync` also reaches the subscribers. A 429 is not sent again.
- A `job_done` that arrives before the answer bound its job id is kept (at most 256) and ends the ticket at the bind.

## 7. Errors

Every error answer has the body `{"error": <class>, "msg": <text>}` (`wire.error_to_wire`); the client gets the same
class back (`wire.error_from_wire`), an unknown class becomes `RuntimeError`.

| Class | HTTP | When |
|---|---:|---|
| `QueryRefused` | 403 / 400 | query unknown, role, local_only, arguments, too many open (429) |
| `CommandRefused` | 403 / 400 | command unknown, role, local_only, arguments, choices, rate or job queue full (429) |
| `StepUpRequired` | 403 | a reveal or (core_only, §8) a protected command needs the password again (`web.gui.step_up` on, no step-up within 10 min): the client asks the user, calls `step_up` (§4.5) and sends the request again as a new one (O9) |
| `QueryTimeout` | 504 | a job query got no answer within `JOB_WAIT_S`; it is dropped, not run later |
| `JobFailed` | 200 in `job_done` (`ok: false`) | the job ran and failed; over the net a general text (`NET_ERROR`), details only in the station's log |
| `AuthFailed` | 401 | login wrong (always the same answer), token unknown, expired, of another connection |
| `ProtocolMismatch` | 409 | no common protocol version (§3) |
| `WireError` | 400 | body not wire data (`wire.loads`: too deep, NaN, broken int keys, not UTF-8); a proxy header (§2, `http_bad` / `proxy_header`); Content-Length missing or `Transfer-Encoding` (411); content type not JSON (415) |
| `TooLarge` | 413 | body over 256 KiB |
| `Refused` | 403 | Origin header, host not on the list |
| `Unavailable` | 503 | listener closing, "remote off", core shutting down |
| `Gone` | 410 | `part`: the transfer is unknown, gone (end, timeout, rights) or of another login (§5.3); the call fails 'transfer gone', no new request by itself |
| `JobFailed` | 400 / 429 (§5.3) | `result too large` over `result_max` or for a client without `parts`; `busy, too many large results open` (429); the connection stays (§5.3) |

- **Answers over the wire limit** (TW-P147-1, R75, 8470e313a; `core/ui_port/net/size_guard.py`): one wire message
  is at most `wire.MAX_TEXT_BYTES` (256 KiB), the client takes nothing larger. An answer to a query, a command, the
  login or the logout over it goes out as `JobFailed` with the text `<name>: result too large (<n> bytes, at most
  <max>)`; the connection stays, one throttled WARNING per way and name in the core's log. The event stream sends at
  most `EVENTS_BYTES` (256 KiB − 32 KiB) of events per answer, the rest with the next request; one event alone over
  it is replaced: a `job_done` by a failed `job_done` with that reason, any other event by `resync`.
- **Pages of big lists** (TW-P147-1; `ax25/ax25_util/mh_ui_port.py`): `mh.list`, `mh.by_port` and `mh.paths`
  answer `{'total', 'offset', 'rows', 'next'}` with at most `LIST_MAX` (1000) rows and at most `PAGE_BYTES`
  (`queries.RESULT_MAX_BYTES` 192 KiB − 4 KiB) in the wire form. `next` is the offset of the following page, `None`
  at the end; a page cut by bytes is shorter than the limit, the client reads on from `next` (the first row always
  comes, so `next` moves). Page 0 sorts anew; the following pages of the same order within 10 s
  (`ORDER_KEEP_S`) keep that order, so one read of all pages shows no station twice or not at all.
- **Errors mean refused** (MUSS 4): if the role check, the token check, `sections_for`, Security `allow` or any other
  check raises, the request is refused, logged throttled, never let through. One test per path with a raising stub.
- Error texts for the net never carry paths, stack traces, passwords or tokens.
- `AuthFailed`, `ProtocolMismatch`, `WireError`, `TooLarge`, `Refused` and `Unavailable` are new classes of the
  transport (S3.1, in `wire._error_classes`).

## 8. Roles and `local_only`

- Roles `viewer` < `operator` < `admin` (`roles.ROLES`), from the user DB; the local GUI is always admin and `local`.
- **Over the net never `local`** (MUSS 1), also not over 127.0.0.1 or an SSH tunnel: `NetSession.origin` is fixed
  `net`.
- `local_only` per command and query in **one** table in the core (`commands.py`, `local_only_for`); by area
  `LOCAL_ONLY_PREFIXES` (`security.`, `rights.`, `cfg.`, `port.`, `system.` …), changed only with DEV-Security.
  Always local: Security as a whole, `allow_plain`, the `gui` listener's address, TLS and switch, admin of rights and
  accounts, "remote off"/`remote_lock` - for `viewer`/`operator`; a remote admin: `core_only` below (S4).
- Events: `KIND_ROLE` allow-list, `LOCAL_KINDS` never over the net but for a network admin (`core_only` below),
  `snapshot_changed` as in §6.1.
- **Secrets in answers** (R69, SECURITY>KOORDINATION-421 MUSS; `leaks.py`, `commands.py`, `queries.py`):
  - every answer to a network client, for any role, goes through `leaks.redact_result`: command results
    (`result=True`, also in `job_done.result`), job, slow and asynchronous queries, snapshots. The value under a
    secret or address key (`leaks.SECRET_KEY`, `leaks.ADDR_KEY`) becomes `leaks.REDACTED` (`'***'`); a bool,
    `null` or an empty string there stays (`pw_set`, `prp_set`, `with_secrets` say whether, never what; `''` since
    R83/A13: an unset password read "set" in the remote GUI). Local answers are unchanged;
    the audit keeps `leaks.redact`.
  - `secret_result=True` on `@command`/`@query`/`@snapshot`: the answer **is** the secret, without a key the redact
    would find. For `net` it is refused in the check, **before** the handler runs (slow queries before
    `jobs.submit`): `udbsync.key_new` would otherwise replace the partner's key and drop the new one. Refused also
    for admin; `snapshot_versions` leaves such a snapshot out. Marked today: `udbsync.key_new` (the key),
    `bbs.fwdneg_code` (one-time code), `converse.console` (free host answer, users' addresses), `userdb.access`
    (SYS password in clear). `cfg.get` carries `secret_result='redact'` (CORE-158, WEB>CORE-20): from the net
    without reveal it is not refused - the answer goes through `leaks.redact_result` (secrets and addresses
    `***`); an admin on a safe transport (P137 standing) gets `secret_gate.MASKED`: the addresses plain, secrets
    and key material `***` (`leaks.redact_secrets`); with `reveal` as every reveal (step-up, brake, audit).
  - `cfg.patch(area, changes, base_version)` (CORE-158, WEB>CORE-21), admin, local_only like `cfg.set`: changes
    `{path: value}`, a path `'key.key'` of 1-8 parts (≤ 200 characters, an int part indexes an existing list
    element; in a dict with int keys - `port_cfgs` - it names the int key, never a new str key, CORE-181), at most
    64 paths; the parent of each path must exist (a dict may get a new key). A value that is or
    holds `'***'` refuses the patch (`PatchError`), nothing is written. The core sets the paths into its stored
    area and writes it as `cfg.set` does (StaleVersion, the schema of DEV-Config, `CORE_FIELDS`, audit
    `area_set`). `net_admin` rules on the stored area and the patched one (`cfg_port.apply_patch`); a patch that
    cannot be applied counts as no change there and the command refuses it with its reason.
  - Before the `net_admin` rules (CORE-158) the `'***'` of `cfg.set`/`cfg.set_many` become the core's values
    (`_keep_redacted`): the rules compare the real old and new area.
  - DEV-Core (KOORDINATION>CORE-135): `cfg.set`/`cfg.set_many` from `net` take a value equal to `leaks.REDACTED`
    as unchanged, also nested - a client never writes the mark back as a password. Required before `cfg.*` opens
    to the network. The core puts its own value in the place of each mark: in dicts by key; in a list a dict by its
    identity (the first of `cfg_port.ID_KEYS` - call, name, id, port_id, peer, key - with the same value in exactly
    one stored element, SECURITY>CORE-68), so a client may reorder, delete and append; other list elements by
    position at the same length (a swap there stays within one list). A mark without such a place refuses the whole
    write (`RedactedLeft`): a new entry, an entry without identity, two stored ones with the same.
  - **`secret_read`** (S4, R69, SKIZZE_FERN_ADMIN_TRANSPORT §3–§5, N172/N173; `core/ui_port/secret_gate.py`): the
    redact above is the default, not a wall. A remote admin reads what the local GUI shows - secrets and addresses
    - only when the client asks for it: the user chose "show" (`NetSession.query_reveal` / `call_reveal`, the core
    side of `reveal: true`; the protocol field is DEV-Web's). Then, in this order, **before anything runs**:
    - role below admin: refused;
    - `gui.step_up` on (default off; a read error counts as on) and no step-up of this login within 10 min
      (`ClientRecord.mark_step_up`, called by the listener's step-up): refused `StepUpRequired: ...` (O9);
    - more than 30 reveals of one **account** in the last hour (all its logins together, so a new login does not
      reset it): refused, and once an hour a notice `secret_read_limit` (warn) at the core's computer.
    Granted: the answer goes out like the local one, but values under hashes and key material
    (`leaks.NEVER_READ`: `*_hash`, `*sha256*`, salt, host mask, private/pair/sync keys) stay `'***'` - not even the
    local GUI shows those. Key material (`leaks.KEY_MATERIAL`, a narrow part of NEVER_READ: salt, private/pair/
    sync keys, `sha256`, `pw_hash`) is `'***'` in every answer to a network client, with and without reveal, also
    where no secret key names it (`pair_key`); a bool or None stays ("set"). One audit line per answer: service `gui`, action `secret_read`, `call`, `by`, `login`
    (client id, never the token), `entry`, `target` (`area=db_cfg`, `call=...`), `fields` (the paths that went out
    unmasked, relative to the answer, e.g. `password,ports.3.axip_add`; `*` when the answer is the secret itself) -
    never a value. A slow query, an async query and a command with result send `job_done` with `secret: true`
    (`events.KINDS` job_done `[secret]`); the client keeps such an answer in no cache and writes it into no log or
    file, and shows it masked until the user chooses "show" (DEV-GUI).
    A `secret_result` entry runs from the net only with a granted reveal; a reveal on a command without result is
    refused. `udbsync.key_new` (SECURITY>CORE-67): its new key is shown this one time, only to the asking client
    (`job_done` goes to the sender alone), never stored; each one raises a notice `secret_read_key_new` (warn) at
    the core's computer (`secret_gate.NOTICE_ENTRIES`); the stored key stays unreadable (`udbsync.link`: `key_set`
    only). The audit line carries the login's peer address (`ClientRecord.peer`, set by the listener).
    Without reveal nothing changed. Local clients: no gate, no audit.
  - **A remote admin on a safe transport sees answers plain** (PRIO 137, R75, user decision 28.12.; 5d9a3ccc7,
    f3c33956d; `secret_gate.standing`). The reveal above stays for viewer/operator and for `secret_result` entries;
    for an admin login the core sends queries, command results, snapshots and events like the local GUI, without a
    reveal, when the login's transport may carry secrets (`ClientRecord.plain` = `GuiApi._transport_plain`, read
    at each answer):
    - TLS or loopback; or the local switch N201 "show secrets without TLS" (`web.gui.secrets_plain`, default off,
      only exactly `true` counts) on; at the Tk page or without a screen `PoPT.py --web gui on|off
      --web-secrets-plain on|off` (warning, audit `secrets_plain=on|off`; R78 audit A6). Switching it off during a
      login redacts again at once.
    - Values under `leaks.NEVER_READ` (hashes, key material) stay `'***'` all the same.
    - With `gui.step_up` on only while the login's step-up window (10 min) runs; without it, or once it ends,
      redacted at once. A switch that cannot be read counts as on (fail-closed).
    - Such an answer carries the mark `'secret': true` like a revealed one (a synchronous value, snapshot, async
      `value`; `GuiApi._shown_plain`): the client keeps it in no cache and no log. The remote GUI's short query
      cache (`ui_access`, TB-FG-1, R75) reads that mark with each answer (`query_marked`, `query_async(marked=
      True)`, SECURITY>GUI-2-23/25) and keeps only an answer marked `secret: false`; a missing mark counts as
      secret (fail-closed). The cache is per login generation (lost, reconnect, resume, logout, a command forget it).
    - Audit: one line `secret_plain_session` per login when plain goes on (at the login, or when N201 is switched
      on during it), never per answer; the reveal brake (30 per hour) does not count these. The line means "this
      login's transport allows plain" - not that a plain value was sent (SECURITY>GUI-2-21 b).
    - Below admin, local, or an error in the decision: `None`, the normal redact (fail-closed).
  - **The GUI readers take redacted values** (PRIO 137, 84205622c): a decoder that gets `'***'` where it expects a
    number or an address (monitor `axip`, schema host, routing IP) leaves the field out or shows the mark - never a
    traceback. Rule for every new reader of the remote GUI: a redacted value is a valid input.
    System schema (R78, KOORDINATION>GUI-2-98): a whole part of `schema.state` masked (`'***'`, e.g. `host`,
    `ip_srv`) looks the same in every box - the box is there, state unknown, line "hidden" (`sy_masked`) with the
    hint who sees it (`sy_masked_hint`); `view.sources[part] = 'masked'`. A part that is `None` (no source, an older
    core) keeps its old look (no box for the services that exist only with data); another odd form: "no data".
- **Remote admin: `core_only`** (S4, R69, SKIZZE_FERN_ADMIN_TRANSPORT §4/§5, SECURITY>CORE-70, RECHTE>CORE-9..11;
  `core/ui_port/net_admin.py`, one table, changed only with DEV-Security). `local_only` means for `net`:
  - `viewer`/`operator`: shut, as before (the allow-list is the `local_only=False` names).
  - `admin`: open (N172 "alles steuern"), the same entries as the local GUI, except
    - `CORE_ONLY`: never from the net;
    - `REMOTE_SYSTEM` (pipe tool, external programs, files of the core's computer: `ft.*`, `cfg.import`/`export` with
      a path, `prp.file_save`, `prp.logs_fetch`, `routing.debug_bundle`, `station.dump`, `ext.dw_conf`,
      `bbs.import_state`, `pacsat.delete_received`, `pacsat.out_add`): only while the local switch `gui.remote_system`
      is on (default off; a read error = off; switched on only at the core's computer: Settings › Services ›
      "Remote GUI" asks with the warning of SKIZZE 2.2 first, or `PoPT.py --web gui on|off --web-remote-system
      on|off`; the page audits `gui_switch`, the console `remote_system=on|off`). `sys.serial_ports` (the serial device names of the core's computer for
      the settings pages, sorted, `[]` without pyserial) is open to a network admin without the switch (`SAFE_REMOTE`:
      names only, no access);
    - `ARG_RULES` on the checked arguments: `security.remote_lock_set` on=True from afar, off only at the core;
      `prp.admin_request` sub_op RUN_COMMAND/REBOOT/SHUTDOWN/FILE_* only with `gui.remote_system`; `cfg.set`/
      `set_many`/`cfg.patch` of `web` (CORE-158, SECURITY>KOORDINATION-662, N172): a listener `sys`/`bbs`/`gui`
      opened wider (`net_admin.web_widened`: `enabled`, `allow_plain`, `behind_proxy`, `sys_actions`, `public_ok`,
      `send`, `send_bulletins`, `converse`, `reg_radio` on, `reg_approve` off; `host` not loopback; `port`;
      `allowed_hosts`/`private_nets` an entry added or emptied; a limit up; fail-closed, SECURITY>CORE-127: any key
      not in a list of net_admin - only `WEB_HARMLESS` (`aprs_map`, `map_tiles`, `map_max_age_min`) is free) is
      allowed with step-up `switch`, the notice `remote_listener` ("opens a listener", the keys) and an audit line
      `gui remote_listener` with the keys, never a value; narrowing is free; core_only stay only
      `gui.remote_system` on, `gui.step_up` off, `gui.secrets_plain` either way (`gui_change`) and any change of
      `web.sys.net` (P100, R83; an import keeps it local too); `sys.sys_actions` on adds to the notice
      "System-Web actions are ON", a log warning and an audit line `web sys_actions_on` (R83); a TLS file of any
      listener needs `gui.remote_system`. Old and new are compared as the core runs them (normalized: a key left
      out is its default, SECURITY>CORE-131 MUSS 1). `cfg.set` of `routing` the same way (`net_admin.routing_widened`,
      step-up `switch` and notice, SECURITY>CORE-126/-129/-131): `routing.ip` per SERVER_NETROM_IP.md; outside it
      the node on, `node_call`/`alias`/`cli_rights` changed, `params.autoipr` changed, a link or local link new or
      changed beyond its `info` or switching it off, a bridge export on, a `check.blocked` lock removed or a check
      switch changed, `auto` on/`unknown` on/a lock off/`max_links` up/`max_km` wider (0 = none)/a port's mode up,
      an `axip_share.allow` address added or a share switch changed, a `stability.trusted` call added or the mode
      lower, `debug.frames` on/`anonymize` off/a category or frame call added, a `route_quality` entry new or
      smaller, a protecting limit weaker (`net_admin.PROTECT_UP`/`PROTECT_DOWN`, PRP>CORE-11: `min_quality` down,
      `l3_max_lt`/`max_nodes` up, `l3_max_time` up or 0, `new_dest_max`/`jump_factor` up, `max_block`/
      `backoff_max`/`probation_factor` down, `anomalies` up, share `window` down); free: `beacon`, `flap_damp`,
      the timing params and limits; any key not classed counts as wider
      (tests/test_routing_failclosed_core162). Accounts (`userdb.sysweb_access_set`,
      `sysweb_password_clear`, `entry_set`, `entry_delete`, `rights.block_list_set`): nothing that leaves no admin
      in effect, nothing on one's own account (`rights_manager.gui_admins_after`, `own_account_hit`, DEV-Rechte).
    - `cfg.set`/`set_many` (SECURITY>CORE-72): a field of `cfg/schema.LOCAL_FIELDS` the client changes (any depth,
      order free, a value sent back or `'***'` is no change) in a program, file or device area
      (`net_admin.FILE_AREAS`: pipe, external programs, printer, file transfer, 1-wire, planner, beacon files) or a
      TLS certificate/key (web sys/bbs, mail servers): only with `gui.remote_system`. A network endpoint
      (`NET_AREAS`: APRS server, mail servers, multicast, BBS AXIP, APRS-IS host): allowed, with step-up and a notice
      `remote_endpoint`. A secret (`leaks.SECRET_KEY`) set anew: step-up.
    - every error in the decision, a missing helper: core_only (fail-closed); an entry with an argument rule asked
      without arguments: core_only, but for the probe of a snapshot list (`probe=True`).
  - Step-up (`StepUpRequired`, the gate of `secret_read`): with `gui.step_up` on for passwords and access of
    accounts, security writes, the key commands of PRP and udbsync, `core.quit`, every `REMOTE_SYSTEM` entry and an
    opening of the rights (`rights_manager.rights_opening`: telnet mode up, unblock, a shorter block list, more
    rights, `glb_rights` remote access); **always** (F5, `rights_manager.f5_action`): another account becomes
    admin, a password for another admin.
  - One's own password: `gui.own_password_set(old_password, new_password)` (any role, `net` only) - the login's
    account, never an argument; a wrong old password counts as `login_fail` in the `gui` login brake, a waiting
    brake refuses without a check; the audit gets its name only (`commands.ARGS_NOT_AUDITED`). After a change the
    listener's hook (`clients.set_password_changed_hook`) ends the account's other logins (without it: all of them,
    by the fingerprint). The listener (`GuiApi.password_changed`) ends every login of the base call but the caller's
    with `password_changed` (audit `session_end`), and the caller's takes the new fingerprint.
  - Audit (SECURITY>CORE-73): a secret under a name `leaks.SECRET_KEY` misses goes in as `'***'`
    (`commands.AUDIT_REDACT`: `udbsync.key_set` key, `bbs.fwdneg_start` code); a guard test covers every argument
    named like key, code, psk, pass, token, hash. The notice of a command is decided before it is queued.
  - Refusal texts (DEV-Web maps them to 403): `net_admin.LOCAL_TEXT`, `CORE_ONLY_TEXT`, `REMOTE_SYSTEM_TEXT`.
  - Notices (warn) at the core's computer: `remote_quit`, `remote_restart`, `remote_security_cfg` (`security.cfg_set`:
    Security off, protect list ...), `remote_admin_grant`/`remote_admin_pw` (F5, with the target call),
    `remote_endpoint` and `remote_own_unban` (the login's own address) each time;
    `remote_system_used` at the first `REMOTE_SYSTEM` entry of a login.
  - Events: `save_all` also to a network admin, `station_dump_done` only with `gui.remote_system`; every event
    payload to a network client goes through `leaks.redact_result` (events have no reveal: ask with a query).
  - Guard (`tests/test_ui_port_net_admin_r69.py`): every `local_only` entry with a path/file/dir/cmd/program/script
    argument or dump/debug/export/import/run/exec/shell/start/file/browse in its name is in `REMOTE_SYSTEM`,
    `CORE_ONLY`, `ARG_RULES` or `SAFE_REMOTE` (with its reason) - a new one does not open silently.
- `viewer` reads (also QSO texts, user question 5) but never sends over radio and never writes.

## 9. Security summary (verbindlich: SKIZZE_FERN_GUI §9.1)

| | Rule | Here |
|---|---|---|
| MUSS 1 | local stays local, one table in the core, unknown refused | §8 |
| MUSS 2 | token 256 bit, short-lived, bound to the connection, `compare_digest`, never logged or in a URL | §4.2, §4.3 |
| MUSS 3 | host list also on loopback, Origin refused, therefore no CSRF | §2 |
| MUSS 4 | an error in a check means refused, throttled log, test per path | §7 |
| SOLL | `login_fail` service `gui`; limits for unauthenticated connections and message size; slow reader → `resync`; audit of writing commands; certificate fingerprint pinned on the GUI side (confirm once, never accept a change silently); no reverse proxy, `X-Forwarded-For` never read (MUSS 2 to S3.0) | §2, §4.1, §5.2, §11 |

## 10. Run time (N165: usable up to 200 ms)

- LAN and WLAN fluid, internet up to 200 ms round trip usable. Measured with the test stand S3.3
  (`DEV-GUI/berichte/BERICHT_S3_3_LATENZ.md`).
- The GUI therefore never waits for the network in the Tk thread: snapshots from its own table (filled by queries
  in the background and kept up by `snapshot_changed`), commands asynchronous (`job_done`), job queries asynchronous
  (`core_query_then`).
- Polling per tick is replaced by the stream (§6.3).

## 11. What the GUI side keeps (N165)

- GUI settings (window sizes, fonts, channel view: `gui_main_parm`, `gui_channel_vars`, `gui_pacman`, `netplan`) in
  a file on the GUI computer, per core address. They never go over `cfg.set` to the core.
- Map tiles: the GUI loads them itself from the internet into its own folder; the positions come from the core.
- Sound and speech: the GUI plays them on an event (Q4).
- Texts, help, images: from the GUI's own source tree.
- The server's certificate fingerprint per core address (pinned on first connect after the user confirmed it).
- N200: the start choice of this computer (shown at a start, countdown to the local start) in `remote_gui.json`
  (`settings`), next to the stored connections; local to the GUI computer, never over `cfg.set`, never a password.
- Never: the password, the token, logs, databases, ports, the user DB, files of the core (paths are named by the
  core only).

## 12. Open points (for the build, not decided here)

- **O1** decided: ticket (§4.3).
- **O2** decided for the build (§6.6); open is only the build (masking of login answers, port filter).
- **O3** combining `snapshot_changed` of one name within a bundle to the newest version (core, events queue:
  today a coalesce keeps the oldest waiting event). DEV-Core, after S3.4a.
- **O4** `cfg.*` is `local_only`: the remote config mirror needs `cfg.get` over the net. Conditions (Security):
  per area a registered redact function and a lowest role, else the area stays `local_only` (fail-closed); secrets
  (passwords, keys, tokens) never, addresses only to admin; the areas security, `gui` listener, web listener, TLS,
  `remote_lock` and `allow_plain` never; `cfg.set` over the net nowhere by default, an opening per area only with
  Security, admin only, with audit. Build: DEV-Config with DEV-Core.
- **O5** files (S4): own ways for upload and download with limits by size and role.
- **O7** (DEV-GUI) the snapshots the main window's tick reads are `local_only`: `channel_states`, `core_state`,
  `dx_state`, `sound.state`, `mh_recent`. Over the net the main window would show none of them. Frame (Security
  SECURITY>CORE-39): no opening as a whole; per snapshot a net variant with an explicit field allow-list and a
  role (a field not on the list never travels), addresses only to admin. Expected: `channel_states` from viewer
  without addresses or hosts of AXIP/Telnet partners, with `call_unproven`; `core_state` from viewer without paths,
  host or file names and error texts with paths; `mh_recent` from viewer only call, port, time, counters (AXIP
  addresses only to admin); `dx_state` and `sound.state` from operator. Per name a test against a frozen snapshot
  of a real core: the net variant has no key off the list.
- **O8** (DEV-GUI) after `snapshot_changed` the GUI reads the snapshot again; over the net in the background (fetch
  on the event, never in the Tk thread) or the value of small snapshots comes in the bundle itself. GUI side in
  S3.4b. Never values of large snapshots in the bundle, so the size limits hold (Security).
- **O9** step-up (SKIZZE_FERN_ADMIN_TRANSPORT §5, F4/F5, SECURITY>CORE-63): **wire part done (R69)** - the class
  `StepUpRequired` (403, §7) and the way `step_up` (§4.5). Open (DEV-GUI): in the client it comes as its own class
  in `done(False, ...)`; the client asks the user and sends the request again only then, as a new one - never on
  its own, never with a kept password; `RESULT_UNKNOWN` (§5.2a) is not touched by it. A sentence in §5.2b.
- **O6** which commands a GUI sends more than once a second (GUI sketch §5 point 2), so the job-name rule does not
  refuse them over the net. Measured in S3.3: `notify.popup_take` (259 times in the smoke test, refused once
  locally), `sound.speak` (queued by the GUI since R65), `chan.bell_ack`; DEV-GUI queues `notify.popup_take` like
  `sound.speak`.

## 13. Tests (DEV-Testwache writes them; counter-checks of the security tests by DEV-Security)

Contract (the same row against `LocalClient` and `NetClient` over loopback, the same answers, also for errors):
1. Wire form: int keys, nesting, NaN refused, 256 KiB limit, every error class round trip (§7).
2. Query of a snapshot returns `value` and `version`; a job query; a `slow` query: `job_id`, then `job_done` with
   `result` to the asking client only.
3. Call: `job_id`, then `job_done` to the sender only; a second GUI does not see it.
4. Refusals: unknown name, role too low, `local_only` over the net (also over loopback), wrong arguments, `choices`.

Events:
5. Sequence numbers without gaps; bundle at the latest 250 ms after the first event; `wait` held and answered empty.
6. Tail: the same `seq` again within 30 s gives the same events; older `seq` or a future `seq` → `resync`.
7. Overflow of the queue (slow reader) → `resync`, the core goes on (round time measured); after `resync` the
   client reads the snapshots again.
8. `versions` in each bundle; `snapshot_changed` not for `local_only` snapshots and not above the role.
9. Start order (§6.5): a command after step 3 never loses its `job_done`.
9c. `snapshot_versions` (§5.1b): the same numbers as `snapshot_version` per name; an unknown, `local_only` (over
    the net) or too high name is missing; 65 names or a str instead of a list: `ValueError`; never waits.
9d. `call_async` (§5.2b), against `LocalClient` and `NetClient`: ticket 0 and no `done` for an unknown name, wrong
    arguments, role / `local_only` or a full limit; one `done` per ticket, only inside `poll()`; `result` of a
    `result=True` command; `JobFailed` as `done(False, text, None)`; two commands of one client in their order;
    `cancel` before and after the end: no `done`, the command still runs; connection loss / `resync` / `close()`:
    `done(False, RESULT_UNKNOWN, None)` for every open one (net) or `'no connection to the core'` (local close).
9b. Result unknown (§5.2a), against `NetClient` (and the book `call_book.PendingCalls` alone): a call without
    an answer gives a local id < 0 and one `job_done` with `unknown: true`; an accepted call and then connection
    loss, `resync`, logout or `close()`: one unknown `job_done` per open command, none for finished ones; an error
    answer gives 0 and no `job_done`; a late real `job_done` is dropped; nothing is sent again; `LocalClient`
    unchanged (no `unknown` ever). Counter-check: without the book the waiter gets no end or a plain error.
9a. `query_async` (§5.1a), against `LocalClient` and `NetClient`: one `done` per ticket, only inside `poll()`,
    never an exception; ticket 0 for an unknown name, wrong arguments or a full limit; `cancel`/`cancel_owner`
    before and after the answer arrived: no `done`; two queries of one name in their order, another name not held
    up; connection loss and `resync` end every open ticket with the fixed text, a late `job_done` is dropped; the
    9th open ticket over the net → 0/429; a too large result → `ok false`; rights ratchet over all names with
    `async` (viewer, operator, admin; `local_only` over the net → 403); `query_async` does not wait (test stand).

Login and token:
10. Wrong password, unknown call, no GUI role, account off → the same answer and run time order; `login_fail` at
    Security; ban after 3 per hour; over loopback no ban, the account waits after 3 failures per hour.
11. Token: on a second connection → refused; after logout, password change, role change, account off, "remote
    off", core restart, `idle_s`, `max_s` → refused.
12. Ticket: single use, 10 s, only with its token; without token, with another login's token or from another
    address → refused; the event connection takes nothing but `events`; a broken event connection ends no token.
13. Protocol: no common version → `ProtocolMismatch`, no token; other `popt_ver` → token and `warn`.

Transport:
14. Origin header → refused; host not on the list on 127.0.0.1 → refused; other content type → refused;
    `X-Forwarded-For` changes neither the address in audit and ban nor the binding: a request with a proxy header
    (§2 list) is answered 400 `WireError` and reported `http_bad` (`proxy_header`), the login does not run.
15. Non-loopback address without TLS → the listener does not start; key file readable by others → does not start.
16. Unauthenticated connections over the limit, login deadline 10 s, body over the limit, chunked body, no
    `Content-Length`, headers over the limits → closed / refused.
17. Raising stub per check path (role, token, Security `allow`, host list) → refused, throttled log (MUSS 4).
18. Log scan: no token, no password, no ticket in any log line of the whole run.

Roles and data:
20. A viewer calls every registered command → each refused; a command without a role needs admin.
21. `qso` over the net: own login answers and password lines masked; `monitor` entries of non-radio ports only to
    admin.
22. `cfg.get` of an area without a redact entry → refused; a registered area gives no secret, addresses only to
    admin.

Run time:
23. The GUI groups and the smoke test with the S3.3 test stand at 200 ms: no wait in the Tk thread above the limit
    of the S3.3 report.

Large results (§5.3, R75; DEV-Core with the build, then DEV-Testwache):
24. Live forms x1/x10/x20/x50 (`tw_bloat_p147`) of `mh.list`, `userdb.overview`, `bbs.fwd_queue`,
    `bbs.fwd_q_state` and `routing.snapshot` over loopback with `NetClient`: the whole result arrives (equal to
    the local answer), no message over 256 KiB, the client stays connected.
25. Interleaving: while a transfer is fetched, another query and a command of the same client are answered between
    two parts; the event connection keeps delivering.
26. End: cancel, logout, end of the login, closed control connection, `part_idle_s`, `part_max_s` -> the next part
    is 410 `Gone` and the core holds no bytes of it; a part of another login -> `Gone`.
27. Rights: a role change between two parts -> `Gone`; a `secret` result: every part `secret`, no cache, no log.
28. Limits: over `result_max` -> `result too large`, connection open, one log line with name and size; the clamp of
    `web.gui.result_max`; transfers per login and in all; the client's own limit (cancel, `JobFailed`); a wrong
    `sha256` or part length -> `transfer broken`.
29. Old and new: a client without `caps` gets `too large for this client`; a new client at a core without `caps`
    asks no parts; `job_done` with `transfer` (slow and async queries, commands with a result).
30. A command whose result is lost (broken, `Gone`, too large) keeps `ok: true` with `result_lost`; a query fails.
31. The client's checks (a)-(d) before any buffer: a wrong `parts`, another `n` or `transfer`, a short or long part,
    loose base64, a changed `secret` mark -> 'transfer broken', nothing kept (SECURITY>CORE-122 SOLL 1).
32. A `secret` transfer is gone after 60 s; a transfer has no idle time before an answer naming it is written
    (M2): the client reads its events 40 s late and the `job_done` transfer is still there; a part on its way is
    not idle; over the real listener the clock starts after the write (`Response.sent`).
33. A command with a large result whose transfer breaks: `ok` stays, `result` null, never sent again (M1).
34. A snapshot change during the parts: the transfer stays the frozen copy, the client asks anew after it (S2).
35. Two part requests of one transfer at once: both answered, `part_max_s` still ends it (S3).
36. An older core with a `Content-Length` over the client's limit: not read, the connection is built anew (S4).
37. `busy` (429) on the first answer and on a part: the client does not ask again by itself (S5).
38. Resume (TB-FG-2): the open transfers of the login are gone, the new event stream still shapes `job_done`; a
    login without `parts` gets no `caps` in the resume answer.

## 14. Answers

- **DEV-GUI (GUI>CORE-16, 26.12.):** two connections with ticket (O1: one connection would put every call behind the
  long-poll); `job_done`/`resync` end the bundle at once (§6.1); versions table fits S3.4a (the GUI reads
  `snapshot_version` from it, O3 not critical); new O7, O8; streams move to asynchronous reads in S3.4b; O6 list.
- **DEV-Security (SECURITY>CORE-38, 26.12.):** 2 MUSS (attach with token and ticket from the same address; no
  reverse proxy), 5 SOLL (login brake per account over loopback; only the control connection ends the token;
  binding to the TCP connection, not the TLS session; chunked and header limits; viewer never writes, in the core),
  3 KANN (own GUI password, PBKDF2 in a worker, `[::1]` on the host list), decisions O1 (ticket), O2, O4. All in the
  text above; tests 10, 12, 14, 16 extended, 20–22 new (run time is 23).
- **DEV-Security (SECURITY>CORE-39, 26.12.):** S3.0 acceptable as it stands; frame for O7 and a limit for O8 in §12.

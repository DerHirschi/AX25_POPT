# PoPT events and notifications (notify)

| | |
|---|---|
| Status | draft, content DEV-Plan-Headless (answer to DOKU>PLAN-HEADLESS-6, PLAN-HEADLESS>DOKU-7), text DEV-Doku |
| Version | configuration `NOTIFY_CFG_VERSION = 1`; no wire protocol – document 2026-12-22, code base feature/notify-o2 591753fa, merged in R39 (integration/2026-12-21-r39, f9087a03) |
| Owner | DEV-Plan-Headless |
| Code | `core/notify/hub.py` (`NotifyHub`, `PortWatch`), `core/notify/__init__.py` (`create_notify`, `publish`, `alarm`), `core/notify/targets.py` (`NotifyTarget`, `LogTarget`, `mask_ips`), `core/notify/telegram.py`, `core/notify/bbs_mail.py` (`PrMailTarget`, `build_mail`), `core/notify/popup.py` (`PopupTarget`), `core/notify/texts.py` (DE/EN), `cfg/notify_cfg.py`, `cfg/schema/notify.py`, `gui/settings/guiNotifySettings.py`, `core/notify/notify_ui_port.py` (S2 facade: `notify.status`, `notify.report_preview`, `notify.test` at most one per `TEST_GAP_S` = 30 s, `notify.popup_take`), `core/notify/uptime.py` (uptime journal of the monthly report); event sources in `core/core_api.py`, `bbs/bbs_main.py`, `core/notify/hub.py` `on_station_alarm` (MH station alarm) and `core/statistics/db_provider.py` (database) |
| Layer | inside PoPT only; targets: PoPT log, GUI window, local BBS mail, HTTPS (Telegram). **No radio protocol** |
| Tests | `tests/test_core_notify.py`, `tests/test_core_notify_local_targets.py`, `tests/test_core_notify_telegram.py`, `tests/test_core_notify_own_call.py`, `tests/test_core_notify_status_report.py`, `tests/test_core_notify_status_block.py`, `tests/test_gui_notify_settings.py` |

Example values: MD1ABC (own station), MD1BBS (sysop of the own BBS), MD2ABC, MD2SAW-7 (other stations),
`host-1a2b` (a masked address).

## Kurzfassung (Deutsch)

PoPT meldet ausgewählte Ereignisse an Ziele, damit der Sysop sie auch ohne Blick auf den Bildschirm
mitbekommt: Sysop-Glocke, neue Mail, Port ausgefallen oder wieder da, Sicherheitsalarm, Start und Ende,
eigenes Rufzeichen über einen fremden Weg. Ziele sind das PoPT-Log, ein GUI-Fenster, eine PR-Mail in die
eigene BBS und Telegram. Eine Meldung ändert nichts an der Station. Ab Werk ist der Hauptschalter aus; nur das
Ziel Log ist angelegt. Gleiche Ereignisse in einem Zeitfenster werden zu einer Sammelmeldung. Ohne „Details“
gehen nur Kurztexte hinaus, ohne fremde Rufzeichen und ohne QSO- oder Mailtext. Ziele außerhalb der Station
bekommen IP-Adressen nie im Klartext. Über Funk geht nichts verschlüsselt; die PR-Mail ist Klartext in der
eigenen BBS.

## 1. Purpose

- PoPT tells the sysop about selected events, also when nobody sits at the screen.
- An event never changes anything on the station. A notification is only a message.
- One interface (`publish`) for all sources; one hub that groups, filters, throttles and retries.
- Default: master switch off. Only the target `log` exists (on, details on).
- The status report is a separate feature with its own specification
  (`core/notify/status_report.py`, `doc/specs/popt_status_block.txt`). It does not depend on the master
  switch. Monthly by default; since R75 (PRIO 129 e) `notify.status_report.interval` = `weekly` builds it from
  03:00 on Monday for the previous ISO week (BID `PW<YY><WW><call>`, tables cut to 5 rows), and the facade query
  `notify.report_preview(note, dist, interval)` shows the text for the interval of the form. Without a
  distributor (`notify.status_report.dist`, default empty) the bulletin stays in the own BBS; with one (the
  settings tab asks first) it goes out over the normal bulletin forward. Help: HELP STATUSREPORT.
- Telegram wire details are in [foreign_protocols_telegram.md](foreign_protocols_telegram.md).

## 2. Frame format

There is no radio or network protocol of its own. A notification is text.

### 2.1 Message text

| Part | Content |
|---|---|
| line 1 | short text of the event, in the GUI language (`gui_lang` 0 = DE, else EN). Never a foreign callsign, never QSO, mail or bell text. Exceptions: the own callsign (station start/stop, O2 events) |
| line 2 (only with "details") | the detail, e.g. a foreign callsign, the bell text, the path, a masked address |
| length | at most 1000 characters per message (`MAX_TEXT`) |
| summary | `<short text>: <n> weitere in <s> s` (DE) or `<short text>: <n> more in <s> s` (EN); no detail |

### 2.2 Event set

| Category | Default | Trigger | Short text (EN; DE in `texts.py`) | Detail |
|---|---|---|---|---|
| `sysop_bell` | on | //BELL of a connected station | `Sysop bell on channel {ch}` | callsign and bell text |
| `pms_mail` | on | new personal mail in PMS/BBS (also from a mail beacon) | `New PMS mail` | – |
| `pms_fwd` | off | PMS forward exchanged mails | `PMS forward` | – |
| `aprs_mail` | on | APRS message to the station | `New APRS message` | – |
| `station_alarm` | off | station alarm of the MH list (`core/station_alarm.py`, R41 D7; reasons `STATION_ALARM_REASONS` in `core/notify/hub.py`: `new`, `back`, `rare`, `dx`, `unknown`, `list`); replaces `dx_alarm` (`RENAMED_CATEGORIES` in `cfg/notify_cfg.py`: an old `dx_alarm` switch is taken over once on load) | `Station alarm: {reason}`, `… (port {port})`, `Station alarm: +{n} more` | – |
| `dx_mode` | off | DX mode switched on or off (`feature/notify-o2` 1078add5) | – | – |
| `tracer` | off | APRS tracer alarm | `APRS tracer alarm` | – |
| `port_down` | on | port watch: a port stopped, or did not start within 120 s | `Port {port} is not running` | – |
| `port_up` | on | port watch: the port runs again after `port_down` | `Port {port} is running again` | – |
| `security` | on | alert or automatic ban of `core/security` | `Security alert {rule} ({service})`, `Security: IP banned ({rule}, {service})` | address and reason (masked for external targets) |
| `station` | on | PoPT started / stopped | `PoPT {call} started`, `PoPT {call} stopped` | – |
| `database` | on | statistics database: none, MySQL driver missing, history cut, lost while running (`core/statistics/db_provider.py`, via `alarm()`, key = the cause; gap audit R42 L18) | `Database problem` | – |
| `own_call_suspect` | off | O2: the exact own callsign comes in over a foreign way | `Suspect: own call {call} from a foreign way (port {port}, {n}x)` | `hop {hop}, path {path}` |
| `own_call_check` | off | O2: own base callsign with a foreign SSID | `Check: {call} (foreign SSID) on port {port}` | `hop {hop}, path {path}` |

- The default is per category. A message goes out only when the master switch, the target and the category
  are on.
- Each target may have its own category list and its own "details" switch.
- `pr_mail` never sends `pms_mail` and `pms_fwd` (no mail → notification → mail loop).
- O2: the Security Center lists these events anyway when the notices under Security > Rules > System are on.
  The security engine throttles them: one notice per callsign and way, then at most once a day.
- A test message (`Test message from PoPT {call}`) goes to every enabled target and ignores the categories.

### 2.3 Targets and their formats

| Target | Leaves the station | Min. gap | Format |
|---|---|---|---|
| `log` | no | 0 s | one INFO line `Notify: <line 1> \| <line 2>`; IP addresses masked; control characters removed; at most 300 characters |
| `popup` | no | 0 s | GUI window with a list; "OK" confirms the selected (or first) message, "All OK" all. Queue up to 100 messages. Without a GUI (`--nogui`) messages are dropped; one log line says so |
| `telegram` | yes | 1 s | `sendMessage`, see [foreign_protocols_telegram.md](foreign_protocols_telegram.md) |
| `pr_mail` | yes (counts as such) | 30 s | local personal mail (type P) to 1–5 callsigns, see 2.4 |

### 2.4 PR mail

- **Receivers:** `call` of the target, up to 5 local callsigns separated by comma or blank. Empty = the
  sysop callsign of the BBS settings.
- **Subject:** `PoPT: ` + first non-empty line, at most 79 characters.
- **Body:** the whole message, then an empty line and the footer:

  ```
  <line 1>
  <line 2, only with details>

  -- 
  PoPT (Settings > Notifications)
  ```

- IP addresses are masked in subject and body (`mask_ips`).
- The mail goes in through `BBS.queue_system_pn` (DEV-BBS). It is a local system PN, delivered on this box
  only, never forwarded. It still counts as "leaves the station", because a mail can be read over the air.

## 3. Procedures

1. **Event.** A source calls `publish(category, text, detail, key)` (or `alarm(category, on, …)`).
   - Sources are port, CLI, GUI, BBS and security threads. The call never blocks.
   - If no enabled target wants the category (or the master switch is off), nothing is queued.
   - `alarm()` sends only on the change from off to on. The database state (`core/statistics/db_provider.py`
     `_notify`, category `database`) uses it; new mail and the other alarms call `publish()` each time.
2. **Grouping.** The hub worker (thread `Notify`, tick 1 s) takes the events. The first event of
   (category, key) goes out at once. Equal events within the window (`window_s`, default 60 s,
   allowed 5–3600 s) are counted. At the end of the window one summary goes out.
   - `bbs_held` has its own gap before the hub: the BBS publishes it at most once in `held_every_min`
     (default 60, allowed 5–1440 min), only when more mails are held than at the last notice (B7).
3. **Per target** that is enabled and wants the category:
   - privacy filter (section 6);
   - queue per target, at most 50 messages; on overflow the oldest is dropped.
4. **Delivery** with the minimum gap per target (log and popup 0 s, Telegram 1 s, PR mail 30 s).
   - On failure: up to 4 attempts in all, with waits of 30, 60 and 120 s.
   - Then the message is dropped, with a throttled WARNING in the log.
   - While a target reports a problem (e.g. BBS not running), nothing is sent and no attempt is counted.
     The message waits in the queue.
   - A target may say "not now" (rate limit, service not reachable, token refused): the message waits for the
     time the target names (1 s to 1 h) and no attempt is counted. A long outage is bounded by the queue.
   - A target may say "refused for good" (e.g. Telegram does not take this text): the message is dropped at once
     with a throttled WARNING, without the 3 further attempts.
5. **Stop.** PoPT publishes `station` (stopped), flushes open groups and empties the queues once without
   throttling, for at most about 3 s.
- **Port watch:** every 10 s the hub reads the state of the configured ports. A port that stops gives
  `port_down`. A port that never ran gives `port_down` after 120 s. When it runs again: `port_up`.
- **Start:** on start the hub publishes `station` (started).

## 4. States

| Object | States |
|---|---|
| hub | off (master switch) · running · stopped |
| target | ready · problem. Problems: `no receiver call`, `receiver call not valid`, `BBS not running`, `BBS cannot take system mail`, `unknown target type`. Each problem is logged once and shown in the settings tab |
| group (category, key) | open until the window ends, then flushed (summary if more than one) |
| alarm (category, key) | off · on; only off → on sends |

## 5. Errors, edge cases, limits

- Inbox at most 500 events, per target at most 50 messages. On overflow the oldest goes (counter
  `dropped`, throttled WARNING per target).
- Text, detail and external detail are cleaned on `publish()`: no control characters (C0 except line feed, DEL,
  C1), no BiDi overrides or isolates, a lone surrogate becomes U+FFFD; CR and CRLF become LF, a tab a blank. They
  may come from the air (sysop bell text) and go into PR mail, Telegram JSON and Tk.
- 4 delivery attempts, then dropped (counter `failed`).
- An error in a target never stops the hub. A broken periodic job never stops notifications.
- A source that calls `publish()` never waits for a target.
- `publish()` with a category that is not in `CATEGORIES` is dropped.
- Telegram: each HTTP call has its own timeout (10 s).
- PR mail with several receivers: delivered when at least one receiver got it. A retry would give the others
  a second copy.
- A full BBS system-mail queue counts as a failed attempt.
- Popup without GUI: dropped on purpose, never retried.
- A category that is not in the event set (2.2) is never sent.

## 6. Security

- **Privacy filter.** Without "details" only the short texts go out: no foreign callsigns, no QSO, mail or
  bell text, no path.
- "Details" is global and per target. Default off; only the log has it on.
- **IP addresses.** Targets that leave the station (Telegram, PR mail) never get a plain IP address:
  - the source gives a masked detail (`detail_ext`, `mask_host`);
  - in addition `mask_ips` masks every IPv4 or IPv6 address left in the detail.
- Local targets show the detail as it is. The log line masks IP addresses anyway.
- **Never sent:** passwords, tokens, user data from `data/`. The Telegram bot token is a configuration
  secret; it is exported only with `--with-secrets`.
- **No encryption over radio.** Nothing is sent encrypted on air. The PR mail is plain text in the own BBS.
- Telegram is an external service: it sees every message sent to it. Keep "details" off there unless needed.

## 7. Versions

- The configuration carries `NOTIFY_CFG_VERSION = 1`. There is no wire version.
- New categories come with their default. An old configuration without the key gets the default; for O2
  this is off.
- Unknown categories and values of the wrong type are dropped when the configuration is loaded. Unknown
  other keys are kept.

| Version | Date | Change |
|---|---|---|
| 1 | 2026-12 | hub, log and Telegram targets (Headless S2/S6) |
| 1 | 2026-12 | targets `pr_mail` and `popup`; settings tab |
| 1 | 2026-12-21 | O2: `own_call_suspect`, `own_call_check` (feature/notify-o2, merged in R39) |
| 1 | 2026-12 (R41) | `dx_alarm` renamed to `station_alarm` (D7); the old switch is taken over on load |
| 1 | 2026-12 (gap audit R42, L18) | category `database`, on by default |

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| PR mail readers | compatible | a normal local personal mail of the own BBS; any client reads it like any other mail |
| FBB | not applicable, not tested | no counterpart; FBB users of the own BBS can read the PR mail |
| TNN | not applicable | no counterpart |
| BPQ | not applicable | no counterpart |

## 9. Examples

Telegram, without details:

```
Port 3 is not running
```

Summary (DE):

```
Sysop-Glocke auf Kanal 2: 4 weitere in 60 s
```

Telegram, with details (address masked):

```
Security alert conn_flood (telnet)
host-1a2b: 10x tcp_connect in 60 s
```

PR mail to MD1BBS, details on (DE):

```
Subject: PoPT: Verdacht: eigener Call MD1ABC von fremdem Weg (Port 3, 4×)

Verdacht: eigener Call MD1ABC von fremdem Weg (Port 3, 4×)
hop MD2SAW-7, path p3|MD2SAW-7|host-1a2b

-- 
PoPT (Settings > Notifications)
```

Log line (local, details on, DE):

```
Notify: Sysop-Glocke auf Kanal 2 | MD2ABC: bitte melden
```

## 10. References

- Code and tests: see the header table.
- [foreign_protocols_telegram.md](foreign_protocols_telegram.md) – Telegram Bot API calls, limits, tests.
- `doc/specs/popt_status_block.txt` – status report (monthly or weekly) and machine block `POPT-STATUS/1`.
- `cfg/schema/notify.py` – settings and help texts.
- Content: DEV-Plan-Headless, internal contribution.

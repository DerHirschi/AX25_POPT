# PRP remote GPIO – service 1 over PRP-UI

| | |
|---|---|
| Status | **built in R72** (PRIO 106; spec DEV-PRP, 2026-12-27): service `prp/prp_gpio` (DEV-PRP), GPIO side `poptGPIO/remote_gpio.py` (DEV-Direwolf), window and frame (DEV-GUI-2, section 15), CLI `GPIO`, rights `gpio_read` / `gpio_set`, setup check (DEV-Plan-Wizard, 15.3). Off by default (`prp_cfg` `ui_gpio_enabled`). GUI sketch approved by the user (N194) |
| Builds on | `doc/protokolle/prp.md` appendix B (datagrams, OPT 40: frame, tag, counters, repeats, burst planner) |
| Planning | `planung/PRP/PLAN_PRP_VISION.md` §9, `planung/AUTOMATION/PLAN_AUTOMATION.md` §3.7, §3.9 |
| Parts | DEV-PRP: service handler, client object, monitor, CLI command (sections 3–8, 10); DEV-Direwolf: GPIO side `poptGPIO/remote_gpio.py` (section 9); DEV-Plan-Wizard: GUI sketch of the Pi header (section 11) |

## Kurzfassung (Deutsch)

* Fern-GPIO ist **Dienst 1 „GPIO“** im PRP-UI-Hub (Anhang B von `prp.md`). Jede Nachricht ist ein UI-Frame mit
  Signatur (Schlüssel je Stationspaar, Prüfwert 6 B) und Zähler je Richtung. Es gibt keine Verschlüsselung, keine
  Verbindung und kein Streaming. Die Antwort ist die Bestätigung.
* Es gibt fünf Nachrichten:
  * `LIST`: Belegung, nur bei geänderter CRC32;
  * `READ`: Pegel der Leiste;
  * `SET`: bis 8 Pins absolut mit Dauer;
  * `PULSE`: ein Puls;
  * `SENS`: Sensorwerte.
* Eine Antwort ist 49–147 B lang, also ein Frame von höchstens 1,3 s bei 1200 Bd.
* **Ab Werk ist alles aus.** Sichtbar und schaltbar sind nur Pins, die der Sysop je Pin freigibt; Bus-Pins, DCD-Pins
  und Pins von Regeln nie.
* Lesen braucht `gpio.read`, Schalten `gpio.set`. Beide Rechte gelten nur ausdrücklich je Call, nie über eine Rolle.
* Mehr als 2 Digipeater verwirft der Server, ohne zu antworten.
* Jedes Schalten steht im Audit.
* Die CLI `GPIO` nutzt dieselben Prüfungen, Rechte und dasselbe Audit.
* Die GPIO-Seite (Zustand, Schalten, Kollisionen) liefert `poptGPIO/remote_gpio.py`. Er wird mit DEV-Direwolf
  abgestimmt.

## 1. Purpose and limits

A PoPT station (the *operator*, usually with GUI) reads and switches GPIO pins and reads sensor values of another
PoPT station (the *Pi*, often headless) without a connection, by short UI frames.

- Only UI frames of appendix B (OPT 40, service 1). No connection, no streaming: a request is sent when the user
  asks or at most every 5 minutes while the window is open (section 7).
- Each message is signed with the pair key of appendix B (B.3) and carries a counter per direction (B.4 point 5):
  origin and freshness are proven, the content stays plain text. Nothing is encrypted.
- One open request per peer (stop-and-wait, B.5); the answer is the acknowledgement.
- Off from the factory; only pins the sysop releases one by one (section 5).
- Commands are absolute ("BCM 17 = 1 for 600 s"), never "toggle" (B.5: a repeat by hand does no harm).

## 2. Transport (appendix B, unchanged)

- Service id **1**, name `GPIO`, registered at the hub only while the switch `ui_gpio_enabled` is on
  (section 5). Without the registration the hub drops every service-1 frame quietly (B.4 point 4).
- DATA (0–200 B) of appendix B carries the messages of section 3. Key, tag, counters, repeats, duplicate cache,
  wrong-tag lock and burst planner are those of appendix B; this service adds no key and no counter of its own.
- **At most 2 digipeaters** (decision A22). New hub option: `register_service(1, 'GPIO', handler, max_digis=2)`.
  - A request with more vias is dropped **before** the tag check, with no answer and no counter written, and
    logged throttled.
  - The client refuses to send over more than 2 vias (`PATH_TOO_LONG`, nothing is sent).
- New hub detail: the handler gets the path length, `handler(peer_call, data, info)` with
  `info = {'digis': n, 'port_id': p}`. Today's two-argument handlers stay valid: the hub calls a handler with
  three arguments only if it was registered with `max_digis`.

## 3. Messages

All numbers are big endian (as in appendix B). A pin mask is 4 bytes, bit *n* = BCM *n* (BCM 0–27 are used;
bits 28–31 are 0 and are ignored by the receiver). The first byte of DATA is the type: requests `0x01`–`0x05`,
answers = request type `| 0x80`. Every answer has `STATUS` (1 B, section 4) as second byte; an answer with a
`STATUS` ≥ `0x10` ends after `STATUS`.

Receiver rules for all messages:
- DATA shorter than the fixed part of its type: answer `FORMAT`;
- bytes after the known fields are ignored (room for later fields, section 8);
- an unknown type: answer `UNKNOWN_TYPE` (signed, so a newer client learns it is talking to an older Pi).

### 3.1 LIST – static layout

Request: `01 | CRC (4)` – CRC32 of the layout the client knows, 0 = none.

Answer: `81 | STATUS | SVC_VER (1) = 1 | CRC (4)`, and only when the CRC differs from the request's (STATUS `OK`):

    | READ_MASK (4)   released for reading
    | OUT_MASK (4)    output (else input)
    | SET_MASK (4)    released for switching AND the asker has gpio.set (subset of OUT_MASK and READ_MASK)
    | NSET (1) | NSET x ( PIN (1) | MAX_ON_S (2) | MAX_PULSE_MS (2) | REST (1) )
    | NSENS (1) | NSENS x ( IDX (1) | PIN (1) | KIND (1) )
    | NAMES (rest, optional) | ( PIN (1) | LEN (1) | UTF-8 name, at most 8 B ) ...

- Same CRC: `STATUS = UNCHANGED`, nothing after CRC.
- CRC32 is taken over the bytes from READ_MASK to the end (names included).
- `MAX_ON_S` 0 = no limit (only if the sysop has set it so, section 5).
- `REST` = the level the pin returns to after the time.
- `NSET` ≤ 16, `NSENS` ≤ 12.
- `SET_MASK` already holds the right of the asking call: without `gpio.set` it is 0, and the operator sees the
  locks before the first try (PLAN-WIZARD>PRP-2). The CRC covers SET_MASK, so a new grant changes the CRC.
- Names are foreign text from the other station (SECURITY>PRP-74 SOLL 4). The client replaces control and bidi
  characters visibly (`prp/prp_shell/client.clean_output`) and cuts a name to 12 characters before it reaches
  Tk. The Pi accepts only printable characters when the name is saved.
- Names are added in pin order while DATA stays ≤ 200 B. Names that do not fit are left out; the client then
  labels those pins by BCM number.
- `KIND`: 1 = 1-Wire temperature (0.1 °C), 2 = BME280 temperature (0.1 °C), 3 = BME280 humidity (0.1 %),
  4 = BME280 pressure (0.1 hPa), 5 = CPU temperature (0.1 °C, PIN 255). Values are metric; the operator's display
  converts them (`cfg/units.py`). Unknown kinds are shown as raw numbers.

### 3.2 READ – levels of the header

Request: `02 | CRC (4)` (layout the client knows).

Answer: `82 | STATUS | CRC (4) | LEVEL (4) | VALID (4) | AGE_S (2) | NHELD (1) | NHELD x ( PIN (1) | LEFT_S (2) )`
- `LEVEL`: level of every released readable pin (logical, after `active_low`);
- `VALID`: pins whose level is known (0 = unknown or read error);
- `NHELD` entries: outputs with a running time or pulse (remote SET with DUR_S, PULSE) and the seconds left,
  65535 = more; the GPIO side gives them back to `REST` at the end (usually 0–2 entries, at most 16);
- `AGE_S`: age of the hardware snapshot in seconds, 65535 = older;
- `STATUS = LAYOUT_CHANGED` if CRC is not the current one; the values are sent anyway, the client asks `LIST` next.
- Only pins of `READ_MASK` are ever set in LEVEL/VALID or listed in NHELD; every other bit is 0.

### 3.3 SET – absolute values

Request: `03 | N (1, 1..8) | N x ( PIN (1) | VALUE (1, 0/1) | DUR_S (2) )`
- `DUR_S` 0 = until further notice; that is allowed only where `MAX_ON_S` is 0. Otherwise the result is
  `TOO_LONG`, and the pin is not switched.
- `VALUE = REST` always works: back to rest, any running time ends.
- Entries are checked one by one; one refused entry does not stop the others.

Answer: `83 | STATUS | N x ( PIN (1) | RESULT (1) | LEVEL (1, read back: 0/1, 2 = unknown) ) | LEVEL (4)`
- the read back level is the confirmation, not "ok" (§3.9.2 of the automation plan);
- `LEVEL (4)` is the header after the command, as in READ.

### 3.4 PULSE – one pulse

Request: `04 | PIN (1) | MS (2)` – the pin goes to the opposite of `REST` for MS milliseconds, then back.

Answer: `84 | STATUS | PIN (1) | RESULT (1) | LEVEL (1)`
- The answer goes out when the pulse has started, with LEVEL = the active level.
- The end of the pulse is not confirmed; the next READ shows it.
- A repeated request does not pulse a second time: the duplicate cache of the hub answers it (B.4 point 7).
- **Also not after a restart of the Pi** (R72, KOORDINATION, load bug hunt L1): the cache entries of SET and
  PULSE are kept on disk (`prp/prp_ui/answer_keep.py`, `data/prp_ui_answers.json`):
  - written before the service runs (answer `null`: running) and again with the answer; a write error means BUSY,
    nothing switches;
  - per peer, service, REQ_ID and DATA with the answer; at most 256 entries, each at most `UI_DUP_TTL_S`
    (180 s) old by the wall clock and not more than that ahead of it (a clock set back, SECURITY>PRP-86 KANN 1);
    others are dropped on load and on save;
  - written atomically: `<file>.new` (exclusive, no link followed, 0600), fsync, `os.replace`, fsync of the folder;
    a link as the file or as `<file>.new` is never followed;
  - at the start only entries younger than the TTL are loaded: a repeat of one of them gets the stored answer
    (BUSY if it was still running at the stop), the service does not run again;
  - an unreadable or broken file (also a link): for `UI_DUP_TTL_S` after the start every SET and PULSE is
    answered BUSY instead of run, with a WARNING (a repeat cannot be told from a new request then); after that the
    file is written anew. LIST, READ and SENS are never kept.

### 3.5 SENS – sensor values

Request: `05 | CRC (4)`.

Answer: `85 | STATUS | CRC (4) | AGE_S (2) | N (1) | N x ( IDX (1) | VALUE (2, int16) )`
- `VALUE = 0x8000`: no value (sensor missing, never read);
- IDX as in LIST (0–127); bit 7 of IDX set = **stale**: the value is the last good one, but the last read failed
  or is older than three read intervals (a dead DS18B20 must not stay green with its old value);
- `LAYOUT_CHANGED` as in READ.

## 4. Status and result codes

| STATUS | Name | Meaning |
|---|---|---|
| `0x00` | `OK` | |
| `0x01` | `UNCHANGED` | LIST: the client's layout is current |
| `0x02` | `LAYOUT_CHANGED` | READ/SENS: values sent, but the layout changed (ask LIST) |
| `0x10` | `FORMAT` | DATA too short or a field out of range (N = 0 or > 8, VALUE > 1) |
| `0x11` | `UNKNOWN_TYPE` | type not known to this Pi |
| `0x12` | `NO_READ_RIGHT` | the sender lacks `gpio.read` (any request) |
| `0x15` | `NO_SET_RIGHT` | SET/PULSE: the sender has `gpio.read` but lacks `gpio.set`; nothing is switched |
| `0x13` | `NO_DEVICE` | no GPIO device runs on the Pi |
| `0x14` | `BUSY` | the GPIO hardware thread did not answer in 2 s; nothing was switched |

| RESULT (SET/PULSE, per pin) | Name | Meaning |
|---|---|---|
| `0x00` | `DONE` | switched, level read back |
| `0x01` | `NOT_RELEASED` | pin not in SET_MASK |
| `0x02` | `TOO_LONG` | DUR_S above MAX_ON_S, DUR_S 0 not allowed, or MS above MAX_PULSE_MS |
| `0x03` | `CONFLICT` | pin is held by another owner now (DCD of a port, a rule, Dire Wolf PTT/DCD; section 9) |
| `0x04` | `HW_ERROR` | the write failed or the read back level differs |

Client: unknown STATUS ≥ `0x10` and unknown RESULT values are shown as "refused (code n)".

Errors the client sees without an answer:
- `NO_ANSWER`: after the repeats of B.5. On purpose it cannot be told apart from "service off", "no key at the
  Pi", "wrong key" or "more than 2 digis" (B.4: a station without the pair key learns nothing) or from "out of
  range"; the GUI says so in one line. A lock after wrong tags does not exist for valid tags (B.4 point 6), so
  there is no "locked" answer.
- `CHANNEL_BUSY`: the burst planner found no quiet channel for 60 s; the request is dropped, not sent (F21 of the
  automation plan: switching is not urgent).
- `PATH_TOO_LONG`.
- `NO_KEY`: no pair key for this peer.

## 5. Settings and defaults (Pi side)

**`gpio_cfg` from remote** (PRP admin, remote GUI; built by DEV-Core, 4807fab26, `core/ui_port/net_admin`:
`gpio_device_hits`, `gpio_local_only_hits`, `OPEN_LOCAL_ONLY`):
- direction, start values and names only with `gui.remote_system` (switch, warning, audit);
- the remote GPIO releases (`remote_read`, `remote_set`, `mqtt_switch`, the sensor releases,
  `prp_cfg.ui_gpio_enabled`) are **never switched on** from remote, not even with `remote_system`;
- the limits `remote_max_s` and `remote_pulse_ms` are only lowered from remote; `taken_despite` is never changed;
- switching off and removing always work.

PRP admin `SET_CONFIG` refuses every `prp_cfg.ui_*` key in any case, and an import never switches
`ui_gpio_enabled` on (section 6, `cfg_transfer`).

**Config import** (SECURITY>KOORDINATION-540 SOLL 6, R72; the same line as `ui_gpio_enabled`):
- per pin `remote_read`, `remote_set`, `mqtt_read`, `mqtt_switch` are in `IMPORT_NEVER_SWITCHED_ON`: a file only
  switches them off;
- `taken_despite` is in `IMPORT_LOCAL_PATHS`: the local marks stay;
- `remote_max_s`, `remote_pulse_ms`, `mqtt_max_s` are only lowered (`_gpio_import_never_opens`, the rule of the
  remote GUI: 0 of `remote_max_s` = no limit, an invalid value counts as raised); a pin new here compares with
  the default;
- a sensor in `remote_sensors` is never released by a file, nor changed while released;
- a release does not move to another line (SECURITY>PRP-76 SOLL 1): while a pin entry is released here or after
  the import (`cfg.gpio_fields.gpio_released`, any of the four switches), its line fields
  (`cfg.gpio_fields.GPIO_LINE_FIELDS`: `pin`, `pin_dir_in`, `value`, `polarity_high`, `task_name`,
  `reset_on_close`) stay local - the same list as for the remote GUI.
- Every value set back shows in the preview ("Switched on: ...", "List widened: ..." and the kept fields);
  `--local` (the sysop's own file) takes the file.

| Key | Default | |
|---|---|---|
| `prp_cfg.ui_gpio_enabled` (global) | `False` | service 1 registered only when on (and `prp_cfg.ui_enabled`) |
| per pin `remote_read` | `False` | pin in READ_MASK |
| per pin `remote_set` | `False` | pin in SET_MASK. Can be ticked only for an output with `remote_read`. Never for a bus pin (`pin_check.BUS_PINS`), an ALT pin, the DCD pin of a port, a pin with an alarm task or named by a rule, or a Dire Wolf PTT/DCD pin. The settings refuse it with the reason; the GPIO side checks again on every command (section 9) |
| per pin `remote_max_s` | 3600 | 0 = no limit, needs a confirmation question in the settings |
| per pin `remote_pulse_ms` | 5000 | 0 = no PULSE for this pin |
| (per pin `value` of `gpio_cfg`) | as set up | is `REST`: the level after the time, at shutdown and after a restart of PoPT (F9, F19 of the automation plan); no key of its own. The settings say it next to `remote_set`: with start value ON the pin goes back to ON after the time (SECURITY>PRP-75 KANN 1) |
| per sensor `remote_read` | `False` | sensor in the LIST/SENS lists |

A setup check `remote_gpio` (like `prp_run_cmd`, K7) warns:
- when the service is on but no call has `gpio.set` or `gpio.read`;
- for each pin with `remote_max_s` 0.

## 6. Rights, audit, security

- **Rights:**
  - Reading (LIST, READ, SENS) needs `gpio.read`.
  - Switching (SET, PULSE) needs `gpio.read` **and** `gpio.set`.
  - Both are `explicit_only`: only a grant on the call counts, never a role or `all` (A5).
  - `gpio.read` is a **new right**: `Right('gpio.read', 'gpio', 'admin', needs_login=True, explicit_only=True)`.
  - `gpio.set` exists.
- **Call and "login":**
  - The right is checked for **the call the verified key belongs to**: the peer of the pair whose key made the
    tag valid in the hub (SECURITY>PRP-74 SOLL 1). The hub picks the key by the FROM call and the tag covers
    FROM and TO (B.3), so this is the FROM call; the handler takes the call from the hub's check, never from the
    frame again. A frame with a foreign FROM call and a tag of another pair is dropped before the handler runs,
    and gives no right of the FROM call (test T1).
  - Over UI there is no login; a valid tag of the pair key counts as the login for `needs_login`. This holds only
    in this service: the hub has verified the tag before the handler runs.
  - On the CLI the SYS login is needed for every subcommand, reading too: both rights are `needs_login`
    (section 10).
- **Remote lock** (SECURITY>KOORDINATION-540 SOLL 2): while remote control is locked
  (`core.security.remote_lock.is_remote_locked()`, an unreadable state counts as locked) no right counts. Over UI
  the right check (`wiring.make_has_right`) asks the lock first and answers `NO_READ_RIGHT` / `NO_SET_RIGHT`
  without asking the rights; the refusal is logged once per call (`remote_lock.refused`). On the CLI
  `sysop_right` refuses the same way.
- **Switching off always works** (SECURITY>KOORDINATION-540 SOLL 4, R72): `wiring.ReleaseWatch` runs as a timer
  of the hub (`PRPDatagramHub.add_ticker`, also while PRP-UI is off); the switch and the remote lock are read
  every hub round (0.2 s, SECURITY>PRP-81 KANN 1), the rights every 2 s:
  - `ui_gpio_enabled` or PRP-UI off (or unreadable): every running time of a SET or PULSE over PRP ends now with
    the pin's REST (`RemoteGpio.release_all(way='prp')`), once per switching off;
  - the remote lock on (or unreadable): the times of every call that switched over PRP end
    (`release_all(way='prp', call=…)` each); local times stay;
  - a call that was granted `gpio_set` has it no longer (rights, remote lock, an unreadable right):
    `release_all(way='prp', call=…)` ends only that call's times;
  - the hub stops: all PRP times end.
  Every pin released is logged and audited as `gpio_release` (`why`, `outcome` `ok` / `hw_error` / `busy`).
- **Audit:**
  - Every SET and PULSE entry goes into the security audit as event `gpio_remote` (accepted and refused). Fields:
    call, way (`ui`/`cli`), pin, value, duration, result.
  - Reads are not audited one by one, only counted (statistics).
  - `NO_READ_RIGHT` and `NO_SET_RIGHT` raise the security notice `gpio_no_right` (warn, throttled per call).
- Wrong tags, counters, the 5-in-10-min pause and AXIP reports are those of appendix B (B.4 point 6). The service
  sees none of them. Note (SECURITY>PRP-74 KANN 3): a stranger with a forged FROM call can trigger the pause, but
  it only pauses the log and the notice; frames with a valid tag are still taken, so the real operator is not
  locked out. Should the pause ever drop frames, it must count per port or path, not per call.
- **Audit fail closed** (SECURITY>PRP-74 SOLL 2, as the console K5): if `sec.audit_healthy()` is not True, SET
  and PULSE answer `BUSY` and nothing is switched. Reading stays allowed.
- **Keys:** the pair key is the one of appendix B (`data/prp_ui_keys.json`: file 0600, never exported, never read
  remotely, only replaced, shown once when made). This service stores no key of its own.
- **Rights at the Pi:** a table "calls with read and switch" on the GPIO settings page is no second list of
  rights. It reads and writes the same explicit grants as the rights editor (`core/rights`, owner DEV-Rechte).
- **Fail closed (B-0318):**
  - Any error in the handler gives `BUSY` or `HW_ERROR`, never a switch.
  - An unreadable setting means off: an unreadable `remote_set` is not released, an unreadable `remote_max_s` is
    the default, unreadable `ui_gpio_enabled` means not registered.
  - A release counts only when exactly `True`: `remote_read` and `remote_set` of a pin, `remote_read` of a sensor
    in `remote_sensors` (`poptGPIO/remote_gpio.py`); any other value is not released (R72).
- The handler runs in the hub thread. It never waits on the port thread; it waits on the GPIO hardware thread for
  at most 2 s (`BUSY`).
- **Rate limit:** the hub allows one open request per peer. In addition the handler answers at most 30 requests
  per peer per hour. A request above that gets no answer at all, and the count is logged throttled.

## 7. Client side (operator)

- Tk-free client object `prp/prp_gpio/client.py` (one per peer):
  - `refresh()`: LIST if the layout is not known, then READ and SENS in one go, as two requests one after the
    other;
  - `set(entries)`: up to 8 entries;
  - `pulse(pin, ms)`;
  - `rows()` for the GUI.
- Clicks in the GUI are collected while a request is open and leave as one SET (up to 8 entries); a newer value
  for the same pin replaces the older one.
- Order and marks (R72):
  - the click order of writes holds: SETs collected before a PULSE leave before it, a SET clicked after a
    PULSE after it; reads come after the writes;
  - an answer does not mark a pin `confirmed` (or refused) while a newer value for it is collected or queued
    and not sent; that pin keeps `sent` until its own answer;
  - a type the peer answered `UNKNOWN_TYPE` (section 8) is not sent again; a SET or PULSE of it ends
    `refused:UNKNOWN_TYPE` at once, not `sent` for ever;
  - another request to the peer still open (for example of a window closed before): the ops wait in order,
    `error` is `busy`; none is dropped.
- `discard()` (R72, the window's "Pending (n) / Discard"): drops what is collected and not sent yet - the SET
  entries and queued PULSEs - and sends nothing. Their pins lose the `sent` mark, unless the request already out
  carries them; that request is not touched, its answer comes as usual. `rows()['wanted']` is the number not sent.
- **Polling:**
  - by hand at most every 10 s;
  - automatic off / 5 / 15 / 60 min; the default is off;
  - automatic only while the window is open.
- The layout is cached per peer with its CRC (`data/prp_gpio_layouts.json`, no secrets).
- **Facade** (admin; remotely `REMOTE_SYSTEM` like the shell client, R80, prp.md D.11):
  - `prp.gpio_client(peer)`: query, the rows of section 11;
  - `prp.gpio_client_send(peer, op, ...)`: command; op `open`, `close`, `tick`, `refresh`, `set`, `pulse`,
    `interval`, `discard` (answer `{'ok': True, 'dropped': n}`).
- A remote GUI admin drives remote GPIO only while `gui.remote_system` is on at the core (R80, SECURITY>PRP-97);
  `prp.gpio_client` and `prp.gpio_client_send` are `REMOTE_SYSTEM`, every switching (`set`, `pulse`) needs the
  step-up `switch`. Off: refused with the hint of the switch.
- Audit of remote use: per switching the station, pin, value and the remote login; the first use per remote
  session a notice at the core (`remote_system_used`, warn).

## 8. Byte budget at 1200 Bd and mixed operation

Fixed part per frame:
- AX.25 UI header with flags and FCS ≈ 20 B, plus 7 B per digi;
- PRP frame 7 B (`8D 81`, OPT, LEN 2, CRC16 2);
- appendix B body 13 B for a request (VER, SERVICE, REQ_ID, COUNTER 4, TAG 6), 17 B for an answer
  (+ REQ_COUNTER 4).

That is **40 B per request** and **44 B per answer**. 150 B/s, TXDelay 300 ms.

| Message | DATA | Frame | Air time incl. TXDelay |
|---|---|---|---|
| LIST / READ / SENS request | 5 B | 45 B | 0.60 s |
| LIST answer unchanged | 7 B | 51 B | 0.64 s |
| LIST answer, 4 switchable pins, 6 sensors, no names | 63 B | 107 B | 1.01 s |
| LIST answer with 4 names of 8 characters | 103 B | 147 B | 1.28 s |
| READ answer, no timer / 2 timers | 17 / 23 B | 61 / 67 B | 0.71 / 0.75 s |
| SENS answer, 6 sensors | 27 B | 71 B | 0.77 s |
| SET request, 1 pin / 8 pins | 6 / 34 B | 46 / 74 B | 0.61 / 0.79 s |
| SET answer, 1 pin / 8 pins | 9 / 30 B | 53 / 74 B | 0.65 / 0.79 s |
| PULSE request / answer | 4 / 5 B | 44 / 49 B | 0.59 / 0.63 s |

- **Typical exchanges:**
  - Switching one pin with confirmation takes ≈ 1.3 s.
  - A full refresh (READ and SENS, layout known) takes ≈ 2.7 s.
  - Over 2 digis every frame goes out 3 times and carries 14 B more, so a refresh takes ≈ 9 s.
- **Polling cost:** automatic polling every 5 minutes uses ≈ 0.9 % of the channel, every 15 minutes ≈ 0.3 %.
  5 minutes is the minimum.
- **Frame length:** every message fits in DATA ≤ 200 B, so it is one UI frame with an info field of at most
  224 B (below the AX.25 limit of 256 B). The largest LIST without names is 153 B of DATA (16 switchable pins,
  12 sensors). PacLen limits the I frames of a connection, not these UI frames.

**Mixed operation:**
- An old PoPT without hub, with `ui_enabled` off, or without service 1: the frame is an ordinary UI frame there,
  or it is dropped quietly. The client ends with `NO_ANSWER` after the repeats; nothing is switched.
- **Newer client with an older Pi:**
  - An unknown type gets `UNKNOWN_TYPE`, and the client stops using that type for this peer until the next LIST.
  - `SVC_VER` in the LIST answer says what the Pi knows. Version 1 is this text.
- **Newer Pi with an older client:**
  - Extra fields come after the known ones and are ignored by the client.
  - New STATUS or RESULT codes are shown as "refused (code n)".
  - A new KIND is shown as a raw number.
- Bits 28–31 of the masks are reserved for boards with more lines; a version-1 Pi sends 0 there.

## 9. GPIO side: where the Pi gets the state (interface, with DEV-Direwolf)

The service handler (DEV-PRP) never touches the hardware. The GPIO side, built later by DEV-Direwolf, provides
one module `poptGPIO/remote_gpio.py`, Tk-free. Its functions are called from the hub thread; they return fast or
wait at most 2 s on the hardware thread.

    layout() -> Layout              masks, per-pin limits and rest values, sensors, names, crc
                                    (from gpio_cfg + automation rules + port configs; cached, new on reinit)
    state() -> (level, valid, age_s, [(pin, left_s)])   from the GpioWorker snapshot and the running times
    set_pins(entries, call, way) -> [(pin, result, level)]
    pulse(pin, ms, call, way) -> (result, level)
    sensors() -> (age_s, [(idx, value or None)])  from automation/sensors.py (last values, no read on demand)

- **State:** comes from the snapshot of `poptGPIO/gpio_worker.GpioWorker`, the same one as for the `gpio.state`
  query, with logical levels.
- **Switching:** goes through the hardware thread (`GpioWorker.write`). The read back level comes from the next
  read of the same pin. **Order** (SECURITY>PRP-74 SOLL 3): `set_pins` first enters the deadline (REST after the
  time), then writes. An exception after the write must not leave a pin without a running time (test T3). The pin task of an alarm rule is never on a released pin (section 5), so the two do not
  fight.
- **Times** (DIREWOLF>PRP-4):
  - `remote_gpio` itself keeps the table of deadlines, not the GpioWorker (the hardware thread only does setup,
    read, write and apply) and not the automation manager (its pulses belong to rules).
  - **Built in R72 (DIREWOLF>PRP-6/-7, 7818b7c9e):** the hardware thread ends every deadline itself:
    `GpioWorker.write_until(pin, level, dur_s, rest, pulse=False)`. The time runs from the real write; on every
    round the thread checks it (monotonic clock) and writes `REST`, also with a hanging core tasker (SECURITY>PRP-75
    KANN 2, the emergency brake). Durations and pulses end at the same place. `remote_gpio` only mirrors the
    deadline (for `state()` `left_s`); a new SET overwrites the worker job, `VALUE = REST` ends it. The 0.5 s tick
    of `gpio_tasker` is gone: it only calls `expire_due` when no hardware thread runs.
  - At shutdown `close_gpio_pins` sets the rest values (as today).
  - **Pulses:** `MIN_PULSE_MS` = 100; a shorter MS is raised to it. Raising never goes past the sysop's limit: a
    pin with `MAX_PULSE_MS` below 100 answers every pulse with `TOO_LONG` and nothing pulses. (The former rule
    "the settings page offers no `MAX_PULSE_MS` between 1 and 999" is dropped.)
  - `set_pins` checks `dur_s` 0 and `MAX_ON_S` once more itself (fail closed, after the service's check).
  - Switchable is never a bus pin, nor a pin the hardware thread does not hold as an output (busy = `CONFLICT`).
    The level `set_pins` gives back is already read back, so the `state()` after SET shows it.
  - Sensors: `sensors()` gives `(idx, value, stale)`; `AGE_S` is the age of the oldest value there is, 65535
    without any value. The sensor PIN is 255, unless `gpio_cfg['remote_sensors'][name]` is
    `{'remote_read': True, 'pin': n}`.
  - After a restart the pins start with their `value` of `gpio_cfg`. Therefore **`REST` is that start value**;
    there is no key of its own (section 5).
- **Layout and reinit:** there is no callback. On every call `layout()` compares two things:
  - `poptGPIO_main.cfg_generation`, which counts up on every GPIO reinit;
  - a small CRC over the inputs that change without a GPIO reinit: DCD pins of the ports, pins of rules, Dire
    Wolf pins.
  If either changed, `remote_gpio` builds the layout again and drops the running deadlines. On a GPIO reinit
  `_apply_reinit` sets the pins to their rest value; otherwise (only the CRC changed) `remote_gpio` writes REST
  for the dropped deadlines itself through `GpioWorker.write`. The layout CRC of LIST comes from these inputs.
- **Collision check:** before every command, not only in the settings, through **`edge_service.remote_conflicts`**.
  It works on the same data as `automation_owners` (lines as `(chip, offset)`, `line_key`), so there is no second
  list. It leaves out the released `gpio_cfg` entry itself; `automation_owners` counts every `gpio_cfg` pin, and
  `pin_conflicts` is made for DCD. A pin is refused with `CONFLICT` if it is any of:
  - a DCD pin of a port;
  - a pin with an alarm task (`task_name`) or named by a rule;
  - a PTT/DCD pin of a managed Dire Wolf;
  - an input instead of an output;
  - held by another program (EBUSY).
- **Rights and audit:** the handler checks the rights before it calls `set_pins`/`pulse`. The **caller** (the UI
  service or the CLI command) writes the audit event from the results and levels that `set_pins`/`pulse` give
  back, refused entries and errors too (built in R72, DIREWOLF>PRP-5). `remote_gpio` only logs technically
  (hardware errors, `CONFLICT`, without the call).
- **Details agreed for the build (DIREWOLF>PRP-5):**
  - `dur_s` 0 = no deadline: the pin stays until the next SET. The service allows it only when the pin has no
    time limit (`MAX_ON_S` 0) or the value is `REST`; otherwise `TOO_LONG`.
  - The level given back is read in the same job of the hardware thread right after the write (logical, with
    polarity); None only when that read fails.
  - `remote_gpio` imports `prp.prp_gpio.proto` (standard library only) for `Layout`, `PinLimit` and the codes.
  - `stale` of a sensor value: older than 3 times the read interval of the sensor (`automation/sensors.py`),
    300 s when no interval is known.
  - Hub and CLI thread may call at the same time: `remote_gpio` serializes `set_pins`/`pulse` with a lock and
    puts a deadline in before the write (T3).
  - A PULSE on a pin with a running deadline leaves the deadline as it is; the pulse ends on the level from
    before the pulse.
- **Fake backend:** tests run without hardware on the existing fake backend.

DEV-Direwolf builds `remote_gpio.py`, `remote_conflicts` and the delayed write of the worker, with fake backend
tests, once the coordinator gives the job.

## 10. CLI command `GPIO` (simple access, automation plan §3.7)

For users of the node CLI over a connection, without PoPT at the other end. It reads and switches through the
same `remote_gpio` functions, with the same rights and the same audit (`way = 'cli'`).

| Command | Right | Answer (short, ≤ 2 lines per pin) |
|---|---|---|
| `GPIO` | SYS login + `gpio.read` | released pins: BCM, name, in/out, level; "no GPIO released" when empty |
| `GPIO <pin>` | SYS login + `gpio.read` | one pin with its limits |
| `GPIO SET <pin> 0\|1 [s]` | SYS login + `gpio.set` | result and read back level, as in SET |
| `GPIO PULSE <pin> <ms>` | SYS login + `gpio.set` | result |
| `GPIO SENS` | SYS login + `gpio.read` | released sensors with unit (metric) |

- **Login and logs:** without a SYS login `SET` and `PULSE` answer "SYS login needed" and change nothing. Every
  SET and PULSE also goes into `cli/cli_cmd_log.py`.
- **Off switch:** the command exists only when `ui_gpio_enabled` is on; when it is off it answers like an
  unknown command.
- **Path limit** (O3, decided KOORDINATION>PRP-74): A22 (at most 2 digis) applies only to the UI transport.
  `GPIO` over a connection follows the normal CLI rules, also over digis or NET/ROM. The same pin releases,
  limits, rights and audit apply.
- **Building:** the command is built after the CLI guide `AGENTS/wissen/CLI_NEUER_BEFEHL.md`, with help in all
  languages.

## 11. GUI: data per pin (for the sketch of DEV-Plan-Wizard)

The client gives the GUI one row per pin of the 40-pin header (the header table is fixed at the client:
physical number, BCM, kind 3.3 V / 5 V / GND / GPIO / ID-EEPROM, bus use):

| Field | From | |
|---|---|---|
| `phys`, `bcm`, `kind`, `bus` | fixed table at the client | |
| `name` | LIST names, else `BCM n` | |
| `readable`, `out`, `settable` | LIST masks | not readable = grey, hatched |
| `max_on_s`, `max_pulse_ms`, `rest` | LIST | shown in the click menu ("on for … min", at most max_on_s) |
| `level`, `valid`, `left_s` | READ | unknown = grey; `left_s` = time left of a running time or pulse |
| `age_s`, `stamp` | READ | "as of 14:03 (2 min ago)" |
| `pending` | client | `sent` / `confirmed` / `refused:<code>` / `unconfirmed` / `channel busy` |
| `sensors` | LIST + SENS | list of (kind, value, unit, stale) at this pin; PIN 255 in the header line |

The header line carries:
- the peer and its port/path, at most 2 digis;
- the key state (key there, last tag error);
- the "Refresh" button and the automatic interval;
- `wanted`: entries collected and not sent yet ("Pending (n) / Discard", op `discard`);
- `SVC_VER`.

## 12. Open points

- **O1 (answered, DIREWOLF>PRP-4, built DIREWOLF>PRP-7):** the deadlines end in the hardware thread
  (`write_until`), `remote_gpio` mirrors them; reinit is found through `cfg_generation` and a CRC (section 9).
- **O2 (built, c49910e56):** the right `gpio.read` (explicit_only), granted per call in the User-DB, tab Rights
  (not in the level editor).
- **O3 (decided, KOORDINATION>PRP-74):** A22 only for UI frames; the CLI follows the normal CLI rules (section 10).
- **O4 (answered, SECURITY>PRP-74):** the tag of the pair key is enough as login, with the right checked for the
  owner of the verified key (section 6); 30 requests per hour and peer plus one open request is right.

## 13. Tests (for the build, besides the format and budget tests)

- **T1:** a frame with a foreign FROM call and a valid tag of another pair: dropped, no handler call, no right of
  the FROM call used.
- **T2:** with `audit_healthy()` False, SET and PULSE give `BUSY` and the fake backend sees no write; READ still
  answers. Counter-check: with the audit healthy the same SET switches.
- **T3:** an exception after `write` in `set_pins`; after the time the pin is still set to REST.
- **T4:** LIST names with ESC, CR, U+202E reach the GUI rows replaced visibly and cut to 12 characters; plain
  names and umlauts stay as they are.
- **T5:** more than 2 vias: dropped before the tag check, the counter file is unchanged.
- **T6:** SET_MASK is 0 for a call without `gpio.set`, and the CRC changes when the grant is given.
- **T7:** collisions: each kind of `remote_conflicts` gives `CONFLICT`, the released entry itself does not.
- **T8:** CLI `GPIO` without SYS login refuses reading and switching; with the login and the rights it works.
- **T9:** mixed operation: an unknown type gives `UNKNOWN_TYPE`; extra bytes after the known fields are ignored;
  an old Pi (service not registered) gives `NO_ANSWER` after the repeats and nothing is switched.
- **O5 (answered, PLAN-WIZARD>PRP-2):** the fields of section 11 are enough for the sketch.
- **O6 (answered, PLAN-WIZARD>PRP-2):** names stay in LIST, at most 8 B per pin, empty names cost nothing;
  renaming at the operator comes later (KANN).

## 14. Entry points (for tests against this spec)

Fixed with the build (R72), so that tests can bind without reading the code. All Tk-free.

| What | Entry |
|---|---|
| Messages | `prp.prp_gpio.proto`: `req_list/req_read/req_sens(crc)`, `req_set([(pin, value, dur_s)])`, `req_pulse(pin, ms)`, `decode_request(data) -> (type, fields)`; `ans_*` and `decode_answer(data, want, n_set=0)` (a SET answer has no count: `n_set` = entries sent); `layout_body(Layout)`, `layout_crc(body)`, `decode_layout(body)`; errors `FormatError`, `UnknownType` |
| Service at the Pi | `prp.prp_gpio.server.GpioService(backend, has_right, audit, notice=None, clock=time.monotonic)`: `backend()` gives the GPIO side (section 9) or None (= `NO_DEVICE`); `has_right(call, name)` with `name` `'gpio_read'` / `'gpio_set'`, only exactly True counts; `audit(action, call, **detail)` True only when written, `audit.healthy()` asked before SET and PULSE; `notice(kind, call, text)` |
| Handler | `GpioService.handle(peer, data, info) -> bytes or None` (None: no answer, rate limit); `peer` is the verified call of the hub |
| Hub | `prp.prp_ui.hub.PRPDatagramHub.register_service(service_id, name, handler, max_digis=None, enabled=None)`: more vias than `max_digis` are dropped before the tag check; `enabled()` not exactly True = not registered. The station registers through `prp.prp_gpio.wiring.register(hub, core)`: service 1, `max_digis=2`, `enabled=wiring.gpio_enabled` |
| Switch | `prp.prp_gpio.wiring.switch_on()` (`prp_cfg.ui_gpio_enabled` exactly True), `gpio_enabled()` = switch and PRP over UI available |
| GPIO side | `prp.prp_gpio.backend.get_backend(core)`; the interface of section 9 in that module's docstring |
| CLI | `cli.cli_commands.cli_cmd_gpio.CliCmdGpio.cmd_gpio()`, command `GPIO` in `cli.cli_const.CLI_SYSOP_ONLY_CMDS`; rights through `cliMain.sysop_right(name, login_too=True)`, audit `wiring.make_audit('cli')` |
| Client (operator) | `prp.prp_gpio.client.GpioClient(hub, own, peer, port_id, vias=(), clock=time.monotonic, layouts=None)`: `refresh()`, `set_pin(pin, value, dur_s)`, `pulse(pin, ms)`, `set_interval(min)`, `discard() -> dropped`, `tick()`, `rows()` (section 11; `rows()['wanted']` = not sent yet). Errors in `rows()['error']`: `E_PATH = 'path_too_long'` (more than 2 vias, nothing sent; the pin shows `refused:path_too_long`), `E_NO_KEY`, `E_NO_ANSWER`, `E_BAD_ANSWER`, `E_BUSY_PEER`, else the status name |
| Names (T4) | `prp.prp_gpio.client.show_name(text)`: one line - CR, LF and TAB shown as `\x0d`, `\x0a`, `\x09` - then `clean_output` of appendix D (ESC as `␛`, other control and bidi characters as `\xNN` / `\uNNNN`), cut to `NAME_SHOW` = 12 |
| Window facade | `prp.gpio_client(peer)` and `prp.gpio_client_send(peer, op, ...)` in `prp.prp_gpio.ui_port` (admin, local only, CORE_ONLY); op `discard` -> `{'ok': True, 'dropped': n}`, nothing sent |

## 15. Entry points GUI (window, frame)

Fixed with the build (R72, sketch SKIZZE_FERN_GPIO, N194), so that GUI tests can bind without reading the code.
The GUI reaches the core only through `gui.settings.core_link` (CORE_ONLY, no `prp` import at run time: the
S2 guard `test_arch_*`); tests patch `core_link.query`, `query_then`/`query_async`, `call_result`, `call` and
`remote`, and may answer with the real facade functions of `prp.prp_gpio.ui_port` (section 14, "Window facade").

### 15.1 Window "Fern-GPIO" (operator side)

| What | Entry |
|---|---|
| Class | `gui.automation.guiRemoteGpio.RemoteGpioWin(root_win)`; `root_win.main_win` (Tk root) and `root_win.toplevel_manager.remote_gpio_win` (set to the window, None after close). Fixed `WIN_SIZE` 1200 × 640, not resizable, no scrolling |
| Opening | Menu Netz › "Fern-GPIO …" (`menubar_model` action `remote_gpio`), `ToplevelManager.open_remote_gpio(peer='')` = `open_window('remote_gpio')` then `win.select_peer(peer)`. Module `auto` (`gui_modules.OWNER['window']['remote_gpio']`) |
| Right click | `gui.gui_classes.guiCL_row_menu.remote_gpio_entry(gui_root, column)` -> RowMenu action entry with `visible(values)`; `remote_gpio_peer(gui_root, call)` -> the keyed peer or `''` (module off, remote GUI, no key); `open_remote_gpio(gui_root, call)`. In the MH window, the MH side frame, the UserDB overview and window |
| Peers | `prp.ui_keys` (query) -> `{'usable', 'pairs': [[own, peer], ...], 'more'}`; `remote_gpio_view.pairs_of(answer)`, `keyed_peer(pairs, call)` (exact call, else the one base call), `own_of(pairs, peer)`, `ports_of(port_cfgs, own)` (ports whose `parm_StationCalls` hold `own`, from the GUI mirror), `vias_of(text)` |
| Rows | `prp.gpio_client(peer)` (query, section 11 rows, `state` `'none'` = no client) read every `TICK_MS` (1000 ms) while a peer is open |
| Ops | `prp.gpio_client_send(peer, op, ...)` with `call_result` (`done(ok, error, result)`): `open` (own, port_id, vias), `refresh`, `set` (pin, value, dur), `pulse` (pin, ms), `interval` (minutes), `discard`; with `call`: `tick`, `close` |
| On opening | Only op `open` for the first keyed peer (or the one of `select_peer`): **nothing goes on the air**; the board shows the cached layout or every pin `?`. No automatic refresh: `interval` is 0 until the user picks 5/15/60 min. "Abfragen" = op `refresh`, then greyed `MANUAL_MIN_S` (10 s). No keyed peer: the page with the three steps, no call at all |
| Switching | Click on a pin (`win._click(phys)`) selects it and opens the menu of `remote_gpio_view.switch_menu(pin_row)` -> `[MenuItem(op, key, value, dur, max_value)]` (only inside the LIST limits); the detail buttons `win._d_btns` (`on`, `off`, `pulse`, `on_for`) run `win._detail_op(op)`. **Every switch asks first**: `win.confirm(pin_row, item, spec) -> None` (cancelled, nothing sent) or True / the chosen duration; the real one is `ConfirmDialog`, tests replace the method. `win.confirm_text(pin_row, item, dur)` gives the text (action, port, path, frames, seconds of section 8). Values are absolute (`set` with value and dur) |
| Pending | Status line "Offen: n" (pins `pending == 'sent'`) and "Ausstehend: n" with "Verwerfen" (rows `wanted`, op `discard`, nothing sent, no question), only while n > 0 |
| Pin look | `remote_gpio_view.pin_look(pin_row, target) -> Look(sym, style, reason, locked)`; `target` = the value sent (a confirmed pin reading otherwise is `'rg_p_mismatch'`); `hint(rows, peer) -> Hint(code, key, buttons)` H1..H9 |
| Remote GUI | `core_link.remote(win)` True: no call to the core at all, hint `rg_h_remote`, "Abfragen" greyed, no discard button. The facade is `local_only` anyway |
| New peer | `NewPeerDialog`: writes the pair key over `prp.ui_key_set` (`gui.prp.ui_key_proxy.UiKeyProxy(win).set_key(own, peer, key, done)`); the key text is not kept |
| Closing | `win.destroy_win()`: op `close`, the after job cancelled |

### 15.2 Frame "Fern-GPIO (Gegenstationen)" on Settings › GPIO (Pi side)

| What | Entry |
|---|---|
| Class | `gui.settings.gpio_remote_frame.RemoteGpioFrame(parent, tab, has_device=True)`; `tab._get(key)`, `tab.cfg_view()` with `get_gpio_cfg()` and `prp_cfg`. Built by `gui.settings.guiGPIO_Settings.GPIOSettings` as `page.remote_frame` below the pin table (page `GPIO`, module `auto`) |
| Switch | Checkbutton "Fern-GPIO erlauben" = `prp_cfg.ui_gpio_enabled` (off by default), asks before it goes on |
| Per pin | `frame.select_bcm(bcm)` (also from a table row); fields `frame._vars[key]` for `gpio_remote_model.KEYS` (`SWITCHES` remote_read, remote_set, mqtt_read, mqtt_switch; `NUMBERS` remote_max_s, remote_pulse_ms, mqtt_max_s; `NAMES` remote_name, mqtt_name), the checkbuttons `frame._checks[key]` |
| Rules | Tk-free in `gui.settings.gpio_remote_model`: `check(form, bcm, old, remote)`, `raised(key, was, now)`, `problems(...)` (reasons of `remote_gpio.release_problems`), `why_text`, `bus_of(bcm)`, `taken_unknown(pin_conf)`, `unlimited_question` (0 s only after a question) |
| Core queries | `gpio.pin_live` (per pin) and `ext.dw_gpio_pins`, both slow, through `core_link.query_then` (`job_done.result`); until they answer the line says "not checked yet" and only reasons already known refuse a tick; saving checks again |
| Questions | `frame._ask(text, icon) -> bool` (real: `messagebox.askyesno`): switching on, "Trotzdem freigeben …" (only at the core's computer, stronger text for `USUAL_BUS_PINS`), 0 s |
| Remote GUI | `core_link.remote(tab)` True: releases that are off are greyed, limits only go down (core rule `gpio_local_only_hits`), one line says why |
| Saving | `frame.has_changes()`, `frame.save()` in the settings window's transaction, `frame.errors`; `gpio.reinit` after its `cfg.set` (`frame.reinit_sent`). Every other key of a pin entry, `taken_despite` too, stays as stored |

### 15.3 Setup check (`_check_remote_gpio`)

`core/wizard/setup_check._check_remote_gpio(prp_cfg, gpio_cfg, pairs=None, has_read=None, own_calls=())` → list of
`Finding(level, text_key, args, fix, area)`. It is called by `check_setup(..., prp_cfg=, gpio_cfg=, gpio_pairs=,
gpio_has_read=)` with the own station calls (no MCAST server) as `own_calls`. `check_popt_cfg(cfg, ..., gpio_pairs=,
gpio_has_read=)` reads `cfg.prp_cfg`, and `get_gpio_cfg()` only while the service is on. Sketch: SKIZZE_FERN_GPIO §7 (DEV-Plan-Wizard).

It says nothing unless `prp_cfg['ui_gpio_enabled'] is True` (exactly True, unreadable = off).

| Rule | `text_key` | Level | Condition | `args` | `fix` / `area` → target of the button |
|---|---|---|---|---|---|
| 1a | `wz_ck_rgpio_ui_off` | WARN | `prp_cfg['ui_enabled']` is not exactly True: the service never answers | `()` | `FIX_SETTINGS` / `prp` → Settings › PRP (`prp_settings`) |
| 3 | `wz_ck_rgpio_no_key` | WARN | `pairs == []`: no pair key, nobody can read or switch | `()` | `FIX_SETTINGS` / `prp` → Settings › PRP (`prp_settings`) |
| 1b | `wz_ck_rgpio_no_right` | WARN | `pairs` not empty, at least one peer asked, and `has_read(call) is False` for **every** peer | `()` | `FIX_SETTINGS` / `gpio` → Settings › GPIO (`GPIO`) ¹ |
| 2 | `wz_ck_rgpio_unlimited` | INFO | a pin entry with `remote_read is True`, `remote_set is True` and `remote_max_s` an `int` equal to 0 | `(pins,)` | `FIX_SETTINGS` / `gpio` → Settings › GPIO (`GPIO`) |

Inputs:
- `pairs`: list or tuple of `(call, call)` as `prp.ui_keys` answers them (`answer['pairs']`). `None` = not known: rules 1b and 3 say nothing.
  The setup center (`gui/wizard/center_app.gpio_pairs`) asks `prp.ui_keys` only while the service is on. It gives `None` when there is no answer, the query is refused or the store is not `usable`.
- `has_read(call)` → `True` / `False` / `None` (`None` = not known): the right `gpio.read` of a peer.
  - Only the peers are asked: the calls of `pairs` that are not in `own_calls`.
  - `None`, an exception or `has_read=None` → no finding.
  - Not asked when `pairs == []`.
  - The setup center passes it as `gui/wizard/center_app.gpio_has_read`: one query `rights.function_right(call, name='gpio_read')` per peer (DEV-Rechte). An answer that is not a bool, a refusal or an error gives `None`.
- Rule 2:
  - `pins` is the BCM numbers, ascending, joined by `', '`, e.g. `'5, 17'`. From the fifth pin on it reads `'5, 6, 12, 13 (+2)'`.
  - `pin` must read as an int (int or digits).
  - `remote_read`/`remote_set` other than exactly True, or `remote_max_s` as `'0'` / `False`, do not count. This is the same fail-closed reading as `poptGPIO.remote_gpio.remote_pin_cfg`.
  - There is no stored "confirmed" flag: the settings ask before 0 is stored (`gui/settings/gpio_remote_model.unlimited_question`), so a stored 0 is a confirmed one. That is why rule 2 is INFO, not WARN.

Order: in `_check_remote_gpio`, `ui_off`, then `no_key` or `no_right`, then `unlimited`. `check_setup` sorts all findings by level (errors, warnings, info).

Texts are `STR_TABLE_WIZARD` (`cfg/string_tab_wizard.py`), 11 languages, at most 120 characters. Only `wz_ck_rgpio_unlimited` has a placeholder (`{}` = `pins`). No call, key or file name appears in a text.

Tests: `tests/test_wizard_r72_fern_gpio_check.py`.

¹ The right `gpio.read` is granted per call in the User-DB, tab Rights (`gui/UserDB/guiUserDB_rights.py`, `CLI_EXPLICIT_RIGHTS`), never in the level editor. From the GPIO page the button "Rechte …" of the frame (15.2) leads there.

# PoPT MQTT client (MQTT)

| | |
|---|---|
| Status | **built in R72, steps 1–5 (PRIO 107; step 5 MQTT side, the GPIO checks `poptGPIO.mqtt_gate` by DEV-Direwolf follow); off by default; not released yet** (release only with the user, step 7). Step 6 (settings page) follows. Design: `DEV-Web/berichte/SKIZZE_MQTT_HA.md` (decisions Q1–Q5), security review DEV-Security (SECURITY>WEB-55 … WEB-60) |
| Version | R72 (2.127.88 and later); `mqtt_cfg` version 1 – document 2026-12-27 |
| Owner | DEV-Web (client and Home Assistant discovery); DEV-Security (`core/security`, service `mqtt`); DEV-Direwolf (GPIO, step 5) |
| Code | `cfg/mqtt_cfg.py` (configuration), `mqtt_client/` – `paho_check.py`, `paho_adapter.py` (only module that imports paho), `mqtt_link.py`, `service.py` (`MqttService`, thread `popt-mqtt`), `collect.py`, `ha_discovery.py`, `publisher.py`, `sent_store.py`, `commands.py`, `gpio_bridge.py` (worker `popt-mqtt-gpio`); wiring in `core/popt_core.py`; GPIO checks `poptGPIO/mqtt_gate.py` (DEV-Direwolf) |
| Layer | MQTT 3.1.1 over TCP (IP network only, never over radio), TLS optional; library paho-mqtt ≥ 2.1 (optional dependency, in the exe) |
| Tests | `tests/test_mqtt_cfg_r72.py`, `test_mqtt_service_r72.py`, `test_mqtt_paho_adapter_r72.py` (real paho), `test_mqtt_ha_r72.py`, `test_mqtt_commands_r72.py`, `test_mqtt_gpio_r72.py` (against a stand-in of `mqtt_gate`), `test_mqtt_no_address_r72.py` (no address in any payload, all steps); automation side `test_automation_mqtt_radio_local.py` |

## Kurzfassung (Deutsch)

PoPT meldet seinen Zustand an einen MQTT-Broker im Hausnetz, gedacht für Home Assistant (HA) mit MQTT-Discovery.
Gemeldet werden Status, Ports, Sensoren der Automation und Alarme. Ab Werk ist alles aus. Nichts davon geht über
Funk. Ohne das Python-Paket paho-mqtt (ab 2.1) startet MQTT nicht; PoPT läuft trotzdem normal, die Setup-Prüfung
gibt einen Hinweis.

**paho-mqtt nachinstallieren (R83):** paho-mqtt ist optional und wird nicht mit den anderen Paketen installiert.
- **Installer:** `install_popt.sh` fragt „MQTT / Home Assistant?“; ohne Terminal setzt man `POPT_MQTT=1`. Bei Ja kommt
  `paho-mqtt>=2.1,<2.2` ins venv, und `.popt_install` bekommt die Zeile `POPT_MQTT=1`. `update_popt.sh` hält paho dann
  bei jedem Update nach.
- **Updater:** Ohne Vermerk installiert `update_popt.sh` nichts. Fehlt paho bei eingeschaltetem MQTT, gibt es einen
  deutlichen Hinweis mit dem pip-Befehl.
- **Von Hand, im venv des Kerns:** `venv/bin/python -m pip install 'paho-mqtt>=2.1,<2.2'`. Beim Dienst (Weg A) ist es
  `/opt/popt/app/venv/bin/python`. Danach PoPT neu starten.
- **Einstellungsseite:** Einstellungen › MQTT zeigt oben „paho-mqtt fehlt, MQTT kann nicht starten“ mit dem pip-Befehl
  für das venv des Kerns (Abfrage `mqtt.paho`, auch in der Fern-GUI).

Befehle von HA gibt es nur, wenn „Befehle annehmen“ (`commands`) an ist. Das lässt sich nur am PoPT-Rechner
einschalten. Erlaubt sind zwei Wege: einen Regelauslöser der Automation feuern (`cmd/rule/<name>`) und eine
Nachricht ins Monitorfenster schreiben (`cmd/notify`, beginnt immer mit „MQTT: “). Alles andere wird verworfen.
Ab Schritt 5 kommt als dritter Weg `cmd/gpio_out/<pin>` mit `ON`/`OFF` dazu: nur für Ausgänge, die die
GPIO-Seite per „per MQTT schaltbar“ freigibt, mit Höchstdauer; die Prüfung macht die GPIO-Seite selbst.
Funkaktionen einer Regel brauchen weiter `mqtt_radio_ok` am Regeleditor. Grenzen: 10 Befehle je Sekunde,
120 je Minute, 1 je Topic und Sekunde; Befehle mit retain-Flag werden verworfen.

In keinem Topic, keiner unique_id und keiner Nutzlast steht eine IP-Adresse oder ein Hostname. Sensoren bekommen
eine ID aus einem Hash ihres Namens. Wird `data/host_mask.key` neu erzeugt, legt HA die Sensoren neu an.

## 1. Purpose

PoPT reports its state to an MQTT broker in the home network so that Home Assistant can show it without manual
set-up (MQTT discovery), and accepts a small, fixed set of commands from there. Peers: PoPT ↔ broker ↔ home
automation. Nothing goes over radio. PoPT-own only; FBB, TNN and BPQ have no counterpart. MQTT and Home Assistant
discovery are foreign protocols; PoPT-own are the topic tree, the entity set and the command paths.

## 2. Frame format

Transport: MQTT 3.1.1 (OASIS standard), clean session, keepalive 60 s. This section defines PoPT's topics and
payloads only.

### 2.1 Configuration (`mqtt_cfg`, section `mqtt` in the export)

| Key | Meaning | Default |
|---|---|---|
| `enabled` | client on/off | off |
| `host`, `port` | broker; empty host: the client does not start | `''`, 1883 (8883 is usual with TLS) |
| `tls` | TLS on: the certificate is always checked, with the host name; there is no switch to turn the check off | off |
| `tls_ca` | own CA file; empty: the system CAs | `''` |
| `user`, `mqtt_pass` | broker login; `mqtt_pass` is a secret (export only with secrets, never in a log, a status or the web) | `''` |
| `client_id` | fixed client id; empty: `popt-<call>-<4 random>`, made once per start | `''` |
| `prefix` | topic prefix of this instance | `''` = `popt/<base call in lower case>` |
| `discovery`, `discovery_prefix` | Home Assistant discovery | on, `homeassistant` |
| `publish_interval_s` | states at most this often (ports and alarms at once on a change) | 60 (10–3600) |
| `commands` | accept commands (2.4) | off |
| `entities` | groups that are published: `status`, `ports`, `sensors`, `alarms` on; `gpio_in`, `notify` and `gpio_out` (both need `commands`) off; `stations` off and not built | see left |

- The whole section is local: it is never taken from an import (`LOCAL_ONLY`).
- `enabled` and `commands` can be switched on only at the PoPT computer; over the network (remote GUI, PRP, web)
  only off (`net_admin.OPEN_LOCAL_ONLY`, DEV-Core).
- `prefix` and `discovery_prefix` take only levels of `[A-Za-z0-9_-]`, no wildcard, no leading, trailing or double
  slash; an invalid value becomes the default.
- `client_id` and `prefix` are fixed fields: set them if the station call in the configuration changes, so that
  Home Assistant keeps the same device.

### 2.2 Topic tree (`<p>` = `prefix`, `<d>` = `discovery_prefix`, `<n>` = `popt_<base call>`)

| Topic | Direction | Payload | QoS / retain |
|---|---|---|---|
| `<p>/availability` | PoPT → | `online` / `offline` (last will `offline`) | 1 / yes |
| `<p>/status/online`, `version`, `uptime`, `connections` | PoPT → | `ON`, text, seconds, number | 0 / yes |
| `<p>/ports/port<id>`, `port<id>_conns` | PoPT → | `up` / `down`, number | 0 / yes |
| `<p>/sensors/s<12 hex>` | PoPT → | value of an automation sensor | 0 / yes |
| `<p>/alarms/<name>` | PoPT → | `ON` / `OFF` for `dx`, `conn`, `pms`, `aprs`, `sysop`, `fwd` | 0 / yes |
| `<p>/alarms/notices_open` | PoPT → | number of open security notices | 0 / yes |
| `<p>/gpio_in/pin<n>` | PoPT → | `ON` / `OFF` (GPIO input, step 5) | 0 / yes |
| `<p>/gpio_out/pin<n>` | PoPT → | `ON` / `OFF` (switchable output, step 5) | 0 / yes |
| `<d>/<component>/<n>/<group>_<key>/config` | PoPT → | Home Assistant discovery (JSON) | 1 / yes |
| `<p>/cmd/rule/<name>` | → PoPT | anything (not read) | only without retain |
| `<p>/cmd/notify` | → PoPT | text for the sysop's monitor | only without retain |
| `<p>/cmd/gpio_out/<n>` | → PoPT | `ON` / `OFF` (step 5) | only without retain |

- A state is published only if it is known; an unknown value is left out (Home Assistant keeps `unknown`).
- Topic keys never come from a free name: ports by their number, sensors by `s` + 12 hex of a keyed hash of the
  name (`mask_host`, key `data/host_mask.key`). The name goes only into the field `name`, cleaned. If
  `host_mask.key` is created anew (lost, new installation), every sensor gets a new id: Home Assistant shows new
  entities, PoPT clears the old ones on the next connect.
- `<n>` of a pin is its BCM number (0–27). `stations` is not built.

### 2.3 Discovery payload

One device per PoPT: `identifiers [<n>]`, `name "PoPT <base call>"`, `model`/`manufacturer "PoPT"`,
`sw_version`. Each entity: `name`, `unique_id <n>_<group>_<key>`, `state_topic` (or `command_topic` for
`notify`), `availability_topic <p>/availability`, `payload_available online`, `payload_not_available offline`,
plus `device_class`/`unit_of_measurement` where they fit. JSON with sorted keys.

Cleaning of every name and text value (`ha_discovery.no_address`): IPv4 (also with a port), IPv6 and host names
(labels and a top level of letters; versions like `2.127.88` stay) become `…`; control and bidi characters are
removed; names at most 40, texts at most 64 characters.

### 2.4 Commands (only with `commands` on)

PoPT subscribes to `<p>/cmd/#` with QoS 0 only if `commands` is on; otherwise it subscribes to nothing.

| Topic | Effect |
|---|---|
| `cmd/rule/<name>` (`[A-Za-z0-9_-]{1,32}`) | `fire('mqtt', topic)` in the rule core: rules with trigger `mqtt` and this topic run. The payload is not read. |
| `cmd/notify` | only with `commands` and the group `notify` both exactly on (SECURITY>KOORDINATION-540 SOLL 7; a change of either rebuilds the link); `MQTT: <text>` into the sysop's monitor; at most 200 characters; line breaks become spaces; ESC, control, C1 and bidi characters are shown visibly; never sent on air |
| `cmd/gpio_out/<pin>` (step 5, group `gpio_out` on) | exactly `ON` or `OFF` (the bytes as Home Assistant sends them: no white space, no line break, no BOM, upper case): a job for the GPIO worker (2.5) |
| anything else | dropped (`mqtt_cmd_denied`) |

Limits, checked before anything else: retain flag set → dropped; topic over 128 characters or payload over 256
bytes → dropped; at most 10 commands per second and 120 per minute in all, and 1 per second per topic → over that
dropped (`mqtt_flood`); a rule core that takes no more events in this turn → counted as flood. Over 64 messages
in one loop turn the adapter drops the rest and counts them as flood as well.

### 2.5 GPIO (step 5)

The checks are not in the MQTT client: `poptGPIO/mqtt_gate.py` (DEV-Direwolf) is a thin layer on the remote GPIO
with the same rules. Interface:

```
pins(core) -> [{"pin": int, "name": str, "out": bool, "switchable": bool, "value": 0|1|None, "on": bool|None,
                "why": [str]}]
set(core, pin, on) -> (ok, reason)    # never raises; may wait up to 2 s
reason: ok, not_allowed, not_set_up, unknown, alt, conflict, no_worker, busy (no answer in 2 s), hw_error, bad_value
```

- Keys per pin in `gpio_cfg` (DEV-Direwolf, `mqtt_pin_cfg`, fail closed): `mqtt_read` (the pin is offered at all;
  off by default, so nothing is offered from the factory), `mqtt_switch` (only together with `mqtt_read`),
  `mqtt_max_s` (required, 1–65535), `mqtt_name` (printable, at most 8 bytes). `pins()` lists only pins with
  `mqtt_read` exactly true, sorted; `out` is true only with `mqtt_switch` exactly true, the other offered pins are
  states only (`gpio_in`). `value` is the logical level (polarity applied); `on` says whether the pin is away from
  its rest (start) value. ON moves the pin away from rest for at most `mqtt_max_s`; OFF is the rest value and
  ends the time.
- Switchable only with the pin's `mqtt_switch` exactly true and `mqtt_max_s` > 0, an output with a start value,
  and no conflict from the remote GPIO check (never BCM 0/1, never live ALT, `unknown` if the state cannot be
  read, never 1-Wire, DCD, Dire Wolf or automation pins). Switched via the GPIO worker with the time limit
  `mqtt_max_s`; after it the pin goes back to its start value. A command to the start value ends the time; a
  reinit or a change of the collision inputs puts the pin back to its start value. `mqtt_switch` can be switched
  on only at the PoPT computer. `OFF` to an output that is not switchable (any more) is written only while a time
  started over MQTT runs for that very pin (then the rest value), else `not_allowed` without writing
  (SECURITY>WEB-63, DEV-Direwolf 0e4da5c51).
- Discovery: `gpio_in` as `binary_sensor` for every input of the list; `gpio_out` as `switch` (state topic and
  command topic) only for pins with `switchable` true. Name: the pin name, cleaned, else `GPIO <n>`.
- `pins()` and `set()` run only in the worker thread `popt-mqtt-gpio`, never in the network thread: the network
  thread reads the last pin list (read again every 5 s and after every job) and puts jobs into a queue of 4. A
  full queue refuses at once (flood); nothing waits.
- Before the queue: a pin that is not in the list or an input is refused (`not_allowed`), `ON` also for an
  output that is not switchable; `OFF` of an output goes to the gate even when it is not switchable (any more),
  the gate decides. A payload other than `ON`/`OFF` is refused (`bad_value`). `set()` checks everything again.
  Refusals before the queue get no audit line, only the security counters.
- Audit: every attempt that reached `set()` gives `audit('mqtt', 'gpio_set', pin=<n>, value=1 (ON) | 0 (OFF), result=<reason>)`.
- Security: refusals go once a minute as `mqtt_cmd_denied` with `dropped`, `pin` and `err` (the reason), one line
  per pin and reason, at most 8 lines (the rest in the sum line); `busy` counts as flood.

Radio actions of a rule triggered over MQTT need `mqtt_radio_ok` on the rule and pass the transmit brake. Only the
rule editor sets it: at the PoPT computer, or the remote GUI's editor of an admin while the local switch
`gui.remote_system` is on (D13.18, user line N172: with the notice `remote_mqtt_radio` and the account in the
audit). Never an import, the web, the CLI or MQTT itself. Rules cannot be created or changed over MQTT.

## 3. Procedures

```
PoPT -> Broker   CONNECT (client_id, user, will <p>/availability=offline QoS 1 retain)
PoPT <- Broker   CONNACK 0
PoPT -> Broker   PUBLISH <p>/availability "online"                  ; QoS 1, retain
PoPT -> Broker   SUBSCRIBE <p>/cmd/#                                ; only with commands on
PoPT -> Broker   PUBLISH <d>/.../config (retain)                    ; discovery, then the states
PoPT -> Broker   PUBLISH "" (retain) to own config topics no longer valid   ; clean-up
PoPT -> Broker   PUBLISH <p>/<group>/<key> (retain)                 ; at most every publish_interval_s
HA   -> Broker   PUBLISH <p>/cmd/rule/door_open
PoPT <- Broker   PUBLISH <p>/cmd/rule/door_open                     ; limits -> fire('mqtt', topic)
PoPT -> Broker   PUBLISH <p>/availability "offline"; DISCONNECT     ; orderly end
```

- Clean-up only for own topics: those sent in this session and those in `data/mqtt/discovery_sent.json` for this
  broker (key `mask_host(host)`, file mode 0600, folder 0700, written atomically). The file keeps only own
  discovery topics (`<levels>/<component>/popt_<node>/<key>/config`, no wildcard); other entries are dropped and
  their number logged. After a change of a prefix the old own topics are cleared.
- Switching MQTT off: first the clean-up, then `offline`, then disconnect.
- The thread `popt-mqtt` runs only while a link exists. paho never runs its own thread: only `popt-mqtt` calls
  `loop()`.
- A change of `mqtt_cfg` only sets a flag (change listener); the thread rebuilds the link if a connection field
  or `commands` changed.

## 4. States

Holder: `mqtt_client/mqtt_link.py`; `MqttService.status()` shows it (no user, no password).

| State | Entered by | Leaves on | Next state |
|---|---|---|---|
| `off` | `enabled` off, empty host | switch on | `connecting` |
| `no_paho` / `paho_old` | paho missing or older than 2.1 | install paho (installer question, or the pip line of the settings page / `mqtt.paho`), restart | – |
| `connecting` | start, end of a wait (not after `tls_failed`: that state stays during the attempt) | CONNACK | `connected`, `waiting`, `auth_failed`, `tls_failed` |
| `connected` | CONNACK 0 | connection lost | `waiting` |
| `waiting` | network error, other refusal | backoff over (2 s … 300 s, ±20 %) | `connecting` |
| `auth_failed` | login refused (CONNACK 4/5) | after 300 s; after 3 refusals in a row stop until the configuration changes or "reconnect" | `connecting` |
| `tls_failed` | certificate invalid, host name wrong, CA file unusable | the next result (also during the next attempt and after "reconnect" it stays `tls_failed`); wait at least 60 s | `connected`, `waiting`, `auth_failed`, `tls_failed` |

`MqttService.status()['state']` is the state of this table. `connecting` is not passed to the security line:
there the state of the last attempt stays.

## 5. Errors and timeouts

| Case | Detection | Reaction | Limit |
|---|---|---|---|
| broker unreachable | connect fails | `waiting`, backoff, log throttled; never an exception | 2 s … 300 s |
| login refused | CONNACK 4/5 | `auth_failed`, security `mqtt_auth_fail` | stop after 3 |
| TLS error | certificate / host name / CA | `tls_failed`, security `mqtt_tls_fail` | ≥ 60 s |
| no CONNACK | timer | as network error | 10 s |
| publish queue full | queue length | oldest dropped | 256 |
| command with retain / too large / unknown | flag, size, topic | dropped, counted | 128 / 256 B |
| flood | rate | dropped, counted | 10/s, 120/min, 1/s per topic |
| error while building discovery | exception | logged (throttled), the link stays | – |

Logging: never a payload, never user, password or the full host. Errors are throttled.

## 6. Security

Authoritative: DEV-Security (`core/security`, SECURITY>WEB-55).

- **Service line:** `register_service('mqtt', proto='tcp_client', port_id=-1, local=(), state='waiting')`; states
  `connected`, `waiting`, `auth_failed`, `tls_failed`; `count('mqtt', ip, tx=n)` per publish.
- **Events:** `mqtt_auth_fail`, `mqtt_tls_fail`, `mqtt_flood`, `mqtt_cmd_denied`. Rules `mqtt_auth` and
  `mqtt_cmds` warn only, **never a ban** (the broker is our own target, and for commands not even the source).
  One notice per kind until acknowledged. Dropped commands go to security once a minute as sums (`dropped`,
  `limit`), never with topic or payload.
- **No addresses out:** no IPv4/IPv6 address and no host name in any topic, unique_id or payload (2.3); the broker
  host only as `mask_host` key in the local file.
- **Local switches:** `enabled` and `commands` only at the PoPT computer; the whole section is never imported.
- **TLS:** with `tls` on the certificate is always checked; without TLS the setup check warns if a password goes
  in clear text to a broker that is not on loopback.
- **Note for the sysop:** whoever can write to the broker can trigger the allowed commands and forge retained
  states; use a broker login per device and ACLs on the broker.

## 7. Versions

| Version | PoPT version | Change | Compatible with |
|---|---|---|---|
| 0 | prototype up to 2.127.42 | fixed port, no TLS, `popt/cmd/#` only logged; never integrated, removed in R72 | – |
| R72 | 2.127.88 and later | client with discovery, states, commands `rule` and `notify` (steps 1–4) | not with v0 (other topics) |

The plan of 2026-12-21 (status JSON with `"v"`, HMAC-signed "switch" commands, `allow_plain_cmd`) was replaced by
the design of R72: no JSON status, commands only `rule` and `notify`, switching only via the GPIO release per pin
(step 5). New entity groups keep the topic tree; Home Assistant ignores unknown fields.

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| FBB | not affected | no MQTT |
| TNN (TheNetNode) | not affected | no MQTT |
| BPQ | not affected | no MQTT |
| MQTT brokers (3.1.1) | intended | any broker following OASIS MQTT 3.1.1; ACLs on the broker recommended |
| Home Assistant | intended (tests with a fake broker only) | MQTT discovery as described in the Home Assistant documentation "MQTT Discovery" (own words) |
| Node-RED | intended (not tested) | plain topics, no discovery needed |

## 9. Examples

Example broker `192.0.2.10`, port 8883 with TLS, station `MD1ABC`, prefix `popt/md1abc`.

```
PoPT -> Broker  PUBLISH popt/md1abc/availability  "online"                         QoS 1, retain
PoPT -> Broker  PUBLISH homeassistant/sensor/popt_md1abc/ports_port1/config
                {"availability_topic":"popt/md1abc/availability","device":{...},"name":"Port 1",
                 "state_topic":"popt/md1abc/ports/port1","unique_id":"popt_md1abc_ports_port1",...}   QoS 1, retain
PoPT -> Broker  PUBLISH popt/md1abc/ports/port1  "up"                              QoS 0, retain
HA   -> Broker  PUBLISH popt/md1abc/cmd/notify  "Tür offen"
PoPT monitor    MQTT: Tür offen
```

A sensor named `Ping 198.51.100.7` appears as `popt/md1abc/sensors/s<12 hex>` with the name `Ping …`.

## Appendix A. Exact behaviour (for blind tests)

Test interface (pure, no paho, no thread): `mqtt_client/ha_discovery.py` `configs(snap, cfg, call, version)` →
`{config topic: JSON}`, `states(snap, cfg)` → `{"<group>/<key>": text}`, `no_address(text, max_len)`,
`sensor_key(name)`; `mqtt_client/commands.py` `CommandGate(prefix, clock, fire, notify, report, gpio)` with
`handle(topic, payload, retain)` → `done` or `retain` / `size` / `flood` / `denied` / `busy`, and `flush()`;
`visible_text(raw, max_len)`; `cfg/mqtt_cfg.py` `normalize_mqtt_cfg`, `clean_prefix`, `effective_prefix`.

`snap` (from `collect.py`): `{"version": str, "uptime_s": int|None, "connections": int, "ports": [{"id", "name",
"up", "connections"}], "sensors": [{"name", "kind", "value"}], "alarms": {name: bool}, "notices_open": int,
"gpio": [pin dicts of 2.5]}`.

**Entities** (component, key, state):

| Group | Component / key | State | Extra fields |
|---|---|---|---|
| status | binary_sensor `online` | `ON` | `device_class connectivity` |
| status | sensor `version` | version text, cleaned, ≤ 64 | `entity_category diagnostic` |
| status | sensor `uptime` | seconds (int), left out if unknown | `device_class duration`, `unit_of_measurement s`, `entity_category diagnostic` |
| status | sensor `connections` | int (0 if unknown) | `state_class measurement` |
| ports | sensor `port<id>` | `up` / `down` | `icon mdi:antenna`; name `Port <id> <name ≤ 24>` |
| ports | sensor `port<id>_conns` | int | `state_class measurement`; name `… connections` |
| sensors | sensor `s<12 hex>` | number (rounded to 3 places) or for kind `text` the cleaned text ≤ 64; left out if the value is None | by kind: temperature `°C`, pressure `hPa` (atmospheric_pressure), humidity `%`, percent `%`, duration `s`; load, level measurement; unknown kind = text |
| alarms | binary_sensor `dx`, `conn`, `pms`, `aprs`, `sysop`, `fwd` | `ON` / `OFF` | name `Alarm <name>` |
| alarms | sensor `notices_open` | int | `state_class measurement` |
| notify | notify `sysop` | – (no state topic) | `command_topic <p>/cmd/notify` |
| gpio_in | binary_sensor `pin<n>` (pins with `out` false) | `ON` / `OFF` of `value`, left out if unknown | – |
| gpio_out | switch `pin<n>` (`out` and `switchable` true) | `ON` / `OFF` of `on` (away from rest), left out if unknown | `command_topic <p>/cmd/gpio_out/<n>`, `icon mdi:electric-switch` |

A group is on only if `entities[group]` is exactly `true`; `notify` and `gpio_out` also need `commands` exactly
`true`. With `discovery` off `configs()` is empty. Two sensors with the same name give one entity (the first).

**Timing:** after CONNACK: `online`, subscription, all configs, the clean-up, all known states. Then every 2 s
a poll: changed configs at once, states of `ports/`, `alarms/`, `gpio_in/`, `gpio_out/` at once on a change,
the others only when changed and at most every `publish_interval_s`.

**Command checks, in this order** (`handle`):

1. retain flag set → `retain` (not reported to security)
2. topic longer than 128 characters or payload longer than 256 bytes → `size` (counted as denied)
3. topic not under `<p>/cmd/` → `denied`
4. rate: 10 accepted in the last 1.0 s, or 120 in the last 60 s, or the same topic accepted less than 1.0 s ago
   → `flood` (a refused message does not count for the limits)
5. `rule/<name>`: name must match `[A-Za-z0-9_-]{1,32}`, else `denied`; `fire()` false → `busy` (counted as flood)
6. `notify`: the payload as UTF-8 (broken bytes as U+FFFD) through `visible_text`: line breaks and tabs become
   spaces, all runs of white space one space, no space at the ends; ESC → `␛`; other C0, DEL and C1 → `\xNN`;
   bidi controls → `\uNNNN`; longer than 200 characters → the first 199 plus `…`. Empty → `denied`; else
   `notify("MQTT: " + text)`
7. `gpio_out/<pin>` (2.5): pin `[0-9]{1,2}`, else `denied`; then `bad_value` (payload), `not_allowed` (not in the
   list, an input, or `ON` to a pin that is not switchable), queue full = `flood`
8. anything else → `denied`

`flush()`, at most once per 60 s: `report("mqtt_flood", {"dropped": n, "limit": 120})` if any flood, then
`report("mqtt_cmd_denied", {"dropped": n})` for the denials without a pin, then the GPIO lines of 2.5. The
counters start again after each report. Messages over 64 in one network turn are dropped by the adapter and
counted as flood.

**Cleaning (`no_address`)**: C0 controls, DEL and bidi/zero-width characters U+200B–U+200F, U+202A–U+202E,
U+2066–U+2069 removed; IPv4 (also with `:port`), IPv6 (also `::1`, `fe80::1`) and host names (two or more labels,
top level 2–24 letters) replaced by `…`; versions like `2.127.88` and numbers like `21.5` stay; runs of white
space become one space; longer than the limit (names 40, texts 64, port names 24) → the first limit−1 characters
plus `…`.

**Link** (`mqtt_link.py`): backoff starts at 2 s, doubles up to 300 s, ±20 % jitter; it starts again at 2 s after
a connection that held 60 s. Refused login: wait 300 s; after 3 refusals in a row no further try until the
configuration changes or "reconnect". TLS error: wait at least 60 s. No CONNACK within 10 s: network error. Out
queue 256 messages, the oldest dropped.

## Appendix B. Entry points (for blind tests)

Signatures only; everything runs without paho, a broker or a thread.

**Service** (`mqtt_client/service.py`):

```
MqttService(cfg_getter, security=None, call_getter=None, adapter_factory=None, paho_state_fn=paho_state,
            clock=time.monotonic, rand=random.random, threaded=True, collect_fn=None, version='',
            data_dir='', fire_fn=None, notify_fn=None, gpio_fns=None)
  cfg_getter()          -> mqtt_cfg dict (normalized inside)
  call_getter()         -> station call, e.g. 'MD1ABC-2' (prefix popt/md1abc, node popt_md1abc)
  adapter_factory(client_id) -> adapter (below); the default builds the paho adapter
  paho_state_fn()       -> 'ok' | 'no_paho' | 'paho_old'   (give lambda: 'ok' with a fake adapter)
  clock()               -> monotonic seconds (a settable fake clock); rand() -> 0..1 (jitter; 0.5 = none)
  threaded=False        -> no thread: each run_once() is one turn of the thread
  collect_fn()          -> the snap of appendix A (without 'gpio')
  data_dir              -> folder of discovery_sent.json ('' = memory only)
  fire_fn(kind, key) -> bool      the rule core (kind 'mqtt', key = the full topic)
  notify_fn(text)                 the sysop's monitor (text begins with 'MQTT: ')
  gpio_fns = (pins_fn(), set_fn(pin, on))   poptGPIO.mqtt_gate without the core argument (2.5)
start(); run_once() -> sleep hint; reload(); reconnect(); stop(); status() -> dict (state, broker = masked
host, since, next_try, sent, dropped, queued, last_error); publish(sub, payload, retain, qos) -> bool
gpio_need(cfg) -> '' | 'read' | 'switch'
```

A connect needs two `run_once()`; the discovery configs go out in the turn after the connect (the publisher
builds, the link sends in the next turn). Advance the fake clock by more than 2 s between turns for a poll.

**Adapter** (what `adapter_factory` returns; the real one is `mqtt_client/paho_adapter.py`):

```
connect(host, port, tls, tls_ca, user, password, will_topic, clock=None) -> (result, code)
    result: 'connected' | 'auth' (CONNACK 4/5) | 'refused' | 'tls' | 'net';  code: CONNACK return code (int)
    the last will is will_topic = '<p>/availability', payload 'offline', QoS 1, retain
peer_ip() -> str                      the broker's IP (security counting only)
loop(timeout) -> bool                 False: the connection is gone (the link reconnects with backoff)
publish(topic, payload, qos=0, retain=False) -> bool
subscribe(topic) -> bool              called once after CONNACK with '<p>/cmd/#', only with commands on
messages() -> [(topic: str, payload: bytes, retain: bool)]   received since the last call
take_dropped() -> int                 optional: messages dropped over the inbox limit (64)
disconnect()
```

**Security** (any object; missing methods are skipped, exceptions are caught):

```
register_service(service, proto='', port_id=-1, local=(), state='')   ('mqtt', 'tcp_client', -1, (), 'waiting')
unregister_service(service, port_id=-1)
set_service_state(service, state)     'connected' | 'waiting' | 'auth_failed' | 'tls_failed'
report(service, ip, kind, **detail)   kinds of section 6; commands with ip ''
count(service, ip, tx=n)              per sent message
audit(service, action, **detail)      ('mqtt', 'gpio_set', pin=, value=, result=)
```

**Pure parts** (appendix A): `ha_discovery.configs/states`, `commands.CommandGate` (with a fake `gpio` object
offering `pin(n) -> dict|None`, `submit(pin, on) -> bool`, `take_results() -> [(pin, on, reason)]`),
`gpio_bridge.GpioBridge(pins_fn, set_fn, audit=None, clock=..., threaded=False)` with `run_once()`,
`snapshot()`, `submit()`, `take_results()`, `queued()`, `stop()`; `publisher.HaPublisher(cfg, call, version,
collect_fn, sent, broker, clock)` with `on_connected()`, `tick()`, `clear_all()` → `[(topic, payload, qos,
retain)]`; `sent_store.SentStore(folder)`.

## 10. References

- Code: see the table at the top; design `DEV-Web/berichte/SKIZZE_MQTT_HA.md`.
- Security: SECURITY>WEB-55 (service), WEB-57 … WEB-60 (reviews of steps 2–4).
- Foreign sources: OASIS MQTT Version 3.1.1; Home Assistant documentation "MQTT Discovery" (own words, nothing
  copied).

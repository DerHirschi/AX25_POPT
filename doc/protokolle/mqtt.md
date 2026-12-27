# PoPT MQTT client (MQTT)

| | |
|---|---|
| Status | **built in R72, steps 1–4 (PRIO 107); off by default; not released yet** (release only with the user, step 7). Steps 5 (GPIO) and 6 (settings page) follow. Design: `DEV-Web/berichte/SKIZZE_MQTT_HA.md` (decisions Q1–Q5), security review DEV-Security (SECURITY>WEB-55 … WEB-60) |
| Version | R72 (2.127.88 and later); `mqtt_cfg` version 1 – document 2026-12-27 |
| Owner | DEV-Web (client and Home Assistant discovery); DEV-Security (`core/security`, service `mqtt`); DEV-Direwolf (GPIO, step 5) |
| Code | `cfg/mqtt_cfg.py` (configuration), `mqtt_client/` – `paho_check.py`, `paho_adapter.py` (only module that imports paho), `mqtt_link.py`, `service.py` (`MqttService`, thread `popt-mqtt`), `collect.py`, `ha_discovery.py`, `publisher.py`, `sent_store.py`, `commands.py`; wiring in `core/popt_core.py` |
| Layer | MQTT 3.1.1 over TCP (IP network only, never over radio), TLS optional; library paho-mqtt ≥ 2.1 (optional dependency, in the exe) |
| Tests | `tests/test_mqtt_cfg_r72.py`, `test_mqtt_service_r72.py`, `test_mqtt_paho_adapter_r72.py` (real paho), `test_mqtt_ha_r72.py`, `test_mqtt_commands_r72.py`, `test_mqtt_no_address_r72.py` (no address in any payload, all steps); automation side `test_automation_mqtt_radio_local.py` |

## Kurzfassung (Deutsch)

PoPT meldet seinen Zustand an einen MQTT-Broker im Hausnetz, gedacht für Home Assistant (HA) mit MQTT-Discovery.
Gemeldet werden Status, Ports, Sensoren der Automation und Alarme. Ab Werk ist alles aus. Nichts davon geht über
Funk. Ohne das Python-Paket paho-mqtt (ab 2.1) startet MQTT nicht; PoPT läuft trotzdem normal, die Setup-Prüfung
gibt einen Hinweis.

Befehle von HA gibt es nur, wenn „Befehle annehmen“ (`commands`) an ist. Das lässt sich nur am PoPT-Rechner
einschalten. Erlaubt sind zwei Wege: einen Regelauslöser der Automation feuern (`cmd/rule/<name>`) und eine
Nachricht ins Monitorfenster schreiben (`cmd/notify`, beginnt immer mit „MQTT: “). Alles andere wird verworfen.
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
| `entities` | groups that are published: `status`, `ports`, `sensors`, `alarms` on; `notify` (needs `commands`), `stations`, `gpio_in`, `gpio_out` off | see left |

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
| `<d>/<component>/<n>/<group>_<key>/config` | PoPT → | Home Assistant discovery (JSON) | 1 / yes |
| `<p>/cmd/rule/<name>` | → PoPT | anything (not read) | only without retain |
| `<p>/cmd/notify` | → PoPT | text for the sysop's monitor | only without retain |

- A state is published only if it is known; an unknown value is left out (Home Assistant keeps `unknown`).
- Topic keys never come from a free name: ports by their number, sensors by `s` + 12 hex of a keyed hash of the
  name (`mask_host`, key `data/host_mask.key`). The name goes only into the field `name`, cleaned. If
  `host_mask.key` is created anew (lost, new installation), every sensor gets a new id: Home Assistant shows new
  entities, PoPT clears the old ones on the next connect.
- Step 5 adds `gpio_in` (binary_sensor) and `gpio_out` (switch, `<p>/cmd/gpio_out/<pin>`); `stations` is not built.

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
| `cmd/notify` | `MQTT: <text>` into the sysop's monitor; at most 200 characters; line breaks become spaces; ESC, control, C1 and bidi characters are shown visibly; never sent on air |
| anything else | dropped (`mqtt_cmd_denied`) |

Limits, checked before anything else: retain flag set → dropped; topic over 128 characters or payload over 256
bytes → dropped; at most 10 commands per second and 120 per minute in all, and 1 per second per topic → over that
dropped (`mqtt_flood`); a rule core that takes no more events in this turn → counted as flood. Over 64 messages
in one loop turn the adapter drops the rest and counts them as flood as well.

Radio actions of a rule triggered over MQTT need `mqtt_radio_ok` on the rule (only the local rule editor sets
it, never an import or the remote API) and pass the transmit brake. Rules cannot be created or changed over MQTT.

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
| `no_paho` / `paho_old` | paho missing or older than 2.1 | install paho, restart | – |
| `connecting` | start, end of a wait | CONNACK | `connected`, `waiting`, `auth_failed`, `tls_failed` |
| `connected` | CONNACK 0 | connection lost | `waiting` |
| `waiting` | network error, other refusal | backoff over (2 s … 300 s, ±20 %) | `connecting` |
| `auth_failed` | login refused (CONNACK 4/5) | after 300 s; after 3 refusals in a row stop until the configuration changes or "reconnect" | `connecting` |
| `tls_failed` | certificate invalid, host name wrong, CA file unusable | wait at least 60 s | `connecting` |

`connecting` is not passed to the security line: there the state of the last attempt stays (a `tls_failed` stays
an alert while the next attempt runs).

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

## 10. References

- Code: see the table at the top; design `DEV-Web/berichte/SKIZZE_MQTT_HA.md`.
- Security: SECURITY>WEB-55 (service), WEB-57 … WEB-60 (reviews of steps 2–4).
- Foreign sources: OASIS MQTT Version 3.1.1; Home Assistant documentation "MQTT Discovery" (own words, nothing
  copied).

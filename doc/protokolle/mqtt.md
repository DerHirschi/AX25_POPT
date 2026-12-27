# PoPT MQTT client (MQTT)

| | |
|---|---|
| Status | **experimental – NOT ACTIVE: MQTT is not loaded in PoPT; this document describes the planned v1 framework; the security rules are a precondition for any later integration.** Draft, reviewed by DEV-Plan-Headless (PLAN-HEADLESS>DOKU-4); content DEV-Plan-Headless (PLAN-HEADLESS>DOKU-3) and DEV-Security (SECURITY>DOKU-6), text DEV-Doku |
| Version | 1 (planned, field `"v": 1` in the status JSON) – document 2026-12-21 (base ai-dev 441212b4, 2.127.42) |
| Owner | DEV-Plan-Headless |
| Code | `mqtt_client/` (v1 client class, name fixed when it is built); today only the v0 prototype `mqtt_client/popt_mqtt_client.py`, `mqtt_client/mqtt_devices.py` – not integrated; rights path `mqtt` exists in `core/rights/identity.py` (`PATHS`). Automation side built: trigger type `mqtt` with `topic` (`automation/rules.py` `EVENT_TRIGGERS`, `automation/rule_api.py`), action `mqtt_publish` in `LOCAL_ACTIONS` (no publisher yet), plan brake caller `mqtt:<name>` (`schedule/plan_brake.py`) |
| Layer | MQTT 3.1.1 over TCP (IP network only, never over radio), TLS allowed |
| Tests | client: none yet (to be written with v1); automation side: `tests/test_automation_mqtt_radio_local.py` (radio actions of an MQTT rule only with `mqtt_radio_ok`, switched on only locally) |

## Kurzfassung (Deutsch)

**experimental – NOT ACTIVE: MQTT is not loaded in PoPT; this document describes the planned v1 framework; the
security rules are a precondition for any later integration.**

Geplant: PoPT meldet Zustände (Station online, Ports, Verbindungen, Sensoren der Automation) an einen MQTT-Broker
im Hausnetz, typisch für Home Assistant oder Node-RED, und nimmt von dort eng begrenzte Befehle an. Nichts davon
geht über Funk; TLS ist erlaubt. Befehle gibt es in zwei Klassen: „melden“ (z. B. Variable setzen) und
„schalten“ (z. B. GPIO); schaltende Befehle brauchen zusätzlich eine HMAC-Signatur. Befehle nur mit
Broker-Anmeldung und TLS oder Broker auf demselben Gerät. Ab Werk aus. Rein PoPT-eigen, FBB/TNN/BPQ sind nicht
betroffen. Der heutige Prototyp (v0) ist nicht eingebunden und darf so nicht verwendet werden.

## 1. Purpose

**experimental – NOT ACTIVE: MQTT is not loaded in PoPT; this document describes the planned v1 framework; the
security rules are a precondition for any later integration.**

PoPT reports states (station online, ports, connections, sensors of the automation) to an MQTT broker in the home
network, typically for Home Assistant or Node-RED, and can accept tightly limited commands from there. Peers:
PoPT ↔ broker ↔ home automation. Nothing of this goes over radio; TLS is allowed (IP network only). Off by
default. PoPT-own only; FBB, TNN and BPQ have no counterpart. MQTT itself and Home Assistant discovery are foreign
protocols; PoPT-own are the topic tree, the JSON fields, the command classes and the signature.

When the client is built, the owner updates this file in the same commit.

## 2. Frame format

Transport: MQTT 3.1.1 (OASIS standard). This section defines only PoPT's topics and payloads.

### 2.1 Configuration (section `mqtt`, local only, off by default)

| Key | Meaning | Default |
|---|---|---|
| `enabled` | client on/off | off |
| `host`, `port` | broker | empty; 8883 with TLS, 1883 without |
| `user`, `password` | login; `password` is a secret (never exported, never logged) | empty |
| `tls` | TLS on/off | on |
| `ca_file` | CA file for the normal certificate check | empty = system CAs |
| `tls_pin` | SHA-256 fingerprint of the server certificate (self-signed; trust on first use, confirmed in the GUI) | empty |
| `prefix` | topic prefix per instance | `popt/<callsign in lower case>` |
| `allow_plain_cmd` | commands also without TLS / loopback; changeable only locally in the GUI; warning in the setup check (`mqtt_plain`) | off |
| `commands` | allow list of command names with class and binding (rule / action) | empty |
| `cmd_key` | HMAC key for "switch" commands; stored like `host_mask.key` (mode 0600, never exported), GUI shows only its fingerprint | created on first enable (`secrets.token_bytes(32)`) |

The connection is made only after the core has started and only if `enabled`. `client_id` = prefix plus a random
part, created once per start.

### 2.2 Topic tree (`<p>` = `prefix`)

`<p_flat>` = the prefix with `/` replaced by `_`, e.g. `popt_md1abc`. `<call>` is written in lower case like the
prefix (MQTT topics are case sensitive); the SSID keeps its hyphen, e.g. `md1abc-7`.

| Topic | Direction | Payload | QoS / retain |
|---|---|---|---|
| `<p>/availability` | PoPT → | `online` / `offline` (last will `offline`) | 1 / yes |
| `<p>/status` | PoPT → | JSON core (2.3) | 1 / yes |
| `<p>/station/<call>/status` | PoPT → | JSON station (2.3) | 1 / yes |
| `<p>/sensor/<name>` | PoPT → | JSON sensor value (automation) | 0 / yes |
| `<p>/cmd/<name>` | → PoPT | JSON command (2.4), only names from `commands` | 1 / **no** |
| `<p>/cmd/<name>/result` | PoPT → | JSON result `{"seq", "ok", "error"}` | 1 / no |
| `homeassistant/<component>/<p_flat>_<id>/config` | PoPT → | Home Assistant discovery | 1 / yes |

- PoPT subscribes only to `<p>/cmd/<name>` for each name of the allow list, **no wildcard** (`#`, `+`).
- The v0 topic `popt/station/<call>/notify` is dropped in v1 until there is a use for it.
- R72: a sensor's topic key and `unique_id` are never its name, but `s` + 12 hex of a keyed hash of the name
  (`data/host_mask.key`), so no address or host name in a sensor name reaches the broker. If `host_mask.key` is
  created anew (lost, new installation), every sensor gets a new id: Home Assistant shows new entities, PoPT
  clears the old ones on the next connect (`data/mqtt/discovery_sent.json`). The full topic tree of R72 follows
  with the settings page (step 6).

### 2.3 JSON fields (status)

Core `<p>/status`:

```
{"v": 1, "uptime_s": int, "ports_up": int, "ports": int, "conns": int, "ver": "2.127.42"}
```

Station `<p>/station/<call>/status`:

```
{"v": 1, "connected": bool, "conns": int}
```

No IP addresses, no callsigns of remote stations, no user data (privacy as for notify; `mask_ips` as last
safeguard).

### 2.4 Commands

Payload at most **1 KiB** (checked before parsing), UTF-8, one JSON object with a fixed schema per command.

| Class | Examples | Precondition |
|---|---|---|
| report ("melden") | set a `$Var`, sysop message, request status | broker login + (TLS **or** broker on loopback **or** `allow_plain_cmd`); name in the allow list; schema |
| switch ("schalten") | `gpio_set`, `gpio_pulse`, `gpio_follow`, any rule with `mqtt_radio_ok` | as "report" **plus** signature |

Signature (class "switch" only), extra fields in the payload:

| Field | Meaning |
|---|---|
| `ts` | Unix time; accepted within ±60 s |
| `seq` | sequence number, strictly increasing per instance; the last accepted `seq` per key is written to `data/` at once (not at autosave; not in the configuration, not in exports), so a command cannot be replayed after a restart within the ±60 s window |
| `sig` | HMAC-SHA256 with `cmd_key`, hex, over `topic + "\n" + canonical JSON without sig + "\n" + ts + "\n" + seq` |

Canonical JSON: keys sorted, separators `,` and `:` without spaces, ASCII only (non-ASCII as `\uXXXX`), without
`sig`. `ts` and `seq` are therefore both inside the JSON and again at the end of the signed text; this is intended.

The check uses a constant-time compare (`compare_digest`). Actions relevant to radio additionally need
`mqtt_radio_ok` on the rule and the transmit brake (plan F13). Who cannot create a signature gets no "switch"
commands over MQTT – a deliberate limit.

## 3. Procedures

Code: v1 client class in `mqtt_client/` (planned).

```
PoPT -> Broker   CONNECT (client_id <p>-<random>, user, will <p>/availability=offline)
PoPT <- Broker   CONNACK 0
PoPT -> Broker   PUBLISH <p>/availability "online" (retain)
PoPT -> Broker   PUBLISH homeassistant/.../config (retain)          ; discovery
PoPT -> Broker   SUBSCRIBE <p>/cmd/<name> ...                       ; only if commands are allowed (2.4)
PoPT -> Broker   PUBLISH <p>/status (retain), periodically
HA   -> Broker   PUBLISH <p>/cmd/fan {...}
PoPT <- Broker   PUBLISH <p>/cmd/fan {...}                          ; queue (max 50) -> checks -> action
PoPT -> Broker   PUBLISH <p>/cmd/fan/result {"seq":42,"ok":true}
PoPT -> Broker   PUBLISH <p>/availability "offline"; DISCONNECT     ; orderly end
```

- If the preconditions for commands are missing, PoPT only publishes its status and subscribes to **no**
  command topic; one log line says why.
- Checks for an incoming command: retain flag, size (before parsing), name in allow list, schema, and for class
  "switch" time window, sequence number and signature (section 5).

Hand-over to the automation: `engine.fire('mqtt', name, auth='plain'|'sig', by='mqtt:<name>')`. The existing
`fire(kind, key)` (`automation/rules.py`) takes no `auth` or `by`: v1 must extend it. Built already: a rule with
trigger `mqtt` matches on its `topic`; it may send on air only with `mqtt_radio_ok`, which only the local rule
editor switches on; the plan brake knows the caller `mqtt:<name>` (`schedule/plan_brake.py`). The action
`mqtt_publish` is accepted in a rule (`LOCAL_ACTIONS`), but nothing publishes it yet (built, not connected). Rules
cannot be created or changed over MQTT. Radio actions triggered over MQTT are subject to the remote lower limit of 60 s.

## 4. States

Holder: the v1 client class in `mqtt_client/` (name fixed when it is built).

| State | Entered by | Leaves on | Next state |
|---|---|---|---|
| `OFF` | `enabled` off | start by the core with `enabled` | `CONNECTING` |
| `CONNECTING` | start, end of backoff | CONNACK 0 | `ONLINE_PUBLISH` or `ONLINE_CMD` |
| `ONLINE_PUBLISH` | connected, commands not allowed (2.4) | connection lost | `BACKOFF` |
| `ONLINE_CMD` | connected, commands allowed | connection lost | `BACKOFF` |
| `BACKOFF` | connection lost, connect failed, exception in the client | backoff time over (5 s … 5 min) | `CONNECTING` |

```
OFF -> CONNECTING -> ONLINE_PUBLISH | ONLINE_CMD -> BACKOFF -> CONNECTING
```

- From every state to `OFF` when `enabled` is switched off.
- CONNACK ≠ 0 (e.g. wrong login) leads to `BACKOFF`.
- If the configuration changes (TLS, login, `commands`), the client reconnects (via `CONNECTING`). A change
  between `ONLINE_PUBLISH` and `ONLINE_CMD` happens only this way, never in the middle of a connection.

## 5. Errors and timeouts

| Case | Detection | Reaction | Limit |
|---|---|---|---|
| broker unreachable / wrong login | connect fails | status + backoff, log throttled; no exception | 5 s … 300 s |
| command with retain flag | MQTT flag | drop, count | – |
| unknown name / schema error | allow list, schema | drop, `sec.report('mqtt', …, 'cmd_unknown')` | – |
| wrong signature / outside time window / `seq` not increasing | HMAC, `ts`, `seq` | drop, `cmd_bad_sig` / `cmd_replay` | ±60 s |
| payload too large | size before parsing | drop before parsing | 1 KiB |
| flood | queue full | drop, `cmd_flood`; rate per topic limited | 50 entries |
| exception in the client | – | count, report, backoff; never a silent end | – |

Logging: only the topic (through `safe_text`, shortened), the result and counters, throttled. **Never the
payload**, never password or key. Executed "switch" commands go to the audit: `sec.audit('mqtt', name,
ip=broker, seq=…)`, without payload. Rights path `mqtt` (`core/rights/identity.py`), login `None` or `mqtt_sig`.

## 6. Security

Authoritative: DEV-Security (internal contribution). These rules are the precondition for
any integration.

**(a) Who may trigger what.** Class "report": broker login, condition (b), topic prefix per PoPT, command from the
allow list, payload with a fixed schema. Class "switch": all of that **and** the HMAC-SHA256 signature over
topic, payload, time stamp and sequence number (2.4); key per PoPT (32 random bytes, local only, never in
exports, GUI shows only the fingerprint); time window ±60 s; sequence number strictly increasing. Rules relevant
to radio additionally need `mqtt_radio_ok` per rule and the transmit brake (plan F13).

**(b) When commands are accepted.** Only with broker login **and** (TLS **or** broker on the same device:
127.0.0.1 / ::1). Login without TLS over the network counts as open (password in clear text). For this case there
is the switch `allow_plain_cmd`: off by default, changeable only locally in the GUI, never over PRP or web; when on,
the setup check in the security window shows a notice. Without the preconditions PoPT only publishes its status
and subscribes to no commands; a log line says why.

**(c) TLS without certificate check.** Normal case: check against a CA file. Self-signed only with a **pinned
fingerprint** (SHA-256 of the server certificate): the GUI shows it on the first connection and asks for
confirmation (confirmed trust on first use). TLS **without** check and **without** fingerprint counts as
unencrypted (rule b): no commands.

**Further duties on integration:** credentials only from the configuration; no connection when the module is
loaded; prefix per PoPT and allow list instead of `popt/cmd/#`; payload never in the log; drop **retained**
commands; size limit (1 KiB) before parsing; bounded queue and throttle; `client_id` with a random part; dropped
commands as security event (rule `mqtt_cmd_reject`: warn, no block, because the sender is the broker; created by
DEV-Security on integration); executed "switch" commands in the audit.

**Notes for the sysop.** In a home network many devices often share one broker user; the broker login alone does
not prove who writes, so it is not enough for "switch" commands. Retained states and Home Assistant discovery can
be forged by anyone with write access to the broker; only an ACL on the broker helps against that.

## 7. Versions

| Version | PoPT version | Change | Compatible with |
|---|---|---|---|
| 0 | prototype in `mqtt_client/` (up to 2.127.42) | prototype: MQTT 3.1.1, port 1883 fixed, no TLS, topics `popt/…` without per-instance prefix, `popt/cmd/#` only logged. **Not integrated, not to be used.** | – |
| 1 | open (not integrated) | planned framework of this document: prefix per instance, TLS, allow list, two command classes, HMAC for "switch" | not with v0 (other topics) |

Version on the wire: field `"v"` in the status JSON (v1: `1`; v0 has no such field). New fields in the status JSON
keep `v` = 1; receivers ignore unknown fields. `v` rises only with an incompatible change. Commands carry no `v`:
their schema is fixed per name, and unknown fields in a command are a schema error. `uptime_s` is the run time in
seconds (in v0 the field `uptime` was wrongly a Unix time stamp). A command with an unknown name is dropped (`cmd_unknown`).

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| FBB | not affected | no MQTT |
| TNN (TheNetNode) | not affected | no MQTT |
| BPQ | not affected | no MQTT |
| MQTT brokers (3.1.1) | intended | any broker following the OASIS MQTT 3.1.1 standard; ACLs on the broker recommended |
| Home Assistant | intended (not tested; v1 not built) | MQTT discovery as described in the Home Assistant documentation "MQTT Discovery" (own words) |
| Node-RED | intended (not tested) | plain topics and JSON, no discovery needed |

## 9. Examples

Example broker `192.0.2.10:10093` with TLS, prefix `popt/md1abc`.

Status after connect:

```
PoPT -> Broker  PUBLISH popt/md1abc/availability  "online"                                   QoS 1, retain
PoPT -> Broker  PUBLISH popt/md1abc/status        {"v": 1, "uptime_s": 3600, "ports_up": 2,
                                                   "ports": 3, "conns": 1, "ver": "2.127.42"} QoS 1, retain
PoPT -> Broker  PUBLISH popt/md1abc/station/md1abc/status {"v": 1, "connected": true, "conns": 1}
```

Command of class "report": topic `popt/md1abc/cmd/door`, payload `{"state": "open"}`.

Command of class "switch": topic `popt/md1abc/cmd/fan`, payload

```
{"on": true, "ts": 1798600000, "seq": 42, "sig": "<64 hex>"}
```

Result: `popt/md1abc/cmd/fan/result` `{"seq": 42, "ok": true}`.

## 10. References

- Code: `mqtt_client/` (v0 prototype `popt_mqtt_client.py`, `mqtt_devices.py`; v1 to be built).
- Content: DEV-Plan-Headless (planning and contribution), DEV-Security (security review); internal documents.
- Foreign sources: OASIS MQTT Version 3.1.1; Home Assistant documentation "MQTT Discovery" (own words, nothing
  copied).

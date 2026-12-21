# PoPT converse host links (ping-pong host protocol)

| | |
|---|---|
| Status | stable over AX.25 (tested live against ping-pong conversd 3.14t); TNN end to end not yet tested – draft, reviewed by DEV-Converse (CONVERSE>DOKU-3/-4), text DEV-Doku |
| Version | REV `PoPT-cv2`, FEATURES `Admpun` – document 2026-12-21 (feature/converse up to 4e27dfec) |
| Owner | DEV-Converse |
| Code | `converse/hostproto.py` (frame, arguments, REV/FEATURES), `converse/hostcmds.py` (handshake, host commands, PING, loops, `HOST_LIMITS`), `converse/hostlink.py` (link and remote user state), `converse/permlinks.py` (partners, dial plan, route check), `cli/LocalConverse.py` (AX.25/NET/ROM transport, settings, states), `cli/cli_frontends/cliConvLink.py` (lines over AX.25), `cli/converse_l4.py` (link over NET/ROM L4) |
| Layer | AX.25 L7 (I frames, PID 0xF0) via the node command `convers`, or a NET/ROM L4 connection to the partner node; text, line by line |
| Tests | `tests/test_converse_hosts.py`, `tests/test_converse_links.py`, `tests/test_routing_l4_converse.py`, `tests/test_converse_settings.py`, `tests/test_cli_conv*.py` (CONV C/H/R/S, DEV-CLI) |

## Kurzfassung (Deutsch)

Der Converse (Chat) eines PoPT verbindet sich mit den Converse-Hosts anderer Stationen (TNN, conversd Ping-Pong,
andere PoPT) zu einem Netz. Nutzer, Kanäle, Themen und private Nachrichten laufen über alle verbundenen Hosts.
Das Protokoll ist das Ping-Pong-Host-Protokoll, wie TNN es spricht; PoPT-eigen sind nur die Kennung, die
Schutzgrenzen, die Wegprüfung beim Annehmen und die Übernahme des Converse-Namens. Transport über AX.25 (Port,
Digis) oder NET/ROM. Ab Werk aus: Hauptschalter „Host-Links einschalten“ und Partner im Tab Einstellungen ›
Converse oder mit CONV C am Node-Prompt. Partner nur nach Absprache eintragen, denn andere Hosts gelten wie bei
TNN als vertrauenswürdig.

## 1. Purpose

A PoPT shall be able to replace a TNN converse host one to one. Peers: TNN (convers in the node), ping-pong
conversd, PoPT. The host protocol (ping-pong dialect) is foreign; PoPT-own are the REV string, throttles and
limits, the route check when accepting a link, and the automatic takeover of the converse name.

## 2. Frame format

Code: `converse/hostproto.py` (`fmt()`, `split()`, `Args`).

```
host-line = "/" %xFF %x80 name *(SP argument) CR    ; the last argument (text) may contain spaces
```

- Detection: the three bytes `2F FF 80` at the start of a line. Everything else is text or a user command.
- Charset on the line: ISO-8859-1 (bytes), no conversion per link (like TNN).
- Line end CR. On receive LF also ends a line, empty lines are dropped, BS deletes, ESC is dropped
  (`LineAssembler` in `cliConvLink.py`). Over Telnet (TNN) there is no IAC escaping; 0xFF goes raw.
- Lengths: names 15 (`NAME_LEN`, cut), sender 64, away/personal text 255, topic 511, channels 0..32767.
- Command names: lower case, prefix match, the first table entry wins (like TNN). Commands (`COMMANDS`):
  `away cmsg dest host invi link mode oper ping pong rout topi uadd udat umsg user`. Unknown host commands are
  passed on, throttled (`link_fwd_lines`, `link_fwd_len`).
- Identification in the handshake: `HOST <hostname> PoPT-cv2 Admpun`. REV at most 8 characters. FEATURES as in
  TNN: `A` new AWAY, `d` DEST, `m` MODE, `p` PING/PONG, `u` UDAT/USER, `n` nicknames (UADD only to hosts with
  `n`). Unknown feature letters are stored, not evaluated.

## 3. Procedures

Code: `cli/LocalConverse.py` (`_dial`, `_dial_l4`, `_links_tick`, `accept_host_link`), `converse/hostcmds.py`
(`link_open`, `_h_host`, `_dump`). Calling side MD1NOD, answering side MD2NOD:

```
MD1NOD -> MD2NOD   AX.25 connect (or NET/ROM L4)              ; with digis, SSID = host_ssid
MD1NOD <- MD2NOD   node greeting and prompt                   ; discarded
MD1NOD -> MD2NOD   convers CR
MD1NOD <- MD2NOD   converse greeting                          ; = acknowledgement, only then:
MD1NOD -> MD2NOD   /\xff\x80HOST md1nod PoPT-cv2 Admpun CR
MD1NOD <- MD2NOD   /\xff\x80HOST md2nod <rev> <features> CR   ; then MD2NOD's inventory
MD1NOD <- MD2NOD   DEST / USER / OPER / UADD / AWAY / TOPI / MODE ...
MD1NOD -> MD2NOD   own inventory
...                CMSG, UMSG, USER, ... ongoing; PING/PONG
```

- `convers` and HOST are never in the same I frame: the node prompt reads one command only.
- The answering side accepts a host only from configured, enabled partners and only over their configured way
  (`permlinks.route_ok`): AX.25 only on the partner's port; NET/ROM only if the origin node of the L4 connection
  is the partner's node. Otherwise the caller is a normal user (WARNING in the log).
- Name: if the partner's converse name is empty, it is taken from the first HOST and stored; afterwards it is
  fixed. A different name later ends the link with `wrong host: <name>`.
- NET/ROM: `engine.l4_service_connect(own_call, dest, on_data, on_state)` (DEV-NetRom) gives an L4 connection to
  the partner node; then the same procedure from `convers` on. Without the NET/ROM service: state "NET/ROM not
  available", no call.
- A second connection of the same partner replaces the old one (`link reorg`).
- End: disconnect; the other side signs off the users behind the link and sets the destinations behind it to
  rtt 0.

## 4. States

- Partner (`permlinks.py`, `PermLink.state`): idle → connecting → up (HOST exchanged) → idle (end, with
  `reason`); plus `locked` (after a loop) and `enabled`.
- Link in the engine (`hostlink.py`): `unknown` (connected, waiting for HOST) → `host`.
- Overall state for GUI and schema (`LocalConverse.host_status()['state']`): off | none | connecting | up | error.
- Warning conditions (`LocalConverse.conditions()`, since 2.127.42, provider `converse` of the status hub):

| Key | Meaning | Severity |
|---|---|---|
| `master_off` | master switch off, partners active | warn |
| `no_call` | no node callsign | warn |
| `wrong_host:<p>` | partner uses another name than configured | warn |
| `host_in_use:<p>` | name already used by another direct link | warn |
| `no_l4:<p>` | NET/ROM partner without NET/ROM service | warn |
| `locked:<p>` | locked after a loop | warn |
| `down:<p>` | active, not connected for 300 s (`DOWN_GRACE`) | warn |
| `learned:<p>` | converse name taken over, shown for 600 s | info |

## 5. Errors and timeouts

Config `POPT_CFG['converse']`, limits in `host_limits`.

| Case | Value | Key / constant |
|---|---|---|
| wait for the `convers` acknowledgement or for HOST | 60 s (10..600) | `host_limits.host_timeout` (`hostcmds.HOST_LIMITS`) |
| first retry after losing a link that was up | 9 s | `WAIT_FIRST` |
| further retries | 150 s, then doubled, at most 3 h | `WAIT_MAX` (`PermLinks.due`) |
| lock after a loop (`loop detect`) | 1 h | `WAIT_LOCKED` |
| first PING | 60 s after HOST | `PING_FIRST` |
| further PINGs | by round trip time, 120 s .. 2 h | `_h_pong` |
| no PONG | 7300 s: destinations behind the link unreachable, link stays | `PING_NOREPLY` |
| lines per link | 200 per 10 s, more dropped | `link_rate_lines`, `link_rate_window` |
| output queue per link | 128 KiB, more: link disconnected | `link_queue` |
| limits | 10 links, 500 remote users, 200 destinations | `links_max`, `remote_users_max`, `dests_max` |

Disconnect reasons (in `/links`, CONV C, log): `timeout`, `loop detect`, `wrong host: <name>`,
`host in use: <name>`, `link reorg`, `me<>peer broken`, `link killed`, `NET/ROM not available`, `no route`.
Repeated error lines in the log at most every 10 min.

## 6. Security

- Off by default (`host_enabled` False); new partners in the tab are not active.
- Only configured partners become hosts, and only over their configured way; Telnet guests with a partner's call
  stay users; blocked stations come neither as user nor as link.
- Other hosts are trusted as in TNN (MODE/OPER/TOPI without checks): add partners only by agreement.
- Throttles and limits per link (TNN has none); overloaded links are disconnected.
- Protocol trace (channel 32767) off by default and for sysops only (TNN: on, for everyone, including private
  messages). Converse texts do not go to the log.
- Sysop functions in the converse only with SYS login; changing `/hostname`, `/restart`, `/wall` sysop only.

## 7. Versions

| REV | PoPT | Change |
|---|---|---|
| `PoPT-cv2` | 2.127.x (Dec 2026) | first host link version: AX.25, NET/ROM, route check, name takeover; line format unchanged since |

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| TNN | compatible (same host protocol), end to end not yet tested | deviations below |
| ping-pong conversd 3.14t | tested live over AX.25 | a host name with capitals is taken over in lower case |
| FBB | not affected | no converse host protocol known |
| BPQ | not tested | – |
| Linux conversd over TCP (port 3600) | not supported | open, needs a decision |

Deliberate deviations from TNN: throttles and limits; trace off; `/hostname` sysop only; AWAY of an unknown user
dropped; the partner's prompt before the handshake is discarded; host names of foreign hosts from 1 character (TNN
wants 4 in USER lines); the converse name is stored (TNN keeps it in memory only); two partners with the same
name are refused instead of being treated as a loop; no `/zap`, no `/name`, no TCP host link.

Note for sysops: TNN accepts HOST only from partners in its link list (in the TNN converse as sysop
`/l <hostname> <port> [via]`). Otherwise PoPT becomes a silent user there; PoPT disconnects after `host_timeout`
and writes a hint to the log.

## 9. Examples

See section 3. Name takeover: partner `md9nod` without a fixed name sends
`/\xff\x80HOST Musterstadt PP-3.14t Admpun` → the partner becomes `musterstadt` (lower case, stored); user
`md9abc@musterstadt` is visible.

## 10. References

- `doc/specs/converse_hostlinks.txt` (German, to be replaced by this file).
- TheNetNode source: `src/cvs_cmds.c`, `src/cvs_serv.c`, `include/cvs_cmds.h` (read for behaviour, nothing copied).
- Changelog 2.127.x, entries "Converse-Host-Links".

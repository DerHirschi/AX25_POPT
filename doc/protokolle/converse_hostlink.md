# PoPT converse host links (ping-pong host protocol)

| | |
|---|---|
| Status | stable over AX.25 (tested live against ping-pong conversd 3.14t); TNN end to end not yet tested; TCP transport (appendix A) merged in R39 (integration/2026-12-21-r39, f9087a03) – draft, reviewed by DEV-Converse (CONVERSE>DOKU-3/-4), appendix A and additions DEV-Converse (CONVERSE>DOKU-5), text DEV-Doku |
| Version | REV `PoPT-cv2`, FEATURES `Admpun` – document 2026-12-22 (feature/converse up to 4e27dfec; appendix A: S1 935ff1e3, S2 cd2fa030 + 09cfcfe5 + 2eb9da39) |
| Owner | DEV-Converse |
| Code | `converse/hostproto.py` (frame, arguments, REV/FEATURES), `converse/hostcmds.py` (handshake, host commands, PING, loops; re-exports `HOST_LIMITS` of `cfg/converse_const.py`), `converse/guard.py` (protection: rates, bans, filters, drop record; PRIO 56 S3), `converse/hostlink.py` (link and remote user state), `converse/permlinks.py` (partners, dial plan, route check), `cli/LocalConverse.py` (AX.25/NET/ROM transport, settings, states), `cli/cli_frontends/cliConvLink.py` (lines over AX.25), `cli/converse_l4.py` (link over NET/ROM L4), `cli/converse_tcp.py` (TCP transport, appendix A), `converse/tnb_conv.py` (TNB import) |
| Layer | AX.25 L7 (I frames, PID 0xF0) via the node command `convers`, or a NET/ROM L4 connection to the partner node, or TCP (appendix A); text, line by line |
| Tests | `tests/test_converse_hosts.py`, `tests/test_converse_links.py`, `tests/test_routing_l4_converse.py`, `tests/test_converse_settings.py`, `tests/test_cli_conv*.py` (CONV C/H/R/S, DEV-CLI), `tests/test_converse_tnb_import.py`, `tests/test_cfg_converse.py`, `tests/test_converse_guard.py` (guard), `tests/test_converse_hardening.py`, `tests/test_proto_converse_host.py` (host protocol); TCP: `tests/test_converse_tcp.py` (127.0.0.1 only) |

## Kurzfassung (Deutsch)

Der Converse (Chat) eines PoPT verbindet sich mit den Converse-Hosts anderer Stationen (TNN, conversd Ping-Pong,
andere PoPT) zu einem Netz. Nutzer, Kanäle, Themen und private Nachrichten laufen über alle verbundenen Hosts.
Das Protokoll ist das Ping-Pong-Host-Protokoll, wie TNN es spricht; PoPT-eigen sind nur die Kennung, die
Schutzgrenzen, die Wegprüfung beim Annehmen und die Übernahme des Converse-Namens. Transport über AX.25 (Port,
Digis), NET/ROM oder TCP (Anhang A). Zeilen eines TCP-Links gehen ab Werk nicht auf Funk. Ab Werk aus: Hauptschalter „Host-Links einschalten“ und Partner im Tab Einstellungen ›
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
  Deviation from TNN: TNN keeps a personal text of at most 118 characters, PoPT 256 (`PERS_MAX`). To a host
  whose REV does not start with `PoPT` the personal text in USER and UADD is cut to 118 characters at the last
  blank (`hostproto.pers_for`), so TNN does not cut it in the middle of a word.
- Command names: lower case, prefix match, the first table entry wins (like TNN). Commands (`COMMANDS`):
  `away cmsg dest host invi link mode oper ping pong rout topi uadd udat umsg user`, and `nick` last (R80, so
  that the prefix match of the others stays: no other name starts with `n`). Unknown host commands are passed on,
  throttled (`link_fwd_lines`, `link_fwd_len`); see 3.2 for `nick`, `ban` and `info`.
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
- HOST again on an established incoming link (`_h_host_again`): the partner restarted and its new SABM reset our
  old session. The old state of the partner ends (its users leave, its destinations go) and the handshake runs
  again on the same connection (our HOST answer and the dump). A HOST within `HOST_AGAIN_MIN` = 30 s after the
  handshake is a duplicate and ignored; a HOST without a name changes nothing.
- Protection (`converse/guard.py`, PRIO 56 S3): every host line in and out passes `Guard.check` before the
  engine handles it or it goes out (`hostcmds._guard_ok`). Dropped lines are counted, the link stays:
  - rates per origin host, per user and per channel for `cmsg`, `umsg`, `invi`, `away`, `topi` (defaults 150, 40,
    100 lines per 10 s; `guard_defaults`, ranges `GUARD_RANGES` in `cfg/converse_cfg.py`, 0 = off);
  - sysop bans (stored in converse cfg `guard`, at most 500): `host` (lines with that origin dropped, its
    destination not passed on), `call` (muted in the network, no login here), `channel` (cut off from the host
    network); each with reason and end time;
  - filters (at most 100): `word`, `regex` (risky patterns refused, searches 1024 characters), `len`, `ctrl`; per
    direction `from_net` / `to_net` / `both` / `all`; action `drop` or `count`;
  - drop record: ring of 500 entries with time, link, origin, user, command and reason, never the text.
- End: disconnect; the other side signs off the users behind the link and sets the destinations behind it to
  rtt 0.

### 3.1 Converse station and TNB import

- **Converse station:** a PoPT station of CLI type CONV (`station_call`) is the station under which host links
  dial. A connect to it ends in the converse without a node prompt. Optional NODES alias (e.g. `CONV`), empty by
  default.
- **TNB import** (`converse/tnb_conv.py`): `CONV C <name> <call> [port]` becomes a partner (with port: AX.25,
  without: NET/ROM); `CONV C <name> <host> <port>` with an address becomes a TCP partner; `CONV H` becomes the
  host name; `PAR ConvSSID n` suggests a CONV station `<node>-n`. The import never switches on the main switch;
  the hand list says so and names the switch "may go to radio" for TCP partners.
- **Web users in the host net** (`web_hostnet`, off by default): web users and their texts stay on this host;
  when on, they are normal local users (section 5).

### 3.2 NICK, BAN and INFO of other hosts (R80)

Seen in a live replay of two converse nodes (PRIO 178, 60 h): NICK 211 lines, BAN 6, INFO 4. Formats from the
forms of these lines and public pp-convers documentation, not from TNN source. PoPT never sends any of them (its
own nick goes out in `UADD`).

```
/\xff\x80NICK <user> <host> <newnick> CR      ; a user of another host changed the nickname
/\xff\x80BAN  <arguments ...> CR               ; ban of another host (form not evaluated)
/\xff\x80INFO <arguments ...> CR               ; information of another host (form not evaluated)
```

- `NICK` (`hostcmds._h_nick`): the remote user `<user>@<host>` behind **this** link gets `<newnick>` (at most 9
  characters, cleaned as in `UADD`); an empty new nick or the name itself clears it. Never a local user, never a
  user of another link. Stored like `UADD` in the pers store (net entry). Then passed on unchanged to the other
  links, throttled like an unknown command (as before R80). Guard: user and host are its facts, so a ban of the
  call or host drops the line.
- `BAN` and `INFO`: not evaluated, passed on unchanged like any unknown command. A ban of another host has no
  effect here; local bans are set by the sysop only (`guard`).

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
| wait for the `convers` acknowledgement or for HOST | 60 s (10..600) | `host_limits.host_timeout` (`HOST_LIMITS` in `cfg/converse_const.py`, re-exported by `hostcmds`) |
| first retry after losing a link that was up | 9 s | `WAIT_FIRST` |
| further retries | 150 s, then doubled, at most 3 h | `WAIT_MAX` (`PermLinks.due`) |
| lock after a loop (`loop detect`) | 1 h | `WAIT_LOCKED` |
| first PING | 60 s after HOST | `PING_FIRST` |
| further PINGs | by round trip time, 120 s .. 2 h | `_h_pong` |
| no PONG | 7300 s: destinations behind the link unreachable, link stays | `PING_NOREPLY` |
| lines per link | 200 per 10 s, more dropped | `link_rate_lines`, `link_rate_window` |
| output queue per link | 128 KiB, more: link disconnected | `link_queue` |
| limits | 10 links, 500 remote users, 200 destinations | `links_max`, `remote_users_max`, `dests_max` |
| share of one link | with other links up, one link fills at most 3/4 of `remote_users_max` and `dests_max` | `LINK_SHARE` |
| state dump to a new neighbour | 1 MiB, more cut (counted); sent in pieces of `link_queue` / 4 while the transport has room | `dump_max`, `DUMP_PARTS` |
| channels of one remote user | 64, more joins dropped (counted) | `chan_per_remote` |
| channel memberships of the remote users of one link | 8000, more dropped | `remote_members_link` |
| retry after a stale host session of the partner (first try only) | 5 s instead of the doubled wait | `STALE_RETRY` (`permlinks.retry_soon`) |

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

## 8. Compatibility with FBB, TNN, (X)NET and BPQ

| System | Status | Notes |
|---|---|---|
| TNN | compatible (same host protocol), end to end not yet tested | deviations below |
| ping-pong conversd 3.14t | tested live over AX.25 | a host name with capitals is taken over in lower case |
| FBB | not affected | no converse host protocol known |
| (X)NET 1.20 | compatible by its manual (same DK5SG host protocol as TNN, FlexNet, WAMPES), not tested | link with `/l <host> [port [via]]` there |
| FlexNet conversd | compatible by the (X)NET manual (same host protocol), not tested | – |
| BPQ32 / LinBPQ Chat | not compatible: own chat protocol with named topics, no ping-pong host lines | only through a bridge (e.g. XRouter, which links BPQ chat and ping-pong as two networks) |
| PoPT over TCP | tested with unit tests on 127.0.0.1 (2026-12-21), ok | appendix A |
| Linux conversd over TCP (port 3600) | not tested (only a scripted fake conversd that answers HOST) | appendix A |
| TNN 1.79 with IP links over TCP | not tested | open: does TNN expect `convers` before HOST over TCP? |

Deliberate deviations from TNN: throttles and limits; trace off; `/hostname` sysop only; AWAY of an unknown user
dropped; the partner's prompt before the handshake is discarded; host names of foreign hosts from 1 character (TNN
wants 4 in USER lines); the converse name is stored (TNN keeps it in memory only); two partners with the same
name are refused instead of being treated as a loop; no `/zap`; `/name <call> [channel]` only changes the channel
(the user keeps the login name); no TCP user access (IPCONV); personal text 256 instead of 118 characters (see §2).
User-visible, after the TNN 1.79 and (X)NET 1.20 manuals (R75 converse interop): `/who` with the options
`a l q * u <users>`, the greeting with a stored personal text ends in a line `***`, a new channel tells the user
`conversd made you a channel operator for channel N` like (X)NET; `/me` shows `name@host` (the manuals: name only).
`!<command>` at the start of a line runs one node command like TNN, with the rights of the user's node CLI and
the answer only to the user; never from a host link, never into a channel, a link or the trace. Unlike TNN:
an allowlist of commands that only show something (`cliConv.NODE_CMDS_OK`), aliases refused, commands that
change the session (QUIT, CONV, SYS ...) refused, `!C` first logs the user out of the converse, then connects.

Note for sysops: TNN accepts HOST only from partners in its link list (in the TNN converse as sysop
`/l <hostname> <port> [via]`). Otherwise PoPT becomes a silent user there; PoPT disconnects after `host_timeout`
and writes a hint to the log.

## 9. Examples

See section 3. Name takeover: partner `md9nod` without a fixed name sends
`/\xff\x80HOST Musterstadt PP-3.14t Admpun` → the partner becomes `musterstadt` (lower case, stored); user
`md9abc@musterstadt` is visible.

## Appendix A: TCP transport

Stage S1 (dialling, 935ff1e3) and stage S2 (server, reviewed by DEV-Security:
cd2fa030, 09cfcfe5, 2eb9da39) are merged in R39 (f9087a03). The host protocol (sections 2–5) is unchanged; only the transport is new.

**Code:** `cli/converse_tcp.py` (`TcpNet` network thread with selectors, `TcpHostLink` one link, `TcpServer`
accept, address cache, setup check); `cli/LocalConverse.py` (`_dial_tcp`, `_tcp_incoming`, `_tcp_server_cfg`,
`tcp_server_state`, login deadline in `_links_tick`, audit); `converse/permlinks.py` (`switch_way`, `route_ok`);
radio border in `converse/engine.py`, `hostcmds.py`, `hostlink.py`, `session.py` (`_net_actor`,
`stats['net_held']`); config `cfg/converse_cfg.py`, `cfg/schema/converse.py`; CLI `CONV C <name> <address>
[<port>]` in `cli/cli_commands/cli_cmd_conv.py`.

### A.1 Purpose

Connect converse hosts (PoPT, TNN with IP links, Linux conversd) over the internet or a LAN without a radio path.
Everything is off by default: main switch, TCP server, "may go to radio".

### A.2 Frame format

- TCP byte stream, lines end with CR (LF and CRLF are accepted). No envelope, no length fields.
- Charset as over AX.25: ISO-8859-1 bytes; host lines start with `2F FF 80` (section 2).
- Default port 3600 (as conversd), settable per partner (dialling) and for the server.

### A.3 Procedures

Dialling (S1):
1. Partner with way `tcp`, address (name or IP) and port.
2. A short thread resolves the name. For each address PoPT checks the block list (`allow_tx`) and connects with a
   20 s timeout.
3. When TCP is up, PoPT sends its HOST line at once: no node prompt, no `convers`. The partner answers with HOST;
   the link is up.

Accepting (S2):
1. The server runs only with the main switch and `tcp_listen` on; by default it binds to 127.0.0.1:3600.
2. Every connection: `sec.accept` checks lock and whitelist; the address must be that of a registered partner
   (way `tcp`, or "accept only" with an address); the first bytes go through `sec.check_data`.
3. At most one `convers` line may come, then the HOST line must follow. PoPT answers with its HOST line.

Fallback: a TCP partner may have a fallback over AX.25 (`l2`, port and digis) or NET/ROM (`l4`); it needs the call.
When TCP ends, PoPT dials the fallback at once; when the fallback ends, TCP follows the dial plan again.

### A.4 States

Per partner as in section 4 (`idle` → `connecting` → `up`, plus `off`, `held`, `locked`), plus `way`: `main`
(TCP) or `fallback`. Per link: `l3_state` 5 = TCP up; engine state `unknown` → `host` after the HOST exchange.

### A.5 Errors, edge cases, limits

- Reasons in the partner state: dialling `tcp_dns`, `tcp_refused`, `tcp_timeout`, `tcp_blocked`; during the link
  `closed by partner`, `read`/`write`, `send queue full`; accepting `login timeout`, `no HOST line`,
  `tcp_blocked: foreign protocol`, `link reorg`.
- Line up to 2048 bytes (as TNN); send buffer 64 KiB, more means disconnect; login deadline 15 s until the HOST
  exchange.
- One link per partner: a second TCP link of the same partner replaces the running one only after it has passed
  the HOST exchange; until then the old link keeps running. If the new one misses the login deadline
  (`login timeout`), the old one stays. A host known via the running link of the same partner counts as the new
  link of that partner, not as a loop.
- If two partners have the same address, only one of them can come in over TCP; PoPT warns in the log.
- Names are never resolved in the accept path, only beforehand in a thread and again every 10 min. IPv4 in IPv6
  (`::ffff:`) counts as IPv4.
- If the server cannot bind (port in use), reason and port appear in the warning line of the tab and in the log;
  every save retries.

### A.6 Security

- Security service `converse_tcp` (known service, TCP service). Fail closed: if the security system is missing or
  a check throws, there is no connect and no accept.
- Events: `not_whitelisted` (unknown address), `decode_error` (no HOST line); `protocol_probe` (HTTP/TLS/SSH) is
  reported by the security system itself. Audit `converse_tcp` `link_up`/`link_down` with partner and direction.
- Setup check `converse_tcp_public`: warning if the server does not listen on loopback only and a partner has a
  public address.
- Host links have no password (TNN and conversd have none); only the address protects. No encryption.
- **Radio border:** lines of a TCP link do not go to radio links (AX.25, NET/ROM) nor to users on radio ports
  (radio = every port except TELNET, TNC2-EMU and INTERN). Covered: text, `/msg`, join/quit, topic, away and the
  link end. Per partner "may go to radio" (off by default) lifts this, for backbone nodes with licensed users;
  without it the tab asks once and then names the partner in its warning line. Known gap: displayed state (topic
  on entering, `/who`).
- Filters per direction to and from internet links, rates and bans: built in `converse/guard.py` (section 3).

### A.7 Versions

- The host protocol and REV are unchanged; S1/S2 add a transport only.
- New config keys: `tcp_listen`, `tcp_bind`, `tcp_listen_port`, per partner `addr`, `tcp_port`, `fallback`,
  `to_radio`. Missing in older configs, then the defaults apply (off).
- Built: filters, rates and bans (`converse/guard.py`, PRIO 56 S3). Planned stages: filters for the displayed state, permanent channels, topic protection, MOTD, user clients
  with password, Telegram.

### A.8 Compatibility

See the table in section 8. TNN over TCP is open; the test run against a TNN test node decides whether `convers`
is needed before HOST.

### A.9 Examples

Dialling: `CONV C md2tcp 192.0.2.10 10093` → partner `md2tcp`, way TCP, address 192.0.2.10, port 10093. Log:
`Converse: dialing host link md2tcp over TCP (host-xxxxxx, port 10093)` (address masked in the log), then `... host link md2tcp is up`.

Accepting: server on 0.0.0.0:10094, partner `md3cnv` "accept only", address 198.51.100.7, without call.
Connection from 198.51.100.7 → `convers` (optional) → `/\xff\x80HOST md3cnv ...` → answer with the own HOST line.
Refused: from 203.0.113.9 (no partner) → `not_whitelisted`; first line `GET / HTTP/1.0` → `protocol_probe`,
disconnect.

## 10. References

- `doc/specs/converse_hostlinks.txt` (German, to be replaced by this file).
- TheNetNode source: `src/cvs_cmds.c`, `src/cvs_serv.c`, `include/cvs_cmds.h` (read for behaviour, nothing copied).
- Changelog 2.127.x, entries "Converse-Host-Links".

# PoPT AXIP multicast server (MCast)

| | |
|---|---|
| Status | stable (behaviour); compatibility with TNN/BPQ not tested – draft, content DEV-Multicast (MULTICAST>DOKU-3), text DEV-Doku; reviewed by DEV-Multicast (MULTICAST>DOKU-4); content additions DEV-Multicast (MULTICAST>DOKU-5) |
| Version | protocol version 1 (no version field on the wire) – document 2026-12-22 (`feature/multicast` @ `c3a000d9`, contains integration/2026-12-21-r39 `0cd9141b`); wire format and forwarding unchanged since cf0fd103 (VER 2.127.42) |
| Owner | DEV-Multicast |
| Code | `ax25/ax25_ports/ax25Multicast.py` (server class `ax25Multicast`, `MCastChannel`), `ax25/ax25_ports/mcast/dupfilter.py`, `mcast/hosts.py`, `mcast/limits.py`, `mcast/stat_provider.py` (statistics provider `mcast`, read only, hosts masked), `cli/cli_frontends/cliMCAST.py` (`MCastCLI`, text commands), `ax25/ax25_ports/ax25Port.py` `_process_rx_buf` (RX hook), `ax25/ax25_ports/ax25Port_AXIP.py` `_tx_device` / `tx_multicast` (TX), `init` (registers the port with the server), `ax25/ax25_ports/axip_watch.py` (peer watch); `ax25Multicast.cfg_lock`, `prp/prp_admin/cfg_apply.py` `section_lock` (remote SET); `ax25Port._call_allowed` with `core/security` `call_allowed` (allowlist on SABM); `bbs/bbs_passive_fwd.py` `listen_port` (`MCAST_PORT_TYP`, `MCAST_PORT_FLAG`); `cliMain._ctext_suppressed` (C text rule) |
| Layer | AXIP (AX.25 in UDP, CRC-16 behind the frame); any AX.25 frame type and PID. Text commands: AX.25 L7, I frames (PID 0xF0) to the server call |
| Tests | `tests/test_mcast_server.py`, `tests/test_mcast_udp.py`, `tests/test_mcast_cli_gui.py`, `tests/test_mcast_snapshot.py`, `tests/test_cfg_mcast_defaults.py`, `tests/test_statistics_mcast_window.py`, `tests/test_mcast_ctext_u2.py`, `tests/test_mcast_cfg_lock.py`, `tests/test_prp_admin_cfg_apply.py`, `tests/test_prp_admin_mcast_live.py`, `tests/test_bbs_passive_fwd.py`, `tests/test_bbs_passive_fwd_port.py`, `tests/test_ax25_axip_watch_p44.py`, `tests/test_gui_schema_detail_mcast.py`, `tests/test_mcast_member_rate.py`, `tests/test_mcast_ui_port.py`, `tests/test_mcast_dup_window_settings.py`, `tests/test_mcast_soak.py`, `tests/test_mcast_udp_stress.py`, `tests/test_cfg_import_mcast_live.py`, `tests/test_cfg_import_mcast_members.py`, fake `tests/mcast_fake.py` |

## Kurzfassung (Deutsch)

Der MCast-Server verteilt AX.25-Frames, die über AXIP (AX.25 in UDP) ankommen, an alle Mitglieder desselben Kanals.
Für die Teilnehmer wirkt das wie eine gemeinsame Funkfrequenz im Internet. Auf der Leitung steht reines AXIP (Frame
ohne Flags plus CRC-16 nach X.25), einen eigenen Rahmen gibt es nicht. PoPT-eigen sind: Anmeldung per Connect an
das Server-Rufzeichen über AXIP, Kanäle, die Textbefehle `CH`, `CHLIST`, `CHINFO`, `SETAXIP`, Hinweis-UI an
Nicht-Mitglieder, Zeitlimits und Duplikatfilter. Es gibt keinen Abmeldebefehl; wer nichts mehr sendet, ruht nach dem
Zeitlimit. Ab Werk aus. Der Sysop braucht einen AXIP-Port mit „Multicast“ an und eine Station mit CLI-Typ MCAST
(deren Rufzeichen ist das Server-Rufzeichen). Teilnehmen kann jede Station, die AXIP spricht, ohne PoPT-Erweiterung;
mit TNN und BPQ ist das nicht getestet.

Stand 22.12.: Leitungsformat und Weiterleitung unverändert. Neu am Rand: Die Allowlist pro Port gilt auch für die
Anmeldung; der passive BBS-Forward liest auf dem MCast-Port mit (sendet nie); ein Fern-SET von `mcast_cfg` läuft
unter der Zustandssperre des Servers; der AXIP-Port beobachtet tote Gegenstellen und öffnet bei ICMP-Fehlern nicht
neu; der C-Text der MCast-Station folgt der Regel von NODE und BOX.

Stand 22.12. abends (Entscheidung A der Koordination): Je Mitglied verteilt der Server höchstens
`mcast_member_max_pps` Frames pro Sekunde (ab Werk 20, 0 = aus), der Rest wird verworfen und gemeldet. Das ist die
einzige Änderung der Weiterleitung. Alle Grenzwerte haben jetzt ein Feld in den MCast-Einstellungen. Abschnitt 5.2
beschreibt die Grenzen des Duplikatfilters und von AX.25 Modulo 8 bei verspäteten Duplikaten.

## 1. Purpose

The server gives AXIP stations a shared "frequency" on the internet: every AX.25 frame a member sends is copied to
all other members of the same channel.

- **Participant ↔ server:** a participant sends AX.25 frames by UDP to the MCast port of the server. The server sends
  a copy by UDP to every other member of the same channel. The frame content is arbitrary (UI, I, S, U; any PID).
  The server does not look into it and does not change it; it only changes the UDP destination.
- **Participant ↔ server station (connect):** with a normal AX.25 connect to the server call over the same AXIP port a
  participant registers and can use the text commands. The server does not forward this connection (section 3.4).
- **Server → participant (UI):** the server sends UI notices with the server call as source: registration hint,
  welcome, entering or leaving a channel, beacons.
- **Own and foreign:** foreign is only AXIP, the UDP format AX.25 plus CRC (the common AXUDP style). Everything else
  is PoPT-own: channels, registration, commands, notices, filters.

## 2. Frame format

### 2.1 AXIP datagram (wire)

Code: `ax25/ax25_ports/ax25Port_AXIP.py` (RX part, `_tx_device`).

| Offset | Size | Field | Values / meaning |
|---|---|---|---|
| 0 | n | AX.25 frame | address field (destination, source, digis), control, PID and info if present; no HDLC flags, no bit stuffing |
| n | 2 | CRC | CRC-16 X.25 (`crc_x25`) over bytes 0..n-1, **low byte first** |

- One datagram carries exactly one frame. There is no marker, no version and no type field.
- Whether a frame is MCast traffic is decided by the port alone: everything that arrives on the AXIP port with
  Multicast on goes to the server.
- RX:
  - datagrams of `AXIP_RX_SIZE` or more are dropped; security reports `axip/oversize`;
  - a wrong CRC drops the datagram; security reports `axip/crc_error`;
  - blocked IPs (security) are dropped before decoding.
- TX: if there is no IP for the destination or it is blocked, nothing is sent. A host name as destination address is
  resolved through a cache (`mcast/hosts.py`, `HostCache`), never in the port thread. This applies to every AXIP
  port.
- On a copy the server changes only the UDP destination address (`frame_copy.axip_add`). The frame bytes stay
  unchanged, including the digi bits.

### 2.2 UI notices of the server

Code: `ax25Multicast._send_UI_to_user`. Source is the server call, PID `0xF0`. The text is UTF-8 and is **cut to 256
bytes**. Server UI notices are response frames with the F bit: `cmd_poll=(False, True)`, i.e. cmd=False,
poll/final=True. The control field is therefore 0x13 instead of 0x03.

| Occasion | Destination call | Text (key in `cfg/string_tab.py`, language = GUI language of the server) |
|---|---|---|
| frame of a non-member | call of the station | `mcast_welcome_text`; empty = default DE/EN "please register first: connect <server call>" (`WELCOME_TEXT_DEFAULT`) |
| registration successful | call of the member | `mcast_new_user_reg_beacon` (channel number, channel name) |
| member enters a channel | `CH2ALL`, to every member of the channel | `mcast_user_enters_channel_beacon` |
| member leaves a channel | `CH2ALL`, to every member of the old channel | `mcast_user_left_channel_beacon` |
| beacon to all (`send_UI_to_all`) | as set in the beacon | beacon text, cut to 256 bytes, to every member of all channels |

Variables in the notice text:
- `$serverCall` and `$ownCall` = server call
- `$destCall` = addressed station
- otherwise the StringVARS as for beacons (`cli/StringVARS.replace_StringVARS`)

### 2.3 Text commands (connect to the server call)

Code: `cli/cli_frontends/cliMCAST.py` (`MCastCLI`), `ax25/ax25_ports/ax25Multicast.py`.

- Line end CR. Output lines start with ` # MCast: `.
- Short forms: the number in the table is the preferred minimum length; every unique shorter prefix works too. This
  is handled by the CLI registry `cli/cli_help/registry.py`.

| Command | Short | Syntax | Effect | Code |
|---|---|---|---|---|
| `CH` | 2 | `CH <nr>` | move to channel `<nr>` (not into private channels) | `MCastCLI._cmd_mcast_move_channel` → `ax25Multicast.move_channel` |
| `CHLIST` | 3 | `CHLIST` | list of all channels: number, `P` = private, name, number of members | `get_channels` |
| `CHINFO` | 3 | `CHINFO` | configuration of the own channel: id, name, private, rx_feed, member list | `get_channel_info_fm_member` |
| `SETAXIP` | 5 | `SETAXIP` | show the own stored address | `_cmd_mcast_set_member_axip` |
| | | `SETAXIP <host\|ip> <port>` | set the own address as fixed, also DynDNS names (section 3.3) | same → `UserDB.set_AXIP`, `set_member_ip(fixed=True)` |

`CH`, `CHINFO` and `SETAXIP` act on the station of the connection, so they work only when the connection comes over
the MCast port from the IP the station is heard from (a stored host name is resolved; `ax25Multicast.is_own_connection`).
Over L4, telnet, radio or another port the call proves nothing; the answer is then
`Only over the MCast AXIP port from your own address.` (bug hunt 22.12.: before, `SETAXIP` showed any member's IP to
whoever connected with its call, could fix it, and `CH` moved the member).

`CH` replaces the terminal command `CH` in this CLI (own help page `mcast_ch`). The other commands of the standard CLI
remain available, according to the rights list of the CLI type MCAST.

Answers of `CH`: `You are now in Channel <nr> (<name>)`; errors `Error ! Channel <nr> is Private.`,
`Error ! Channel <nr> not exists.`, `Error ! while try to move to Channel <nr>.` plus `Please contact Sysop!`.

- Without a parameter or with a non-number the CLI answers itself: `Error ! Invalid Channel !`
  (`MCastCLI._cmd_mcast_move_channel`).
- `CH` is for members only: a station that is in no channel gets `Error ! You are not registered.` and stays a
  non-member (no UI notice). Joining goes through the registration (section 3.1: only via the MCast port,
  `mcast_new_user_reg`). Before 95ccc5f9 a learned non-member could join any public channel with `CH`.
- Order of the checks: first membership, then private, then "not exists".
- `CH` into the own channel is allowed. The UI notices "left" and "entered" still go to the channel.

### 2.4 Station identification

On connect the server first sends the station identification `{PoPTMCast-<VER>-<flags>}` (`sw_id = 'PoPTMCast'`).
Format and flags: see `cli_station_ident_login.md`. Then follow the C text of the station, the channel list
(`CHLIST`), the result of the registration and the prompt (`MCastCLI._s0`).

## 3. Procedures

### 3.1 Registration (join)

Code: `ax25Multicast.register_new_member`, `MCastCLI._s0`. Server call MD0MCS, participant MD1ABC:

```
MD1ABC -> MD0MCS   SABM (over AXIP, UDP from 192.0.2.10:10094)   ; address learned (candidate, destination = server)
MD1ABC <- MD0MCS   UA
MD1ABC <- MD0MCS   I: {PoPTMCast-2.127.42-4} C text, channel list
                      " # MCast: New Member MD1ABC registered!"
all in channel 0 <- MD0MCS   UI to CH2ALL: "-= MD1ABC has entered the channel =-"   ; MD1ABC is already in it
MD1ABC <- MD0MCS   UI to MD1ABC: "-= You have been successfully registered on the MCast server =-" CR
                                  "-= You are on channel 0 (Lobby) =-"
```

Order in the code: `register_new_member` first moves the member into the channel (`_add_member_to_channel` sends
"entered" to the channel, the new member included), then sends the registration UI.

The UI texts are shown in English from `cfg/string_tab.py`; their language is the GUI language of the server. On
leaving a channel the old channel gets `-= MD1ABC has left the channel =-`.

`register_new_member` refuses in these cases:
- The connect did not come over the MCast port (e.g. over radio). Answer:
  `MCast: Registration only via AXIP. Please connect this server via AXIP.`
- No AXIP address has been heard for the call, or its time limit has expired. Answer: the same.
- The call is already in a channel. Answer: `MCast: <call> already registered !`
- `mcast_new_user_reg = False`. Answer: `MCast: Please contact Sysop to get registered to the MCast-Server`. Then
  only the sysop adds members (GUI, MCast tab).

Without the remote access right (`rights_manager.is_remote_access_allowed`) the station gets only the identification
and the C text and is then disconnected. No registration takes place.

New members go to the default channel `mcast_default_ch`, by default 0 "Lobby".

**Allowlist per port (since R39):** the registration connect (SABM to the server call on the MCast AXIP port) passes
the same checks as any incoming connect (`ax25Port._call_allowed`, `core/security` `call_allowed`):
1. The call block list comes first.
2. If the allowlist of the MCast AXIP port is on, it is checked next, with station = server call. Only listed calls
   can register. Others get DM ("reject") or no answer ("ignore"), as set. The log book line reads
   `*** Connection rejected (Allow List)! Port: <port>, Call: <call>` (or `ignored`); the security event is
   `call_not_allowed`.
3. The allowlist is off by default. Note for operators: switching it on at the MCast port locks out every new
   participant that is not listed.
4. Members already registered keep their forwarding. The allowlist checks new connects only; forwarding of member
   frames does not ask it.

**Call and SSID:** the call is stored as it was heard when the address was learned. Lookup tries the full call with
SSID first, then the base call (`_get_member_call`).

### 3.2 No leave command; idle-out

There is **no** leave command. A disconnect (`D`/`Q`) only ends the CLI session; the membership stays. A station is a
member until:
- the sysop deletes the member (GUI, `del_member`), or
- the channel is deleted. Then the member goes to the default channel (`del_channel`). The default channel itself
  cannot be deleted.

In practice a member that no longer sends goes idle: after `mcast_member_timeout` it gets no more copies (section 5).
With the next heard frame it takes part again.

### 3.3 Fixing the address (SETAXIP)

```
MD1ABC -> MD0MCS   I: "SETAXIP md1abc.example.org 10094"
MD1ABC <- MD0MCS   I: " # MCast: New AXIP Address set successfully ..."
```

Conditions:
- The name must be resolvable.
- It must point to the same IP as the address from which the member is currently heard.
- The port must be the same.

Error answers: `The address you entered is not the same one you called from!`, `Invalid IP-Address or Domain Name`,
`No Address found for <call> !`.

The address is stored in the user DB and in the server and is from then on **fixed** (`mcast_fixed_add`, section 6).
The sysop sets fixed addresses in the GUI through the same call `set_member_ip`.

### 3.4 Normal operation (forwarding)

For every frame received over AXIP (`ax25Port._process_rx_buf`):

1. `mcast_update_member_ip` learns or refreshes the source address (timestamp for the time limit). Exceptions:
   duplicates, forged sources (section 6) and non-candidates.
2. The normal RX handler runs (monitor, MH, connects to own stations).
3. `mcast_rx` checks:
   - Source is the server call: dropped, a loop is logged.
   - The frame belongs to a connection with an own station (address UID in `connections`): **not** forwarded. This
     covers for example the connect to the server.
   - Duplicate within the window (section 5): dropped.
   - A member with a fixed address sent from another IP: dropped (section 6).
   - A member over its rate limit (`mcast_member_max_pps`, section 5): dropped.
   - Source is a member: one copy goes to each **distinct** address of the members of its channel. Skipped are
     members without a valid address (time limit) and the source address itself; a host name is resolved for this.
   - Source is not a member but a candidate: it gets the registration notice (UI, section 2.2), within the limits of
     section 5.

```
MD1ABC -> server   UI MD1ABC>CQ "hello"   (from 192.0.2.10:10094)
MD2XYZ <- server   the same bytes         (to 198.51.100.20:10095)
MD3CCC <- server   the same bytes         (to 203.0.113.30:10096)
```

**Candidate** (`_is_candidate`): a non-member that sends a frame to the server call is always a candidate. Not a
candidate are frames to another own station call and frames from known AXIP partners. Partners are routing links with
an AXIP IP (infrastructure, no users); the list is reread every 60 s. Since R78 (KOORDINATION>CORE-172) user DB entries
with an AXIP address are no partners any more: known is not registered, they get the notice like in the dev branch.
Recommendation: use a separate AXIP port for MCast.

**Notice switch and loop guard (R78, CORE-171):**
- `mcast_welcome_on` (default on, as in the dev branch; missing in an old config = on): off = no registration notice.
- No notice on a UI response (source C bit set, destination C bit clear) to the server call or to `CH2ALL`: that is
  how a server sends its notices (section 2.2). Two servers that are no members of each other would otherwise answer
  each other's notices without end. Beacons and other UI frames to other destinations still get the notice (PoPT
  sends its UI frames as responses too).

**Listening by the passive BBS forward (R37):**
- **Who listens:** if the passive BBS forward of PoPT is on, it also listens on the AXIP port that serves the own
  MCast server (`parm_axip_Multicast` on; `bbs_passive_fwd.listen_port`).
- **Why there:** by decision of the user (R37) this port is a shared medium like a radio channel. All member frames
  pass through it.
- **Where not:** other AXIP ports (point to point, also when PoPT is an MCast participant there) and Telnet ports.
- **What it does:**
  - It only reads. It sends nothing of its own on the MCast port.
  - It changes no frames and has no effect on forwarding.
  - Heard mails are never offered back to the stations of the heard session.
  - Mails without CRC16 are held back (R37).
- **Privacy:** the server operator can store mails of other participants this way, as on a radio channel. This
  should be stated in the user documentation.

### 3.5 Own station and RX echo into a channel (channel option `ch_rx_feed`)

What the own station or the RX echo sends on the MCast port (`_tx_device` with `multicast=True`) is copied to the
members of all channels with `ch_rx_feed=True` (`mcast_tx`). The option is off by default.
- Frames of the server call are not fed in.
- The duplicate filter applies.
- The directly addressed station gets no second copy.
- Forwarded member frames come with `multicast=False` and cause no loop.

### 3.6 Start, reinit, stop

- **Start:** the server reads `mcast_cfg` and keeps its own deep copy. All configured members get a "last heard"
  value that expires after `mcast_member_init_timeout` minutes, so after the start they receive frames for a short
  time without being heard again. Addresses from the user DB fill missing entries or replace an IP by a host name.
- **Reinit** (`reinit_mcast_cfgs`, e.g. after saving in the GUI or a remote SET): the configuration is read again.
  "Last heard" values and learned non-member addresses are kept.
- **Remote SET of `mcast_cfg`:** the whole SET runs under the state lock of the server (`ax25Multicast.cfg_lock()`,
  an RLock, taken through `cfg_apply.section_lock`): from the "local only" check over read, change and store to the
  reinit. Before, a participant that registered, changed channel or set SETAXIP in between was lost.
  - Lock order: the MCast lock outside, the POPT_CFG lock inside when saving; never the other way round.
  - Without a server there is no lock; the remote admin is never blocked.
  - RX of the MCast port waits while the lock is held.
- **Stop:** `mcast_save_cfgs()` writes the runtime state back: new members, channel changes and addresses. Learned
  non-members are not saved.

## 4. States

State per call, held in `ax25Multicast` (`_mcast_member_add_list`, `_mcast_member_timeout`, `_mcast_channels`,
`_fixed_add`).

| State | Entered by | Leaves on | Next state |
|---|---|---|---|
| UNKNOWN | – | frame heard as candidate | LEARNED |
| LEARNED (address known, no channel; memory only) | frame heard | registration by connect / sysop adds · older than 24 h or more than 256 entries | MEMBER-ACTIVE · UNKNOWN |
| MEMBER-ACTIVE (in channel, heard in time) | registration, sysop, frame heard | `mcast_member_timeout` without frame · sysop deletes | MEMBER-IDLE · UNKNOWN |
| MEMBER-IDLE (in channel, no copies) | time limit | frame heard · sysop deletes | MEMBER-ACTIVE · UNKNOWN |

Additional attribute "fixed" (`_fixed_add`): set by SETAXIP or by the sysop; removed by the sysop
(`set_member_ip(fixed=False)`), by deletion or when a learned entry is forgotten.

Channel state: `MCastChannel`, configuration `mcast_ch_conf[<id>]` with `ch_id`, `ch_name`, `ch_private`,
`ch_members`, `ch_rx_feed`. A member is in exactly one channel. A move removes it from all other channels.

The server is active only with a server call (`is_active()`). Without a station of CLI type MCAST nothing is learned,
forwarded or answered; the log shows a warning.

No new server states since cf0fd103. The state query `mcast_snapshot` (system schema, statistics) only reads and
returns numbers only; IP, host, port, `axip_list` and passwords are never returned (MULTICAST>GUI-4). If the read
hangs (server lock), the system schema shows the last picture marked as stale (`gui/schema/sources.py`,
`detail_mcast.py`). The statistics provider lists channels in number order.

## 5. Errors and timeouts

Config `POPT_CFG['mcast_cfg']` unless a port parameter is named.

| Case | Detection | Reaction | Value (default, range, key) |
|---|---|---|---|
| member no longer sends | "last heard" older than limit | gets no copies and no UI, stays member | 60 min, 1–10080, `mcast_member_timeout` |
| grace period after start | – | all members count as heard for this time | 5 min, 0–1440, `mcast_member_init_timeout` |
| duplicate / loop (two servers know the same member) | same frame bytes (BLAKE2b hash, 16 bytes) within the window | not forwarded, address not moved; DEBUG log throttled | 2 s, 0–60, 0 = off, port parameter `parm_Multicast_anti_spam` of the MCast port (field on the MCast tab); at most 4096 entries (`DUP_MAX`) |
| registration notice to non-members | `WelcomeLimiter` per station (base call, all SSIDs and addresses, R78) | at most 1 notice per cooldown | 10 min, 0–1440 (0 = on every frame), `mcast_welcome_cooldown` |
| flood of non-members / forged sources | global limit per minute | further notices suppressed; security event `mcast_notice_limit` at most 1 per minute, WARNING | 20/min, 0–1000 (0 = off), `mcast_welcome_max_per_min` |
| one member sends too fast (flood) | token bucket per base call (all SSIDs share it), refilled with the rate, holds max(rate, 64) frames: a full modulo 128 window (up to 63) passes in one block; monotonic clock | frames above the limit are dropped, not forwarded; security event `mcast_member_rate` (call, dropped, limit, no rule) and a WARNING without IP, plus a monitor line: at most once per call in 10 min. Duplicates are filtered before and do not count | 20/s, 0–1000 (0 = off), `mcast_member_max_pps` |
| many learned non-members | count / age | oldest forgotten | 256 entries, 24 h (`LEARNED_MAX`, `LEARNED_MAX_AGE`, fixed) |
| cooldown memory | count | trimmed | 1024 (call, IP) (fixed) |
| host name of a member | resolved through a cache, never under the server lock | hit kept 300 s, failure 60 s; at most 512 names | fixed (`mcast/hosts.py`) |
| text too long | – | UI text cut to 256 bytes UTF-8 | `mcast_welcome_text` max. 256 characters (schema) |
| server call received as source | comparison | dropped, WARNING "Loop detected" | – |
| sending fails (device error) | `AX25DeviceERROR` of the own socket | with device restart (`parm_dev_reconnect`, default on): the port thread opens a new socket with backoff 1-2-5-10-30 s; the server keeps the port. Without device restart: forwarding stopped (`_mcast_port = None`), ERROR | restart the port only if device restart is off |
| sending to one destination fails (path error, ICMP) | errno of the path to one peer | only this datagram is dropped; the member stays registered; never a socket reopen | – |
| wrong CRC / too large | AXIP RX | dropped, security `axip/crc_error` or `axip/oversize` | – |

Logging:
- No IPs at INFO level.
- In DEBUG lines addresses appear only masked as `host-<hash>:port` (`_fmt_add`, `mask_host`).
- Statistics provider `mcast` (R83 point 6): the member table shows the host plain in the local window; a
  remote client without standing (admin on TLS / loopback) gets `***` (`core/statistics/stats_ui_port`).
- Messages about new stations at most once per call and IP in 10 min.

### 5.1 AXIP transport below the server (DEV-AX25)

This concerns the AXIP port under the server; the MCast protocol itself is unchanged.

**Peer not reachable** (port parameter `parm_axip_watch`, default on; `axip_watch.py`). Three findings per peer IP:
- **A:** ICMP "port unreachable" for an address we sent to. This is a suspicion only, because ICMP can be forged.
- **B:** the UDP source port of a call keeps changing (NAT).
- **C:** the peer sends itself, but does not answer our attempts after a quiet time (120 s).

Messages:
- **WARNING** with call and masked address: once per peer, finding and hour; at most 20 per port and hour.
- **INFO without address** when the finding ends.
- The server keeps forwarding as before. The watch removes no member.
- With the port switch `parm_axip_watch_block` (off by default, R46) finding C can block sending to that address
  for a while; see `foreign_protocols_axip_agwpe.md`, AXIP block.

**ICMP errors:**
- A forged ICMP no longer reopens the socket and cannot keep the port down.
- The socket is reopened only on errors of the own socket, with backoff (see the table above).

**Host names** of fixed addresses are cached and never resolved in the port thread (as since M1–M3, now for every
AXIP port).

**Bind check:** the periodic check that the bound address still belongs to this host (every 30 s) checks only a
literal IP address.

### 5.2 Limits of the duplicate filter and of AX.25 modulo 8

The duplicate filter compares the frame bytes within the window (default 2 s). Two cases it cannot solve:

- **Legitimate identical repeats (C, kept by decision of the coordination 22.12.):** a station that repeats an I
  frame within the window with the same bytes (REJ, go-back-N) loses this repeat at the server. The connection
  recovers with the next T1. The window is a trade-off: shorter lets more network duplicates through, longer loses
  more repeats.
- **Late duplicates and AX.25 modulo 8 (B):** the network (not the server) may deliver a copy of an I frame 1–3 s
  late. If the sequence numbers 0–7 have wrapped meanwhile, the receiver takes the late copy for a new frame and the
  data gets wrong (seen in the soak test: 6272 instead of 6000 bytes). This is a limit of AX.25 modulo 8 and applies
  to AXIP in general; the server catches only duplicates on the way to it within the window. Copies that are late by
  up to about 0.5 s are harmless. Remedy for long connections over MCast: modulo 128 (extended AX.25, SABME/EAX) if
  both sides support it. The user help says so (`HELP MCAST`). DEV-AX25 is informed.
  From R43 PoPT also has an I frame duplicate filter per AXIP port (`parm_axip_i_dupe_s`, off by default, 10 s
  recommended; `foreign_protocols_axip_agwpe.md`). It works at the **receiving station**: a participant whose AXIP
  port has it on drops such late copies on its connections. On the server it does nothing for forwarded frames,
  because the server only relays them and is not an end of those connections.

## 6. Security

- **No authentication.** A member is whoever is in the channel, recognised by the call in the source field. Whoever
  forges a member call can send in the member's name. Protection:
  - **Fixed addresses** (SETAXIP or sysop): frames with this call from another **IP** are not forwarded and do not
    move the address. The UDP port may change (NAT). Security event `ip_change` with `action=dropped`, throttled.
  - If the fixed name cannot be resolved, the frame is **not** dropped; then `ip_change` with `action=unresolved`,
    INFO, throttled.
  - Without a fixed address the address follows the last frame, and `ip_change` is reported as a hint only.
- **Registration only over AXIP and the MCast port.** The remote access right of the rights management applies;
  without it the station is disconnected. With `mcast_new_user_reg=False` only the sysop registers members.
- **Blocked IPs** (security) are neither received nor served (`allow`, `allow_tx`).
- **Flood protection:** cooldown and upper limit for notices, and a rate limit per member against a member that
  floods its channel (section 5). Learned addresses of non-members are kept in
  memory only and are limited.
- **Security events** (service `mcast`): `mcast_new_member`, `ip_change`, `mcast_notice_limit`, `mcast_member_rate`
  (the last two never feed a rule: with forged senders a ban would hit others). The rule for new
  members is off by default. In the system schema the service `mcast` shows the port as -1.
- **Clear text:** everything is unencrypted (AXIP). When forwarded to radio, the amateur radio rules apply.
- **Remote admin (PRP):** a remote SET of `mcast_cfg` is allowed except for the local fields `mcast_axip_list`
  and `mcast_fixed_add` (only together; protects fixed addresses). The schema marks only `mcast_new_user_reg` and
  `mcast_welcome_text` as `remote=True`; this becomes an allowlist only once `mcast_cfg` is in
  `REMOTE_ALLOWLIST_AREAS` (planned). A remote SET takes the runtime state of the server as its base (`cfg_apply.live_section`)
  and runs under the server state lock (section 3.6).
- **Allowlist per port (R39):** also applies to registration, see section 3.1.
- **Passive BBS forward (R37):** listens on the shared MCast medium, never sends there, see section 3.4.
- **C text (U2, decision of the coordination 21.12.):**
  - The MCast station uses the same rule as NODE and BOX (`cliMain._ctext_suppressed`, DEV-CLI): no C text with the
    port setting "-", and none for a converse host on the path of its host link (by `mode`).
  - Up to 2.127.5x `MCastCLI.init` loaded the text again, so a converse host got the C text of the MCast station.
- **Confidential:** member calls and IPs are not named in logs at INFO level. The statistics table `members` is not
  public (`public=False`).
- **Off by default:** without an AXIP port with Multicast on and a station of CLI type MCAST the server does nothing.

## 7. Versions

| Version | PoPT version | Change | Compatible with |
|---|---|---|---|
| 1 | up to 2.110 | MCast server: channels, registration by connect, `CH`/`CHLIST`/`CHINFO`/`SETAXIP`, time limit | AXIP in general |
| 1 (behaviour) | 2.127.26 (M1–M3) | duplicate/loop filter, fixed addresses against redirection, notice only to candidates with cooldown and upper limit, learned addresses in memory only, host name cache, channel option `ch_rx_feed`, server call from the station of CLI type MCAST, registration only over the MCast port | wire format unchanged |
| 1 (behaviour) | 2.127.3x (M4) | state for system schema / statistics (`mcast_snapshot`) | no wire change |
| 1 (behaviour) | R43 | rate limit per member (`mcast_member_max_pps`, default 20/s): frames above it are dropped; CH/CHINFO/SETAXIP only over the MCast port from the own address; every limit has a field in the MCast settings | wire format unchanged |
| 1 (behaviour) | 2.127.4x–5x | allowlist per port also for registration (R39); passive BBS forward listens on the server's AXIP port (R37); remote SET of `mcast_cfg` under the server state lock; AXIP transport: peer watch, ICMP never reopens, cached host names, device restart after socket error, bind check by IP only; MCast C text rule like NODE/BOX (U2); stale mark in the system schema | wire format unchanged |
| 1 (behaviour) | R78 | notice switch `mcast_welcome_on` (default on); cooldown per station instead of per (call, IP); no notice on a UI response to the server call or `CH2ALL` (no loop between servers); user DB AXIP entries get the notice again | wire format unchanged |

The wire format is plain AXIP; there is no version negotiation. Older PoPT participants and foreign AXIP software
notice the changes only by behaviour: they get fewer notices, and duplicates are dropped.

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| FBB | not affected / not tested | FBB is a mailbox; it takes part only if its AX.25 attachment speaks AXIP (e.g. through a node in front of it). |
| TNN (TheNetNode) | not tested | TNN speaks AXIP/AXUDP (CRC-16 behind the frame). A TNN port with the server as AXIP destination should work like any participant. Not checked in the test network. |
| BPQ | not tested | BPQ knows AXIP. The server checks the CRC; a BPQ port that sends the datagram without CRC would be dropped (`crc_error`). Whether BPQ appends the CRC is not checked here. |
| other AXUDP software (ax25ipd style, Dire Wolf through a bridge) | not tested | should work if the format is AX.25 + CRC-16 (low byte first) |

Tested peers (version, date, result): none new since cf0fd103 (state 2026-12-22). Only PoPT participants and the
test fakes are tested. TNN, BPQ and other AXUDP software remain **not tested**.

Deliberate deviations:
- The server is not a digipeater. It does not evaluate the digi field and sets no H bits; it only copies. It is not a
  "conference" service like conversd; it works on frame level below L3/L7.
- For registration the participant needs AX.25 connected mode to the server call. Every terminal and node can do
  that.

## 9. Examples

Configuration (extract of `mcast_cfg`, invented values):

```
mcast_default_ch = 0
mcast_ch_conf = {0: {ch_id: 0, ch_name: 'Lobby', ch_private: False, ch_members: ['MD1ABC', 'MD2XYZ'],
                     ch_rx_feed: False},
                 1: {ch_id: 1, ch_name: 'Test',  ch_private: True,  ch_members: ['MD3CCC'], ch_rx_feed: False}}
mcast_axip_list = {'MD1ABC': ('192.0.2.10', 10094), 'MD2XYZ': ('md2xyz.example.org', 10095),
                   'MD3CCC': ('203.0.113.30', 10096)}
mcast_fixed_add = ['MD2XYZ']
```

`CHLIST`:

```
 ### Total Channels: 2
 # Channel 0    - Lobby      - Members: 2
 # Channel 1  P - Test       - Members: 1
```

Non-member MD4DDD (198.51.100.44:10097) sends UI to CQ:

```
MD4DDD <- MD0MCS  UI MD0MCS>MD4DDD "-= MCast: Bitte zuerst anmelden: connect MD0MCS / Please register first: connect MD0MCS =-"
```

A second frame within 10 min gets no notice; it is not forwarded either.

AXIP datagram (hex dump), UI command MD1ABC>CQ, PID 0xF0, info "hello":

```
0000  86 a2 40 40 40 40 e0 9a 88 62 82 84 86 61 03 f0
0010  68 65 6c 6c 6f 35 cb

; 0x00-0x06  destination CQ, SSID byte 0xE0 (C bit = 1, SSID 0)
; 0x07-0x0D  source MD1ABC, SSID byte 0x61 (C bit = 0, end of address field)
; 0x0E       control 0x03 (UI, P = 0)
; 0x0F       PID 0xF0
; 0x10-0x14  info "hello"
; 0x15-0x16  CRC 0xCB35, low byte first (35 cb)
```

CRC as `crc_x25`: reflected, polynomial 0x8408, start 0xFFFF, final XOR 0xFFFF; check value for "123456789" =
0x906E. The server forwards exactly these 23 bytes unchanged to every other member; only the UDP destination
changes.

Allowlist at the MCast port (invented values): server MD1MCS, port 3 (AXIP, 192.0.2.10:10093), allowlist on port 3
with only MD2ABC.

```
MD5XYZ -> MD1MCS   SABM (port 3)
MD5XYZ <- MD1MCS   DM ("reject") or nothing ("ignore")
log book: *** Connection rejected (Allow List)! Port: 3, Call: MD5XYZ    ; not registered
MD2ABC -> MD1MCS   SABM (port 3)          ; registration as in section 3.1
MD4DEF -> server   UI frames              ; already a member: forwarded as before
```

## 10. Configuration keys

Defaults: `cfg/default_config.py` (`getNew_mcast_cfg`, `getNew_mcast_channel_cfg`); schema: `cfg/schema/mcast.py`
(DEV-Config).

| Key | Default | Range | Meaning | GUI |
|---|---|---|---|---|
| `mcast_server_call` | '' | derived | set at start from the station of CLI type MCAST, not configurable | – |
| `mcast_ch_conf` | {0: Lobby} | – | channels | MCast tab, one sub-tab per channel |
| `mcast_axip_list` | {} | – | call → (host/IP, port) | MCast tab |
| `mcast_default_ch` | 0 | channel ID | channel for new members, never private | MCast tab "Default channel" |
| `mcast_new_user_reg` | True | bool | registration by connect allowed | MCast tab |
| `mcast_member_timeout` | 60 | 1–10080 min | see section 5 | MCast tab |
| `mcast_member_init_timeout` | 5 | 0–1440 min | see section 5 | MCast tab |
| `mcast_fixed_add` | [] | – | calls with fixed address | indirect (set address = fixed); member list column "Fixed", button "Release fixed" (address stays, follows the member again) |
| `mcast_welcome_cooldown` | 10 | 0–1440 min | see section 5 | MCast tab "Notice Cooldown" |
| `mcast_welcome_max_per_min` | 20 | 0–1000 | see section 5 | MCast tab "Notices max/min" |
| `mcast_member_max_pps` | 20 | 0–1000 /s | rate limit per member, see section 5 | MCast tab "Member max frames/s" |
| `mcast_welcome_text` | '' | max. 256 bytes | notice text, '' = default DE/EN | MCast tab "Notice text" |
| port: `parm_axip_Multicast` | False | bool | this AXIP port serves the server (exactly one) | port settings |
| port: `parm_Multicast_anti_spam` | 2 | 0–60 s, 0 = off | duplicate window (section 5.2) | MCast tab "Duplicate window s" (port page keeps the live value) |
| port: `parm_axip_watch` | True | bool | watch for unreachable peers (section 5.1) | port settings |
| `security.port_allow["<port_id>"]` | `on` False | `action` reject/ignore, `calls`, `stations` | allowlist per port; also for registration (section 3.1); local only | security settings |

## 11. References

- Code: see header table; tests: see header table.
- Station identification format: `cli_station_ident_login.md`.
- Content source: DEV-Multicast, internal contribution (German).
- AXIP/AXUDP: common practice (AX.25 frame plus CRC-16 in one UDP datagram); no PoPT extension.

# PoPT AXIP multicast server (MCast)

| | |
|---|---|
| Status | stable (behaviour); compatibility with TNN/BPQ not tested – draft, content DEV-Multicast (MULTICAST>DOKU-3), text DEV-Doku; reviewed by DEV-Multicast (MULTICAST>DOKU-4) |
| Version | protocol version 1 (no version field on the wire) – document 2026-12-21 (`ai-dev` @ `441212b4`, VER 2.127.42) (MCast code unchanged since cf0fd103) |
| Owner | DEV-Multicast |
| Code | `ax25/ax25_ports/ax25Multicast.py` (server class `ax25Multicast`, `MCastChannel`), `ax25/ax25_ports/mcast/dupfilter.py`, `mcast/hosts.py`, `mcast/limits.py`, `cli/cli_frontends/cliMCAST.py` (`MCastCLI`, text commands), `ax25/ax25_ports/ax25Port.py` `_process_rx_buf` (RX hook), `ax25/ax25_ports/ax25Port_AXIP.py` `_tx_device` / `tx_multicast` (TX), `init` (registers the port with the server) |
| Layer | AXIP (AX.25 in UDP, CRC-16 behind the frame); any AX.25 frame type and PID. Text commands: AX.25 L7, I frames (PID 0xF0) to the server call |
| Tests | `tests/test_mcast_server.py`, `tests/test_mcast_udp.py`, `tests/test_mcast_cli_gui.py`, `tests/test_mcast_snapshot.py`, `tests/test_cfg_mcast_defaults.py`, `tests/test_statistics_mcast_window.py`, fake `tests/mcast_fake.py` |

## Kurzfassung (Deutsch)

Der MCast-Server verteilt AX.25-Frames, die über AXIP (AX.25 in UDP) ankommen, an alle Mitglieder desselben Kanals.
Für die Teilnehmer wirkt das wie eine gemeinsame Funkfrequenz im Internet. Auf der Leitung steht reines AXIP (Frame
ohne Flags plus CRC-16 nach X.25), einen eigenen Rahmen gibt es nicht. PoPT-eigen sind: Anmeldung per Connect an
das Server-Rufzeichen über AXIP, Kanäle, die Textbefehle `CH`, `CHLIST`, `CHINFO`, `SETAXIP`, Hinweis-UI an
Nicht-Mitglieder, Zeitlimits und Duplikatfilter. Es gibt keinen Abmeldebefehl; wer nichts mehr sendet, ruht nach dem
Zeitlimit. Ab Werk aus. Der Sysop braucht einen AXIP-Port mit „Multicast“ an und eine Station mit CLI-Typ MCAST
(deren Rufzeichen ist das Server-Rufzeichen). Teilnehmen kann jede Station, die AXIP spricht, ohne PoPT-Erweiterung;
mit TNN und BPQ ist das nicht getestet.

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
  resolved when sending.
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

`CH` replaces the terminal command `CH` in this CLI (own help page `mcast_ch`). The other commands of the standard CLI
remain available, according to the rights list of the CLI type MCAST.

Answers of `CH`: `You are now in Channel <nr> (<name>)`; errors `Error ! Channel <nr> is Private.`,
`Error ! Channel <nr> not exists.`, `Error ! while try to move to Channel <nr>.` plus `Please contact Sysop!`.

- Without a parameter or with a non-number the CLI answers itself: `Error ! Invalid Channel !`
  (`MCastCLI._cmd_mcast_move_channel`).
- Order of the checks: first private, then "not exists".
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
MD1ABC <- MD0MCS   UI to MD1ABC: "-= You have been successfully registered on the MCast server =-" CR
                                  "-= You are on channel 0 (Lobby) =-"
all in channel 0 <- MD0MCS   UI to CH2ALL: "-= MD1ABC has entered the channel =-"
```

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
an AXIP IP and user DB entries with an AXIP address; the list is reread every 60 s. So normal AXIP peers on the same
port get no registration notice. Recommendation: use a separate AXIP port for MCast.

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

## 5. Errors and timeouts

Config `POPT_CFG['mcast_cfg']` unless a port parameter is named.

| Case | Detection | Reaction | Value (default, range, key) |
|---|---|---|---|
| member no longer sends | "last heard" older than limit | gets no copies and no UI, stays member | 60 min, 1–10080, `mcast_member_timeout` |
| grace period after start | – | all members count as heard for this time | 5 min, 0–1440, `mcast_member_init_timeout` |
| duplicate / loop (two servers know the same member) | same frame bytes (BLAKE2b hash, 16 bytes) within the window | not forwarded, address not moved; DEBUG log throttled | 2 s, 0 = off, port parameter `parm_Multicast_anti_spam` (no GUI field yet); at most 4096 entries (`DUP_MAX`) |
| registration notice to non-members | `WelcomeLimiter` per (call, IP) | at most 1 notice per cooldown | 10 min, 0–1440 (0 = on every frame), `mcast_welcome_cooldown` |
| flood of non-members / forged sources | global limit per minute | further notices suppressed; security event `mcast_notice_limit` at most 1 per minute, WARNING | 20/min, 0–1000 (0 = off), `mcast_welcome_max_per_min` |
| many learned non-members | count / age | oldest forgotten | 256 entries, 24 h (`LEARNED_MAX`, `LEARNED_MAX_AGE`, fixed) |
| cooldown memory | count | trimmed | 1024 (call, IP) (fixed) |
| host name of a member | resolved through a cache, never under the server lock | hit kept 300 s, failure 60 s; at most 512 names | fixed (`mcast/hosts.py`) |
| text too long | – | UI text cut to 256 bytes UTF-8 | `mcast_welcome_text` max. 256 characters (schema) |
| server call received as source | comparison | dropped, WARNING "Loop detected" | – |
| sending fails (device error) | `AX25DeviceERROR` | forwarding stopped (`_mcast_port = None`), ERROR | restart the port |
| wrong CRC / too large | AXIP RX | dropped, security `axip/crc_error` or `axip/oversize` | – |

Logging:
- No IPs at INFO level.
- In DEBUG lines addresses appear only masked as `host-<hash>:port` (`_fmt_add`, `mask_host`).
- Messages about new stations at most once per call and IP in 10 min.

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
- **Flood protection:** cooldown and upper limit for notices (section 5). Learned addresses of non-members are kept in
  memory only and are limited.
- **Security events** (service `mcast`): `mcast_new_member`, `ip_change`, `mcast_notice_limit`. The rule for new
  members is off by default. In the system schema the service `mcast` shows the port as -1.
- **Clear text:** everything is unencrypted (AXIP). When forwarded to radio, the amateur radio rules apply.
- **Remote admin (PRP):** the section `mcast_cfg` is `remote=False` in the schema. From the merge of the PRP fix
  (feature/prp@4a8c2d00, pending) a remote SET takes the runtime state of the server as its base.
- **Confidential:** member calls and IPs are not named in logs at INFO level. The statistics table `members` is not
  public (`public=False`).
- **Off by default:** without an AXIP port with Multicast on and a station of CLI type MCAST the server does nothing.

## 7. Versions

| Version | PoPT version | Change | Compatible with |
|---|---|---|---|
| 1 | up to 2.110 | MCast server: channels, registration by connect, `CH`/`CHLIST`/`CHINFO`/`SETAXIP`, time limit | AXIP in general |
| 1 (behaviour) | 2.127.26 (M1–M3) | duplicate/loop filter, fixed addresses against redirection, notice only to candidates with cooldown and upper limit, learned addresses in memory only, host name cache, channel option `ch_rx_feed`, server call from the station of CLI type MCAST, registration only over the MCast port | wire format unchanged |
| 1 (behaviour) | 2.127.3x (M4) | state for system schema / statistics (`mcast_snapshot`) | no wire change |

The wire format is plain AXIP; there is no version negotiation. Older PoPT participants and foreign AXIP software
notice the changes only by behaviour: they get fewer notices, and duplicates are dropped.

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| FBB | not affected / not tested | FBB is a mailbox; it takes part only if its AX.25 attachment speaks AXIP (e.g. through a node in front of it). |
| TNN (TheNetNode) | not tested | TNN speaks AXIP/AXUDP (CRC-16 behind the frame). A TNN port with the server as AXIP destination should work like any participant. Not checked in the test network. |
| BPQ | not tested | BPQ knows AXIP. The server checks the CRC; a BPQ port that sends the datagram without CRC would be dropped (`crc_error`). Whether BPQ appends the CRC is not checked here. |
| other AXUDP software (ax25ipd style, Dire Wolf through a bridge) | not tested | should work if the format is AX.25 + CRC-16 (low byte first) |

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

## 10. Configuration keys

Defaults: `cfg/default_config.py` (`getNew_mcast_cfg`, `getNew_mcast_channel_cfg`); schema: `cfg/schema/mcast.py`
(DEV-Config).

| Key | Default | Range | Meaning | GUI |
|---|---|---|---|---|
| `mcast_server_call` | '' | derived | set at start from the station of CLI type MCAST, not configurable | – |
| `mcast_ch_conf` | {0: Lobby} | – | channels | MCast tab, one sub-tab per channel |
| `mcast_axip_list` | {} | – | call → (host/IP, port) | MCast tab |
| `mcast_default_ch` | 0 | channel ID | channel for new members | MCast tab |
| `mcast_new_user_reg` | True | bool | registration by connect allowed | MCast tab |
| `mcast_member_timeout` | 60 | 1–10080 min | see section 5 | MCast tab |
| `mcast_member_init_timeout` | 5 | 0–1440 min | see section 5 | MCast tab |
| `mcast_fixed_add` | [] | – | calls with fixed address | indirect (set address) |
| `mcast_welcome_cooldown` | 10 | 0–1440 min | see section 5 | MCast tab "Notice Cooldown" |
| `mcast_welcome_max_per_min` | 20 | 0–1000 | see section 5 | – |
| `mcast_welcome_text` | '' | max. 256 characters | notice text, '' = default DE/EN | – |
| port: `parm_axip_Multicast` | False | bool | this AXIP port serves the server (exactly one) | port settings |
| port: `parm_Multicast_anti_spam` | 2 | s, 0 = off | duplicate window | – |

## 11. References

- Code: see header table; tests: see header table.
- Station identification format: `cli_station_ident_login.md`.
- Content source: DEV-Multicast, internal contribution (German).
- AXIP/AXUDP: common practice (AX.25 frame plus CRC-16 in one UDP datagram); no PoPT extension.

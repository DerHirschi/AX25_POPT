# Net facade commands: what a remote GUI may send on channels, link probe and converse store (R78)

| | |
|---|---|
| Status | as built (read from the code of `integration/2026-12-28-r77`, d3b5b49eb; findings F1-F3, F5, F6 built in R78, §6); PoPT-internal (S2 facade over the remote GUI, `fern_gui.md`) |
| Code | `core/ui_port/actions.py` (`chan.send`, `chan.disconnect`, `chan.disconnect_all`, `chan.linkholder`, `chan.cli_remote`), `core/ui_port/conn_port.py` (`chan.connect`), `core/ui_port/commands.py` (`check_writable`, `_live_conn`), `core/ui_port/net_chan.py` (rule and limits below admin), `core/link_probe_ui_port.py` (`linkprobe.*`), `converse/converse_ui_port.py`, `cli/LocalConverse.py` (`converse.user_store_*`) |
| Tests | `tests/test_net_facade_r78_core165.py`, `tests/test_net_chan_prio108.py`, `tests/test_chan_write_guard_r71.py`, `tests/test_gui_chan_refusal_r71.py`, `tests/test_gui_chan_uid_p151.py`, `tests/test_gui_connect_autologin_admin_r71.py`, `tests/test_ui_port_s2_security.py`, `tests/test_linkprobe_facade_p112.py`, `tests/test_converse_pers_store_r73.py`, `tests/test_gui_converse_user_store_r73.py`, `tests/rights_facade_inventory.py` |
| Owner | DEV-Core (chan, linkprobe), DEV-Converse/DEV-Core (converse); spec DEV-Plan-Protokoll |

## Kurzfassung (Deutsch)

Diese Spec beschreibt die 14 Fassaden-Befehle aus dem Auftrag (und `linkprobe.request_accept` als fünfzehnten), die über die Fern-GUI kommen dürfen (`local_only=False`):

- sechs Kanal-Befehle: senden, trennen, alle trennen, Linkhalter, Fernbefehle der Gegenstation, verbinden;
- sieben Linkprobe-Befehle;
- zwei Converse-Befehle für den Nick- und Text-Speicher.
- R83 (§4a): die Listen des Dialogs „Neue Verbindung“ (`newconn.*`, eine Abfrage, vier Befehle, ab operator):
  Favoriten und Verlauf gehören der Station, lokale und Fern-GUI teilen sie.

Zu jedem Befehl stehen Name, Argumente mit Typen, Rolle, Antwort, Fehler und Grenzen, so wie der Code sie heute
umsetzt. Die Funde aus §6 sind in R78 gebaut (F1–F3, F5, F6); F4 bleibt wie es ist (N172), F7 ist ein Doku-Hinweis.

## 1. Common rules

- **Call:** `POST /gui/v1/command` as every command (`fern_gui.md` §5.2). The job answer is `job_done` with `ok`,
  `error` and, for the names marked "result", `result` (§5.2, §5.3 for large results; all results here are small).
- **Arguments:** typed by the `@command` declaration (`commands.command`): a wrong type or a missing argument is
  `ValueError` before the function runs; an unknown argument is refused. `(type, default)` marks an optional
  argument.
- **Roles:** `operator` or `admin`, checked by the core for each call (`fern_gui.md` §8). `viewer` never reaches
  these names. `local_only=False`: the name is on the allow-list of the net; no `net_admin` table (CORE_ONLY,
  REMOTE_SYSTEM, ARG_RULES, STEP_UP) lists any of the 14 names, so a net admin sends them without step-up.
- **Errors** (`fern_gui.md` §7): `ValueError` (bad argument), `LookupError` (no connection on the channel),
  `JobFailed` (refused or failed, the text reaches the client). Fixed refusal texts the GUI translates
  (`commands.REFUSAL_KEYS`, matched as a part of the error text):
  - `WRITE_DENIED` = `only admin: connection of admin/forward/sysop`;
  - `SEND_LIMIT_DENIED` = `send limit: too much at once from the remote GUI, wait a moment`, followed by
    ` (retry_s=N)` (`commands.RETRY_MARK`; N = -1: never, shorten the text);
  - `channel not readable`;
  - and `CONN_CHANGED` = `the connection on this channel changed`, which has no key.

  Every action limit of the `chan.*` names (also `chan.connect` and `chan.disconnect_all`, R78 F3) is refused
  with `<name>: SEND_LIMIT_DENIED (retry_s=N)`.
- **Channel commands below admin** (`commands.check_writable`, fail closed; an unknown client counts as below admin):
  - **local client below admin:** `commands.write_refusal`. It is free only on a connection this client's
    account built (`built_by_client`) or on an incoming one. It is never free on a service channel or on a
    connection with a sysop login (ours, running, or the other station's).
  - **net client below admin:** the stricter rule `net_chan.net_chan_refusal`, an allow-list. Free is only:
    - (1) a connection built by this account;
    - (2) an incoming connection to a station of the port, called exactly with its SSID, whose base call is
      the account's and whose CLI type is `USER` or `NO-CLI`.

    Always closed, also for (1) and (2): node sessions and links, local links, forward, pipe and app bindings,
    file transfers, a PRP handshake, every sysop login, and a peer above a plain user level
    (`PLAIN_PEER_LEVELS`). The net client also gets the limits below.
  - **Admin and the local GUI:** not touched.
- **Limits from the net below admin** (`net_chan`, constants by decision, no setting):

  | Constant | Value | Meaning |
  |---|---|---|
  | `NET_ACTIONS_PER_MIN` | 30 | channel commands per minute per account |
  | `NET_SEND_BYTES_S` / `NET_SEND_BURST` | 256 B/s / 2048 B | bytes of `chan.send` per account |
  | `NET_TX_PENDING_MAX` | 4096 B | bytes not sent yet per connection |
  | `NET_LINKHOLDER_MIN_MIN` | 10 min | the shortest link holder interval |
  | `NET_MAX_CONNS` | 3 | connections an account built that are open at once |

  An account is the base call of the login (`net_chan.account_key`, `account:<CALL>`; every SSID is the same
  account).
- **P151 (`uid`, `gen`):** where a command takes them (`chan.send`, `chan.disconnect`, `chan.linkholder`,
  `chan.cli_remote`), they name the connection the user acted on (channels snapshot); the GUI sends them for these
  four (`gui/guiMain/chan_refusal.CONN_BOUND`). Another connection on the channel by now: `JobFailed`
  `CONN_CHANGED (channel N)`, a WARNING, nothing done (`commands._live_conn`).
- **No channel oracle (R78 F5):** from the net below admin the rights come before the lookup
  (`commands.net_live_conn`, for `chan.send`, `chan.disconnect`, `chan.linkholder`, `chan.cli_remote`,
  `chan.set_rnr`): an empty channel and a connection the client may not use both give `<name>: WRITE_DENIED`
  (audit reason `no connection` or the rule's reason), never `LookupError` or `CONN_CHANGED`. Admin and the local
  GUI get `LookupError` for an empty channel as before.
- **Audit:** a refusal below admin writes `gui chan_write_denied` (account, address, command, channel, reason;
  throttled per client). `chan.send` from the net below admin writes `gui chan_send` with account, channel and
  bytes, never the text; at most one line per client and channel every 60 s, the bytes in between summed.

## 2. Channel commands (`chan.*`)

### 2.1 `chan.send` - text to the station of a channel

| Argument | Type | Default | Meaning |
|---|---|---|---|
| `ch_id` | int | - | channel |
| `text` | str | - | at most 65536 characters (`MAX_TEXT`) |
| `encoding` | str | `''` | `''` = the station's UserDB encoding, else UTF-8; an unknown name is `ValueError` |
| `use_prp` | bool | `true` | send through PRP when the link has it |
| `uid`, `gen` | str, int | `''`, `0` | P151 |

Role `operator`, no result. Sequence:
1. Length check, then the connection (`commands.net_live_conn`: from the net below admin the rights first,
   then `LookupError` / `CONN_CHANGED`).
2. Encoding: `'\n'` becomes `'\r'`, and the text is encoded. Characters the encoding does not hold refuse the
   whole text, nothing is sent (R78 F5): `JobFailed`
   `chan.send: characters the encoding does not hold (<encoding>): U+20AC U+2603` (each one once, at most 8).
3. `check_writable` with the bytes (from the net: action, byte bucket and send buffer), then the audit.
4. `conn.send_data`.

The text goes out as it is: no variables or macros are expanded.

### 2.2 `chan.disconnect` - end the connection of a channel

Arguments `ch_id` int, `uid` str `''`, `gen` int `0`. Role `operator`, no result. `_live_conn` (P151), then
`check_writable`, then `conn.conn_disco()`.

### 2.3 `chan.disconnect_all` - end every connection

No arguments. Role `operator`, no result.
- **Admin:** `disco_all_Conn()`, every connection, also those without a channel.
- **Below admin:** only the connections the rule of §1 allows, the others stay. Every connection is checked
  with the net rule (net) or `write_refusal` (local). From the net the call takes **one** action of the limit
  (`SEND_LIMIT_DENIED (retry_s=N)` when it is used up, R78 F3); skipped connections write no audit line.

### 2.4 `chan.linkholder` - link holder on or off

| Argument | Type | Default | Meaning |
|---|---|---|---|
| `ch_id` | int | - | channel |
| `on` | bool | - | on / off |
| `interval_min` | int | `0` | 0 = unchanged; 0..1440, else `ValueError` |
| `text` | str or null | `null` | null = unchanged; 1..512 characters (`LINK_HOLDER_TEXT_MAX`), `'\n'` / `'\r\n'` become `'\r'` |
| `uid`, `gen` | str, int | `''`, `0` | P151 (R78 F2) |

Role `operator`, no result.
- `net_live_conn` (P151), then `check_writable`.
- From the net below admin with `on`, the interval becomes at least 10 minutes: the given one, or the current one
  when 0 is given.
- With `on` the first text goes out in the next round (`link_holder_timer = 0`).
- Publishes `channel_changed` (`what='status'`).

### 2.5 `chan.cli_remote` - remote commands of the other station

Arguments `ch_id` int, `on` bool, `uid` str `''`, `gen` int `0` (P151, R78 F2). Role `operator`, no result.
- `net_live_conn` (P151), then `check_writable`.
- From the net below admin only **off**: switching on a connection where it is off is `JobFailed`
  `chan.cli_remote: WRITE_DENIED`, because it opens our CLI to the other station.
- From the net (a net admin) **on** needs the `uid`: without it `JobFailed`
  `chan.cli_remote: on from the net only with the uid of the connection (P151)` (`actions.CLI_REMOTE_NEEDS_UID`),
  so it never reaches a station that came onto the channel after the click. Off, and the local GUI, need none.

### 2.6 `chan.connect` - outgoing connection on a channel

| Argument | Type | Default | Meaning |
|---|---|---|---|
| `ch_id` | int | - | channel, from 1 (`ValueError` below) |
| `dest_call` | str | - | destination |
| `own_call` | str | - | own call of the connection |
| `via` | list of str | `[]` | at most 8 digipeaters (`MAX_VIA`), each a non-empty text |
| `port_id` | int | - | port; -1 for `local` |
| `axip_host`, `axip_port` | str, int | `''`, `0` | AXIP address |
| `local` | bool | `false` | over the local interlink to another station of this PoPT (N191) |

Role `operator`, no result.
- **Path:** as given (exclusive, no MH lookup).
- **Refusal:** a refusal of the connection manager (`Busy`, invalid port, no AXIP address, a digi twice …) is
  `JobFailed` with its text, otherwise `connect refused`.
- **`local`:** no port, no via and no AXIP (`ValueError`); local refusals are `JobFailed`.
- **Auto login with a stored SYS password:** only when the GUI role is `admin`. Every other role logs in by hand.
  The connection gets the owner key of the account (`auto_login_gate.mark`).
- **From the net below admin**, before anything (`net_chan.connect_refusal`, fail closed): `JobFailed`
  `chan.connect: <why>` when one of these holds:
  - no account → `no account`;
  - the switch `gui.remote_system` is off → `needs the switch 'remote system' at the core's computer`;
  - `local` → `local connect: not from the net`;
  - the channel is not in 1..`SERVICE_CH_START`-1 → `service channel`;
  - `own_call` is not the account's base call → `own call: only your account call`;
  - `own_call` (exact, with SSID) is not a station of the port → `own call: not a station of this port`;
  - its CLI type is not USER/NO-CLI → `own call: station type`;
  - the account already has 3 connections → `too many connections`;
  - an AXIP address other than the one PoPT knows for `dest_call` →
    `AXIP address: only the known one of the destination`.

  After that one action of the limit is taken. When it is used up: `chan.connect: SEND_LIMIT_DENIED (retry_s=N)`
  (R78 F3; before: the short `send limit`, untranslated).
- **Audit (F4):** every `chan.connect` from the net, also from a net admin, is a `gui net_command` line with the
  account, the address of the GUI and the arguments (`own_call`, `dest_call`, `via`, `port_id`; `axip_host` and
  `axip_port` as `***`, the general address redaction of the audit).

## 3. Link probe (`linkprobe.*`, `linkprobe_lmin.md`)

Common to all six:
- **Role and result:** role `admin`, every one has a result.
- **`call`:** exactly `CALL` or `CALL-n` (n 1..15), in upper case, without `-0` and without blanks, else
  `ValueError`.
- **`port_id`:** a configured port, else `ValueError`.
- **Audit:** each change is audited in `core/link_probe.py` with `by` = origin and account of the client
  (`_by`), e.g. `linkprobe_known_add`. The limits are in `linkprobe_lmin.md`: `KNOWN_MAX` 100, `REQ_MAX` 20,
  `BLOCKED_MAX` 200, a request kept 7 days, a block 90 days.

| Name | Arguments | Result | Errors (`JobFailed`) |
|---|---|---|---|
| `linkprobe.request_accept` | `call`, `port_id` | the request `{call, port_id, digis, mess}` (now a known measurer; for the GUI's optional counter link) | `no open request of <call> on port <n>` |
| `linkprobe.request_reject` | `call`, `port_id` | `true`; the call may ask again after 24 h | as above |
| `linkprobe.request_block` | `call`, `port_id` | `true`; the base call sends no requests for 90 days | `block list full (200 calls): unblock one first; the request stays open`; no open request |
| `linkprobe.unblock` | `call` | `true` | `<call>: not blocked` |
| `linkprobe.known_add` | `call`, `port_id` | `true`, or `false` if it is known already | - |
| `linkprobe.known_del` | `call`, `port_id` | `true`; its measurement connects get the C-text again | `<call> on port <n>: not a known measurer` |
| `linkprobe.status_set` | `on` (bool) | the store's answer | `ValueError` if not bool |

The link probe has **seven** net names. The gap list of R75 counts six of them, because `request_accept` had
already been counted elsewhere. This spec covers all seven, so it describes 15 names in all.

## 4. Converse user store (`converse.user_store_*`)

The stored nicks and personal texts of the converse (`converse.user_store` query, KOORDINATION>CORE-152).
- **Role and result:** role `admin`, result `{ok: true, text: str}` (text at most 400 characters).
- **Refusals:** a refusal of the store is `JobFailed` with its text, as everywhere here (R78 F6; before: `ok: false`
  inside the result). Bad arguments and a missing converse are `JobFailed` too.
- **Without a running converse:** `JobFailed` `no converse running`.
- **Names and hosts:** `^[A-Za-z0-9._-]{1,15}$` (`bad name` / `bad host`); `host` `''` = the local entry of the
  login name. Nick at most 15 characters, personal text at most 256, else `JobFailed` `<what> longer than <n>
  characters`.
- **Audit:** `LocalConverse._role_audit` (`user_store_set` / `user_store_del`, target, book `local`/`net`, host,
  result; nick and text cut to 80 characters). Declared `with_client` (R78 F1): from the net `call` is the GUI
  account (`client:<id>` without one), with `by` = origin and `ip` = the GUI's address; at the core's window
  `call` is the converse console call (the node call) as before, without an address.

| Name | Arguments | Effect |
|---|---|---|
| `converse.user_store_set` | `name` str, `host` str `''`, `nick` str or null, `pers` str or null | null = kept, `''` = cleared |
| `converse.user_store_del` | `name` str `''`, `host` str `''`, `all_net` bool `false` | deletes one entry; `all_net`: every entry learned from the net (then `name` and `host` must be empty, else `JobFailed` `all_net: no name or host`; text `<n> deleted`) |

## 4a. Connect dialog lists (`newconn.*`, R83)

R83 user bug (KOORDINATION): "New connection" in the remote GUI showed the favourites and the history of the
computer the remote GUI runs on, with port numbers of another station. The two lists are the **station's**
(`gui_main_parm` `gui_parm_connect_favs` / `gui_parm_connect_history`, `cfg/new_conn_lists.py`); the local window
and every remote GUI of the station share them. Code `core/new_conn_ui_port.py`, GUI `gui/new_conn_lists.py`,
tests `tests/test_newconn_remote_lists_r83.py` (real remote path, two stations), P176 `menu:new_conn` (the seed
gives the station and the remote GUI's own computer different lists).

- **Role:** `operator`, open for the net (`local_only=False`; release of the coordination R83, DEV-Security reads
  in R84). A viewer is refused for all five names (the GUI shows empty lists and sends nothing).
- **Entry:** `{own_call str, ssid int, dest_call str, target str, port_id int, local bool?, last float?}` - `target`
  is the AX.25 path (destination and digis, calls only). In the station's config the field is `address_str`; on the
  wire it is `target`, because a key `address...` is masked as an address (`core/ui_port/leaks.ADDR_KEY`). Strings
  at most 128 characters; another field, a wrong type or a missing `target` is `ValueError` (nothing stored).
- **Path:** a history entry is named by its `path` (destination and digis, 1..128 characters) - not `key`, which the
  audit counts as a secret.
- **Limits:** at most 20 favourites (no double ones: same path, port and own call), the newest 100 history entries.

| Name | Kind | Arguments | Effect |
|---|---|---|---|
| `newconn.lists` | query | - | `{favs: [entry], history: {path: entry}}` (history oldest first) |
| `newconn.favs_store` | command | `favs` list of entries | the whole favourites list (the order is by hand) |
| `newconn.history_add` | command | `path` str, `entry` | one connect as the newest entry (an old one of the path moves up) |
| `newconn.history_del` | command | `path` str | one entry out |
| `newconn.history_clear` | command | - | the history empty |

The remote GUI asks `newconn.lists` when the dialog opens and shows the lists when they come; until then they
are empty. The local window reads the lists of its own process and writes them over the same commands (one way,
the S2 rule). It sends each history change as that change (`history_add` / `history_del`), never a whole stale copy,
and stores the favourites only after the station's list came (else it would replace them). The remote GUI never
writes these lists into the config of its own computer (`guiMain._save_GUIvars` no longer writes them; the local
window writes them at each change).

## 5. Versions

All these names belong to `gui/1` (`fern_gui.md` §3). Optional arguments were added without a new version (P151
`uid`/`gen`, R78 F2 also for `chan.linkholder` and `chan.cli_remote`). A client that does not send them gets the
old behaviour, with three changes of R78 that an older GUI meets (it shows the core's error text; the protocol
version stays `gui/1`):

- **F2:** `chan.cli_remote` with `on` from the net (a net admin) without `uid` is now `JobFailed`
  `chan.cli_remote: on from the net only with the uid of the connection (P151)`. Off, and the local GUI, as before.
- **F5:** from the net below admin, a channel without a connection answers `<name>: WRITE_DENIED` instead of
  `LookupError` (`no connection on channel N`). A `uid`/`gen` that no longer fits gives `WRITE_DENIED` too, when
  the rule refuses the connection now on the channel. `chan.send` with characters the encoding does not hold is
  `JobFailed` (before: they were dropped and the rest was sent).
- **F6:** a refusal of `converse.user_store_set` / `_del` is `JobFailed` with the store's text; before, it was a
  job with `ok: true` and `{ok: false, text}` as its result. A GUI that only looked at the result's `ok` now gets
  the error path.

## 6. Findings (code against expectation; reported to DEV-KOORDINATION)

Built in R78 (KOORDINATION>CORE-165): F1, F2, F3, F5, F6 (the sections above describe the new state). F4 stays
(N172; the audit is checked, §2.6). The texts below are the findings as reported.

- **F1 (SOLL, Security):** `converse.user_store_set` / `_del` are declared without `with_client`. The audit's `who`
  is the node call (`console_call`), so a change by a remote admin cannot be told from one at the core's window
  and names no account or address. `linkprobe.*` show the way: `with_client` and `by` = origin and account.
- **F2 (SOLL):** `chan.linkholder` and `chan.cli_remote` take no `uid`/`gen` (P151), unlike `chan.send` and
  `chan.disconnect`. A command meant for a connection that has left the channel hits the next one. With
  `cli_remote on` (admin) that opens our CLI to another station.
- **F3 (SOLL):** `chan.connect` refuses the action limit with `chan.connect: send limit` (`net_chan.SEND_LIMIT`),
  the other chan commands with `SEND_LIMIT_DENIED (retry_s=N)`. The short text matches no `REFUSAL_KEYS` entry
  (matched as a part, the long text is the key), so the GUI shows it untranslated and without a wait time.
  `chan.disconnect_all` from the net has the long text but no `retry_s`.
- **F4 (KANN, Security):** a net **admin** is bound by none of the connect rules: any `own_call`, any AXIP
  address, without `gui.remote_system`, and with SYS auto login. This follows N172 ("alles steuern"); please
  confirm, since below admin the same AXIP is refused as "datagrams from the net to any address".
- **F5 (KANN):** `chan.send` drops characters the encoding does not hold, without a note to the sender.
  `LookupError` (no connection) comes before the rights check, so a net operator learns which channels hold a
  connection.
- **F6 (KANN):** `converse.user_store_*` give a refusal as `ok: false` in the result, while every other command
  here gives `JobFailed`. The GUI must look at both.
- **F7 (NIT):** The facade line in `linkprobe_lmin.md` has the names only, without roles and errors; it can
  point here.

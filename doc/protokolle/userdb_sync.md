# PoPT user database sync (UDS1)

| | |
|---|---|
| Status | **draft – stage S1 (codec, delta, preview, apply, cursor) merged in R39; stage S3 (compact header, partners and keys, sync machine, facade `udbsync.*`, UDB GET file) built on `feature/userdb-r64-uds1` (DEV-UserDB, 2026-12-25, decisions KOORDINATION E1–E8) and picked into R64.** The PRP transport (OPT 29, S3e, DEV-PRP) and `UDB GET` / `UDB PRIVAT` (S3f) are built too. Places still marked **(not final)** are fixed later; the final version comes before the merge. Content DEV-UserDB (USERDB>DOKU-1, USERDB>DOKU-3), text DEV-Doku |
| Version | format version 1, in the first word `UDS1` of every message – document 2026-12-22 (data model `feature/userdb` 823d9666 + 45a2fbba, reviewed by DEV-Security; codec S1 `feature/userdb` 1529bae7) |
| Owner | DEV-UserDB (format, rank rule); DEV-PRP (PRP transport, OPT 29); DEV-CLI and DEV-FileTransfer (`UDB GET`) |
| Code | built: `UserDB/userdb_meta.py`, `UserDB/UserDBmain.py` (source and time per field, rank rule, `update()`, `rev`, `changed_since()`, `export_changes()`, `peek_field()`). Built in S1 (1529bae7 + 1a60857f + 2b38c13f, reviewed by DEV-Security, merged in R39): `UserDB/sync/uds1.py` (codec, signature, limits, parts), `UserDB/sync/merge.py` (delta, preview, apply), `UserDB/sync/state.py` (cursor per partner in `data/UserDB_sync.json`). Test interface for the hub: `userdb_sync_testschnittstelle.md` (`tests/uds1_hub_link.py`). Built in S3: `UserDB/sync/keys.py` (partners and HMAC keys, `data/UserDB_sync_keys.json`), `UserDB/sync/session.py` (sync machine `SyncHub`, transport neutral), `UserDB/sync/hub.py`, `UserDB/sync/udb_file.py` (UDB GET file), `UserDB/userdb_sync_ui_port.py` (facade `udbsync.*`). Built in S3e/S3f: `prp/prp_userdb_sync.py` (OPT 29 transport, `prp_wire_len`; `prp/prp_const.py` `PRP_OPT_USERDB_SYNC` = 29, `PRP_VER_USERDB_SYNC` = 2.127.82), `cli/cli_commands/cli_cmd_userDB.py` (`UDB GET` / `UDB PRIVAT`, function right `udb_get`), `ax25/ax25_ft/ft_udb.py` (the transfer of the file) |
| Layer | (a) inside PRP frames (OPT 29) on an existing connection; (b) a file sent with DIDADIT or AutoBIN on an existing connection. No own PID, no own port |
| Tests | built: `tests/test_userdb_model_v2.py` (data model); at 1529bae7: `tests/test_userdb_sync_uds1.py` (codec), `tests/test_userdb_sync_merge.py` (delta, preview, apply, cursor); protocol tests by DEV-Testwache (`feature/proto-tests` ca8b8c15): `tests/test_proto_userdb_sync.py` (21 tests: 2.2 lines, time, hops; header and signature; 5.1 limits incl. 4 KB, 64 KB over all parts, TAB flood, duplicate codes; parts; merge and rank rule, SYSOP never; fuzz); `tests/test_proto_uds1_prp_s3.py` (PRP transport, budgets), `tests/test_proto_uds1_interop_r65_tw.py`, `tests/test_proto_uds1_nak_rate_tw.py`. S3 tests of DEV-UserDB/DEV-PRP: `tests/test_userdb_sync_s3.py`, `tests/test_userdb_sync_tombstone.py`, `tests/test_userdb_sync_ui_port.py`, `tests/test_userdb_sync_window.py`, `tests/test_userdb_sync_budget.py`, `tests/test_userdb_sync_prp_size.py`, `tests/test_userdb_sync_key_dialog_keys.py`, `tests/test_prp_userdb_sync.py` (test interface `tests/prp_uds1_link.py`), `tests/test_ft_udb_get.py` (case b), `tests/test_gui_uds_partners_menu.py`; R66 H1/F5: `tests/test_proto_uds1_h1_tw.py`, `tests/test_proto_uds1_f5_tw.py`, `tests/test_userdb_sync_f5_prp.py`. Not covered yet: exactly 65 parts (only `p=1/9999` is tested) |

## Kurzfassung (Deutsch)

UDS1 gleicht die **öffentlichen** Daten der User-DB zwischen PoPT-Stationen ab: Name, QTH, Locator, PLZ, Land,
Heimat-BBS, Web, Stationstyp und Software. Übertragen werden nur Änderungen seit dem letzten Abgleich, komprimiert,
ausgelegt für 1200 Bd. Jedes Feld trägt Quelle und Zeit; der Empfänger entscheidet je Feld nach einer festen
Rangregel und übernimmt erst nach einer Vorschau. Zwei Wege: (a) Sysop mit Sysop über PRP (holen, anbieten oder
beides), (b) ein Nutzer holt mit `UDB GET` eine UDS1-Datei von einer PoPT-BBS (DIDADIT oder AutoBIN). Passwörter,
Rechte und Zugänge gehen nie über UDS1; gelöscht wird nichts. Keine Verschlüsselung, nur eine HMAC-Signatur zur
Echtheitsprüfung. **Entwurf: gebaut sind Datenmodell und Stufe S1 (Codec, Teile, Vorschau, Übernahme, Cursor;
1529bae7, in R39 gemergt) und Stufe S3 mit Schlüsselablage, PRP-Transport (OPT 29) und `UDB GET` (R64).
PRIO 122 (R78): `UDB GET` nur über Telnet/AXIP (S1), Feld `A` mit Opt-in (S2); `G` und UDS1 per Mail folgen
(`bbs_netx.md`).**

## 1. Purpose

UDS1 syncs the **public** user database fields between PoPT stations: name, QTH, locator, postcode, country, home
BBS, web, station type, software.

- Only changes since the last sync are sent (delta), compressed, sized for 1200 Bd.
- Every field carries its source and time. The receiver decides per field with a fixed rank rule (5.2).
- Two cases:
  - **(a) sysop ↔ sysop:** two connected PoPT stations over PRP. Fetch, offer or both; only the receiver writes,
    after a preview.
  - **(b) user fetches the data of a PoPT BBS:** command `UDB GET`; the answer is a UDS1 file sent with DIDADIT or
    AutoBIN.
- Not the purpose: remote maintenance (that is PRP admin); rights, passwords, access (never sent); deleting entries
  (there is no delete).

UDS1 does not replace FBB WP. For non-PoPT peers there is `UDB GET WP` (WP line format, section 8).

## 2. Frame format

UDS1 is **line-oriented text** (UTF-8). The header line is always uncompressed; the body may be compressed.

### 2.1 Header line (ends with LF)

```
UDS1 <kind> <from> <base-ts36> <parameters …> [s=<signature>]
```

**Extremely data saving (user requirement 2026-12-25, KOORDINATION>USERDB-81):** only fields changed since the
cursor, never whole entries or unchanged values; "nothing new" is a few bytes; no round trip per entry (a whole
answer in one go, parts back to back); short codes, times in minutes as the step from the time before, every call once per record;
per part the shortest of raw and the compression methods; one signature per part; fixed byte budgets tested
(section 9); never a sync in the background – every sync is started by the sysop.

| Part | Content |
|---|---|
| `UDS1` | format identifier and version. A receiver that does not know the version drops the whole message (section 7) |
| `<kind>` | `DATA` (records), `REQ` (request), `SUM` (checksums), `FILE` (file for case b), `NAK` (refusal). Only DATA and FILE have a body |
| `<from>` | call of the sender as used on the link (upper case, SSID allowed); the cursor is kept per this call; own origin is recognised by the base call |
| `<base-ts36>` | reference time, Unix seconds UTC, **base 36** (`0–9a–z`, at most 8 characters; S3, before: decimal); times in the records are relative to it. freshness and replay: 5.3a |
| parameters | `r=<to>` (S3: the last rev of the answer; the records start after the `c=` of the request, so `r=<c>` means nothing new), `c=<rev>` (with REQ: the cursor, before `since=`), `p=<i>/<total>` (part, 3.1; left out when the answer is one part), `m=1` (more data after this answer, 3.1), `z=<method>` (body compressed, 2.4), `n=<count>` (optional check: records in this message or part; S3 senders leave it out), `f=<field codes>` (fields present, optional), `call=<CALL>` (single query, not final), `why=<reason>` (with NAK) |
| `s=` | signature (section 6), always the last parameter: 8 bytes as **11 characters base64url** without padding (S3, before: 16 hex) |

- The header line is ASCII, at most 512 bytes.
- A parameter is `<name>=<value>`: name 1–8 letters `a–z`, value printable ASCII without space.
- A parameter twice, or `s=` not last: the header is broken.
- Unknown parameters are ignored.
- `NAK` carries `why=` with one fixed word: `version`, `header`, `signature`, `size`, `inflate`, `dictionary`,
  `count`, `records`, `part`, `body`, `not-partner`, `range`, `stale` (base-ts out of the window, 5.3a),
  `replay` (the same message again, 5.3a), `rate` (a full sync asked again within the hour, 5.1; before R65 the
  deliverer said `size` here). `header` stays for a broken header only. A NAK never carries text from the refused
  message. A NAK is signed with the partner's key when the sender has one (Nachtest R65 N1: an unsigned NAK was
  dropped as `signature`). A receiver that has a key takes an **unsigned** NAK only with `why=not-partner` or `header` and
  only while its own fetch runs, and only a NAK without any `s=` (a NAK with a wrong signature stays `signature`) (the sender may not know us and so have no key; SECURITY>USERDB-37): it ends that
  fetch and sets the link error, shown as "(unsigned)", nothing else (as a timeout would); at most one audit line
  per partner a minute. Every other unsigned message is still dropped as `signature`. A wrong signature still gets no NAK (no oracle).

### 2.2 Body: one line per record

```
<CALL> TAB @<time36><source>[^<hops>][/<origin>] TAB <K><value> TAB <K><value> … [TAB @<meta> TAB <K><value> …] LF
```

- `@…` sets the metadata for the **following** fields of the line:
  - `<time36>` (S3, KOORDINATION 2026-12-25): **whole minutes**, base 36 (digits `0–9a–z`, lower case), negative
    with a leading `-`, as the **step from the `@` before it in the message**: the first `@` of the message counts
    from the base minute `⌊base-ts / 60⌋`, every further one (in the same line or the next lines) from the minute
    of the `@` before. The time of the field is that minute × 60. A sender puts the records newest first, so the
    steps stay short. A new `@` only when time, source, hops or origin change. (S1: seconds relative to
    `base-ts`.)
    The base is the time of sending, so a record is usually older: negative times are the normal case;
  - `<source>`: rank letter (5.2);
  - `^<hops>`: number of hand-overs, default 0, at most 15. With more, the meta is dropped (and the fields under
    it are skipped). The receiver stores hops + 1, at most 15;
  - `/<origin>`: call of the station that recorded the value; default is the sender. If the origin is one of the
    receiver's own calls (any SSID), the value counts as the receiver's own.
- Another `@…` in the same line switches the metadata.
- Values never contain TAB, CR or LF; they are cleaned when recorded.
- `<K>` without a value means: the originator cleared the field.
- Codec limit: a value has at most 256 characters; then the field limits of 2.3 apply.
- A field cleared by the sysop or the station itself is sent with an empty value (tombstone, 5.2 rule 5a).

### 2.3 Field codes (fixed; extended only by appending)

| K | Field | Limit / check on receipt |
|---|---|---|
| `N` | name | ≤ 20 characters, printable (longer is cut) |
| `Q` | QTH | ≤ 40, cut |
| `L` | locator | Maidenhead 4/6/8/10 characters, otherwise refused |
| `Z` | postcode | ≤ 10, cut |
| `D` | country | ≤ 30, cut |
| `H` | home BBS | ≤ 64, **too long = refused**, not cut; upper case; a leading `@…` is only the short form on the wire (the call of the record before); a stored value `@…` without a call is refused |
| `W` | web | ≤ 80, only `http://` or `https://`, too long = refused |
| `T` | station type | from PoPT's fixed type list; `SYSOP` is a local key: never sent, never taken over |
| `S` | software | ≤ 30, cut |
| `G` | last heard (day) | infrastructure only, rule I – see `bbs_netx.md` 2.5 (PRIO 122 S3, not built yet) |
| `A` | AXIP address `host:port` | **PRIO 122 S2, built:** only the sender's own record (opt-in of its sysop, `udbsync.axip_publish_set`), host name or public unicast IPv4, no IPv6 literal; receiver takes it only when record call = sender and hops 0; stored as `axip_reported` (never the connect address `AXIP`), never passed on, never in `UDB GET` or a user output – `bbs_netx.md` 2.5 |
| `E` / `I` | e-mail / info | only if the partner released it; never by default, never in case (b) |

Unknown codes are ignored.

### 2.4 Compression

- `z=<method>`: the body (everything after the header line) is compressed. Methods (fixed, versioned; a new one
  gets a new id, an unknown id refuses the message with `dictionary`; both sides check it):
  - `z=1`: raw deflate (zlib, level 9, `wbits=-15`) with the preset dictionary 1;
  - `z=2`: raw deflate without dictionary.
- No `z=`: the body is raw. The sender takes, per part, the shortest of raw, `z=1` and `z=2`, counting the
  ` z=<m>` it adds (S3; before: `z=1` + `k=<id>` and only when it saved 16 bytes).
- Dictionary 1 is fixed in `UserDB/sync/uds1.py` (`DICTS[1]`): frequent field starts and station types, country
  and address parts (such as `TBBS`, `.DEU.EU`, `H@`, `.#`). It is never changed; new content gets a new id.
  An unknown id refuses the message (`dictionary`).
- `z=3` (R67; KOORDINATION>USERDB-82): raw deflate with the preset dictionary 3 = frequent first names
  and parts of place names (generic lists of our own, never taken from a user database; for example
  `Andreas`, `Sabine`, `Bad `, `Neu`, `dorf`, `hausen`), followed by dictionary 1 unchanged (its pieces stay
  nearest to the data). Fixed in `UserDB/sync/uds1.py` (`DICTS[3]`) and never changed, like dictionary 1.
  - Negotiation without bytes on the line: a sender uses `z=3` only towards a partner whose PRP handshake shows
    at least `PRP_VER_UDS1_Z3` (`prp/prp_const.py`, value set by the coordination with the merge, as with
    `PRP_VER_USERDB_SYNC`, 7). Below that version, and always in the file of case (b) (`UDB GET`, no handshake),
    the sender chooses only among raw, `z=1` and `z=2`, as before. No new header parameter: an announcement in
    the REQ would cost every "nothing new" bytes.
  - Signed only (SECURITY>USERDB-40 V1): without a key for the partner the sender never takes `z=3`; an
    unsigned `z=3` message is refused (`signature`).
  - Wrong dictionary (V2', Testwache R67): raw deflate does not check a dictionary, a wrong one inflates to
    wrong values without an error. So the HMAC of a `z=3` message takes the SHA-256 of dictionary 3 as well,
    not on the line: `s = HMAC(key, header + LF + SHA256(DICTS[3]) + compressed body)`. A receiver with
    another dictionary 3 refuses the message before it inflates anything. `z=3` in the signed header keeps
    it apart from `z=1`/`z=2` (a `z=1` message with `z=3` written in is refused). `z=1`/`z=2` stay as they
    are (interop R65/R66); the content of dictionaries 1 and 3 is pinned by tests.
  - A `z=3` message with a key and a signature that does not fit is refused with `dictionary` (a wrong
    dictionary and a forged frame cannot be told apart) and answered with a signed `NAK why=dictionary`, at
    most once per link instance and `DICT_NAK_S` = 600 s, counted on the monotonic clock (B1: forged frames
    give no amplification). The throttle starts anew when the link goes down (as `z=3` itself: a new link
    negotiates `z=3` anew and must be able to say no again; TESTWACHE>KOORDINATION-193); with each such NAK a WARNING `z=3 refused from <call>: dictionary or key mismatch` (a wrong
    key of the partner looks the same here, whereas `z=1`/`z=2` say `signature`; SECURITY>USERDB-41).
  - Fallback: a signed `NAK why=dictionary` (a partner whose dictionary 3 differs, or the case above)
    turns `z=3` off for this link until it goes down, never stored (B2); audit `userdb sync_z3_off` and once a
    WARNING `z=3 off for <call>: dictionary or key mismatch, or forged frame` (no body data). The message is not resent
    on its own; the next fetch or offer goes with `z=1`/`z=2`. An unsigned NAK turns nothing off.
  - Brake (R67 hunt Z1, two real PoPT): if that NAK comes within `TIMEOUT_S` of a full answer we sent with
    `z=3`, that answer does not count for the deliverer's brake (`SERVE_FULL_EVERY_S`): the partner's retry goes
    at once with `z=1`/`z=2`, not an hour later (`NAK why=rate w=…`). At most once an hour per partner, whatever
    the link does, so a partner with the key cannot get a full answer at every new link.
  - An older PoPT (up to R66, without `z=3`) cannot take part in this: it checks the signature first, and the
    HMAC of a `z=3` message covers dictionary 3 as well, so it refuses the message as `signature`, sends no NAK
    and its fetch ends by timeout. The version gate `PRP_VER_UDS1_Z3` is therefore the only protection of older
    partners and must never be lower than the first version that knows `z=3`.
  - The switch (code names, fixed): `SyncHub.set_link(partner, send, own_call, z3=True)` allows `z=3` towards
    this partner (per link; the PRP transport passes `z3=True` only when the handshake allows it, else it leaves
    the keyword out); `uds1.encode(..., z3=True)` and `uds1.encode_parts(..., z3=True)` let the encoder choose
    `z=3`. Default `False` everywhere; `uds1.SEND_METHODS` = `('1', '2')` are the methods without the switch.
  - The receiver takes `z=3` from this version on whatever the handshake said (decoding costs nothing).
  - Selection stays as above: per part the shortest of raw, `z=1`, `z=2` and (when allowed) `z=3`, ` z=<m>`
    counted: the shortest form wins, for any size (a single field goes as `z=3` as soon as that saves one
    byte). "Nothing new" has no body, so nothing changes there. Example from the measurement (appendix A): one
    field of 90 B on the line came out raw, because no method was shorter.
  - Gain and cost: appendix A (measurement).
- Inside a PRP frame there is no second compression (`compress=False`).
- The receiver decompresses with a size limit (5.1).

### 2.5 File (case b)

A file `<BBS>_udb_<YYMMDD>.uds` has the header `UDS1 FILE …` and a body as in 2.2. It is not signed, because
there is no shared key.

## 3. Procedures

### 3.1 Case (a), PRP, fetch

```
A (fetches)                                B (delivers)
PRP login (3.1a), both have OPT 29
UDS1 REQ MD1AAA <ts36> c=<cursor> s=…     →
                                           ← UDS1 DATA MD2BBB <ts36> r=<to> p=1/3 z=1 s=…
                                           ← UDS1 DATA … p=2/3 …   (each part ≤ 2048 B on the line)
                                           ← UDS1 DATA … p=3/3 …   (answer complete)
A checks, shows the preview, the sysop selects, A applies, A sets cursor = to
```

- Every part carries `p=<i>/<total>`; `n=` counts the records of this part.
- The answer is complete after part `total/total`. There is **no** end line with `n=0`.
- If more data remain after this answer, the header has `m=1` (in all parts of the answer, they share the header); the receiver then asks again with
  `REQ c=<to>`.
- Nothing new: one `DATA` with `r=<cursor>` and nothing else (S3: no `n=0 p=1/1`).
- A part out of order, from another sender or with another `r=` aborts the answer (`part`); the cursor stays.

- Repeating is harmless (idempotent): the same records change nothing twice under the rank rule.
- The **receiver** keeps the cursor per partner. There is no ACK ping-pong.
- **The range `r=<to>` is checked before the cursor moves (decision DEV-Plan-Protokoll 2026-12-22, R43; S3 form):**
  `to` must lie in `c` … `c + REV_STEP_MAX` of our REQ (`REV_STEP_MAX` = 100 000) and below 2³¹. Otherwise the
  answer is aborted (`range`), nothing is applied and the cursor stays. Reason: the cursor is set to `to` after applying; a peer (forged, broken or with a reset counter)
  could otherwise move it far ahead, and every later change of that partner below the new cursor would never be
  fetched. A partner whose counter really went back (new installation) is caught by `last_full`: the sysop starts a
  full sync (`c=0`).

### 3.1a Case (a), the PRP transport (OPT 29)

Built in S3e (`prp/prp_userdb_sync.py`; PRP side in `prp.md` 2.2, 2.3 and 3.7a).

- One OPT 29 frame carries exactly one UDS1 message, F1 = 1, no LZHUF (`compress=False`). No ACK, no answer
  frame: REQ, the DATA parts and NAK are the whole dialogue.
- Size (decision KOORDINATION 25.12.): a frame is at most 2048 bytes **on the wire** (head 7 bytes + message +
  escaping). Parts are cut with `prp.prp_userdb_sync.prp_wire_len(part) <= 2048`.
- Budgets on the wire with frames: nothing new ≤ 100 bytes (measured 69), one field ≤ 130 (92), 100 entries with
  2 fields ≤ 1250 (1098).
- The link to the hub exists only between PoPT stations from `PRP_VER_USERDB_SYNC` with a PRP login in either
  direction; logout or disconnect calls `link_down` (nothing applied; complete answers stay as a preview, F5). Linking sends nothing; a sync only runs
  when the sysop starts it.
- `sysop_ok` given to the hub: a REQ needs the peer's PRP login **here** and the PRP right `userdb_sync` (level
  admin; refused while remote control is locked). Our own login at the peer never counts alone: with it only
  DATA/NAK answering our running fetch count, and an unasked offer only from a partner with a key; without a key
  an offer needs the peer's login here and the right (SECURITY>PRP-56). Errors count as no.
- Test interface: `tests/prp_uds1_link.py` (two PRP ends, real frames, byte counter).

### 3.2 Case (a), offer

A sends `UDS1 DATA …` unasked.

- B applies nothing by itself; the data go into its preview ("offer from MD1AAA").
- B accepts offers only from registered partners; otherwise it answers `NAK … why=not-partner`.
- An offer never moves B's cursor.
- A offers only what changed since its last complete offer to this partner (`offered`, per partner in
  `data/UserDB_sync.json`, kept over a restart; "offer all" in the window starts from the beginning once, e.g. after
  the partner set up its user DB anew), and never the fields whose origin is this partner: it has them
  already. The DATA answer to a partner's `REQ` leaves those out too (no echo; interop TEST02/03, 2026-12-25).
- A preview that is empty or holds only values the receiver has already (all `same`) is not kept: a fetch then
  moves the cursor at once. The window always shows the partner's newest preview.
- "Both" means fetch and offer one after the other.

### 3.2a Partners and keys (S3, decisions E1–E5 of the coordination, 2026-12-25)

- **Partners** are registered by the sysop (`udbsync.partner_set`): call as used on the link, rank cap of its data
  (`W` by default; never `M` or `U`), on/off. The first "sync user DB" with a station not registered yet asks the
  sysop in the window and registers it (E4). Only registered, enabled partners get an answer or may offer; any
  other station gets `NAK … why=not-partner` (E5). With PRP the sysop login and the PRP right `userdb_sync` come
  first; without them the answer is `not-partner` too.
  - No own reason on the wire for "no login" / "no right" (R83-2 D3): an older receiver takes an unsigned NAK
    only as `not-partner` or `header` (USERDB-37), and the word would tell a station that is not logged in who
    is a partner. The fetching side knows by itself whether it is logged in at the other station (PRP remote
    `login_ok`): the transport tells the hub per link (`set_login`; `link_state` and `udbsync.link` field
    `login`: true / false / null = not known). With `login` false the window says "no PRP login at the other
    station"; otherwise "not known as partner or no right `userdb_sync` there", with the own call at the link.
  - The refusing side logs once a minute per link why a logged in partner has no right: the call at the link
    (with SSID), its level and where the level comes from (own entry, base call, default level), the login
    (R83-2 D2). An SSID call without own rights has the base call's (`_get_user_level`).
  - The right `userdb_sync` comes with the level `admin` after the login ('all'). A stored `admin` with lists of
    its own (no 'all', an older rights editor save) did not have it: CLI rights version 24 (`cli_const`,
    `cfg/popt_config._migrate_cli_rights`) adds `userdb_sync` and `udb_get` to its `with_login` once, version 25 the
    commands of versions 1–23 to its `no_login`. A list with 'all' gets nothing, nothing is removed, no other level
    is touched; a WARNING and a config notice (`cfg_note_rights_added`) name what was added (R83-2 D2).
- **Keys** (E1–E3): one HMAC key per partner, 16–32 bytes (32–64 hex characters). PoPT makes one on request
  (`udbsync.key_new`) and shows it **once**; the sysops exchange it outside the radio (phone, mail), never over
  UDS1. A key is never read back (only "set yes/no"), never logged, never in an export or cfg transfer.
- Once a key was set for a partner, the partner **expects** one until the sysop clears it on purpose
  (`udbsync.key_clear`). A partner that expects a key but has none (broken file) is refused, and the window
  says so (E2). A partner that never had a key syncs with the PRP login alone.
- **Never in the background:** no timer, no automatic fetch or offer; every sync is started by the sysop.
- **Window** (PRIO 92, `gui/UserDB/guiUserDBsync.py`, from the QSO window's right-click menu "sync user DB"): one
  partner; its state over `udbsync.link(call)` (partner `''` for an invalid or unknown call, link error at most
  20 characters without control characters, never a key) and its previews over `udbsync.reviews(partner)`. The
  table shows 15 rows a page (no scroll bar); rows that change nothing (`same`, `lose`, `tomb`, `check`,
  `invalid`, `limit`) are greyed and cannot be chosen. The link state is asked again every second only while a
  fetch runs, at most 130 s. A station that is no partner yet gets the question of E4 ("register as partner").
  Apply, discard and replacing a key ask first.
- **Partner list** (L1–L5, same window, opened without a call from the menu Tools → "User DB sync: partners"):
  every partner over `udbsync.partners()` with on/off, rank cap, key state, link, state, last applied fetch
  (`last_fetch`), last complete offer (`last_offer`, both unix seconds in `data/UserDB_sync.json`, 0 = never) and
  the number of open previews (`reviews`), 12 rows a page. The key state is told by its text: *set*, *missing*
  (a key is expected but not there: the partner is refused) and *none* (unsigned). "Open" goes to the partner
  view (its previews can be applied or dropped there without a connection), "◀ Partner list" back: a navigation,
  no tab bar. On/off and the rank cap over `partner_set`, "clear key", "remove" and "register" ask first, default
  No, and say that PoPT then also takes unsigned data of that partner (USERDB-34 SOLL 2). A new partner is checked
  by the facade with the core's validator; an own call (any SSID) is refused (`uds_err_own`, also when the own
  calls are not known). Removing a partner drops its open previews; `apply` refuses (and drops) a fetch/offer
  preview whose partner is no longer registered (USERDB-34 SOLL 1).

### 3.3 Case (b), file

```
User:            UDB GET [since YYMMDD] [WP]
BBS:             checks switch, right UDB, port, daily limit → builds UDS1 FILE in memory → DIDADIT (if announced), else AutoBIN
User's PoPT:     recognises "UDS1 FILE" → preview → apply with rank cap C
```

**Port (PRIO 122 S1, `bbs_netx.md` 3.7, built):** only over Telnet or AXIP, by the first connection (a local link
user → node → box by the user's connection); radio ports, NET/ROM (also over an AXIP neighbour, N9), every other
port type and unknown are refused with `UDB GET: only over Telnet or AXIP` before anything is built. The switch
`bbs_main.udb_get_enabled` is set in the user DB sync window (`udbsync.get_enabled_set`), no longer in the BBS
settings; a BBS save keeps it (runtime field).

### 3.4 Single query and checksums

- `UDS1 REQ … call=<CALL>` returns the public record of one call (about 60–100 bytes) (not final).
- `UDS1 SUM <from> <64 × CRC16 hex>`: checksums over 64 buckets of calls. The answer holds only the buckets that
  differ. This finds slow drift; default weekly (not final).

## 4. States (per partner, at the receiver)

| State | Meaning |
|---|---|
| `idle` | no sync running |
| `requested` | REQ sent, waiting for DATA (timeout 120 s without a part → abort, cursor unchanged; a clock set back ends the wait as well, R66 F7) |
| `receiving` | parts arrive and are collected (at most 64 parts, 64 KB decompressed in total) |
| `review` | data wait in the preview (at most 2 open per partner and 20 in all, older ones are dropped); answers with `m=1` are fetched on at once (at most 20 follow-ups, 5000 records) and collected into **one** preview |
| `applied` | applied, cursor set → `idle` |

If the connection breaks (or a fetch ends with timeout, NAK, a broken part or range), nothing is applied
automatically and the half answer is lost. **F5 (R66, KOORDINATION 26.12.):** the answers of the fetch that were
complete before (`m=1` follow-ups, each range-checked and signed, gapless since → r1 → r2) stay as a fetch
preview with the cursor up to the `r=` of the last complete one (moved only when the sysop applies it, as
always); audit `sync_kept`. Once the sysop applied it, the next REQ goes on from there as a delta, so a first full
sync that broke off in answer 2 does not meet the partner's full brake (NAK `rate`); a kept preview that is not
applied leaves the cursor where it was, and the next fetch is a full one again (subject to that brake). Without a complete answer the cursor stays as it was.

## 5. Errors, edge cases, limits

### 5.1 Limits

- header line at most 512 bytes;
- value at most 256 characters in the codec; then the field limits of 2.3 apply;
- `DATA`: at most 500 records, also over all parts of one answer; at most 64 parts per answer; at most 64 KB decompressed over all parts together;
  decompression with `decompressobj(max_length)` against decompression bombs;
- `FILE` (case b): at most 5000 records, 256 KB decompressed, 64 KB on the wire;
- every message except `FILE` at most 4 KB on the wire; a part of an answer is at most **2048 B on the line**
  with the PRP frame of OPT 29 counted (head 7 B plus one byte for each 0x8D and 0x8F, `uds1.prp_wire_len` =
  DEV-PRP's `prp_wire_len`; KOORDINATION 2026-12-25). There is no fixed limit for escapes;
- per record each field code counts once, a second one is skipped; a line with more than 32 TAB parts is broken;
- per partner at most one full sync per hour (the deliverer refuses a second full answer within
  `SERVE_FULL_EVERY_S` = 3600 s, `UserDB/sync/session.py`, NAK `rate`); a full fetch that fails (NAK, timeout, link down, send error; also when complete answers of it stay as a preview, F5) does
  not count, nor a full answer that could not be sent. The deliverer keeps its brake in its state file
  (`served_full`), so it outlives a restart; a full answer that was sent but lost on the radio path counts there,
  the fetcher waits up to 1 h. The deliverer's signed `NAK why=rate` carries `w=<seconds>` until the next full
  answer goes (1-3600; R66); the fetcher sends no full REQ before then (`udbsync.link` `peer_full`; its own `next_full` stays as it is) and the window shows
  "other side: full fetch from HH:MM". A `w` outside 1-3600 is ignored, and so is one in an unsigned NAK from a partner with a key (a partner
  without a key sends everything unsigned, its `w` counts like its data); the window shows when the next full fetch goes
  (`udbsync.link` `next_full`). A fetch or an offer that went through clears the old link error;
- case (b): one fetch per call and day, at most 2 at the same time, file at most 64 KB compressed (otherwise cut to the
  newest records, `m=1`, section 7); a stuck `UDB GET` that never ends frees its slot after `RUN_MAX_S` = 1800 s (`UserDB/sync/udb_file.py`);
- new entries at most 500 per sync, only valid AX.25 calls, without rights or access.

### 5.2 Rank rule per field (source, highest first)

`M` sysop here · `U` the station itself · `W` WP · `C` directory or file from case (b) · `F` From: · `R` R: line ·
`B` WP bulletin · `A` APRS · `K` C text · `I` import

0. **The own station is never changed by a partner** (KOORDINATION MUSS, 2026-12-25): records of the own base
   calls, with any SSID, are left out before the preview is built and counted in one audit line
   (`userdb sync_own_dropped`, partner and number of fields) and a security notice once per partner and day.
   `apply()` refuses them as well. The own calls are the central list of the security system (stations, BBS,
   node with its aliases, pipes, converse and every registered area) plus the station configs and the port
   station calls. **Fail closed** (SECURITY>USERDB-32): if an area could not be read or no own call is known, there
   is no preview and no apply (`uds_own_unknown`, audit `userdb sync_own_unknown`); an open preview stays.
1. `M` is never replaced by foreign data.
2. `U` is only replaced by a newer `U`.
3. Otherwise the higher rank wins, then the newer time, then the smaller origin call (deterministic: both sides
   reach the same result). **Time at the resolution of the sync (S3): one minute.** Two values of different
   origins within the same minute are a tie, and the smaller origin call wins; the own station counts with its
   own call (not as empty), so both stations decide the same whatever seconds each one knows. Values of the same
   origin (edits at one station) keep comparing by the second. Also for rule 2 (`U` against a newer `U`).
   **Accepted on purpose (SECURITY>USERDB-29):** the origin travels as `/origin` and a partner can set it freely,
   so a partner can win every tie by naming a small call. A registered partner is trusted that far anyway: the
   rank cap still holds, `M` and the own values (rule 5) stay out of reach, and the sysop sees every value in the
   preview before it is applied.
4. Foreign sources are lowered to the partner's **rank cap** (default `W`; file `C`; a file without known origin
   `I`). A foreign `M` never becomes a local `M`.
4a. An incoming value equal to the one here is no action (`same`), also from a better source (interop B2).
5. An empty value clears only a value of the same origin. A clearing whose origin is the own station is never
   applied from outside (fix f63a0aa0): only we clear our own values.
5a. **Clearing travels (tombstone, decision DEV-Plan-Protokoll 2026-12-22):** when a field is cleared here (sysop
   `M` or the station itself `U`), it keeps its meta with an empty value: source, time of the clearing, origin =
   own call. `export_changes` sends it like any field, value empty. Receivers apply it by rule 5 (only a value of
   that origin) and the rank rules; they keep the tombstone and pass it on. A tombstone is dropped 180 days
   after its time; until then it beats an older value of the same origin, so a cleared value does not come back
   with the next sync. Old stations that do not send tombstones keep working (they only never clear).
   A receiver keeps a tombstone that wins under the rank rules also when its field is already empty (no value to
   clear, nothing shown in the preview): otherwise the clearing would travel only over stations that still had
   the value (decision 2026-12-22, question USERDB>PLAN-PROTOKOLL-3).
6. The home BBS of a local user never changes directly; it goes into the check list.
7. Times more than 10 minutes in the future are set to "now" when taken over (decision DEV-Plan-Protokoll
   2026-12-22; before: one day). A future time would otherwise block every real newer value, a `U` for up to a
   day across the net (rule 2); a station that sends local time as UTC is hours ahead. The stored and passed-on
   time is the corrected one. Times before 2020-01-01 00:00 UTC (1577836800,
   `merge.MIN_TS`) are set to that value when taken over; the codec itself passes every time on.

### 5.3 Error cases

| Case | Behaviour |
|---|---|
| unknown version (`UDS2…`) | drop the whole message, `NAK … why=version`, log WARNING |
| header broken, signature wrong | drop, audit `userdb sync_reject` (`header`, `signature`) – at most one line per partner and reason a minute, with the count; a wrong signature gets **no** NAK (no oracle); the receiver shows it as link error in the window (`signature`), the fetching side ends after 120 s with "no answer – check the key or the partner entry on the other side" |
| body does not decompress or is too large | drop, nothing applied (`inflate`, `dictionary`, `size`) |
| too many records, `n=` does not match, body on REQ/SUM/NAK | drop (`records`, `count`, `body`) |
| single line broken (call format, invalid value) | skip only this line or field, count it; the rest applies |
| part missing, out of order, other sender or other `r=` | abort (`part`), the half answer is lost; complete answers before it stay as a preview up to their `r=` (F5), else the cursor is unchanged |
| `r=<to>` out of `c` … `c + 100 000` of our REQ (3.1) | abort (`range`), nothing applied; complete answers before it stay as a preview up to their `r=` (F5), else the cursor is unchanged |
| REQ or offer with a base-ts more than ±86 400 s from our clock (5.3a) | drop, `NAK … why=stale` |
| the same REQ or offer again within the window (5.3a) | drop, `NAK … why=replay` |
| file in case (b): header call ≠ call of the connection | refuse |
| offer sent, but its mark (cursor) could not be saved | the offer counts as sent; the window shows the warning `uds_offer_unsaved` (`session.py` `E_OFFER_UNSAVED`); the next offer sends the data again |

### 5.3a Freshness and replay (KOORDINATION 2026-12-25)

- Window **±86 400 s** around the receiver's clock (`FRESH_S`), for `REQ` and for unasked `DATA` (offers). The
  edge itself is still fresh. Outside: `NAK … why=stale` – the sysop sees that the partner's clock is wrong.
  Answers to our own `REQ` are bound to it by state and `r=` and are not checked against the window.
- **Replay** is the same message once more within the window: same partner, same bytes (with a key that includes
  the signature; the hash of the whole message is the id). Answer `NAK … why=replay`, nothing is done. The hub
  remembers the ids for twice the window, at most 4096 (the oldest go first).
- Both are refused before anything is served or collected; the audit line is throttled as for every refusal
  (one per partner and reason a minute, with the count).
- A wrong signature still gets no NAK (no oracle).

## 6. Security

- **No encryption** (amateur radio). The signature only proves authenticity.
- **HMAC:**
  - HMAC-SHA256, truncated to 8 bytes, sent as 11 characters base64url without padding in `s=` (S3; the same 8
    bytes as the 16 hex characters of S1, only shorter on the wire). One signature per message or part.
  - Signed are the header line **without** ` s=…`, then LF, then the body **as transmitted** (i.e. compressed).
  - Key per partner (3.2a), stored in a file of its own, `data/UserDB_sync_keys.json`, mode 0600, written
    atomically: `{"v":1,"partners":{"<CALL>":{"cap":"W","enabled":true,"key":"<hex>","key_expected":true}}}`.
    A change is written to a copy first and taken over only when the file is written. A file that does not load
    is moved aside as `UserDB_sync_keys.json.broken-<ts>` (the old keys stay for the sysop); until a key is set
    again, partners registered after it expect one ("an error never means allowed"). "Does not load" also means
    valid JSON of a wrong form: no object, `partners` no object, a bad call, a missing field or one of a wrong type,
    more than 200 partners - nothing of such a file is taken, nothing is made anew without the sysop, the window
    shows the note. On load (POSIX) the file and its `.broken` copy are set to mode 0600, with a warning if they
    were open to others or the mode cannot be set (SECURITY>KOORDINATION-356). A broken `UserDB_sync.json`
    (cursors) is kept aside as `.broken-<ts>` too; cursors then start at 0. If the cursor file cannot be written
    after an apply or an offer, the data stays applied or sent and the audit line is written; the window says
    "applied, the sync position not saved" (`uds_cursor_unsaved`).
- If the receiver has a key for the partner, the signature is mandatory: missing or wrong → drop (`signature`).
  Without a key (PRP, the session is already logged in) it is optional. Files from case (b) are unsigned and
  therefore get rank cap `C`.
- Cursor file `data/UserDB_sync.json`, mode 0600: `{"v":1,"partners":{"<CALL>":{"cursor":<rev>,"last_full":<ts>}}}`.
  A broken or missing file means cursor 0 (the next sync is a full one; harmless). The keys are not there (E1).
- **Rights:**
  - case (a): PRP login as sysop, PRP right `userdb_sync` (level admin), partner registered;
  - case (b), `UDB GET`: function right `udb_get`, like every function right admin with `needs_login`, **no
    level by default** – the sysop gives it to whom he wants (KOORDINATION 2026-12-25; before: "extended by
    default", no longer valid). The switch in the BBS settings is off by default (E8). `UDB PRIVAT` may be used
    by anyone whose call is proven; an objection (ON) is written to the user DB at once – if that fails the
    user gets an error line and the objection is not reported as kept (SECURITY-334 SOLL 2). Not proven: a
    Telnet guest and a Telnet login with access "call only" (no password), also behind a local link, unless the
    BBS password login passed. `UDB PRIVAT OFF` only after the BBS login and only if a BBS password is stored
    for the call (handbook; E12.76, R83 – before, OFF without a stored password was allowed unchecked).
- **Never sent:** passwords and hashes, rights, lock, Telnet/GUI/web access, PRP options, AXIP, system profile, station type `SYSOP`;
  private notes, own C text, statistics, source and time as fields of their own (they only travel as `@…`).
  The receiver checks the field list itself and does not trust the sender.
- **Case (b), privacy:** only fields whose source is the person (`U`), the sysop (`M`) or WP (`W`); never e-mail or
  info (E6: not in S3), never the station type `SYSOP`. Anyone can object with `UDB PRIVAT` (local field
  `udb_private`, never in a file again). Every fetch is logged. `UDB GET` is off by default; the switch is in the
  BBS settings (E8). One fetch per call and UTC day, at most two at the same time; a file is at most 5000 records
  and 64 KB on the wire, the newest kept (`m=1` when cut).
- Text from the network is cleaned (printable, one line, length) and never logged unfiltered.

## 7. Versions and backward compatibility

- The format version is the word `UDS1`; new fields and parameters are appended, unknown ones are ignored.
- OPT 29 is only sent if the peer, per handshake, has at least version `PRP_VER_USERDB_SYNC` (value set by the
  coordination with the version that takes S3e, E7). Older PoPT versions get nothing.
- S3 changed the header of `UDS1` (base-ts base 36, `s=` base64url, `r=<to>`, `c=`, `z=<method>`, no `p=1/1` and
  `n=`). Nothing of S1 was ever sent over the air (there was no transport), so the word stays `UDS1`; an S1
  header (decimal base-ts, hex signature) is refused as broken (`header`).
- `z=3` (2.4) only from `PRP_VER_UDS1_Z3` on: an older partner never gets it and is answered with `z=1`/`z=2`
  as before. An unexpected `z=3` (gate set too low) would not come back as `NAK why=dictionary`: `z=3` goes out
  signed only, and an older PoPT refuses it as `signature` without a NAK (measured with R66, R67 hunt), so the
  fallback of 2.4 does not reach it; the gate alone protects it.
- Data model: an older PoPT loads a user database with source and time without error and keeps all values; when
  saving it only loses source and time. The new version records them again at the next start. Before the first
  migration a one-time backup `UserDB.json.v1.bak` is written.

## 8. Compatibility with FBB, TNN and BPQ

- UDS1 is PoPT-own. FBB, TNN and BPQ do not know it.
- For foreign BBS there is `UDB GET WP`: the same selection as WP lines, following the FBB WP convention. The exact
  line format comes from DEV-BBS (shared formatter). It holds only name, postcode, QTH and home BBS, without source
  and time, uncompressed.
- Tested peers: none yet.

## 9. Examples

Header and two records before compression (TAB shown as `→`):

```
UDS1 DATA MD2BBB tqhdog r=43 z=1 s=t_cTkRG4eXI
MD2ABC→@-8cU→NErika→QMusterstadt→H@MD1BBS.#XX.YYY.DEU.EU→SPoPT-2.127.24
MD3XYZ→@7lR/MD1BBS→H@MD1BBS.#XX.YYY.DEU.EU→@-7oU/MD3XYZ→QNeustadt
```

- `tqhdog` is 1798000000 in base 36; the base minute is ⌊1798000000 / 60⌋.
- Line 1: all fields come from the station itself (`U`); `-8c` = −(8·36 + 12) = −300 minutes, i.e. base − 5 h.
- Line 2: MD1BBS learned the home BBS from an R: line; `7l` = +273 minutes from the `@` before, i.e. base − 27
  minutes. MD3XYZ gave its QTH itself: `-7o` = −276 minutes from there, i.e. base − 303 minutes.

Request and end:

```
UDS1 REQ MD1AAA tqhdog c=40 s=…             (41 bytes with signature)
UDS1 DATA MD2BBB tqhdog r=40 s=…            (nothing new: 42 bytes with signature)
UDS1 NAK MD2BBB tqhdog why=not-partner      (refusal)
```

**Byte budgets** (R66, KOORDINATION 188: "nothing new" grows with the digits of cursor and rev - 91 B at rev 10^4, 95 B at 10^6, 101 B at 2^31 - 1; the budget is the fixed part plus the digits; S3, KOORDINATION>USERDB-82; REQ plus answer, signed, without the PRP frame; constants in
`tests/uds1_budget.py`, checked by `tests/test_userdb_sync_budget.py` with invented values of realistic size:
first names, town names, 2–3 letter suffixes, times over 30 days). Seconds at about 50 bytes/s effective on
1200 Bd. "On the line": with the PRP frame of OPT 29 – 7 bytes plus one for each escaped byte
(`prp.prp_userdb_sync.prp_wire_len`); a frame is at most 2048 bytes on the line (3.1a).

| Case | Budget | Measured S3 | On the line: budget / measured | Time | S1 format |
|---|---|---|---|---|---|
| nothing new | ≤ 81 B + digits of `c=` and `r=` (≤ 90 B up to rev 9 999; aim 80) | 83 B (rev < 10) | ≤ 95 B + digits / 97 B | about 2 s | 111 B |
| 1 field of 1 entry | ≤ 115 B | 106 B | ≤ 130 B / 120 B | about 2.4 s | 135 B |
| 100 entries × 2 fields, one part | ≤ 1200 B (aim < 1160) | 1157 B | ≤ 1250 B / 1183 B | about 24 s | 1365 B |
| 500 entries × 2 fields | ≤ 5000 B (aim < 4974) | 4979 B in 3 parts | ≤ 5300 B / 5044 B | about 100 s | 5942 B |

"S1 format": the same data in the S1 header and seconds (5bb5e1352). Time from the bytes on the line.
500 × 2 (KOORDINATION 2026-12-25): **every part is compressed on its own** and can be decoded alone. That is
more robust on loss or abort than a dictionary over several parts; the about 10 % more (as one piece it would
be about 4.3 KB) are accepted. 4979 B instead of 4974 B since the parts are cut by line length.

## 10. References

- `prp.md` (PRP frame, OPT values, login)
- `foreign_protocols_file_transfer.md` (DIDADIT, AutoBIN)
- `DEV-UserDB/berichte/BERICHT_USERDB_ANALYSE.md` §5–§6 and `SKIZZE_USERDB_SYNC.md` (planning, not in the repository)

## Appendix A. Measurement z=3 (Anhang Messung, R67)

Built code (`UserDB/sync/uds1.py`, `DICTS[3]`), one DATA answer signed, bytes on the line (`prp_wire_len`:
header, signature, PRP frame and escapes). Test data generic and on purpose not from the dictionary lists
(names partly in it, places composed of other parts, calls `MD<n>xxx`), 2 fields per record, newest first.
Encoder time = `encode_parts` for the whole answer, mean of 3, on pi1 (Raspberry Pi, aarch64) and on the
development PC (x86_64).

| Records x 2 fields | before (raw, z=1, z=2) | after (with z=3) | change | pi1 encode before / after | PC before / after |
|---|---|---|---|---|---|
| 1 | 90 B | 90 B | ±0 (here raw was shortest) | <1 ms / <1 ms | <1 ms / <1 ms |
| 10 | 335 B | 309 B | -7.8 % | 2 ms / 3 ms | 2 ms / 2 ms |
| 50 | 1048 B | 997 B | -4.9 % | 12 ms / 13 ms | 7 ms / 9 ms |
| 500 (5 parts) | 9245 B | 8890 B | -3.8 % | 178 ms / 196 ms | 131 ms / 136 ms |

"Nothing new" carries no body: unchanged (no new header parameter). Decoding is not slower. The encoder tries
one method more per part: about +10 % time on the Pi for a full answer, well below the seconds the answer
takes on the air (8890 B at 1200 Bd = about 3 min).


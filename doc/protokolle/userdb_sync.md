# PoPT user database sync (UDS1)

| | |
|---|---|
| Status | **draft – protocol not built yet.** Only the data model (source and time per field) exists. Places marked **(not final)** are fixed when the codec is built; the final version comes before that merge. The PRP part (3.1, 3.2, 4) is still to be agreed with DEV-PRP. Content DEV-UserDB (USERDB>DOKU-1), text DEV-Doku |
| Version | format version 1, in the first word `UDS1` of every message – document 2026-12-22 (data model `feature/userdb` 823d9666 + 45a2fbba, reviewed by DEV-Security) |
| Owner | DEV-UserDB (format, rank rule); DEV-PRP (PRP transport, OPT 29); DEV-CLI and DEV-FileTransfer (`UDB GET`) |
| Code | built: `UserDB/userdb_meta.py`, `UserDB/UserDBmain.py` (source and time per field, rank rule, `update()`, `rev`, `changed_since()`). Planned (not final): `UserDB/sync/uds1.py` (codec, signature, limits), `data/UserDB_sync.json` (cursor per partner, preview, check list, keys), PRP function `userdb_sync` OPT 29 in `prp/`, file path `UDB GET` in `cli/` and `ax25/ax25_ft/` |
| Layer | (a) inside PRP frames (OPT 29) on an existing connection; (b) a file sent with DIDADIT or AutoBIN on an existing connection. No own PID, no own port |
| Tests | built: `tests/test_userdb_model_v2.py` (data model). Codec, PRP and file path: none yet |

## Kurzfassung (Deutsch)

UDS1 gleicht die **öffentlichen** Daten der User-DB zwischen PoPT-Stationen ab: Name, QTH, Locator, PLZ, Land,
Heimat-BBS, Web, Stationstyp und Software. Übertragen werden nur Änderungen seit dem letzten Abgleich, komprimiert,
ausgelegt für 1200 Bd. Jedes Feld trägt Quelle und Zeit; der Empfänger entscheidet je Feld nach einer festen
Rangregel und übernimmt erst nach einer Vorschau. Zwei Wege: (a) Sysop mit Sysop über PRP (holen, anbieten oder
beides), (b) ein Nutzer holt mit `UDB GET` eine UDS1-Datei von einer PoPT-BBS (DIDADIT oder AutoBIN). Passwörter,
Rechte und Zugänge gehen nie über UDS1; gelöscht wird nichts. Keine Verschlüsselung, nur eine HMAC-Signatur zur
Echtheitsprüfung. **Entwurf: gebaut ist erst das Datenmodell.**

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
UDS1 <kind> <from> <base-ts> <parameters …> [s=<signature>]
```

| Part | Content |
|---|---|
| `UDS1` | format identifier and version. A receiver that does not know the version drops the whole message (section 7) |
| `<kind>` | `DATA` (records), `REQ` (request), `SUM` (checksums), `FILE` (file for case b), `NAK` (refusal) (not final) |
| `<from>` | call of the sender (base call, upper case) |
| `<base-ts>` | reference time, Unix seconds UTC, decimal; times in the records are relative to it |
| parameters | `r=<from>-<to>` (rev range of the sender), `n=<count>`, `f=<field codes>` (fields present), `z=1` (body compressed), `k=<dictionary id>`, `since=<rev>` (with REQ), `call=<CALL>` (single query) |
| `s=` | signature (section 6), always the last parameter |

Unknown parameters are ignored.

### 2.2 Body: one line per record

```
<CALL> TAB @<time36><source>[^<hops>][/<origin>] TAB <K><value> TAB <K><value> … [TAB @<meta> TAB <K><value> …] LF
```

- `@…` sets the metadata for the **following** fields of the line:
  - `<time36>`: seconds relative to `base-ts`, base 36, negative with a leading `-` (not final);
  - `<source>`: rank letter (5.2);
  - `^<hops>`: number of hand-overs, default 0;
  - `/<origin>`: call of the station that recorded the value; default is the sender.
- Another `@…` in the same line switches the metadata.
- Values never contain TAB, CR or LF; they are cleaned when recorded.
- `<K>` without a value means: the originator cleared the field.

### 2.3 Field codes (fixed; extended only by appending)

| K | Field | Limit / check on receipt |
|---|---|---|
| `N` | name | ≤ 20 characters, printable (longer is cut) |
| `Q` | QTH | ≤ 40, cut |
| `L` | locator | Maidenhead 4/6/8/10 characters, otherwise refused |
| `Z` | postcode | ≤ 10, cut |
| `D` | country | ≤ 30, cut |
| `H` | home BBS | ≤ 64, **too long = refused**, not cut; upper case; a leading `@…` means the call of the record before |
| `W` | web | ≤ 80, only `http://` or `https://`, too long = refused |
| `T` | station type | from PoPT's fixed type list |
| `S` | software | ≤ 30, cut |
| `G` | last seen (day) | planned, display only (not final) |
| `E` / `I` | e-mail / info | only if the partner released it; never by default, never in case (b) |

Unknown codes are ignored.

### 2.4 Compression

- `z=1`: the body (everything after the header line) is raw deflate (zlib, `wbits=-15`). With `k=<id>` a fixed
  preset dictionary is added (frequent patterns such as `TBBS`, `.DEU.EU`, `@`, `.#`). The content of dictionary 1
  is not final.
- Compressed only if it saves at least 16 bytes.
- Inside a PRP frame there is no second compression (`compress=False`).
- The receiver decompresses with a size limit (5.1).

### 2.5 File (case b)

A file `<BBS>_udb_<YYMMDD>.uds` has the header `UDS1 FILE …` and a body as in 2.2. It is not signed, because
there is no shared key.

## 3. Procedures

### 3.1 Case (a), PRP, fetch

```
A (fetches)                                B (delivers)
PRP login as sysop, both have OPT 29
UDS1 REQ MD1AAA <ts> since=<cursor> s=…   →
                                           ← UDS1 DATA MD2BBB <ts> r=<cursor+1>-<to> n=… z=1 s=…  (part 1)
                                           ← … further parts, each ≤ 2 KB
                                           ← UDS1 DATA … n=0 (end, not final)
A checks, shows the preview, the sysop selects, A applies, A sets cursor = to
```

- Repeating is harmless (idempotent): the same records change nothing twice under the rank rule.
- The **receiver** keeps the cursor per partner. There is no ACK ping-pong.

### 3.2 Case (a), offer

A sends `UDS1 DATA …` unasked.

- B applies nothing by itself; the data go into its preview ("offer from MD1AAA").
- B accepts offers only from registered partners; otherwise it answers `NAK` with reason `not-partner` (not final).
- "Both" means fetch and offer one after the other.

### 3.3 Case (b), file

```
User:            UDB GET [since YYMMDD] [WP]
BBS:             checks switch, right UDB, daily limit → builds UDS1 FILE in memory → DIDADIT (if announced), else AutoBIN
User's PoPT:     recognises "UDS1 FILE" → preview → apply with rank cap C
```

### 3.4 Single query and checksums

- `UDS1 REQ … call=<CALL>` returns the public record of one call (about 60–100 bytes).
- `UDS1 SUM <from> <64 × CRC16 hex>`: checksums over 64 buckets of calls. The answer holds only the buckets that
  differ. This finds slow drift; default weekly (not final).

## 4. States (per partner, at the receiver)

| State | Meaning |
|---|---|
| `idle` | no sync running |
| `requested` | REQ sent, waiting for DATA (timeout 120 s without a part → abort, cursor unchanged; not final) |
| `receiving` | parts arrive and are collected (at most 64 KB decompressed) |
| `review` | data wait in the preview (at most 2 open per partner, older ones are dropped) |
| `applied` | applied, cursor set → `idle` |

If the connection breaks, nothing is applied; the next REQ starts at the old cursor.

## 5. Errors, edge cases, limits

### 5.1 Limits

- per message at most 500 records and 64 KB decompressed; decompression with `decompressobj(max_length)` against
  decompression bombs;
- parts at most 2 KB;
- per partner at most one full sync per hour;
- case (b): one fetch per call and day, at most 2 at the same time, file at most 64 KB compressed (otherwise delta
  only);
- new entries at most 500 per sync, only valid AX.25 calls, without rights or access.

### 5.2 Rank rule per field (source, highest first)

`M` sysop here · `U` the station itself · `W` WP · `C` directory or file from case (b) · `F` From: · `R` R: line ·
`B` WP bulletin · `A` APRS · `K` C text · `I` import

1. `M` is never replaced by foreign data.
2. `U` is only replaced by a newer `U`.
3. Otherwise the higher rank wins, then the newer time, then the smaller origin call (deterministic: both sides
   reach the same result).
4. Foreign sources are lowered to the partner's **rank cap** (default `W`; file `C`; a file without known origin
   `I`). A foreign `M` never becomes a local `M`.
5. An empty value clears only a value of the same origin.
6. The home BBS of a local user never changes directly; it goes into the check list.
7. Times more than one day in the future are set to "now".

### 5.3 Error cases

| Case | Behaviour |
|---|---|
| unknown version (`UDS2…`) | drop the whole message, `NAK version` (not final), log WARNING |
| header broken, signature wrong | drop, security event `userdb_sync_reject` |
| body does not decompress or is too large | drop, nothing applied |
| single line broken (call format, invalid value) | skip only this line or field, count it; the rest applies |
| part missing or out of order | abort, cursor unchanged; the next REQ fetches everything from the old cursor |
| file in case (b): header call ≠ call of the connection | refuse |

## 6. Security

- **No encryption** (amateur radio). The signature only proves authenticity.
- **HMAC:**
  - HMAC-SHA256, truncated to 8 bytes, sent as 16 hex characters in `s=`.
  - Signed are the header line **without** ` s=…`, then LF, then the body **as transmitted** (i.e. compressed)
    (not final).
  - Key per partner, entered by the sysop, stored in `data/UserDB_sync.json` with file mode 0600 (to be agreed
    with DEV-Security; not final).
- The signature is mandatory on the mail path. In PRP it is optional, because the session is already logged in.
  Files from case (b) are unsigned and therefore get rank cap `C`.
- **Rights:**
  - case (a): PRP login as sysop, PRP right `userdb_sync` (level admin), partner registered;
  - case (b): CLI right `UDB` (levels extended and admin, not guests); switch off by default.
- **Never sent:** passwords and hashes, rights, lock, Telnet/GUI/web access, PRP options, AXIP, system profile;
  private notes, own C text, statistics, source and time as fields of their own (they only travel as `@…`).
  The receiver checks the field list itself and does not trust the sender.
- **Case (b), privacy:** only entries with data from the person, the sysop or WP. Anyone can object with
  `UDB PRIVAT`. Every fetch is logged.
- Text from the network is cleaned (printable, one line, length) and never logged unfiltered.

## 7. Versions and backward compatibility

- The format version is the word `UDS1`; new fields and parameters are appended, unknown ones are ignored.
- OPT 29 is only sent if the peer, per handshake, has at least version `PRP_VER_USERDB_SYNC` (value set by the
  coordination; not final). Older PoPT versions get nothing.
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
UDS1 DATA MD2BBB 1798000000 r=41-43 n=2 f=NQLHTS z=1 k=1 s=3f9a0c1d2e4b5a60
MD2ABC→@dw0U→NErika→QMusterstadt→LJO50AB→H@MD1BBS.#XX.YYY.DEU.EU→TSYSOP→SPoPT-2.127.24
MD3XYZ→@1a0R/MD1BBS→H@MD1BBS.#XX.YYY.DEU.EU→@e10U/MD3XYZ→QNeustadt
```

- Line 1: all fields come from the station itself (`U`); time `dw0` in base 36 = 13·1296 + 32·36 + 0 = 18 000 s,
  i.e. base + 5 h.
- Line 2: MD1BBS learned the home BBS from an R: line (`R`, time base + 1656 s); MD3XYZ gave its QTH itself
  (`U`, base + 18 180 s).
- Sizes (measured on the draft): a full record about 98 bytes raw, about 73 bytes with dictionary; a single QTH
  change about 25 bytes; header about 60 bytes plus 18 bytes signature.

Request and end:

```
UDS1 REQ MD1AAA 1798003600 since=40 s=…
UDS1 DATA MD2BBB 1798003600 r=44-44 n=0 s=…        (nothing new / end; not final)
```

Byte budget (1200 Bd, about 50 bytes/s effective):

| Action | Payload | Time |
|---|---|---|
| delta, 10 changes | about 350 bytes | about 7 s |
| delta, 50 changes | about 1.2 KB | about 25 s |
| first sync, about 480 entries | about 8.4 KB | about 3 min, in parts |
| file case (b), same size | about 8.5 KB plus transfer framing | about 3 min |
| the same as WP text | about 30 KB | about 10 min |

## 10. References

- `prp.md` (PRP frame, OPT values, login)
- `foreign_protocols_file_transfer.md` (DIDADIT, AutoBIN)
- `DEV-UserDB/berichte/BERICHT_USERDB_ANALYSE.md` §5–§6 and `SKIZZE_USERDB_SYNC.md` (planning, not in the repository)

# User DB sync (UDS1) – test interface for the hub

Asked for by KOORDINATION on 2026-12-25 for the independent tests of DEV-Testwache and DEV-PRP. It is the helper
module **`tests/uds1_hub_link.py`** (pattern of `tests/prp_uds1_link.py`). It uses the real hub
(`UserDB/sync/session.py`), the real partner file and cursor file, and no PRP: two stations are wired back to
back. The spec itself is `userdb_sync.md`; this file only names the functions.

Only invented calls (`MD<n>xxx`) and keys made up by the test; no user data.

## Setup

The test loads the `USER_DB` singleton first (`import UserDB.UserDBmain, userdb_boot`) and switches to a temp
data directory (`cfg_tmpdir.TmpDataDirMixin`), as `tests/test_userdb_sync_s3.py` does.

| Name | What it does |
|---|---|
| `Clock(t=1798000000.0)` | the hub clock; `clock.t` moves only when the test sets it (freshness 5.3a, timeouts, rates) |
| `Station(tmp, name, call, clock, db=None)` | one station: its own `UserDB` (or `db`), partner file `<tmp>/<name>_keys.json`, cursor file `<tmp>/<name>_sync.json`, hub with `own_calls = [call]`; `out` = every message it sent, `audit` = its audit lines |
| `wire(a, b, drop=None, mangle=None, sysop_ok=True)` | links a and b: what one sends reaches the other at once. `drop(src, i, data)` → True drops a message, `mangle(src, i, data)` changes it on the way; `sysop_ok` is the PRP sysop login of the receiver |

## Station methods

| Method | Returns |
|---|---|
| `add_partner(call, key=None, cap='W')` | registers a partner, with an HMAC key (32–64 hex) or without; the call as normalized |
| `fetch(call, full=False)` | `''` = REQ sent (the answer comes over the wire at once), else an error key (`session.E_*`) |
| `offer(call)` | `''` = offer sent, else an error key |
| `previews()` | the open previews: list of `{id, partner, kind, n, summary, skipped, ts}` |
| `preview_items(id)` | the field items of one preview (`merge.Item`: call, key, value, ts, src, origin, hops, old value, old source, action, new entry); `[]` if gone |
| `apply(id, selected=None)` | `(error key or '', fields changed)`; `selected`: item indexes, `None` = all |
| `cursor(call)` | the cursor of the partner (rev of the partner up to which everything is applied) |
| `rejects()` | the audit lines of refused messages: list of `{call, why, n, by}` |

Direct access stays possible: `station.hub` (`SyncHub`), `station.db`, `station.partners`, `station.state`.

## Example

```python
clock = Clock()
a = Station(tmp, 'a', 'MD1AAA', clock)
b = Station(tmp, 'b', 'MD2BBB', clock)
a.add_partner('MD2BBB', key=KEY)
b.add_partner('MD1AAA', key=KEY)
wire(a, b)
assert a.fetch('MD2BBB', full=True) == ''
(rev,) = a.previews()
a.apply(rev['id'])
assert a.cursor('MD2BBB') > 0
```

Notes:
- The same REQ or offer twice in one clock second is a replay (5.3a): move `clock.t` between two calls.
- A full fetch is served once per `session.SERVE_FULL_EVERY_S` per partner; deltas are not limited.
- Raw messages: `uds1.encode(...)` and `station.hub.on_payload(partner, data, sysop_ok)`.

## PRIO 122 (bbs_netx.md 2.5, 3.7, 3.8) – names for blind tests (KOORDINATION>USERDB-96)

Built (S1, S2) – stable names:

| What | Name / signature |
|---|---|
| UDB GET port rule | `UserDB.sync.get_path.udb_get_allowed(conn) -> bool`, `port_kind(conn) -> str` (`'TELNET'`, `'AXIP'`, `'AXIP-VIA'`, `'NETROM'`, another type or `''`), `REFUSED` = `'UDB GET: only over Telnet or AXIP'`; the CLI answers with it in `CliCmdUserDB._udb_file_cmd('GET', args)` before `ft_udb.fetch` |
| UDB GET switch | facade `udbsync.get_enabled_set(on: bool)` (admin, local only); `udbsync.status` → `udb_get_enabled`; config key `bbs_main.udb_get_enabled` (a runtime field of `bbs_cfg_check.merge_runtime`) |
| Field A, sender opt-in | facade `udbsync.axip_publish_set(call, addr)` – `call` an own call, `addr` `host:port`, `''` takes it back (= the switch `udb_publish_axip` of the spec: set = on); query `udbsync.axip_publish` → `{own: [...], published: {call: addr}}`. Directly: `db.update(<own call>, {'axip_reported': addr}, 'M', create=True)` |
| Field A, checks | `UserDB.sync.axip_pub.check(value) -> 'host:port' or None`, `takes(record_call, sender, origin, hops) -> bool`; stored under `axip_reported` (entry attribute `AXIP_reported`), both match `leaks.ADDR_KEY`; `udb_meta.NOT_RELAYED` |
| Field A, export | `merge.export_delta(db, since, own_calls=[...])` sends A only in records of `own_calls` with origin `''`; without `own_calls`, never |

Planned (S3a, S4, WP) – names fixed now, so tests can be written beside the build:

| What | Name / signature |
|---|---|
| Rule I | `UserDB.sync.infra.Sources(partners=(), netrom_neighbours=(), own_path_digis=(), sysop_types={}, aprs=None, user_logins=())` and `infra_kind(call, sources) -> 'BBS' / 'NODE' / 'DIGI' / 'IGATE' / 'APRS-DIGI' / None`; never for `SYSOP`, own calls or users (`user_logins`) |
| G | `infra.last_heard(call, sources, mh_days: dict) -> 'YYMMDD' or ''`; `export_delta` writes `G` only when `infra_kind` is not None |
| APRS counters (S3b, after S4) | `infra.AprsSeen.note(role, call, source_call, day)`, `.counts(role, call) -> (sources, days)`; thresholds `AprsSeen.MIN_SOURCES = 3`, `MIN_DAYS = 2` |
| UDS1 by mail | `UserDB.sync.mail.build_part(hub, partner, since) -> bytes` (one UDS1 DATA message, uncompressed, ≤ 6 KiB, signed with the partner key if set); `mail.take_part(hub, partner, data: bytes) -> review id or error key` |
| Rank of mail parts | signed: the partner's cap (`merge.effective_cap`, default `W`); unsigned: `C` (`merge.FILE_CAP`) |
| Without preview | partner flag `apply_mail_direct` (`udbsync.partner_set(..., apply_mail_direct=False)`), default off; then `take_part` applies at once and returns the review id of the applied items |
| WP lines out (3.8) | `UserDB.sync.wp_rows.rows(db, own_bbs, since_ts, limit=100) -> (lines, cursor)`; one line `On <yymmdd> <CALL>/U @ <home H> zip <zip|?> <name|?> <qth|?>`, only users whose home BBS is `own_bbs`, only fields of source `U`/`M`, name ≤ 12, QTH ≤ 30, 7-bit; cursor `wp_sent` per partner kept by DEV-BBS |
| WP in, rank (KOORDINATION>USERDB-97) | WP as PN from a forward partner: source `W`; WP from a bulletin: source `B` (lower: never over `U`/`M` and never over a PN-WP value) |

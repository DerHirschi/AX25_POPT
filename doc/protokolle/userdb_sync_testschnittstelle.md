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

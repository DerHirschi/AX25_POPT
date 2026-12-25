# Mail footer – test interface (PRIO 90)

Fixed by KOORDINATION on 2026-12-25 for the independent tests of DEV-Testwache
(`tests/test_proto_bbs_mail_footer.py`). DEV-BBS builds against it in R64. The spec itself
(`bbs_mail_fusszeile.md`) stays as it is; this file only names the functions.

## bbs/bbs_mail_footer.py

A pure module: no Tk, no network, no `POPT_CFG`. It reads nothing by itself.

| Function | Returns |
|---|---|
| `add_footer(body, *, cfg, ver, cs, feats, auto=False, kind, typ)` | the body with exactly one block at the end (spec 2.1, 3.3) |
| `strip_footer(body)` | the body without its last block (spec 3.3) |
| `parse_footer(body)` | `{v, sw, cs, f, a}`, only the valid fields (spec 2.2, 3.4), or `None` |
| `check_extra(text)` | the text, or `''` if it is invalid (spec 6.4) |

Parameters of `add_footer`:
- `cfg`: the `pms_footer` dict (6.1).
- `ver`: the VER string.
- `cs`: the digit of spec 2.2, as an int.
- `feats`: the built features, a string or an iterable of letters.
- `kind`: `'user'` or `'auto'`.
- `typ`: `'P'` or `'B'`.

Behaviour of `add_footer`:
- No block when `cfg.on` is off, when `typ == 'B'` and `bl` is off, or when `kind == 'auto'` and `auto` is off.
- `ver` of a wrong form: the body comes back unchanged, with an ERROR line (5.1).
- `a=1` is written for `kind == 'auto'` (or `auto=True`).

## cfg/pms_footer_cfg.py

Built like `cfg/pms_compose_cfg.py`:
- `default_config()`: the factory values of 6.1.
- `normalize(cfg)`: a complete dict. Broken values give the factory values; a broken `extra` gives `''`.

## UserDB/userdb_mail_hint.py

`store_mail_hint(userdb, bbs_call, hint: dict, now)`:
- Stores into the field `mail_hint` of an existing entry: `{sw, f, cs, a, ts, src: 'mail'}`.
- Never makes a new entry.
- Write brake: at most 1 write per BBS and hour.
- The return value is truthy if the hint was stored.

The tests skip (`skipUnless`) as long as a module or function is missing. Path tests (T1, T2, T9, T10, T12 at
the BBS, T14–T16) follow once the calls exist in `bbs_main`. T13 goes to DEV-TestBBS.

## Receiver at the BBS (R64, for T12a)

Added by DEV-BBS on 2026-12-25 (KOORDINATION). Decision KOORDINATION on BBS>KOORDINATION-300: a hint comes only
from a mail that its own sender BBS delivered directly as the connected, authenticated forward partner. Nothing
comes over several hops, so the source cannot be forged.

### `BBS.note_rx_footer(msg, partner='')` (bbs/bbs_main.py)

Called by the forward receive after the mail is stored (`BBSConnection._after_rx_stored`, partner =
`_dest_bbs_call`). The passive forward and local delivery do not call it.

`msg` is a dict as the forward receive stores it in the BBS DB. Only these keys are read:

| Key | Value | Rule |
|---|---|---|
| `msg` | body, `bytes` (as stored: lines end with LF) or `str` | the footer at its very end (CR, LF or CRLF) |
| `sender_bbs` | `'MD2BBS.#HH.DEU.EU'` (H address or bare call) | base call without SSID; must equal `partner` |
| `message_type` | `'B'` or `'P'` | other types: nothing |
| `recipient_bbs` | `'DL'`, `'MD1BBS.#HH.DEU.EU'`, `''` | for `P` only: empty or the own BBS call (else a PN in transit: nothing) |
| `hold`, `flag` | optional; `hold` true or `flag == 'H'` | a held mail: nothing |

- `partner`: the call of the forward partner, SSID allowed (`'MD2BBS-1'`). Empty or `None`: nothing is read.
- Nothing is read for an own mail either: `sender_bbs` equal to `_pms_cfg['user']`.
- Return value: `True` if a hint was stored, else `False`. It never raises; an error gives one throttled WARNING
  in the log `BBS`.
- The hint is stored under the base call of `partner` by `store_mail_hint(self.get_userDB(), partner, hint,
  time.time())`.

**User DB:** comes from `BBS.get_userDB()`, which normally is `self._port_handler.get_userDB()`. A test sets the
method on its object, without a port handler:

```python
from bbs.bbs_main import BBS
from bbs import bbs_mail_footer as mf

b = BBS.__new__(BBS)                       # no __init__: no DB, no ports
b._logTag, b._pms_cfg = 'T: ', {'user': 'MD1BBS'}
b.get_userDB = lambda: udb                 # e.g. UserDB() in a TmpDataDirMixin test, with an entry MD2BBS
cfg = {'on': True, 'full_version': True, 'machine': True, 'bl': True, 'auto': True, 'extra': ''}
body = mf.add_footer('Hi', cfg=cfg, ver='2.127.80', cs=4, feats='7N', kind='user', typ='B')
msg = {'message_type': 'B', 'sender_bbs': 'MD2BBS.#HH.DEU.EU', 'recipient_bbs': 'DL',
       'msg': body.replace('\r', '\n').encode('ascii')}
assert b.note_rx_footer(msg, 'MD2BBS') is True        # stored
assert b.note_rx_footer(msg, 'MD3BBS') is False       # brought by another partner: forged @BBS, never read
```

The write brake (1 per BBS and hour) is kept per user DB object. A new `UserDB()` starts without a brake. Within
one object, `UserDB.userdb_mail_hint.reset()` clears all brakes.

### `mail_hint_of(ent)` (UserDB/userdb_mail_hint.py)

- `ent` is a user DB entry, or any object.
- Returns its `mail_hint`, checked again like a new hint: `{sw, f, cs, a, ts, src: 'mail'}`. It returns `{}`
  when there is none or when it is broken (not a dict, `src` not `'mail'`, `sw`/`cs` invalid, `ts` not finite).
- Every display reads the hint only through this function.

```python
from UserDB.userdb_mail_hint import mail_hint_of, store_mail_hint
store_mail_hint(udb, 'MD2BBS', {'sw': '2.127.80', 'cs': 4, 'f': '7N'}, 1000.0)
mail_hint_of(udb.get_entry('MD2BBS', add_new=False))
# -> {'sw': '2.127.80', 'f': '7N', 'cs': 4, 'a': 0, 'ts': 1000.0, 'src': 'mail'}
```

`store_mail_hint(userdb, bbs_call, hint, now)`:
- `now` must be a finite number (not bool), else the return is `False`.
- A `now` before the last write of that BBS also counts as braked (a clock going back).

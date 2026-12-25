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

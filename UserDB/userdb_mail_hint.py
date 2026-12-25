"""
Mail footer hint at the receiver (PRIO 90, doc/protokolle/bbs_mail_fusszeile.md 3.5). Tk-free.

    store_mail_hint(userdb, bbs_call, hint, now) -> truthy if stored
    mail_hint_of(ent) -> the entry's hint checked again ({} if none or broken): the only way to read it (display)

bbs_call is the call of the connected, authenticated forward partner (USERDB>KOORDINATION-156 SOLL 1), never a
sender or origin BBS taken from the mail head: the BBS stores a hint only when that partner is the mail's own
sender BBS (BBS.note_rx_footer).

One field per BBS, 'mail_hint' = {sw, f, cs, a, ts, src: 'mail'} in the user DB entry of the sender BBS (base call),
marked unconfirmed. Last value wins; at most 1 write per BBS and hour (only a written hint counts, so a broken or
forged block never locks out the real one). Never a new entry, never peer_params, SID values or the system profile.
"""
import logging
import math
import threading
import weakref

from cfg.log_helpers import Throttle, log_throttled

FIELD = 'mail_hint'
BRAKE_S = 3600.0
KEYS_MAX = 4096
_log = logging.getLogger('PoPT')
THROTTLE = Throttle()
_brakes = weakref.WeakKeyDictionary()      # user DB -> {base call: time of the last write} (memory only)
_lock = threading.Lock()


def _base(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def reset():
    """ tests: forget the write brake """
    with _lock:
        _brakes.clear()


def _finite(now) -> bool:
    return not isinstance(now, bool) and isinstance(now, (int, float)) and math.isfinite(now)


def _clean(hint: dict, now: float) -> dict:
    """ only fields that bbs_mail_footer.parse_footer gives (2.2), as plain values; {} if anything is broken """
    from bbs.bbs_mail_footer import FEATURES, _sw_ok
    if not isinstance(hint, dict) or not _finite(now):
        return {}
    sw = hint.get('sw')
    cs = hint.get('cs')
    if not _sw_ok(sw) or isinstance(cs, bool) or not isinstance(cs, int) or not 0 <= cs <= 9:
        return {}
    feats = ''.join(sorted(set(ch for ch in str(hint.get('f') or '') if ch in FEATURES)))
    return {'sw': sw, 'f': feats, 'cs': cs, 'a': 1 if hint.get('a') in (1, '1', True) else 0, 'ts': float(now),
            'src': 'mail'}


def mail_hint_of(ent) -> dict:
    """ SOLL 2: the hint of an entry checked again like a new one (a hand-edited or broken UserDB.json is loaded
        as it is); {} when there is none or it is broken. Display: 'seen in mail, unconfirmed' with its date """
    raw = getattr(ent, FIELD, None)
    if not isinstance(raw, dict) or raw.get('src') != 'mail':
        return {}
    return _clean(raw, raw.get('ts'))


def store_mail_hint(userdb, bbs_call, hint: dict, now) -> bool:
    call = _base(bbs_call)
    if not call or not isinstance(hint, dict) or userdb is None:
        return False
    value = _clean(hint, now)
    if not value:
        return False
    with _lock:
        try:
            last = _brakes.setdefault(userdb, {}).get(call)
        except TypeError:           # a stand-in that cannot be weakly referenced: no brake memory
            last = None
        if last is not None and now - last < BRAKE_S:      # KANN 2: a clock going back counts as braked
            return False
    try:
        ent = userdb.get_entry(call, add_new=False)
    except Exception as ex:
        log_throttled(_log, logging.WARNING, ('mail_hint', 'db'), f"Mail footer hint: user DB error {ex!r}",
                      throttle=THROTTLE)
        return False
    if ent is None or getattr(ent, 'volatile', False):
        log_throttled(_log, logging.INFO, ('mail_hint', 'unknown'),
                      "Mail footer hint: sender BBS has no user DB entry - not stored", throttle=THROTTLE)
        return False
    ent.mail_hint = value
    with _lock:
        try:
            last = _brakes.setdefault(userdb, {})
        except TypeError:
            return True
        last[call] = now
        if len(last) > KEYS_MAX:
            for old in sorted(last, key=last.get)[:len(last) - KEYS_MAX]:
                del last[old]
    return True

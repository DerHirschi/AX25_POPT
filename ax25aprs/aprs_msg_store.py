"""
APRS messages and bulletins: store helpers (PRIO 32 M1, BESTAND_APRS_MSG §2.3). Core, no tkinter.

- bulletin board after the spec (APRS 1.0.1 ch. 14): a line is identified by sender + bulletin id
  (BLN0-9, announcement BLNA-Z, group bulletin BLNnGROUP); a new text with the same id replaces the
  line (E5), the same text only refreshes the time it was last heard
- limits (E8, user decision Q6): messages by age and count, bulletins by age; 0 = no limit
- message numbers in the text (E3/E4): 'text{12', 'text{12}', and the APRS 1.1 reply-ack
  'text{12}AB' (AB acknowledges our message AB)
"""
import re
from datetime import datetime, timedelta

BULLETIN_FORMATS = ('bulletin', 'announcement', 'group-bulletin')

MSG_KEEP_DAYS_DEFAULT = 90
MSG_MAX_DEFAULT = 5000
BLN_KEEP_DAYS_DEFAULT = 7

# message number at the end of the text: 1..5 alphanumerics, optional '}' + reply-ack (0..5)
_MSG_NO = re.compile(r'\{([A-Za-z0-9]{1,5})(?:\}([A-Za-z0-9]{0,5}))?\s*$')


def _cfg_int(aprs_cfg, key, default):
    try:
        return max(0, int(aprs_cfg.get(key, default)))
    except (AttributeError, TypeError, ValueError):
        return default


def store_limits(aprs_cfg=None):
    """ (message keep days, message max count, bulletin keep days) from POPT_CFG aprs_ais """
    if aprs_cfg is None:
        from cfg.popt_config import POPT_CFG
        aprs_cfg = POPT_CFG.get_CFG_aprs_ais()
    return (_cfg_int(aprs_cfg, 'aprs_msg_keep_days', MSG_KEEP_DAYS_DEFAULT),
            _cfg_int(aprs_cfg, 'aprs_msg_max', MSG_MAX_DEFAULT),
            _cfg_int(aprs_cfg, 'aprs_bln_keep_days', BLN_KEEP_DAYS_DEFAULT))


def split_msg_no(text):
    """ 'hi{12}AB' -> ('hi', '12', 'AB'); no number -> (text, None, None); reply-ack '' -> None """
    text = str(text or '')
    match = _MSG_NO.search(text)
    if not match:
        return text, None, None
    return text[:match.start()], match.group(1), (match.group(2) or None)


def bulletin_id(pack: dict) -> str:
    """ 'BLN1', 'BLNA' (announcement), 'BLN3WX' (group bulletin) """
    fmt = pack.get('format', '')
    if fmt == 'announcement':
        return f"BLN{pack.get('aid', '')}"
    return f"BLN{pack.get('bid', '')}{pack.get('identifier', '') or ''}"


def bulletin_key(pack: dict):
    return str(pack.get('from', '')).upper(), bulletin_id(pack)


def upsert_bulletin(bulletins: list, pack: dict, now: datetime = None):
    """ -> (new list, 'new' | 'changed' | 'same'). The list given is not changed (readers may iterate it).
    'same': only 'last_rx' of the stored line is set. """
    now = now or datetime.now()
    key = bulletin_key(pack)
    for idx, old in enumerate(bulletins):
        if bulletin_key(old) != key:
            continue
        if old.get('message_text', '') == pack.get('message_text', ''):
            old['last_rx'] = now
            return bulletins, 'same'
        new = list(bulletins)
        del new[idx]
        new.append(pack)
        return new, 'changed'
    return list(bulletins) + [pack], 'new'


def _last_time(pack: dict):
    stamp = pack.get('last_rx') or pack.get('rx_time')
    return stamp if isinstance(stamp, datetime) else None


def prune(items: list, keep_days: int, max_count: int = 0, now: datetime = None) -> list:
    """ New list without entries older than keep_days (last heard; entries without a time stay) and
    with at most max_count newest entries. 0 = no limit. """
    out = list(items)
    if keep_days:
        cutoff = (now or datetime.now()) - timedelta(days=keep_days)
        out = [p for p in out if _last_time(p) is None or _last_time(p) >= cutoff]
    if max_count and len(out) > max_count:
        out = out[-max_count:]
    return out

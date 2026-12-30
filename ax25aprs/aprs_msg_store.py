"""
APRS messages and bulletins: store helpers (PRIO 32 M1, BESTAND_APRS_MSG §2.3). Core, no tkinter.

- bulletin board after the spec (APRS 1.0.1 ch. 14): a line is identified by sender + bulletin id
  (BLN0-9, announcement BLNA-Z, group bulletin BLNnGROUP); a new text with the same id replaces the
  line (E5), the same text only refreshes the time it was last heard
- limits (E8, user decision Q6): messages by age and count, bulletins by age; 0 = no limit
- message numbers in the text (E3/E4): 'text{12', 'text{12}', and the APRS 1.1 reply-ack
  'text{12}AB' (AB acknowledges our message AB)
- sending (M2, user decisions Q2/Q3): retry schema of the spooler, default path per port
- bulletin alarm and groups (R42 §5.1 E6/E7, spec ch. 14 'Alerts'): a new or replaced line of a wanted group
  is unread and alarms, re-sounded until it is read; groups filter display and alarm, everything is stored
"""
import re
from datetime import datetime, timedelta

BULLETIN_FORMATS = ('bulletin', 'announcement', 'group-bulletin')

# C2 (LUECKEN_AUDIT_GESAMT, user decision N8/9): messages of others heard on the air or APRS-IS 7 days, own ones
# (from or to an own call) 1 year - before R83 all 90 days, the own ones were lost with them. The count limit
# (aprs_msg_max) holds the messages of others; own ones only up to OWN_MSG_MAX
MSG_KEEP_DAYS_DEFAULT = 7
MSG_KEEP_DAYS_OWN_DEFAULT = 365
MSG_MAX_DEFAULT = 5000
OWN_MSG_MAX = 5000
BLN_KEEP_DAYS_DEFAULT = 7
BLN_ALARM_DEFAULT = True
BLN_ALARM_IS_DEFAULT = False      # lines heard over APRS-IS alarm only if switched on (a wide filter floods)
BLN_REALARM_MIN_DEFAULT = 5         # re-sound an unread line every n minutes, 0 = once
BLN_GROUP_MAX = 5                   # spec: group name up to 5 characters

# Q2: first retry after 30 s, doubling up to 480 s (30, 60, 120, 240, 480), at most 6 tries, then given up
RETRY_FIRST_DEFAULT = 30
RETRY_CAP_DEFAULT = 480
RETRY_MAX_DEFAULT = 6
# Q3: own default path for messages and acks (not the reversed receive path)
MSG_PATH_DEFAULT = 'WIDE1-1,WIDE2-1'
MSG_PATH_MAX_HOPS = 8
INET_PORT_IDS = ('I-NET',)
# Q4 (reply-acks, APRS 1.1 replyacks.txt): on by default (user decision 2026-12-21); only towards
# stations that use reply-acks themselves
REPLY_ACK_DEFAULT = True

# APRS 1.1 reply-ack form in the raw text: '{MM}' or '{MM}AA' - the station understands reply-acks
_REPLY_ACK_RAW = re.compile(r'\{([A-Za-z0-9]{1,5}\}[A-Za-z0-9]{0,5})\s*\Z')
# message number at the end of the text: 1..5 alphanumerics, optional '}' + reply-ack (0..5).
# Only the fallback when aprslib gave no msgNo; free text ending in '{ok' would be taken as number (review N3).
# Both: \s* takes the '\r\n' an APRS-IS line or a TNC line may legitimately end with; \Z (not '$') ends there (R73 RE-DOLLAR).
_MSG_NO = re.compile(r'\{([A-Za-z0-9]{1,5})(?:\}([A-Za-z0-9]{0,5}))?\s*\Z')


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


def own_keep_days(aprs_cfg=None) -> int:
    """ C2: days own messages (from or to an own call) are kept; 0 = no limit """
    if aprs_cfg is None:
        from cfg.popt_config import POPT_CFG
        aprs_cfg = POPT_CFG.get_CFG_aprs_ais()
    return _cfg_int(aprs_cfg, 'aprs_msg_keep_days_own', MSG_KEEP_DAYS_OWN_DEFAULT)


def is_own_message(pack: dict, own_calls) -> bool:
    """ C2: the message is from or to one of the own calls """
    return pack.get('from', '') in own_calls or pack.get('addresse', '') in own_calls


def prune_messages(items: list, keep_days: int, max_count: int, own_days: int, own_calls,
                   now: datetime = None) -> list:
    """ C2: prune() with two limits - own messages own_days (at most OWN_MSG_MAX), the others keep_days and
        max_count; the order of the list stays """
    own_calls = frozenset(own_calls or ())
    own = [p for p in items if is_own_message(p, own_calls)]
    kept = {id(p) for p in prune(own, own_days, OWN_MSG_MAX, now)}
    kept.update(id(p) for p in prune([p for p in items if not is_own_message(p, own_calls)],
                                    keep_days, max_count, now))
    return [p for p in items if id(p) in kept]


def retry_params(aprs_cfg=None):
    """ (first interval s, longest interval s, max tries); first and tries at least 1 """
    if aprs_cfg is None:
        from cfg.popt_config import POPT_CFG
        aprs_cfg = POPT_CFG.get_CFG_aprs_ais()
    first = max(1, _cfg_int(aprs_cfg, 'aprs_msg_retry_first', RETRY_FIRST_DEFAULT))
    cap = max(first, _cfg_int(aprs_cfg, 'aprs_msg_retry_cap', RETRY_CAP_DEFAULT))
    return first, cap, max(1, _cfg_int(aprs_cfg, 'aprs_msg_retry_max', RETRY_MAX_DEFAULT))


def retry_interval(tries: int, first: int = RETRY_FIRST_DEFAULT, cap: int = RETRY_CAP_DEFAULT) -> int:
    """ seconds to wait after try number <tries> (1 = first send): 30, 60, 120, 240, 480, 480 ... """
    return min(cap, first * 2 ** max(0, min(tries - 1, 20)))


# M2: status of one of our messages (pool field 'ack_state'; 'tries' = sends so far)
#   noack    sent without ack request          queued  waits in the spooler, not sent yet
#   sent     sent, waiting for ack / rej       ack     acknowledged       rej  rejected by the station
#   timeout  given up after the last try       resent  sent again by the user as a new message
#   old      stored before M2 (no status kept)
#   unsent   no try went out (no APRS-IS connection, the port refused the frame) - Fehlerjagd r42
MSG_FINAL_STATES = ('ack', 'rej', 'timeout', 'resent', 'unsent')
MSG_RESEND_STATES = ('rej', 'timeout', 'unsent')
MSG_STATE_SYMBOL = {'noack': '', 'queued': '⏳', 'sent': '⏳', 'ack': '✔', 'rej': '⛔', 'timeout': '❌',
                    'resent': '↻', 'old': '✔', 'unsent': '⚠'}


def msg_status(msg: dict, in_spooler: bool = False) -> str:
    """ status of a message from the pool (see above); in_spooler: its msgNo is in the spooler (only used
    for messages from before M2 without a stored status) """
    msg = msg or {}
    state = msg.get('ack_state', '')
    if state in MSG_STATE_SYMBOL:
        return state
    if not msg.get('msgNo'):
        return 'noack'
    return 'sent' if in_spooler else 'old'


def msg_status_text(msg: dict, in_spooler: bool = False, max_tries: int = 0) -> str:
    """ short text for lists: symbol and, while it is being sent, 'tries/max' """
    state = msg_status(msg, in_spooler)
    text = MSG_STATE_SYMBOL[state]
    tries = int((msg or {}).get('tries', 0) or 0)
    if state in ('sent', 'timeout') and tries:
        text += f' {tries}/{max_tries}' if max_tries else f' {tries}'
    return text


def can_resend(msg: dict) -> bool:
    """ Neu-Senden (Q2): only own messages with ack that were rejected or given up """
    return bool(msg) and bool(msg.get('msgNo')) and msg.get('ack_state', '') in MSG_RESEND_STATES


def clean_tx_path(path) -> list:
    """ path for sending (PRIO 32 S3): without '*' (it would set the H-bit, the digi would not repeat),
    without TCPIP/TCPXX and without q-constructs plus the IGate/server call that follows them """
    out = []
    skip_next = False
    for elm in path or []:
        call = str(elm or '').strip().replace('*', '')
        if not call:
            continue
        if skip_next:
            skip_next = False
            continue
        if len(call) == 3 and call.startswith('qA'):
            skip_next = True
            continue
        if call.upper() in ('TCPIP', 'TCPXX'):
            continue
        out.append(call)
    return out


def parse_path(text) -> list:
    """ 'WIDE1-1,WIDE2-1' / 'WIDE1-1>WIDE2-1' / 'WIDE1-1 WIDE2-1' -> ['WIDE1-1', 'WIDE2-1'] (cleaned) """
    for sep in ('>', ' '):
        text = str(text or '').replace(sep, ',')
    return [p.upper() for p in clean_tx_path(text.split(','))][:MSG_PATH_MAX_HOPS]


def msg_path_check(text) -> tuple:
    """ U6 (settings field): (hops, bad) for a path typed by the user. hops: the path as it would be used
    (parse_path), bad: the entries that are no AX.25 call or lie beyond MSG_PATH_MAX_HOPS. '' = direct. """
    from fnc.ax25_fnc import validate_ax25Call
    raw = str(text or '')
    for sep in ('>', ' '):
        raw = raw.replace(sep, ',')
    tokens = [t.strip() for t in raw.split(',') if t.strip()]
    bad = [t for t in tokens if not validate_ax25Call(t.replace('*', '').upper())]
    good = [t for t in tokens if t not in bad]
    hops = parse_path(','.join(good))
    bad += good[MSG_PATH_MAX_HOPS:]
    return hops, bad


def bln_groups_from_text(text, limit: int = 20) -> tuple:
    """ U6 (settings field): 'wx, club' -> (['WX', 'CLUB'], bad); bad: names that never count (more than
    BLN_GROUP_MAX characters, not letters/digits) or beyond limit. Order kept, duplicates dropped. """
    names, bad = [], []
    for name in str(text or '').replace(',', ' ').split():
        name = name.strip().upper()
        if not (len(name) <= BLN_GROUP_MAX and name.isalnum() and name.isascii()):
            bad.append(name)
        elif name not in names:
            names.append(name)
    bad += names[limit:]
    return names[:limit], bad


def msg_default_path(port_id, aprs_cfg=None) -> list:
    """ Q3: path for our messages and acks on a port: 'aprs_msg_port_paths' {port: path} first, then
    'aprs_msg_path'; '' = direct (no digi). APRS-IS: no path. """
    if str(port_id) in INET_PORT_IDS:
        return []
    if aprs_cfg is None:
        from cfg.popt_config import POPT_CFG
        aprs_cfg = POPT_CFG.get_CFG_aprs_ais()
    try:
        per_port = dict(aprs_cfg.get('aprs_msg_port_paths', {}) or {})
        text = aprs_cfg.get('aprs_msg_path', MSG_PATH_DEFAULT)
    except (AttributeError, TypeError, ValueError):
        per_port, text = {}, MSG_PATH_DEFAULT
    for key, value in per_port.items():
        if str(key) == str(port_id):          # 0 and '0' are the same port
            text = value
            break
    return parse_path(MSG_PATH_DEFAULT if text is None else text)


def reply_ack_field(raw):
    """ 'MD1AAA>APRS::MD9OWN   :hi{12}AB' -> '12}AB'; 'hi{12}' -> '12}'; no reply-ack form -> None """
    match = _REPLY_ACK_RAW.search(str(raw or '').rstrip('\r\n'))
    return match.group(1) if match else None


def reply_ack_on(aprs_cfg=None) -> bool:
    """ Q4: send reply-acks to stations that use them themselves ('aprs_msg_reply_ack') """
    if aprs_cfg is None:
        from cfg.popt_config import POPT_CFG
        aprs_cfg = POPT_CFG.get_CFG_aprs_ais()
    try:
        return bool(aprs_cfg.get('aprs_msg_reply_ack', REPLY_ACK_DEFAULT))
    except AttributeError:
        return REPLY_ACK_DEFAULT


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


def bulletin_parts(bln_id) -> tuple:
    """ 'BLN3WX' -> ('3', 'WX'); 'BLNA' -> ('A', ''); a stored id without 'BLN' is taken as it is """
    text = str(bln_id or '').upper()
    if text.startswith('BLN'):
        text = text[3:]
    return text[:1], text[1:].strip()


def bulletin_group(pack: dict) -> str:
    return bulletin_parts(pack.get('bln_id') or bulletin_id(pack))[1]


def bln_groups(aprs_cfg=None) -> frozenset:
    """ E7: wanted group names (upper case, at most 5 characters); empty = all """
    if aprs_cfg is None:
        from cfg.popt_config import POPT_CFG
        aprs_cfg = POPT_CFG.get_CFG_aprs_ais()
    try:
        raw = aprs_cfg.get('aprs_bln_groups', ()) or ()
    except AttributeError:
        return frozenset()
    if isinstance(raw, str):
        raw = raw.replace(',', ' ').split()
    out = set()
    for name in raw if isinstance(raw, (list, tuple, set, frozenset)) else ():
        name = str(name).strip().upper()
        if name and len(name) <= BLN_GROUP_MAX and name.isalnum():
            out.add(name)
    return frozenset(out)


def bulletin_wanted(pack: dict, groups) -> bool:
    """ general bulletins and announcements always; group bulletins if groups is empty or names them """
    group = bulletin_group(pack)
    return not group or not groups or group in groups


def bln_alarm_params(aprs_cfg=None) -> tuple:
    """ E6: (alarm on, re-sound interval in s; 0 = once, alarm for lines heard over APRS-IS) """
    if aprs_cfg is None:
        from cfg.popt_config import POPT_CFG
        aprs_cfg = POPT_CFG.get_CFG_aprs_ais()
    try:
        on = aprs_cfg.get('aprs_bln_alarm', BLN_ALARM_DEFAULT)
    except AttributeError:
        return BLN_ALARM_DEFAULT, BLN_REALARM_MIN_DEFAULT * 60, BLN_ALARM_IS_DEFAULT
    on_is = aprs_cfg.get('aprs_bln_alarm_is', BLN_ALARM_IS_DEFAULT)
    return (on if isinstance(on, bool) else BLN_ALARM_DEFAULT,
            _cfg_int(aprs_cfg, 'aprs_bln_realarm_min', BLN_REALARM_MIN_DEFAULT) * 60,
            on_is if isinstance(on_is, bool) else BLN_ALARM_IS_DEFAULT)


def bulletin_log_line(why: str, pack: dict) -> str:
    """ E9: one line of the bulletin log; everything from the net goes through safe_text (no control characters,
        no line breaks, limited length; LOGS>APRS-1) """
    from cfg.log_helpers import safe_text
    bid, group = bulletin_parts(pack.get('bln_id') or bulletin_id(pack))
    stamp = _last_time(pack)
    heard = stamp.strftime('%Y-%m-%d %H:%M') if stamp else '-'
    return (f"{why} · {safe_text(pack.get('from', ''), 12)} · BLN{safe_text(bid, 1)}{safe_text(group, 5)} · "
            f"port {safe_text(pack.get('port_id', ''), 8)} · last {heard} · {safe_text(pack.get('message_text', ''), 67)}")


def log_bulletin(why: str, pack: dict):
    """ E9 (APRS 1.0.1 ch. 14 'Logging'): replaced or expired lines into data/logs/aprs_bulletins*.log """
    import logging
    try:
        logging.getLogger('APRSBulletins').info(bulletin_log_line(why, pack))
    except Exception:               # a log line must never break the receive path
        pass


def upsert_bulletin(bulletins: list, pack: dict, now: datetime = None):
    """ -> (new list, 'new' | 'changed' | 'same'). The list given is not changed (readers may iterate it);
    'same' sets 'last_rx' in the stored line itself - call it under the pool lock (APRSsms._bulletin_rx). """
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

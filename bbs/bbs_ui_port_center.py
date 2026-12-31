"""
S2 facade of the BBS (core/ui_port/REGISTRIEREN.md), KOORDINATION>BBS-104: the message center
(gui/msgcenter/center_win.py). Each name is one method of BbsCenterRead / BbsCenterWrite
(bbs/bbs_center_facade.py, bbs/bbs_center_write.py), which keep their rules (own calls, fail closed, N5).

Read (operator; database queries, so they belong in the core's worker - registered as soon as the facade has
slow queries with a result (DEV-Core); until then READS holds them and the tests call them as a stand-in):
    bbs.folders         [{folder, new, total}]
    bbs.msg_list        {items, next, total} - keyset pages, newest first; query {} / {subject, from, to} /
                        {text, fields}
    bbs.msg_read        one mail or None
Every answer is packed as streams.pack does: bytes (also subject in list rows) {'__bytes__': hex}. The time fields
time / rx_time / tx_time of rows and mails are epoch numbers or None, converted per field (BBS-112, see epoch_of).
    bbs.rubrics         the bulletin rubrics
    bbs.queue_partners  the partners with waiting mail
    bbs.route_why       why this mail goes to this partner ({} unknown)
Snapshot (operator, memory only): bbs.center_status {new, queue, active, hold, fwd_on}.
Write (admin, slow; job_done, then bbs_changed(what='mail')): bbs.msg_flag, bbs.msg_set_new, bbs.msg_delete,
bbs.msg_restore, bbs.msg_release, bbs.msg_dequeue, bbs.msg_reroute (error = the text key).
bbs.msg_all_read(folder) (operator, slow, result {count}): 'Mark all as read' of an incoming folder.
The own PMS call is bbs.compose_cfg's user (bbs/bbs_ui_port_msg.py); send now is bbs.fwd_start.
Everything local only. Tk-free.
"""
import calendar
import datetime
import inspect
import time

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot

OFF = 'BBS is off'
NOT_AVAILABLE = 'not available'
KEYS_MAX = 50                   # = bbs_center_write.KEYS_MAX
TEXT_MAX = 64                   # bid, fwd_id, folder, partner, rubric
MARKS = ('I', 'A')
READS = {}                      # name -> (fnc, args): the read side, see the module doc
SLOW_QUERIES = 'slow' in inspect.signature(query).parameters


def _read(name: str, args: dict):
    """ registers a read as slow query when the facade can (DEV-Core); always kept in READS """
    def wrap(fnc):
        READS[name] = (fnc, args)
        if SLOW_QUERIES:
            query(name, role='operator', args=args, local_only=True, slow=True)(fnc)
        return fnc
    return wrap


def _bbs(core):
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is None:
        raise JobFailed(OFF)
    return bbs


def _reader(core):
    from bbs.bbs_center_facade import BbsCenterRead
    bbs = _bbs(core)
    return BbsCenterRead(lambda: bbs)


def _writer(core):
    from bbs.bbs_center_write import BbsCenterWrite
    bbs = _bbs(core)
    return BbsCenterWrite(lambda: bbs)


TIME_KEYS = ('time', 'rx_time', 'tx_time')     # SQL time fields of the reader's rows and mails
OUT_FOLDERS = ('drafts', 'outbox', 'sent', 'templates')     # = tuple(bbs_center_facade.OUT_FLAGS)


def epoch_of(value, utc: bool):
    """ KOORDINATION>BBS-112: a stored time as an epoch number. The DB keeps naive times of two kinds and is not
        migrated: utc=True for a time from an R: line (UTC, 'z'), else local time (datetime.now()). value: a
        datetime (MySQL) or text 'YYYY-MM-DD HH:MM:SS[.ffffff]' (SQLite; the reader's text of a datetime).
        Empty or unreadable -> None. """
    if isinstance(value, datetime.datetime):
        dt = value.replace(tzinfo=None)
    else:
        text = value.decode('latin-1', 'ignore') if isinstance(value, (bytes, bytearray)) else str(value or '')
        text = text.strip()
        try:
            dt = datetime.datetime.strptime(text[:19], '%Y-%m-%d %H:%M:%S')
            if text[19:] and not (text[19] == '.' and text[20:].isdigit() and len(text) <= 26):
                return None
            if text[19:]:
                dt = dt.replace(microsecond=int(text[20:].ljust(6, '0')))
        except ValueError:
            return None
    try:
        whole = calendar.timegm(dt.timetuple()) if utc else time.mktime(dt.timetuple())
    except (OverflowError, ValueError):
        return None
    return float(whole) + dt.microsecond / 1e6


def _time_is_utc(key: str, folder: str, item: dict, own: str, tag: str = '') -> bool:
    """ which kind of time a field holds (BBS-112): rx_time / tx_time local; time of a mail in the out table
        (out folders, trash 'OUT') local; time of a received mail from its R: line UTC - but an own local mail
        in the in table got the local time of its out row (add_local_msg_to_fwd_by_id) """
    if key != 'time' or folder in OUT_FOLDERS or (tag or item.get('tag')) == 'OUT':
        return False
    from_bbs = item.get('from_bbs')
    if isinstance(from_bbs, (bytes, bytearray)):
        from_bbs = bytes(from_bbs).decode('latin-1', 'ignore')
    return not (own and str(from_bbs or '').upper().split('.')[0].split('-')[0] == own)


def with_epochs(item, folder: str, own: str, tag: str = ''):
    """ a row / mail of the reader with its TIME_KEYS as epoch numbers (or None), the rest unchanged. tag: 'IN' /
        'OUT' of a trash mail read by [mid, tag] """
    if not hasattr(item, 'items'):
        return item
    out = dict(item)
    for key in TIME_KEYS:
        if key in out:
            value = out[key]
            out[key] = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else \
                epoch_of(value, _time_is_utc(key, folder, out, own, tag))
    return out


def _own_call(core) -> str:
    try:
        cfg = _bbs(core).get_pms_cfg()
        return str(cfg.get('user', '') or '').upper().split('-')[0] if isinstance(cfg, dict) else ''
    except (AttributeError, TypeError, JobFailed):
        return ''


def plain_out(value, _depth: int = 0):
    """ a reader's answer as plain data: bytes -> {'__bytes__': hex}, datetime -> {'__time__': epoch} (as
        streams.pack, so the window unpacks with streams.unpack), tuples -> lists, any other object -> str.
        The time fields of mails are epoch numbers before (with_epochs, BBS-112). """
    if _depth > 12:
        return None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {'__bytes__': bytes(value).hex()}
    if isinstance(value, datetime.datetime):
        try:
            return {'__time__': value.timestamp()}
        except (OverflowError, OSError, ValueError):
            return None
    if hasattr(value, 'items'):
        return {str(k): plain_out(v, _depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [plain_out(v, _depth + 1) for v in value]
    return str(value)


def _answer(value):
    if value is None:
        raise JobFailed(NOT_AVAILABLE)
    return plain_out(value)


def _text(name: str, value: str, limit: int = TEXT_MAX) -> str:
    if len(value) > limit:
        raise ValueError(f'{name}: at most {limit} characters')
    return value.strip()


def _folder(value: str) -> str:
    from bbs.bbs_center_facade import FOLDER_IDS
    if value not in FOLDER_IDS:
        raise ValueError(f'unknown folder {value!r}')
    return value


def _keys(name: str, keys: list) -> list:
    if not 0 < len(keys) <= KEYS_MAX:
        raise ValueError(f'{name}: 1..{KEYS_MAX} entries')
    return keys


SEARCH_KEYS = ('subject', 'from', 'to', 'text', 'fields')
SEARCH_TEXT_MAX = 200
SEARCH_FIELDS_MAX = 10


def _search(value) -> dict:
    """ the search of bbs.msg_list: known keys only, texts within their length (the reader cuts and checks again) """
    out = {}
    for key, item in dict(value).items():
        if key not in SEARCH_KEYS:
            raise ValueError(f'query: unknown key {key!r}')
        if key == 'fields':
            if not isinstance(item, list) or len(item) > SEARCH_FIELDS_MAX or \
                    not all(isinstance(f, str) and len(f) <= TEXT_MAX for f in item):
                raise ValueError(f'query.fields: at most {SEARCH_FIELDS_MAX} texts')
            out[key] = list(item)
        elif not isinstance(item, str) or len(item) > SEARCH_TEXT_MAX:
            raise ValueError(f'query.{key}: text, at most {SEARCH_TEXT_MAX} characters')
        else:
            out[key] = item
    return out


def _texts(name: str, values: list) -> list:
    if not all(isinstance(v, str) for v in _keys(name, values)):
        raise ValueError(f'{name}: texts')
    return [_text(name, v) for v in values]


def _key(value):
    """ a mail key: mid (int > 0), bid / fwd_id (text) or [mid, 'IN'/'OUT'] (trash) -> as the reader wants it """
    if isinstance(value, bool):
        raise ValueError('key: mid, bid or [mid, IN/OUT]')
    if isinstance(value, int):
        if value <= 0:
            raise ValueError('key: mid > 0')
        return value
    if isinstance(value, str):
        return _text('key', value)
    if isinstance(value, (list, tuple)) and len(value) == 2 and isinstance(value[0], int) \
            and not isinstance(value[0], bool) and value[1] in ('IN', 'OUT'):
        return int(value[0]), str(value[1])
    raise ValueError('key: mid, bid or [mid, IN/OUT]')


# ------------------------------------------------------------------------------------------------- read
@_read('bbs.folders', args={})
def _folders(core):
    """ the folder tree with counts: [{folder, new, total}] """
    return _answer(_reader(core).folders())


@_read('bbs.msg_list', args={'folder': str, 'before_id': (int, 0), 'limit': (int, 50), 'rubric': (str, ''),
                             'partner': (str, ''), 'query': (dict, {})})
def _msg_list(core, folder, before_id, limit, rubric, partner, query):
    """ one page of a folder, newest first: {items, next (id of the last row, None at the end), total (first page
        only)}. before_id 0 = the first page; rubric / partner '' = all; query {} = all, else {subject, from, to}
        or {text, fields} as BbsCenterRead.list (DEV-DB's search) """
    from bbs.bbs_center_facade import MAX_LIMIT
    folder = _folder(folder)
    if not 0 < limit <= MAX_LIMIT:
        raise ValueError(f'limit 1..{MAX_LIMIT}')
    if before_id < 0:
        raise ValueError('before_id >= 0')
    rubric, partner = _text('rubric', rubric), _text('partner', partner).upper()
    query = _search(query)
    page = _reader(core).list(folder, before_id=before_id or None, limit=limit, rubric=rubric or None,
                              partner=partner or None, query=query or None)
    if isinstance(page, dict) and isinstance(page.get('items'), list):
        own = _own_call(core)
        page = dict(page, items=[with_epochs(i, folder, own) for i in page['items']])
    return _answer(page)


@_read('bbs.msg_read', args={'folder': str, 'key': object})
def _msg_read(core, folder, key):
    """ one mail with header and msg (bytes packed as {'__bytes__': hex}) or None. key: mid; bid in fwd_q / hold;
        [mid, 'IN'/'OUT'] in the trash. An own-inbox PN only for an own call (the reader's rule) """
    folder, key = _folder(folder), _key(key)
    mail = _reader(core).read(folder, key)
    if mail is None:
        return None
    tag = key[1] if isinstance(key, tuple) else ''                    # trash: IN or OUT decides the kind of time
    return plain_out(with_epochs(mail, folder, _own_call(core), tag))


@_read('bbs.rubrics', args={})
def _rubrics(core):
    """ the bulletin rubrics (folder pms_bl / bbs_bl filter) """
    return _answer(_reader(core).rubrics())


@_read('bbs.queue_partners', args={})
def _queue_partners(core):
    """ the partners with waiting mail (folder fwd_q filter) """
    return _answer(_reader(core).queue_partners())


@_read('bbs.route_why', args={'bid': str, 'partner': (str, '')})
def _route_why(core, bid, partner):
    """ why this mail goes to this partner (BBS.route_why; text keys bbs_rw_*); {} when the mail is unknown """
    return _answer(_reader(core).route_why(_text('bid', bid), _text('partner', partner).upper()))


@snapshot('bbs.center_status', role='operator', dirty_on=('bbs_changed',), local_only=True, refresh_s=5)
def _center_status(core):
    """ the counters of the center's status line: {new, queue, active, hold, fwd_on}; {} when the BBS is off """
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is None:
        return {}
    snap = bbs.get_status_snapshot() or {}
    return {'new': plain_out(snap.get('new')), 'queue': plain_out(snap.get('queue')),
            'active': plain_out(snap.get('active')), 'hold': plain_out(snap.get('hold')),
            'fwd_on': bool(snap.get('fwd_on'))}


# ------------------------------------------------------------------------------------------------ write
def _done(core, result):
    """ BbsCenterWrite's (ok, text) -> nothing, or JobFailed(text); the center reads again on bbs_changed """
    ok, text = result if isinstance(result, tuple) and len(result) == 2 else (False, 'failed')
    core.ui_events.publish('bbs_changed', what='mail')
    if not ok:
        raise JobFailed(str(text or 'failed'))


@command('bbs.msg_flag', role='admin', slow=True, local_only=True, key='bid',
         args={'bid': str, 'mark': str, 'on': bool})
def _msg_flag(core, bid, mark, on):
    """ mark 'I' (important) or 'A' (archived) of an incoming mail on or off """
    if mark not in MARKS:
        raise ValueError(f'mark one of {MARKS}')
    _done(core, _writer(core).set_flag(_text('bid', bid), mark, on))


@command('bbs.msg_set_new', role='admin', slow=True, local_only=True, key='bid', args={'bid': str, 'on': bool})
def _msg_set_new(core, bid, on):
    """ an incoming mail unread (on) or read """
    _done(core, _writer(core).set_new(_text('bid', bid), on))


@command('bbs.msg_all_read', role='operator', slow=True, local_only=True, result=True, key='folder',
         args={'folder': str})
def _msg_all_read(core, folder):
    """ 'Mark all as read' (GUI-179): every unread mail of an incoming folder (pms_in, pms_bl, bbs_pn, bbs_bl)
        read, exactly the mails the folder shows; -> {'count': mails set read}. Operator (KOORDINATION, GUI-179):
        it changes read marks only; then bbs_changed(what='mail') """
    from bbs.bbs_center_write import READ_ALL_FOLDERS
    if folder not in READ_ALL_FOLDERS:
        raise ValueError(f'folder: one of {READ_ALL_FOLDERS}')
    ok, count = _writer(core).all_read(folder)
    core.ui_events.publish('bbs_changed', what='mail')
    if not ok:
        raise JobFailed(str(count or 'failed'))
    return {'count': int(count)}


@command('bbs.msg_delete', role='admin', slow=True, local_only=True, key='', args={'folder': str, 'keys': list})
def _msg_delete(core, folder, keys):
    """ to the trash (incoming, restorable), flag DL (own mails, drafts, templates), discard (hold: BIDs);
        1..50 keys as bbs.msg_read's key """
    folder = _folder(folder)
    _done(core, _writer(core).delete(folder, [_key(k) for k in _keys('keys', keys)]))


@command('bbs.msg_restore', role='admin', slow=True, local_only=True, key='', args={'keys': list})
def _msg_restore(core, keys):
    """ [[mid, 'IN']] back from the trash (own mails have no way back), 1..50 """
    _done(core, _writer(core).restore([_key(k) for k in _keys('keys', keys)]))


@command('bbs.msg_release', role='admin', slow=True, local_only=True, key='', args={'bids': list})
def _msg_release(core, bids):
    """ held mails (BIDs, 1..50) released into the forward """
    _done(core, _writer(core).release(_texts('bids', bids)))


@command('bbs.hold_by_hand', role='admin', slow=True, local_only=True, key='', args={'bids': list})
def _hold_by_hand(core, bids):
    """ BBS-295 (b, KOORDINATION>BBS-HOLD-FREIGABE): mails (BIDs, 1..50) with an open forward held by hand - their
        open forward rows go, the mail waits in Hold (reason by_hand) for release / discard; refused as a whole
        while an offer of it runs. error = the text key (bbs_hbh_*) """
    _done(core, _writer(core).hold(_texts('bids', bids)))


@command('bbs.msg_dequeue', role='admin', slow=True, local_only=True, key='', args={'fwd_ids': list})
def _msg_dequeue(core, fwd_ids):
    """ forward queue entries (FWDID, 1..50) out: flag DL as the center did (not bbs.fwd_q_delete, the queue
        window's) """
    _done(core, _writer(core).dequeue(_texts('fwd_ids', fwd_ids)))


@command('bbs.msg_reroute', role='admin', slow=True, local_only=True, key='fwd_id',
         args={'fwd_id': str, 'partner': str})
def _msg_reroute(core, fwd_id, partner):
    """ this one waiting entry to another partner, once (BBS.reroute); error = the text key (bbs_reroute_* or
        bbs_rw_<reason>) """
    _done(core, _writer(core).reroute(_text('fwd_id', fwd_id), _text('partner', partner).upper()))

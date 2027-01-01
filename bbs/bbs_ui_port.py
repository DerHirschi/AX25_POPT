"""
S2 facade of the BBS (core/ui_port/REGISTRIEREN.md), PRIO 88 stage 4: the 7PLUS attachments for the message center.

    bbs.attach_files    snapshot  the received files (index of data/bbs/files/)
    bbs.attach_pending  snapshot  files being collected (spool), with missing (part numbers) and expires (epoch)
    bbs.attach_plan     query     the send window's estimate for file sizes: parts, too_big, minutes_1200 (R69)
    bbs.attach_get      query     a piece of a file of the index, base64 (never a free path)
    bbs.attach_folder   query     the folder of the received files (a path on the PoPT computer)
    bbs.attach_send     command   files of the PoPT computer as 7PLUS PN or bulletin (BbsCenterWrite.send_7plus)
    bbs.state           snapshot  the BBS overview of the main window (GUI-294 Q11): get_status_snapshot (admin)
    bbs.action          command   forward now / block / release a partner (the status view's right click; admin)
    bbs.fwd_partners    snapshot  the forward partners: call, connect (outgoing connect allowed) (Fern-GUI S2 order 6)
    bbs.fwd_start       command   forward to one partner now; job_done error = the bbs_fwd_start_* key (admin)
    bbs.fwd_q_state     snapshot  the forward queue window: port blocks and per partner counters, queue, statistic
    bbs.fwd_queue       snapshot  the rows of the forward queue table of the last bbs.fwd_queue_load
    bbs.fwd_queue_load  command   reads the forward queue table from the DB (slow), then bbs_changed('fwd_queue')
    bbs.fwd_q_delete    command   deletes forward entries by FWDID and rebuilds the partners' queues (slow)
    bbs.timeout_reset / bbs.port_block_reset / bbs.statistic_reset   commands of the queue window (admin)
    bbs.fwd_queue_page  query     a page of the loaded forward queue table, filtered (TW-P147-3, R75; admin)
    bbs.fwd_q_partner   query     one partner: its counters, or a page of its queue / next queue (TW-P147-3; admin)
    bbs.fwd_q_stats     query     a page of the partners' statistic (the statistic tab; TW-P147-3, R75; admin)
    bbs.hk_status       query     A7 housekeeping: settings in force, last run and its numbers (admin)
    bbs.hk_confirm      command   A7: ends the dry run once (admin; step-up from the network, SECURITY>BBS-127)
    bbs.hk_run_now      command   A7: one housekeeping run now, in portions (slow; admin)
    bbs.hold_log / bbs.rx_errors / bbs.rx_error_read / bbs.rx_error_delete / bbs.fwdneg_log   P120 diagnose (admin, net)

The attachments are operator (sender calls are QSO content); state and action are admin (hold count, error
reasons with addresses, sysop actions). All local only: paths on the PoPT computer never leave it; a network
release of the rest is DEV-Security's (S3). The snapshots are built again on bbs_attach_changed, which the
inbox's worker publishes after the index or the spool changed.
Tk-free, imports only core.ui_port, the BBS facade and the standard library.
"""
import base64
import json
import logging
import itertools
import os
import stat

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot

GET_MAX = 32 * 1024         # bytes of one bbs.attach_get
PATH_MAX = 4096             # characters of one path of bbs.attach_send
SEND_PATHS_MAX = 32         # = bbs_attach.MAX_FILES
OFF = 'BBS is off'


def _bbs(core):
    """ the BBS or None (off; a core without BBS, as the fakes of other areas' tests) """
    get_bbs = getattr(core, 'get_bbs', None)
    return get_bbs() if callable(get_bbs) else None


def _inbox(core):
    bbs = _bbs(core)
    return None if bbs is None else bbs.sevenplus_inbox()


def _plain_row(row: dict) -> dict:
    """ an index or spool row as plain data: str keys; lists for sets and tuples; numbers and text as they are """
    out = {}
    for key, value in dict(row).items():
        if isinstance(value, (set, tuple, list)):
            value = [v if isinstance(v, (str, int, float)) else str(v) for v in value]
        elif not isinstance(value, (str, int, float, bool)) and value is not None:
            value = str(value)
        out[str(key)] = value
    return out


@snapshot('bbs.attach_files', role='operator', dirty_on=('bbs_attach_changed',), local_only=True, refresh_s=30)
def _attach_files(core):
    """ received 7plus files, newest last: name (in the folder), bytes, sender, receiver, bids, time (epoch),
        repaired, unzip ('' / 'ok' / 'refused: reason'), file (the name in the folder) and files (unpacked names
        below the folder). The index's name / unpacked go out as file / files only: the leak scan takes values
        under those keys as file names (CORE>BBS-17/18). [] when the BBS is off """
    inbox = _inbox(core)
    if inbox is None:
        return []
    rows = []
    for entry in inbox.files():
        row = _plain_row(entry)
        # CORE>BBS-17: the leak scan takes values under file / files as file names (name may be a person's name)
        row['file'], row['files'] = row.pop('name', None), list(row.pop('unpacked', None) or [])
        rows.append(row)
    return rows


@snapshot('bbs.attach_pending', role='operator', dirty_on=('bbs_attach_changed',), local_only=True, refresh_s=30)
def _attach_pending(core):
    """ files being collected: sender, receiver, name83, size, total, parts (found), first (epoch), missing (part
        numbers not found yet), expires (epoch: then the parts go). [] when the BBS is off """
    inbox = _inbox(core)
    return [] if inbox is None else [_plain_row(e) for e in inbox.pending()]


def _index_names(inbox) -> set:
    names = set()
    for entry in inbox.files():
        names.add(str(entry.get('name') or ''))
        names.update(str(n) for n in entry.get('unpacked') or ())
    names.discard('')
    return names


@query('bbs.attach_get', role='operator', args={'name': str, 'offset': (int, 0), 'length': (int, GET_MAX)},
       local_only=True)
def _attach_get(core, name, offset, length):
    """ a piece of a received file: name as in bbs.attach_files (file or one of files). -> {file, size, offset,
        data (base64), eof}. Only names of the index, at most 32 KiB a call """
    if offset < 0 or not 0 < length <= GET_MAX:
        raise ValueError(f'offset >= 0, length 1..{GET_MAX}')
    inbox = _inbox(core)
    if inbox is None:
        raise JobFailed(OFF)
    if name not in _index_names(inbox):
        raise JobFailed('not in the file index')
    root = os.path.realpath(inbox.root)
    path = os.path.join(root, name)
    if not os.path.realpath(path).startswith(root + os.sep):            # a link or '..' on the way out
        raise JobFailed('not in the file index')
    try:                                                                # and no link swapped in meanwhile
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0))
    except OSError:
        raise JobFailed('file not there') from None
    with os.fdopen(fd, 'rb') as fh:
        info = os.fstat(fh.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise JobFailed('not a file')
        fh.seek(offset)
        data = fh.read(length)
    return {'file': name, 'size': info.st_size, 'offset': offset,
            'data': base64.b64encode(data).decode('ascii'), 'eof': offset + len(data) >= info.st_size}


@query('bbs.attach_folder', role='operator', local_only=True)
def _attach_folder(core):
    """ the folder of the received files on the PoPT computer (to open it there); stays local """
    inbox = _inbox(core)
    if inbox is None:
        raise JobFailed(OFF)
    return inbox.root


@query('bbs.attach_plan', role='operator', local_only=True,
       args={'sizes': list, 'zip': (bool, True), 'typ': (str, 'P')})
def _attach_plan(core, sizes, zip, typ):
    """ the send window's estimate before sending (R69, KOORDINATION>BBS-160): sizes the bytes of the chosen
        files -> {parts, too_big, minutes_1200, bytes}; an upper bound (bbs_attach.estimate), the 7PLUS formula
        stays in the core. typ 'B': the bulletin limits of the sysop. Works with the BBS off (default limits) """
    from bbs import bbs_attach
    if str(typ).upper() not in ('P', 'B'):
        raise ValueError("typ: 'P' or 'B'")
    bbs = _bbs(core)
    get_cfg = getattr(bbs, 'get_pms_cfg', None)
    pms_cfg = (get_cfg() or {}) if callable(get_cfg) else {}
    return bbs_attach.estimate(sizes, use_zip=zip, typ=str(typ).upper(), pms_cfg=pms_cfg)


@command('bbs.attach_send', role='operator', slow=True, local_only=True, key='to_call',
         args={'from_call': str, 'to_call': str, 'paths': list, 'to_bbs': (str, ''), 'zip': (bool, True),
               'prefix': (str, ''), 'home_bbs': (str, ''), 'typ': (str, 'P')})
def _attach_send(core, from_call, to_call, paths, to_bbs, zip, prefix, home_bbs, typ='P'):
    """ files of the PoPT computer as 7plus mails, one mail per part: typ 'P' (PN) or 'B' (bulletin: to_call the
        topic, to_bbs the distributor; R69, the bulletin limits of bbs_attach). The window asked before. Fails
        with the bbs_7p_* key (bbs_7p_partial: 'bbs_7p_partial: <MIDs sent>') """
    if str(typ).upper() not in ('P', 'B'):
        raise ValueError("typ: 'P' or 'B'")
    if not paths or len(paths) > SEND_PATHS_MAX:
        raise ValueError(f'1..{SEND_PATHS_MAX} paths')
    if not all(isinstance(p, str) and 0 < len(p) <= PATH_MAX for p in paths):
        raise ValueError(f'paths: text of 1..{PATH_MAX} characters')
    if _bbs(core) is None:
        raise JobFailed(OFF)
    from bbs.bbs_center_write import BbsCenterWrite
    key, mids = BbsCenterWrite(lambda: _bbs(core)).send_7plus(
        dict(from_call=from_call, to_call=to_call, to_bbs=to_bbs, typ=str(typ).upper(), paths=list(paths), zip=zip,
             prefix=prefix, home_bbs=home_bbs))
    if key == 'bbs_7p_ok':
        return None
    if mids:
        raise JobFailed(f"{key}: {' '.join(str(m) for m in mids)}")
    raise JobFailed(key)


ACTIONS = ('block', 'unblock')     # = gui/bbs_gui/bbs_status_view.ACT_*; 'now' is bbs.fwd_start (KOORDINATION>BBS-101)


@snapshot('bbs.state', role='admin', dirty_on=('bbs_changed',), local_only=True, refresh_s=1)
def _state(core):
    """ the BBS overview (BBS.get_status_snapshot, memory only): on, bbs_call, h_addr, fwd_on, fwd_paused, active,
        new, hold, queue, partners [{call, port_id, state, progress, q_pn, q_bl, last_ts, last_ok, next_ts, errors,
        reason, speed}], more, events [{ts, kind, partner, text, severity}]. {'on': False} when the BBS is off """
    bbs = _bbs(core)
    if bbs is None:
        return {'on': False}
    snap = dict(bbs.get_status_snapshot() or {})
    snap.pop('ts', None)                            # the build time only: no new version every second
    snap['on'] = True
    return snap


EVENTS_PAGE_BYTES = 160 * 1024      # PRIO 119 (b): a page of bbs.events stays well under the wire limit (P147)


@query('bbs.events', role='admin', local_only=True,
       args={'kinds': (list, []), 'partner': (str, ''), 'severity': (str, ''), 'since_seq': (int, 0),
             'before_seq': (int, 0), 'limit': (int, 200)})
def _events(core, kinds=(), partner='', severity='', since_seq=0, before_seq=0, limit=200):
    """ PRIO 119 (b): the BBS event log (bbs_events, memory, 500 events): {events [{seq, ts, kind, partner, bid,
        text, severity, detail}] oldest first, last_seq, more, first_seq, kinds}. The newest `limit` (1..500) after
        since_seq / before before_seq; a page ends at EVENTS_PAGE_BYTES (the oldest left out). more: older events
        of the filter are left out - the next page with before_seq = first_seq ("weiter ab ..."). Polling: since_seq
        = last_seq. ValueError for a wrong argument """
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    res = dict(bbs.get_events(kinds=list(kinds or []), partner=partner, severity=severity, since_seq=since_seq,
                              before_seq=before_seq, limit=limit))
    events = list(res.get('events') or [])
    keep, size = [], 0
    for event in reversed(events):                  # newest first: the page keeps the newest
        size += len(json.dumps(event)) + 1          # ASCII escapes: never shorter than the wire text
        if keep and size > EVENTS_PAGE_BYTES:
            break
        keep.append(event)
    keep.reverse()
    res['more'] = bool(res.get('more')) or len(keep) < len(events)
    res['events'] = keep
    res['first_seq'] = keep[0]['seq'] if keep else 0
    return res


# ---------------------------------------------------------------- P120: the diagnose tabs of the BBS window
RX_READ_BYTES = 160 * 1024      # P120: the wire text of one rx_error read stays well under 256 KiB
# KOORDINATION>BBS-588 (Security reads it in R84): the five names are open to a network admin (N172: a remote admin
# may all); reading and deleting a kept mail is audited with its file name only, never with its content


def _rx_audit(action: str, name) -> None:
    try:
        from core.security import get_security
        get_security().audit('bbs', action, name=str(name or '')[:80])
    except Exception as ex:      # noqa: BLE001 - the audit never breaks the read
        logging.getLogger('PoPT').warning(f"BBS UI-Port: {action}: audit not written ({ex!r})")


@query('bbs.hold_log', role='admin', local_only=False, args={'offset': (int, 0), 'limit': (int, 100)})
def _hold_log(core, offset=0, limit=100):
    """ P120: a page of the hold log (pms_hold_log, newest first, 100 a page, the newest 1000): {rows [{ts, bid,
        msgid, action, reason, reason_key, reason_arg, reason_text, by_call, via}], offset, next} """
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    return bbs.get_hold_log(offset=offset, limit=limit)


@query('bbs.rx_errors', role='admin', local_only=False)
def _rx_errors(core):
    """ P120: the mails kept in data/bbs/rx_error/ (stored '+' but not storable), without their text: [{name, size,
        mtime, reason, partner, bid, time}] newest first, at most 200 """
    from bbs import bbs_rx_error_store as rx
    return rx.list_rx_errors(rx.RX_ERROR_DIR)


@query('bbs.rx_error_read', role='admin', local_only=False, args={'name': str})
def _rx_error_read(core, name):
    """ P120: one of them, the text cut at 64 KiB: {name, size, text, cut}; only a name of bbs.rx_errors """
    from bbs import bbs_rx_error_store as rx
    got = rx.read_rx_error(name, rx.RX_ERROR_DIR)
    if got is None:
        raise ValueError('name: not a file of bbs.rx_errors')
    _rx_audit('bbs_rx_error_read', got.get('name', name))
    while len(json.dumps(got['text'])) > RX_READ_BYTES:     # latin-1 escapes: up to 6 bytes a character (P147)
        got['text'], got['cut'] = got['text'][:len(got['text']) * 4 // 5], True
    return got


@command('bbs.rx_error_delete', role='admin', local_only=False, result=True, args={'name': str})
def _rx_error_delete(core, name):
    """ P120: deletes one of them (the window asks first); False: no such file """
    from bbs import bbs_rx_error_store as rx
    done = rx.delete_rx_error(name, rx.RX_ERROR_DIR)
    if done:
        _rx_audit('bbs_rx_error_delete', name)
    return done


@query('bbs.fwdneg_log', role='admin', local_only=False, args={'since_seq': (int, 0)})
def _fwdneg_log(core, since_seq=0):
    """ P120: the step lines of the running and last FWDNEG runs (memory, 200; never an answer or a code):
        {steps [{seq, ts, call, side, text}] oldest first after since_seq, last_seq}. Polling: since_seq = last_seq """
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    return bbs.get_fwdneg_log(since_seq=since_seq)


@command('bbs.action', role='admin', local_only=True, args={'action': str, 'call': str})
def _action(core, action, call):
    """ the status view's right click on a partner: action 'block' or 'unblock' ('forward now' is bbs.fwd_start).
        Fails with 'refused' """
    if action not in ACTIONS:
        raise ValueError(f'action one of {ACTIONS}')
    call = call.strip().upper()
    if not 0 < len(call) <= 9:
        raise ValueError('call: 1..9 characters')
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    ok = bool((bbs.fwd_block if action == 'block' else bbs.fwd_unblock)(call))
    core.ui_events.publish('bbs_changed', what='status')
    if not ok:
        raise JobFailed('refused')


@snapshot('bbs.fwd_partners', role='admin', dirty_on=('bbs_changed',), local_only=True, refresh_s=5)
def _fwd_partners(core):
    """ the configured forward partners, sorted: [{call, connect}] - connect False: the partner calls us
        ('no connect'), 'all partners' leaves it out. [] when the BBS is off """
    bbs = _bbs(core)
    if bbs is None:
        return []
    out = []
    for call in bbs.get_fwd_partner_calls():
        cfg = dict(bbs.get_fwdCfg(call) or {})
        out.append({'call': str(call), 'connect': not cfg.get('noConnect', False)})
    return out


@command('bbs.fwd_start', role='admin', local_only=True, args={'call': str})
def _fwd_start(core, call):
    """ 'Start forward now' for one partner (also while blocked or waiting). Fails with the bbs_fwd_start_* key
        that says why nothing started; ok = started """
    call = call.strip().upper()
    if not 0 < len(call) <= 9:
        raise ValueError('call: 1..9 characters')
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    ok, reason = bbs.fwd_start(call)
    core.ui_events.publish('bbs_changed', what='status')
    if not ok:
        raise JobFailed(str(reason))


QUEUE_ROWS_MAX = 10000          # rows of bbs.fwd_queue (newest kept)
# TW-P147-3 (R75): bbs.fwd_queue (1.2 MB at the live size of 7000 rows) and bbs.fwd_q_state (every queue entry of
# every partner: 251 KB at x1, 2.5 MB at x10) broke off over the network. The window reads pages now; the state
# has the counts, the entries of one partner come by bbs.fwd_q_partner.
PAGE_MAX = 500                  # rows of one bbs.fwd_queue_page / bbs.fwd_q_partner (a row of the table < 300 bytes)
PAGE_DEFAULT = 200
PAGE_BYTES = 128 * 1024         # a page ends before its text reaches this (long subjects; wire: 256 KiB)
FILTER_MAX = 40                 # characters of a text filter
PARTNER_VIEWS = ('counters', 'queue', 'next_q')
FWD_IDS_MAX = 500               # entries of one bbs.fwd_q_delete
QUEUE_ATTR = '_bbs_fwd_queue'   # on the core: {'active_only', 'rows', 'ts'} of the last bbs.fwd_queue_load
QUEUE_NEXT_ATTR = '_bbs_fwd_queue_next'     # loaded by the worker, taken over in the core round


_core_round_n = itertools.count(1)


def _in_core_round(core, name: str, fnc, refused: str):
    """ fnc() as a fast job: in the core tasker round, where the BBS tasker reads its memory too (no race with
        a slow job in the worker thread; KOORDINATION>BBS-102). A unique job name, so a refusal can only mean a
        full queue or shutdown: then JobFailed(refused) - the user learns that this part was not done (BBS-103) """
    if not core.ui_jobs.submit(f'{name}#{next(_core_round_n)}', fnc, slow=False, notify=False):
        raise JobFailed(refused)


def _num(value, default=0):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else default


@snapshot('bbs.fwd_q_state', role='admin', dirty_on=('bbs_changed',), local_only=True, refresh_s=1)
def _fwd_q_state(core):
    """ the forward queue window (memory only): ports {port_id: {block_timer (epoch), block_byte_c, block_tasks}},
        partners {call: port_id}. TW-P147-3 (R75): the counters, statistic and queues of a partner come by
        bbs.fwd_q_partner, the statistic of all by bbs.fwd_q_stats (x50: 5000 partners in 100 KB, was 2.5 MB at
        x10). {} parts when the BBS is off """
    bbs = _bbs(core)
    if bbs is None:
        return {'ports': {}, 'partners': {}}
    return {'ports': _ports(bbs), 'partners': {str(call): _port_of(bbs, call)
                                               for call in dict(bbs.get_bbsQ_vars() or {})}}


def _port_of(bbs, call) -> int:
    port_id = dict(bbs.get_fwdCfg(call) or {}).get('port_id', -1)
    return port_id if isinstance(port_id, int) and not isinstance(port_id, bool) else -1


def _ports(bbs) -> dict:
    ports = {}
    for port_id, var in dict(bbs.get_fwdPort_vars() or {}).items():
        var = dict(var or {})
        ports[int(port_id)] = {'block_timer': _num(var.get('block_timer')),
                               'block_byte_c': _num(var.get('block_byte_c')),
                               'block_tasks': len(list(var.get('block_fwd_tasks') or []))}
    return ports


def _statistic(var: dict) -> dict:
    return {str(k): _num(v) for k, v in dict(var.get('bbs_fwd_statistic') or {}).items()}


def _counters(bbs, call: str, var: dict) -> dict:
    """ one partner: {port_id, byte_c, error_c, timeout (epoch), queue_n, queue_bytes, done, next_n, statistic
        {counter: n}, info {bps, measured, runs, aborts, fail_since, last_good, balance_pn, bl_group} (PRIO 101 c,
        BBS.fwd_partner_info; {} when unknown)} """
    queue = _open_entries(var)
    return {'port_id': _port_of(bbs, call),
            'byte_c': _num(var.get('bbs_fwd_byte_c')), 'error_c': _num(var.get('bbs_fwd_error_c')),
            'timeout': _num(var.get('bbs_fwd_timeout')),
            'queue_n': len(queue), 'queue_bytes': sum(row[3] for row in queue),
            'done': len(dict(var.get('bbs_fwd_q') or {})) - len(queue) + int(_num(var.get('bbs_fwd_done_c'))),
            'next_n': len(list(var.get('bbs_fwd_next_q') or [])),
            'statistic': _statistic(var),
            'info': _partner_infos(bbs, call).get(call, {})}


def _open_entries(var: dict) -> list:
    """ the open forward entries (flag F / S=) of a partner: [[bid, typ, msg_size, bytes_to_send]] """
    out = []
    for entry in list(dict(var.get('bbs_fwd_q') or {}).values()):
        entry = dict(entry or {})
        if entry.get('flag', '') in ('F', 'S='):
            out.append([str(entry.get('bid', '')), str(entry.get('typ', '')), _num(entry.get('msg_size')),
                        _num(entry.get('bytes_to_send'))])
    return out


def _page_args(offset, limit):
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError('offset: a number >= 0')
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= PAGE_MAX:
        raise ValueError(f'limit: a number 1..{PAGE_MAX}')


@query('bbs.fwd_q_partner', role='admin', local_only=True,
       args={'call': str, 'view': (str, 'queue'), 'offset': (int, 0), 'limit': (int, PAGE_DEFAULT)})
def _fwd_q_partner(core, call, view='queue', offset=0, limit=PAGE_DEFAULT):
    """ TW-P147-3: one partner - view 'counters': {call, view, partner (bbs_ui_port._counters, None for an unknown
        partner)}; 'queue' / 'next_q': a page of its open queue (rows [bid, typ, msg_size, bytes_to_send], flag F /
        S=) or next queue (rows [bid]): {call, view, total, offset, rows, more}, an unknown partner: total 0 """
    call = _call_arg(call)
    if view not in PARTNER_VIEWS:
        raise ValueError(f'view one of {PARTNER_VIEWS}')
    _page_args(offset, limit)
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    all_vars = dict(bbs.get_bbsQ_vars() or {})
    var = dict(all_vars.get(call) or {})
    if view == 'counters':
        return {'call': call, 'view': view, 'partner': _counters(bbs, call, var) if call in all_vars else None}
    rows = _open_entries(var) if view == 'queue' else [[str(b)] for b in list(var.get('bbs_fwd_next_q') or [])]
    page = rows[offset:offset + limit]
    return {'call': call, 'view': view, 'total': len(rows), 'offset': offset, 'rows': page,
            'more': offset + len(page) < len(rows)}


@query('bbs.fwd_q_stats', role='admin', local_only=True, args={'offset': (int, 0), 'limit': (int, PAGE_DEFAULT)})
def _fwd_q_stats(core, offset=0, limit=PAGE_DEFAULT):
    """ TW-P147-3: a page of the statistic of all partners, sorted by call: {total, offset, rows [[call,
        {counter: n}]], more} """
    _page_args(offset, limit)
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    all_vars = dict(bbs.get_bbsQ_vars() or {})
    calls = sorted(str(c) for c in all_vars)
    page = [[call, _statistic(dict(all_vars.get(call) or {}))] for call in calls[offset:offset + limit]]
    return {'total': len(calls), 'offset': offset, 'rows': page, 'more': offset + len(page) < len(calls)}


def _partner_infos(bbs, only=None) -> dict:
    """ BBS.fwd_partner_info as plain values (numbers, None, text, bool), of one partner (only) or all; {} when it
        fails """
    fnc = getattr(bbs, 'fwd_partner_info', None)
    try:
        raw = dict(fnc() or {}) if callable(fnc) else {}
    except Exception as ex:     # noqa: BLE001 - the window shows the counters without the partner values
        import logging
        from cfg.log_helpers import log_throttled
        from cfg.logger_config import logger
        log_throttled(logger, logging.WARNING, ('fwd_partner_info', type(ex).__name__),
                      f'bbs.fwd_q_state: partner values not readable ({type(ex).__name__})')
        return {}
    out = {}
    for call, info in raw.items():
        if only is not None and str(call) != only:
            continue
        info = dict(info or {}) if isinstance(info, dict) else {}
        num = {k: (_num(info.get(k), None)) for k in ('bps', 'fail_since', 'last_good')}
        out[str(call)] = dict(num, measured=int(_num(info.get('measured'))), runs=int(_num(info.get('runs'))),
                              aborts=int(_num(info.get('aborts'))), balance_pn=info.get('balance_pn') is True,
                              bl_group=str(info.get('bl_group') or '')[:20])
    return out


@snapshot('bbs.fwd_queue', role='admin', local_only=True, refresh_s=3600)
def _fwd_queue(core):
    """ the forward queue table of the last bbs.fwd_queue_load: {active_only, ts (epoch, 0 = never loaded),
        rows [[FWDID, BID, from_call, from_bbs, to_call, to_bbs, fwd_bbs, typ, subject, size, flag, tx_time]]
        as text, newest last, at most 10000 }. Built again only when a load arrived (marked dirty then) """
    hit = getattr(core, QUEUE_ATTR, None) or {}
    return {'active_only': bool(hit.get('active_only', True)), 'ts': hit.get('ts', 0), 'rows': hit.get('rows', [])}


# column of a queue table row (bbs.fwd_queue rows)
Q_FWDID, Q_BID, Q_FROM, Q_FROM_BBS, Q_TO, Q_TO_BBS, Q_FWD_BBS, Q_TYP, Q_SUBJECT, Q_SIZE, Q_FLAG, Q_TX = range(12)


@query('bbs.fwd_queue_page', role='admin', local_only=True,
       args={'offset': (int, 0), 'limit': (int, PAGE_DEFAULT), 'partner': (str, ''), 'typ': (str, ''),
             'flag': (str, ''), 'text': (str, ''), 'newest_first': (bool, True)})
def _fwd_queue_page(core, offset=0, limit=PAGE_DEFAULT, partner='', typ='', flag='', text='', newest_first=True):
    """ TW-P147-3: a page of the table of the last bbs.fwd_queue_load (memory, no DB): {active_only, ts (0 = never
        loaded), all (rows of the table), total (rows of the filter), offset, rows, more, notes}. notes (T3, 3.8.1):
        one dict per row of the page - {'refused_by': X} on a refused row with a reroute, {'rerouted_from': X} on
        its new row, {} else. Filters: partner (the
        forward BBS), typ (P/B), flag (e.g. F, S=, $), text (in BID, from, to, subject; any case) """
    _page_args(offset, limit)
    for name, value, size in (('partner', partner, 9), ('typ', typ, 1), ('flag', flag, 3), ('text', text, FILTER_MAX)):
        if not isinstance(value, str) or len(value) > size:
            raise ValueError(f'{name}: at most {size} characters')
    hit = getattr(core, QUEUE_ATTR, None) or {}
    rows = list(hit.get('rows') or [])
    partner, typ, flag, text = partner.strip().upper(), typ.strip().upper(), flag.strip().upper(), text.strip().lower()

    def match(row) -> bool:
        if len(row) <= Q_TX:
            return False
        if partner and str(row[Q_FWD_BBS]).upper() != partner:
            return False
        if typ and str(row[Q_TYP]).upper() != typ:
            return False
        if flag and str(row[Q_FLAG]).upper() != flag:
            return False
        return not text or any(text in str(row[i]).lower() for i in (Q_BID, Q_FROM, Q_FROM_BBS, Q_TO, Q_TO_BBS,
                                                                      Q_SUBJECT))
    sel = [row for row in (reversed(rows) if newest_first else rows) if match(row)]
    page, size = [], 0
    for row in sel[offset:offset + limit]:
        size += len(json.dumps(row)) + 1                        # as ASCII: the wire text is not longer
        if page and size > PAGE_BYTES:
            break
        page.append(row)
    from bbs.bbs_fwd_reroute import row_note
    marks = hit.get('marks') or {}
    notes = [row_note(marks, row[Q_BID], row[Q_FWD_BBS], row[Q_FLAG]) for row in page]
    return {'active_only': bool(hit.get('active_only', True)), 'ts': hit.get('ts', 0), 'all': len(rows),
            'total': len(sel), 'offset': offset, 'rows': page, 'more': offset + len(page) < len(sel),
            'notes': notes}


@command('bbs.fwd_queue_load', role='admin', slow=True, local_only=True, key='', args={'active_only': (bool, True)})
def _fwd_queue_load(core, active_only):
    """ reads the forward queue table from the DB (worker thread); the window gets it as bbs.fwd_queue after
        bbs_changed(what='fwd_queue') """
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    import time
    rows = [['' if v is None else str(v) for v in row]
            for row in list(bbs.get_active_fwd_q_tab(active_only=active_only) or [])[-QUEUE_ROWS_MAX:]]
    from bbs import bbs_fwd_reroute
    get_db = getattr(bbs, 'get_db', None)
    marks = bbs_fwd_reroute.marks_for(get_db() if callable(get_db) else None,
                                      [row[Q_BID] for row in rows if len(row) > Q_BID])
    setattr(core, QUEUE_NEXT_ATTR, {'active_only': active_only, 'rows': rows, 'ts': time.time(), 'marks': marks})
    _in_core_round(core, 'bbs.fwd_queue_load:store', lambda: _store_queue(core),
                   'core busy: the loaded table was not taken over, please load again')


def _store_queue(core):
    """ core round: the newest load becomes the table of bbs.fwd_queue (only this snapshot is built again) """
    entry = getattr(core, QUEUE_NEXT_ATTR, None)
    if entry is None:
        return
    setattr(core, QUEUE_ATTR, entry)
    setattr(core, QUEUE_NEXT_ATTR, None)
    core.ui_snapshots.mark_dirty('bbs.fwd_queue')
    core.ui_events.publish('bbs_changed', what='fwd_queue')


def _call_arg(call: str) -> str:
    call = call.strip().upper()
    if not 0 < len(call) <= 9:
        raise ValueError('call: 1..9 characters')
    return call


def _changed(core, what='status'):
    core.ui_events.publish('bbs_changed', what=what)


@command('bbs.fwd_q_delete', role='admin', slow=True, local_only=True, key='',
         args={'fwd_ids': list, 'calls': (list, [])})
def _fwd_q_delete(core, fwd_ids, calls):
    """ deletes forward entries (FWDID) from the queue table (worker thread) and then, in the core round, clears
        the memory queue of the partners (calls), which the BBS builds again - as the queue window's 'delete' did """
    if not 0 < len(fwd_ids) <= FWD_IDS_MAX or not all(isinstance(f, str) and 0 < len(f) <= 64 for f in fwd_ids):
        raise ValueError(f'fwd_ids: 1..{FWD_IDS_MAX} texts')
    if len(calls) > 50:
        raise ValueError('calls: at most 50')
    calls = sorted({_call_arg(c) for c in calls if isinstance(c, str)})
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    bbs.del_fwd_q_by_FWD_ID(list(fwd_ids))

    def clear_memory():
        mem = _bbs(core)
        for call in calls:
            if mem is not None:
                mem.del_bbs_fwdQ(call)
        _changed(core)
    _in_core_round(core, 'bbs.fwd_q_delete:' + ','.join(calls), clear_memory,
                   'core busy: deleted in the database, but the partners\' queues in memory were not cleared')


@command('bbs.fwd_q_reoffer', role='admin', slow=True, local_only=True, key='', result=True,
         args={'fwd_ids': list})
def _fwd_q_reoffer(core, fwd_ids):
    """ R83 user finding (bbs_forward.md 3.4.1): 'Offer again' for given-up forward entries (EL '=' / no answer too
        long, EO, EE): DB in the worker thread, then the memory queue in the core round. -> rows changed """
    if not 0 < len(fwd_ids) <= FWD_IDS_MAX or not all(isinstance(f, str) and 0 < len(f) <= 64 for f in fwd_ids):
        raise ValueError(f'fwd_ids: 1..{FWD_IDS_MAX} texts')
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    rows = bbs.fwd_reoffer_db(list(fwd_ids))

    def memory():
        mem = _bbs(core)
        if mem is not None:
            mem.fwd_reoffer_memory(rows)
        _changed(core)
    if rows:
        _in_core_round(core, 'bbs.fwd_q_reoffer', memory,
                       'core busy: offered again in the database, the queue in memory follows at its next build')
    return len(rows)


@command('bbs.timeout_reset', role='admin', local_only=True, args={'call': str})
def _timeout_reset(core, call):
    """ the partner's forward timeout ends now (the queue window's 'reset timeout') """
    call = _call_arg(call)
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    if call not in dict(bbs.get_bbsQ_vars() or {}):
        raise JobFailed('unknown partner')
    bbs.reset_bbs_timeout_fnc(call)
    _changed(core)


@command('bbs.port_block_reset', role='admin', local_only=True, args={'port_id': int})
def _port_block_reset(core, port_id):
    """ the forward block of the port ends now (the queue window's 'Reset Block') """
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    if port_id not in dict(bbs.get_fwdPort_vars() or {}):
        raise JobFailed('no forward port')
    bbs.reset_port_block_fnc(port_id)
    _changed(core)


@command('bbs.statistic_reset', role='admin', local_only=True, key='')
def _statistic_reset(core):
    """ the forward statistic of every partner starts again from 0 (the window asked before) """
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    bbs.reset_bbs_statistic()
    _changed(core)


# PRIO 153 T4 (bbs_netx.md 3.11.2, SECURITY>BBS-121): the WP ask buttons; admin, local only, a configured partner only
def _wp_ask(core, fnc_name, *args):
    from bbs import bbs_wp_link
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    try:
        done = getattr(bbs_wp_link, fnc_name)(bbs, *args)
    except bbs_wp_link.AskRefused as ex:
        raise JobFailed(str(ex)) from None
    _changed(core, 'wp_ask')
    return bool(done)


@query('bbs.wp_ask_state', role='admin', local_only=True)
def _wp_ask_state(core):
    """ {partner: {kind, requests, open, done, no_answer, cut, todo, start, ended, next}} - counters, no calls """
    from bbs import bbs_wp_link
    bbs = _bbs(core)
    return {} if bbs is None else bbs_wp_link.ask_summary(bbs)


@command('bbs.wp_ask_start', role='admin', local_only=True, result=True, args={'partner': str, 'calls': list})
def _wp_ask_start(core, partner, calls):
    """ a run at a configured partner: calls/patterns (at most 100), [] = all; False: one runs already """
    return _wp_ask(core, 'button_start', partner, calls)


@command('bbs.wp_ask_cancel', role='admin', local_only=True, result=True, args={'partner': str})
def _wp_ask_cancel(core, partner):
    """ the open patterns dropped; a late answer reads as an ordinary update """
    return _wp_ask(core, 'button_cancel', partner)


@command('bbs.wp_ask_restart', role='admin', local_only=True, result=True, args={'partner': str})
def _wp_ask_restart(core, partner):
    """ the run again from its start """
    return _wp_ask(core, 'button_restart', partner)


# PRIO 154 T6 (bbs_forward.md 3.8.2, Security released the name 29.12.): the hint list for the message center
NOROUTE_KEYS = ('bid', 'answers', 'box', 'time', 'pattern', 'why')


@query('bbs.noroute_hints', role='admin', local_only=True)
def _noroute_hints(core):
    """ [{bid, answers, box, time, pattern, why}] newest last - no subject, no text; [] while the BBS is off """
    from bbs import bbs_noroute
    bbs = _bbs(core)
    if bbs is None:
        return []
    return [{k: row.get(k) for k in NOROUTE_KEYS} for row in bbs_noroute.get_hints(bbs).rows()]


# A7 housekeeping (doc/protokolle/bbs_housekeeping.md 7; classes RECHTE>BBS-9, SECURITY>BBS-129): hk_status is open
# to a network admin (numbers and settings only); hk_confirm / hk_run_now stay at the core's computer
# (net_admin.CORE_ONLY) until DEV-Core's step-up (STEP_UP / STEP_UP_IF dry_run_over, CORE>BBS-28) is in.
@query('bbs.hk_status', role='admin')
def _hk_status(core):
    """ {cfg: {...}, rules: n, last_run, last_result: {stage: n}, confirmed: epoch} - numbers only, no mail """
    bbs = _bbs(core)
    return {} if bbs is None else bbs.housekeeping_status()


@command('bbs.hk_confirm', role='admin', local_only=True, result=True)
def _hk_confirm(core):
    """ ends the dry run; False: it was over already or the save was refused """
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    return bool(bbs.housekeeping_confirm())


@command('bbs.hk_run_now', role='admin', slow=True, local_only=True, result=True, key='')
def _hk_run_now(core):
    """ one run now in the job worker (portions, waits for a forward session as the night step) -> stage numbers """
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    report = bbs.housekeeping_night()
    return {k: v for k, v in report.items() if isinstance(v, (bool, int, str))}

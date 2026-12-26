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

The attachments are operator (sender calls are QSO content); state and action are admin (hold count, error
reasons with addresses, sysop actions). All local only: paths on the PoPT computer never leave it; a network
release of the rest is DEV-Security's (S3). The snapshots are built again on bbs_attach_changed, which the
inbox's worker publishes after the index or the spool changed.
Tk-free, imports only core.ui_port, the BBS facade and the standard library.
"""
import base64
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
        partners {call: {port_id, byte_c, error_c, timeout (epoch), queue [[bid, typ, msg_size, bytes_to_send]]
        (flag F / S=), done, next_q [bid], statistic {counter: n}, info {bps, measured, runs, aborts, fail_since,
        last_good, balance_pn, bl_group} (PRIO 101 c, BBS.fwd_partner_info; {} when unknown)}}. {} parts when
        the BBS is off """
    bbs = _bbs(core)
    if bbs is None:
        return {'ports': {}, 'partners': {}}
    ports = {}
    for port_id, var in dict(bbs.get_fwdPort_vars() or {}).items():
        var = dict(var or {})
        ports[int(port_id)] = {'block_timer': _num(var.get('block_timer')),
                               'block_byte_c': _num(var.get('block_byte_c')),
                               'block_tasks': len(list(var.get('block_fwd_tasks') or []))}
    partners = {}
    infos = _partner_infos(bbs)
    for call, var in dict(bbs.get_bbsQ_vars() or {}).items():
        var = dict(var or {})
        queue, done = [], 0
        for entry in list(dict(var.get('bbs_fwd_q') or {}).values()):
            entry = dict(entry or {})
            if entry.get('flag', '') in ('F', 'S='):
                queue.append([str(entry.get('bid', '')), str(entry.get('typ', '')), _num(entry.get('msg_size')),
                              _num(entry.get('bytes_to_send'))])
            else:
                done += 1
        port_id = dict(bbs.get_fwdCfg(call) or {}).get('port_id', -1)
        partners[str(call)] = {
            'port_id': port_id if isinstance(port_id, int) else -1,
            'byte_c': _num(var.get('bbs_fwd_byte_c')), 'error_c': _num(var.get('bbs_fwd_error_c')),
            'timeout': _num(var.get('bbs_fwd_timeout')), 'queue': queue,
            'done': done + int(_num(var.get('bbs_fwd_done_c'))),
            'next_q': [str(b) for b in list(var.get('bbs_fwd_next_q') or [])],
            'statistic': {str(k): _num(v) for k, v in dict(var.get('bbs_fwd_statistic') or {}).items()},
            'info': infos.get(str(call), {})}
    return {'ports': ports, 'partners': partners}


def _partner_infos(bbs) -> dict:
    """ BBS.fwd_partner_info as plain values (numbers, None, text, bool); {} when it fails """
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
    setattr(core, QUEUE_NEXT_ATTR, {'active_only': active_only, 'rows': rows, 'ts': time.time()})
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

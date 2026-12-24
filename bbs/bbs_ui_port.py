"""
S2 facade of the BBS (core/ui_port/REGISTRIEREN.md), PRIO 88 stage 4: the 7PLUS attachments for the message center.

    bbs.attach_files    snapshot  the received files (index of data/bbs/files/)
    bbs.attach_pending  snapshot  files being collected (spool)
    bbs.attach_get      query     a piece of a file of the index, base64 (never a free path)
    bbs.attach_folder   query     the folder of the received files (a path on the PoPT computer)
    bbs.attach_send     command   files of the PoPT computer as 7PLUS PN (BbsCenterWrite.send_7plus)
    bbs.state           snapshot  the BBS overview of the main window (GUI-294 Q11): get_status_snapshot (admin)
    bbs.action          command   forward now / block / release a partner (the status view's right click; admin)
    bbs.fwd_partners    snapshot  the forward partners: call, connect (outgoing connect allowed) (Fern-GUI S2 order 6)
    bbs.fwd_start       command   forward to one partner now; job_done error = the bbs_fwd_start_* key (admin)

The attachments are operator (sender calls are QSO content); state and action are admin (hold count, error
reasons with addresses, sysop actions). All local only: paths on the PoPT computer never leave it; a network
release of the rest is DEV-Security's (S3). The snapshots are built again on bbs_attach_changed, which the
inbox's worker publishes after the index or the spool changed.
Tk-free, imports only core.ui_port, the BBS facade and the standard library.
"""
import base64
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
        repaired, unpacked (names below the folder), unzip ('' / 'ok' / 'refused: reason'); file = name and
        files = unpacked (the same, for the leak scan). [] when the BBS is off """
    inbox = _inbox(core)
    if inbox is None:
        return []
    rows = []
    for entry in inbox.files():
        row = _plain_row(entry)
        # CORE>BBS-17: the leak scan takes values under file / files as file names (name may be a person's name)
        row['file'], row['files'] = row.get('name'), list(row.get('unpacked') or [])
        rows.append(row)
    return rows


@snapshot('bbs.attach_pending', role='operator', dirty_on=('bbs_attach_changed',), local_only=True, refresh_s=30)
def _attach_pending(core):
    """ files being collected: sender, receiver, name83, size, total, parts (found), first (epoch). [] when the
        BBS is off """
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
    """ a piece of a received file: name as in bbs.attach_files (name or one of unpacked). -> {name, size, offset,
        data (base64), eof}; file = name. Only names of the index, at most 32 KiB a call """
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
    return {'name': name, 'file': name, 'size': info.st_size, 'offset': offset,
            'data': base64.b64encode(data).decode('ascii'), 'eof': offset + len(data) >= info.st_size}


@query('bbs.attach_folder', role='operator', local_only=True)
def _attach_folder(core):
    """ the folder of the received files on the PoPT computer (to open it there); stays local """
    inbox = _inbox(core)
    if inbox is None:
        raise JobFailed(OFF)
    return inbox.root


@command('bbs.attach_send', role='operator', slow=True, local_only=True, key='to_call',
         args={'from_call': str, 'to_call': str, 'paths': list, 'to_bbs': (str, ''), 'zip': (bool, True),
               'prefix': (str, ''), 'home_bbs': (str, '')})
def _attach_send(core, from_call, to_call, paths, to_bbs, zip, prefix, home_bbs):
    """ files of the PoPT computer as 7plus PN, one mail per part (PN only). The window asked before. Fails with
        the bbs_7p_* key (bbs_7p_partial: 'bbs_7p_partial: <MIDs sent>') """
    if not paths or len(paths) > SEND_PATHS_MAX:
        raise ValueError(f'1..{SEND_PATHS_MAX} paths')
    if not all(isinstance(p, str) and 0 < len(p) <= PATH_MAX for p in paths):
        raise ValueError(f'paths: text of 1..{PATH_MAX} characters')
    if _bbs(core) is None:
        raise JobFailed(OFF)
    from bbs.bbs_center_write import BbsCenterWrite
    key, mids = BbsCenterWrite(lambda: _bbs(core)).send_7plus(
        dict(from_call=from_call, to_call=to_call, to_bbs=to_bbs, typ='P', paths=list(paths), zip=zip,
             prefix=prefix, home_bbs=home_bbs))
    if key == 'bbs_7p_ok':
        return None
    if mids:
        raise JobFailed(f"{key}: {' '.join(str(m) for m in mids)}")
    raise JobFailed(key)


ACTIONS = ('now', 'block', 'unblock')               # = gui/bbs_gui/bbs_status_view.ACT_*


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
    """ the status view's right click on a partner: action 'now' (forward now), 'block' or 'unblock'. Fails with
        the bbs_fwd_start_* key (now) or 'refused' """
    if action not in ACTIONS:
        raise ValueError(f'action one of {ACTIONS}')
    call = call.strip().upper()
    if not 0 < len(call) <= 9:
        raise ValueError('call: 1..9 characters')
    bbs = _bbs(core)
    if bbs is None:
        raise JobFailed(OFF)
    if action == 'now':
        ok, reason = bbs.fwd_start(call)
    else:
        ok, reason = bool((bbs.fwd_block if action == 'block' else bbs.fwd_unblock)(call)), 'refused'
    core.ui_events.publish('bbs_changed', what='status')
    if not ok:
        raise JobFailed(str(reason))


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

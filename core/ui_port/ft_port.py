"""
S2 (Fern-GUI), the send dialog of a file transfer (KOORDINATION>CORE-93 b, GUI>KOORDINATION-309 1;
gui/ft/guiFileTX.py):

    query   ft_offer(ch_id)       what the dialog shows before OK, None without a connection:
                                  {ch_id, peer, direct, usable, alive, auto_protocol, why, baud, protocols}
                                  peer/direct as ft_status.peer (direct: the call is checked), usable False: the
                                  connection is bound to an external program (app_bind), alive False: the link is
                                  gone or going; auto_protocol/why: DIDADIT if the station announced 'D' in its
                                  ID, else AutoBin (why = the string key of the reason); baud of the port (0 =
                                  unknown); protocols = cfg.constant.FT_MODES
    command ft.send(ch_id, paths, protocol='auto', zip=False, tx_wait=0)
                                  queues the files on the connection as OK did: one FileTransport per file
                                  (several YAPP files as one batch) or, with zip, one archive of all. The files
                                  are read in the FileTransport's own load worker, the command itself only
                                  stats them - so it runs in the core round, where the connection reads its
                                  ft_queue (no race with a worker thread). JobFailed with the dialog's string
                                  key: ft_send_no_conn, ft_send_app_bind, ft_send_link_gone,
                                  'ft_send_files_bad: a, b', 'ft_send_zip_error: text'

R58 (KOORDINATION>FILETRANSFER-45/46, DEV-FileTransfer): the FT manager and the accept bar (gui/ft/guiFT_Manager.py,
guiFT_AskBar.py), all local_only (DEV-Security decides on network use after its review; ft_paths stays local):

    query   ft_rows               running and queued transfers (ft_status.active_rows), at most ROWS_MAX
    query   ft_asks               open accept questions (ft_ask.pending), at most ROWS_MAX
    query   ft_history            {ok, reason, entries}: the FT history, newest first, at most ROWS_MAX
    query   ft_uploads (slow)     {share_enabled, upload_enabled, uploads}: the upload quarantine, at most ROWS_MAX
    query   ft_paths (admin)      folders of this computer for 'open folder'
    command ft.ask_available(flag), ft.answer(ask_id, accept|deny), ft.abort(key), ft.pause(key),
            ft.wait(key, seconds)                                                       (operator)
    command ft.answer_remember(ask_id, always|never), ft.remember_call(call, allow), ft.history_clear(),
            ft.upload_discard(call, name)       write config or files: admin, with an audit line

ft.send takes local paths and sends their content over the air: admin and local only (S3: Security decides
whether a network client may ever send files, and from where). ft_offer is operator (the peer call).

The helpers below are the Tk-free parts of gui/ft/guiFileTX.py and gui/ft/ft_view.py (DEV-FileTransfer), the
same logic: the core does not import gui/ (B-0049). Tk-free (Python >= 3.8).
"""
import os

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

AUTO = 'auto'
PATHS_MAX = 50                  # files of one send
PATH_LEN_MAX = 4096
TX_WAIT_MAX = 3600              # seconds between the TX blocks
PROTO_AUTOBIN, PROTO_DIDADIT = 'AutoBin', 'DIDADIT'
_GONE_STATES = (0, 1, 4)        # L2 states of a link that is gone or going (end, free, release)


# ------------------------------------------------------------------ the dialog's logic (gui/ft, Tk-free)
def auto_protocol(conn):
    """ ('DIDADIT', reason) if the station announced 'D' in its ID, else AutoBin (as ft_view.auto_protocol) """
    sid = getattr(getattr(conn, 'cli', None), 'stat_identifier', None)
    if getattr(sid, 'didadit', False):
        return PROTO_DIDADIT, 'ft_proto_auto_why_d'
    return PROTO_AUTOBIN, 'ft_proto_auto_why_bin'


def port_baud(conn) -> int:
    """ the baud rate of the connection's port, 0 unknown (as ft_view.port_baud) """
    try:
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG.get_port_CFG_fm_id(int(getattr(conn, 'port_id', -1))) or {}
        return int(cfg.get('parm_baud', 0) or 0)
    except Exception:           # noqa: no port config known - no estimate (0)
        return 0


def file_size(path: str):
    """ size in bytes or None (unreadable / not a file) - a stat, no read """
    try:
        return os.path.getsize(path) if os.path.isfile(path) and os.access(path, os.R_OK) else None
    except (OSError, ValueError):
        return None


def usable(conn) -> bool:
    """ a connection files can be queued on: not bound to an external program (TNC emulation, app_bind) """
    return conn is not None and hasattr(conn, 'ft_queue') and getattr(conn, 'app_bind', None) is None


def link_alive(conn) -> bool:
    """ the connection still carries data (R47 F1: after a disconnect its ft_queue is read by nothing) """
    if not usable(conn):
        return False
    if getattr(conn, '_cleaned_up', False) is True or getattr(conn, '_await_disco', False) is True:
        return False
    is_disco = getattr(conn, 'is_disco', None)         # NET/ROM L4 session
    if callable(is_disco) and is_disco() is True:
        return False
    state = getattr(conn, 'l3_state_id', None)
    return not (isinstance(state, int) and state in _GONE_STATES)


def mark_yapp_batch(ft_objs) -> bool:
    """ several YAPP files of one send: one YAPP transfer (SI once, HD per file, ET after the last; F3.4) """
    from ax25.ax25_ft.ax25FileTransfer import YAPP_MODES
    objs = [ft for ft in ft_objs if ft is not None and getattr(ft, 'param_protocol', '') in YAPP_MODES]
    if len(objs) < 2 or len(objs) != len(ft_objs):
        return False
    token = object()
    for ft in objs:
        ft.yapp_batch = token
    return True


def _protocols() -> list:
    from cfg.constant import FT_MODES
    return [str(m) for m in FT_MODES]


# ------------------------------------------------------------------ query and command
@query('ft_offer', role='operator', local_only=True, args={'ch_id': int})
def _ft_offer(core, ch_id):
    """ the send dialog's view of a channel before OK; None without a connection """
    conn = core.get_all_connections().get(ch_id)
    if conn is None:
        return None
    from ax25.ax25_ft.ft_status import peer
    call, direct = peer(conn)
    proto, why = auto_protocol(conn)
    return {'ch_id': int(ch_id), 'peer': str(call), 'direct': bool(direct), 'usable': usable(conn),
            'alive': link_alive(conn), 'auto_protocol': proto, 'why': why, 'baud': port_baud(conn),
            'protocols': _protocols()}


@command('ft.send', role='admin', local_only=True,
         args={'ch_id': int, 'paths': list, 'protocol': (str, AUTO), 'zip': (bool, False), 'tx_wait': (int, 0)})
def _ft_send(core, ch_id, paths, protocol, zip, tx_wait):
    """ the dialog's OK: queues the files on the channel's connection (see the module text) """
    if not 0 < len(paths) <= PATHS_MAX or not all(isinstance(p, str) and 0 < len(p) <= PATH_LEN_MAX
                                                  and '\x00' not in p for p in paths):
        raise ValueError(f'paths: 1..{PATHS_MAX} file paths')
    paths = list(dict.fromkeys(paths))     # each file once, in order, as the dialog lists it (FILETRANSFER>CORE-1)
    if not 0 <= tx_wait <= TX_WAIT_MAX:
        raise ValueError(f'tx_wait 0-{TX_WAIT_MAX}')
    if protocol != AUTO and protocol not in _protocols():
        raise ValueError('protocol: auto or one of ' + ', '.join(_protocols()))
    conn = core.get_all_connections().get(ch_id)
    if conn is None:
        raise JobFailed('ft_send_no_conn')
    if not usable(conn):
        raise JobFailed('ft_send_no_conn' if not hasattr(conn, 'ft_queue') else 'ft_send_app_bind')
    if not link_alive(conn):
        raise JobFailed('ft_send_link_gone')
    bad = [os.path.basename(p) or p for p in paths if not file_size(p)]
    if bad:
        raise JobFailed('ft_send_files_bad: ' + ', '.join(bad))
    if protocol == AUTO:
        protocol = auto_protocol(conn)[0]
    from ax25.ax25_ft import ft_zip
    from ax25.ax25_ft.ax25FileTransfer import FileTransport
    if zip:
        error = ft_zip.check(paths)         # a stat per file, no read
        if error:
            raise JobFailed('ft_send_zip_error: ' + str(error))
        objs = [FileTransport(filename=ft_zip.zip_name(paths), protocol=protocol, connection=conn,
                              tx_wait=tx_wait, direction='TX', zip_paths=list(paths))]
    else:
        objs = [FileTransport(filename=p, protocol=protocol, connection=conn, tx_wait=tx_wait, direction='TX',
                              load_async=True) for p in paths]
        mark_yapp_batch(objs)
    for ft in objs:
        if not ft.e:
            ft.ft_init()
    added = 0
    for ft in objs:
        if ft is not None and not getattr(ft, 'e', True) and ft not in conn.ft_queue:
            conn.ft_queue.append(ft)
            added += 1
    if not added:
        raise JobFailed('ft_send_files_bad: ' + ', '.join(os.path.basename(p) or p for p in paths))
    events = getattr(core, 'ui_events', None)
    if events is not None:
        events.publish('channel_changed', what='status')        # the side frame shows the queued transfer


# ================================================================== R58: FT manager and accept bar (KOORDINATION>FILETRANSFER-46)
# Every query and command here is local_only (fail-closed; DEV-Security decides on NET_QUERIES after its review),
# ft_paths stays admin + local_only. Answers are plain copies, bounded (ROWS_MAX).
ROWS_MAX = 500                  # rows of ft_rows / ft_asks / ft_history, entries of ft_uploads
NAME_MAX = 255
CALL_MAX = 12
WAIT_MAX = 3600                 # send pause of a running transfer, seconds
ANSWERS_OPERATOR = ('accept', 'deny')
ANSWERS_REMEMBER = ('always', 'never')      # they write the FT config: admin (ft.answer_remember)


def _audit(name: str, text: str):
    """ one log line per change a sysop made from the GUI (role admin, local client) """
    from cfg.logger_config import logger
    logger.info(f"UI audit: local sysop (admin) {name}: {text}")


def _rows(rows) -> list:
    from core.ui_port.plain import plain
    return [plain(r) for r in list(rows or ())[:ROWS_MAX]]


def _check_call(call: str) -> str:
    """ a call as the FT lists keep it (base call, A-Z 0-9, no SSID) - ValueError for anything else """
    from cfg.ft_cfg import base_call
    text = str(call or '').strip().upper()
    base = base_call(text) if 0 < len(text) <= CALL_MAX else ''
    if not base or not base.isalnum() or not base.isascii():
        raise ValueError('call: a station call')
    return base


def _check_name(name: str) -> str:
    """ a plain file name of the upload quarantine: no path, no .., no NUL or control character """
    text = str(name or '')
    if not 0 < len(text) <= NAME_MAX or text in ('.', '..') or '/' in text or '\\' in text \
            or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValueError('name: a file name')
    return text


def _transfer(core, key):
    from ax25.ax25_ft.ft_status import find_ft
    ft = find_ft(core.get_all_connections(), key)
    if ft is None:
        raise JobFailed('ft_no_transfer')
    return ft


@query('ft_rows', role='operator', local_only=True)
def _ft_rows(core):
    """ running and queued transfers of all channels (ft_status.active_rows, at most ROWS_MAX rows); key: the
        transfer for ft.abort / ft.pause / ft.wait """
    from ax25.ax25_ft.ft_status import active_rows
    return _rows(active_rows(core.get_all_connections()))


@query('ft_asks', role='operator', local_only=True)
def _ft_asks(core):
    """ open accept questions, oldest first (ft_ask.pending copies, at most ROWS_MAX) """
    from ax25.ax25_ft import ft_ask
    return _rows(ft_ask.pending())


@query('ft_history', role='operator', local_only=True)
def _ft_history(core):
    """ {ok, reason, entries}: the FT history, newest first (read from its file once, then from memory). A read
        error is a reason, never an exception to the GUI """
    from ax25.ax25_ft import ft_history
    try:
        entries = ft_history.entries()
    except Exception as ex:             # noqa: reported as the answer's reason (the GUI shows an empty list)
        from cfg.logger_config import logger
        logger.warning(f"FT: history not readable: {ex!r}")
        return {'ok': False, 'reason': 'ft_hist_unreadable', 'entries': []}
    return {'ok': True, 'reason': '', 'entries': _rows(entries)}


@query('ft_uploads', role='operator', local_only=True, slow=True)
def _ft_uploads(core):
    """ {share_enabled, upload_enabled, uploads: [{call, name, size, mtime}]} - lists the upload quarantine on the
        disk: slow (worker thread), at most ROWS_MAX entries """
    from ax25.ax25_ft import share_upload
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
    cfg = load_ft_cfg()
    rows = []
    for call, e in share_upload.list_uploads()[:ROWS_MAX]:
        rows.append({'call': str(call), 'name': str(e.name), 'size': int(e.size or 0),
                     'mtime': float(e.mtime or 0)})
    return {'share_enabled': bool(cfg.get('share_enabled')), 'upload_enabled': bool(cfg.get('share_upload_enabled')),
            'uploads': rows}


@query('ft_paths', role='admin', local_only=True)
def _ft_paths(core):
    """ folders for 'open folder' on this computer: download_dir, upload_root, share_root, log_file ('' unknown) """
    from ax25.ax25_ft import share_upload
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg, rx_root
    from ax25.ax25_ft.share_area import ShareArea
    out = {'download_dir': '', 'upload_root': '', 'share_root': '', 'log_file': ''}
    try:
        out['download_dir'] = str(rx_root(load_ft_cfg()) or '')
        out['upload_root'] = str(share_upload.upload_root() or '')
        out['share_root'] = str(ShareArea().root() or '')
    except Exception as ex:             # noqa: a folder that can not be found stays '' (its button opens nothing)
        from cfg.logger_config import logger
        logger.warning(f"FT: folders not found: {ex!r}")
    out['log_file'] = _ft_log_file()
    return out


def _ft_log_file() -> str:
    """ today's FT protocol log, '' when the switch is off """
    try:
        from cfg.popt_config import POPT_CFG
        if not POPT_CFG.get_logging_cfg().get('ft_log', False):
            return ''
        from cfg.logger_config import FT_LOG
        for handler in FT_LOG.handlers:
            name = getattr(handler, 'baseFilename', '')
            if name:
                return str(name)
    except Exception:                   # noqa: no log file known - the button stays off
        return ''
    return ''


@command('ft.ask_available', role='operator', local_only=True, args={'flag': bool})
def _ft_ask_available(core, flag):
    """ the accept bar of a front end is there (True) or gone (False): questions wait for an answer """
    from ax25.ax25_ft import ft_ask
    ft_ask.set_available(flag)


@command('ft.answer', role='operator', local_only=True, args={'ask_id': int, 'choice': str})
def _ft_answer(core, ask_id, choice):
    """ accept or deny one file (choice 'accept' / 'deny'); 'always' / 'never' write the config: ft.answer_remember """
    if choice not in ANSWERS_OPERATOR:
        raise ValueError('choice: accept or deny (always / never: ft.answer_remember, admin)')
    from ax25.ax25_ft.ft_status import answer
    if not answer(ask_id, choice):
        raise JobFailed('ft_ask_gone')


@command('ft.answer_remember', role='admin', local_only=True, args={'ask_id': int, 'choice': str})
def _ft_answer_remember(core, ask_id, choice):
    """ accept and remember the call ('always') or deny and remember it ('never') - writes the FT config """
    if choice not in ANSWERS_REMEMBER:
        raise ValueError('choice: always or never')
    from ax25.ax25_ft.ft_status import answer
    if not answer(ask_id, choice):
        raise JobFailed('ft_ask_gone')
    _audit('ft.answer_remember', f'question {ask_id}: {choice}')


@command('ft.remember_call', role='admin', local_only=True, args={'call': str, 'allow': bool})
def _ft_remember_call(core, call, allow):
    """ the call onto rx_allow_calls (allow) or rx_deny_calls - writes the FT config """
    base = _check_call(call)
    from ax25.ax25_ft import ft_ask
    if not ft_ask.remember_call(base, allow):
        raise JobFailed('ft_remember_failed')
    _audit('ft.remember_call', f"{base} {'allowed' if allow else 'refused'}")


@command('ft.history_clear', role='admin', local_only=True)
def _ft_history_clear(core):
    """ empties the FT history (its file too) """
    from ax25.ax25_ft import ft_history
    ft_history.clear()
    _audit('ft.history_clear', 'FT history cleared')


@command('ft.upload_discard', role='admin', local_only=True, args={'call': str, 'name': str})
def _ft_upload_discard(core, call, name):
    """ deletes one upload of the quarantine (share_upload.discard: a regular file of that call's folder only,
        no link); JobFailed with the reason of the core ('No such upload', 'Upload changed', ...) """
    base, fname = _check_call(call), _check_name(name)
    from ax25.ax25_ft import share_upload
    ok, reason = share_upload.discard(base, fname)
    if not ok:
        raise JobFailed(str(reason or 'No such upload'))
    _audit('ft.upload_discard', f'{base}/{fname!r} deleted')


@command('ft.abort', role='operator', local_only=True, args={'key': int})
def _ft_abort(core, key):
    """ stops the transfer of a row of ft_rows (the port thread applies it) """
    _transfer(core, key).request_abort()


@command('ft.pause', role='operator', local_only=True, args={'key': int})
def _ft_pause(core, key):
    """ pause / go on, the transfer of a row of ft_rows """
    _transfer(core, key).request_pause()


@command('ft.wait', role='operator', local_only=True, args={'key': int, 'seconds': int})
def _ft_wait(core, key, seconds):
    """ send pause of the transfer of a row of ft_rows, 0..WAIT_MAX seconds """
    if not 0 <= seconds <= WAIT_MAX:
        raise ValueError(f'seconds 0-{WAIT_MAX}')
    _transfer(core, key).request_wait(seconds)

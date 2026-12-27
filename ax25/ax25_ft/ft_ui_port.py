"""
S2 facade of the file transfer windows (core/ui_port/REGISTRIEREN.md; R58, KOORDINATION>FILETRANSFER-45/46,
DEV-FileTransfer): the FT manager and the accept bar (gui/ft/guiFT_Manager.py, guiFT_AskBar.py). The send dialog
uses ft_offer / ft.send of core/ui_port/ft_port.py.

    query   ft.rows               running and queued transfers (ft_status.active_rows), at most ROWS_MAX
    query   ft.asks               open accept questions (ft_ask.pending), at most ROWS_MAX
    query   ft.history (admin)    {ok, reason, entries}: the FT history with local paths, newest first, at most ROWS_MAX
    query   ft.uploads (slow)     {share_enabled, upload_enabled, uploads}: the upload quarantine, at most ROWS_MAX
    query   ft.private (admin, slow) {private_enabled, files}: the private folders (PRIO 109), at most ROWS_MAX
    query   ft.paths (admin)      folders of this computer for 'open folder'
    command ft.ask_available(flag, front), ft.answer(ask_id, accept|deny), ft.abort(key), ft.pause(key),
            ft.wait(key, seconds)                                                       (operator)
    command ft.answer_remember(ask_id, always|never), ft.remember_call(call, allow), ft.history_clear(),
            ft.upload_discard(call, name), ft.private_release(call, name, target),
            ft.private_discard(target, name)    write config or files: admin, with an audit line

Tk-free; imports only core.ui_port and the standard library at import time, the FT modules in the handlers.
"""
import re

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

# Every query and command here is local_only (fail-closed; DEV-Security decides on network use after its review),
# ft.paths stays admin + local_only. Answers are plain copies, bounded (ROWS_MAX).
ROWS_MAX = 500                  # rows of ft.rows / ft.asks / ft.history, entries of ft.uploads
NAME_MAX = 255
CALL_MAX = 12
WAIT_MAX = 3600                 # send pause of a running transfer, seconds
ANSWERS_OPERATOR = ('accept', 'deny')
ANSWERS_REMEMBER = ('always', 'never')      # they write the FT config: admin (ft.answer_remember)
FRONT_RE = re.compile(r'[A-Za-z0-9_-]{1,40}')


def _audit(name: str, text: str):
    """ one log line per change a sysop made from the GUI (role admin, local client) """
    from cfg.logger_config import logger
    logger.info(f"UI audit: local sysop (admin) {name}: {text}")


def who(core, client) -> dict:
    """ who called a command, for the security audit (SECURITY>FILETRANSFER-28 SOLL 1): a net client (N172: admin
        reaches local_only names) is 'net:<account>' with its peer address, the local GUI 'local sysop';
        never raises """
    try:
        from core.ui_port.clients import registry
        rec = registry(core).get(client)
    except Exception:       # noqa: BLE001 - no record: the local GUI
        rec = None
    if rec is None or getattr(rec, 'origin', '') != 'net':
        return dict(by='local sysop', ip='')
    account = str(getattr(rec, 'account', '') or '').strip().upper() or str(getattr(rec, 'id', '') or '')
    return dict(by=f'net:{account}', ip=str(getattr(rec, 'peer', '') or ''))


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


@query('ft.rows', role='operator', local_only=True)
def _ft_rows(core):
    """ running and queued transfers of all channels (ft_status.active_rows, at most ROWS_MAX rows); key: the
        transfer for ft.abort / ft.pause / ft.wait """
    from ax25.ax25_ft.ft_status import active_rows
    return _rows(active_rows(core.get_all_connections()))


@query('ft.asks', role='operator', local_only=True)
def _ft_asks(core):
    """ open accept questions, oldest first (ft_ask.pending copies, at most ROWS_MAX) """
    from ax25.ax25_ft import ft_ask
    return _rows(ft_ask.pending())


@query('ft.history', role='admin', local_only=True)
def _ft_history(core):
    """ {ok, reason, entries}: the FT history, newest first (read from its file once, then from memory). A read
        error is a reason, never an exception to the GUI. admin: each entry has the local path of the received
        file (Security-291 K1; before any network use 'path' goes for lower roles) """
    from ax25.ax25_ft import ft_history
    try:
        entries = ft_history.entries()
    except Exception as ex:             # noqa: reported as the answer's reason (the GUI shows an empty list)
        from cfg.logger_config import logger
        logger.warning(f"FT: history not readable: {ex!r}")
        return {'ok': False, 'reason': 'ft_hist_unreadable', 'entries': []}
    return {'ok': True, 'reason': '', 'entries': _rows(entries)}


@query('ft.uploads', role='operator', local_only=True, slow=True)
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


@query('ft.private', role='admin', local_only=True, slow=True)
def _ft_private(core):
    """ {private_enabled, files: [{call, name, size, mtime}]} - the private folders on the disk (PRIO 109): slow,
        at most ROWS_MAX entries; calls and file names only, no paths """
    from ax25.ax25_ft import share_private
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
    rows = []
    for call, e in share_private.list_all()[:ROWS_MAX]:
        rows.append({'call': str(call), 'name': str(e.name), 'size': int(e.size or 0),
                     'mtime': float(e.mtime or 0)})
    return {'private_enabled': bool(load_ft_cfg().get('share_private_enabled')), 'files': rows}


@query('ft.paths', role='admin', local_only=True)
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


@command('ft.ask_available', role='operator', local_only=True, args={'flag': bool, 'front': str})
def _ft_ask_available(core, flag, front):
    """ the accept bar 'front' (an id of the front end) is there (True, said again within ft_ask.FRONT_LEASE_S)
        or gone (False): while one is there, questions wait for an answer. A front end that breaks away without
        False counts as gone after the lease (Security-291 K2) """
    if not FRONT_RE.fullmatch(front or ''):
        raise ValueError('front: 1-40 of A-Z a-z 0-9 _ -')
    from ax25.ax25_ft import ft_ask
    if not ft_ask.front_end(front, flag):
        raise JobFailed('ft_too_many_fronts')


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


@command('ft.private_release', role='admin', local_only=True, args={'call': str, 'name': str, 'target': str},
         with_client=True)
def _ft_private_release(core, call, name, target, client=None):
    """ moves one upload of the quarantine (call, name) into the private folder of the target call (PRIO 109):
        plain names and base calls only, the folder is a direct child of the private root, never overwrites;
        JobFailed with the reason of the core """
    base, fname, dest = _check_call(call), _check_name(name), _check_call(target)
    from ax25.ax25_ft import share_private
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
    if not load_ft_cfg().get('share_private_enabled'):
        raise JobFailed('Private files are not enabled')
    ok, text = share_private.release_to(base, fname, dest, **who(core, client))
    if not ok:
        raise JobFailed(str(text or 'No such upload'))
    _audit('ft.private_release', f'{base}/{fname!r} -> {dest}/{text!r}')


@command('ft.private_discard', role='admin', local_only=True, args={'target': str, 'name': str},
         with_client=True)
def _ft_private_discard(core, target, name, client=None):
    """ deletes one file of the private folder of the target call (a regular file listed there, no link) """
    dest, fname = _check_call(target), _check_name(name)
    from ax25.ax25_ft import share_private
    ok, reason = share_private.discard(dest, fname, **who(core, client))
    if not ok:
        raise JobFailed('No such file' if reason == 'No such upload' else str(reason or 'No such file'))
    _audit('ft.private_discard', f'{dest}/{fname!r} deleted')


@command('ft.abort', role='operator', local_only=True, args={'key': int})
def _ft_abort(core, key):
    """ stops the transfer of a row of ft.rows (the port thread applies it) """
    _transfer(core, key).request_abort()


@command('ft.pause', role='operator', local_only=True, args={'key': int})
def _ft_pause(core, key):
    """ pause / go on, the transfer of a row of ft.rows """
    _transfer(core, key).request_pause()


@command('ft.wait', role='operator', local_only=True, args={'key': int, 'seconds': int})
def _ft_wait(core, key, seconds):
    """ send pause of the transfer of a row of ft.rows, 0..WAIT_MAX seconds """
    if not 0 <= seconds <= WAIT_MAX:
        raise ValueError(f'seconds 0-{WAIT_MAX}')
    _transfer(core, key).request_wait(seconds)

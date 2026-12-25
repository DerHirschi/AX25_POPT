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

The FT manager and the accept bar have their own area module: ax25/ax25_ft/ft_ui_port.py (R58).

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

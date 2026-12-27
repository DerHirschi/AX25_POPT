"""
S2 facade of PACSAT (core/ui_port/REGISTRIEREN.md; doc/protokolle/PACSAT_BROADCAST.md 4.1, stage 4).

Registered local_only, no network release of its own. Since R69 (core_only, core/ui_port/net_admin.py) local_only
admin names are open to a remote admin unless net_admin lists them; DEV-Core puts pacsat.out_add and
pacsat.delete_received into REMOTE_SYSTEM (files of the core machine, SECURITY>FILETRANSFER-21 MUSS 1), the others
stay open to a remote admin. viewer and operator from the network get none. The receiver and the server live in the PACSAT worker
(pb_rx.receiver / pb_rx.server); this module never creates them: before the worker ran, the snapshot shows the
switches and the out folder only and the commands that need them fail with 'pb_not_running'.

  pacsat.state            snapshot (operator): switches, keys in work, received files, heard servers, the server's
                          rotation and air time per port, counters, the two folders and pb_tx_max_size_kb
  pacsat.forget           (admin, entry_id = the key) a key in work or a refused key is dropped
  pacsat.delete_received  (admin) a received file by call and name from the index (never a free path)
  pacsat.request_now      (admin) a hole request for a key now, still under the limits and the channel rules
  pacsat.out_add          (admin, remote only with remote_system) copies a file into data/ft_pacsat/out/ (no link,
                          nothing from PoPT's data folder, size <= pb_tx_max_size)
  pacsat.out_remove       (admin) deletes a file of the out folder by its name
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import snapshot

PATH_MAX = 4096
KEY_MAX = 64
NAME_MAX = 255


def _cfg() -> dict:
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
    return load_ft_cfg()


def _rx():
    from ax25.ax25_ft.pacsat import pb_rx
    return pb_rx._RX


def _srv():
    from ax25.ax25_ft.pacsat import pb_rx
    return pb_rx._SRV


def _ports(value) -> list:
    return [int(p) for p in value or () if isinstance(p, int) and not isinstance(p, bool)]


def _paths() -> dict:
    """ the quarantine and the out folder of this PoPT ('open folder' of a local GUI; the snapshot is local_only) """
    import os
    from ax25.ax25_ft.pacsat import pb_rx, pb_tx
    return dict(in_dir=os.path.abspath(os.path.join(pb_rx.ROOT, 'in')), out_dir=os.path.abspath(pb_tx.out_dir()))


def _text(value, size: int, what: str) -> str:
    if not isinstance(value, str) or not value or len(value) > size or '\x00' in value:
        raise ValueError(f'{what}: 1..{size} characters')
    return value


def _out_rows() -> list:
    """ the out folder; R72 PRIO 110: 'owner' = the base call of a user's broadcast (FS PACSAT), '' = the sysop's """
    from ax25.ax25_ft.pacsat import pb_tx, pb_user
    owners = pb_user.owners()
    return [dict(row, owner=owners.get(row['name'], '')) for row in pb_tx.out_files()]


@snapshot('pacsat.state', role='operator', local_only=True, refresh_s=2)
def _state(core):
    """ PACSAT: switches, keys in work, received files, heard servers, the own server's rotation and air time """
    from ax25.ax25_ft.pacsat import pb_tx
    cfg = _cfg()
    out = dict(switches=dict(rx=bool(cfg.get('pb_rx_enabled')), rx_ports=_ports(cfg.get('pb_rx_ports')),
                             req=bool(cfg.get('pb_req_enabled')), req_ports=_ports(cfg.get('pb_req_ports')),
                             tx=bool(cfg.get('pb_tx_enabled')), tx_ports=_ports(cfg.get('pb_tx_ports')),
                             tx_dir=bool(cfg.get('pb_tx_dir')), tx_hours=str(cfg.get('pb_tx_hours') or '')),
               running=_rx() is not None, keys=[], received=[], servers=[], rx_counters={},
               out=_out_rows(), rotation=[], air={}, tx_counters={}, tx_in_window=True,
               paths=_paths(), max_size_kb=int(cfg.get('pb_tx_max_size_kb') or 0))
    rx = _rx()
    if rx is not None:
        snap = rx.snapshot()
        out.update(keys=snap['keys'], received=snap['received'], servers=snap['servers'],
                   rx_counters=snap['counters'])
    srv = _srv()
    if srv is not None:
        snap = srv.snapshot()
        out.update(rotation=snap['files'], air={str(k): v for k, v in snap['ports'].items()},
                   tx_counters=snap['counters'], tx_in_window=bool(snap['in_window']))
    return out


@command('pacsat.forget', role='admin', local_only=True, key='entry_id', args={'entry_id': str})
def _forget(core, entry_id):
    """ PACSAT: drops a key in work or a refused key (its part file goes; a later frame starts it again) """
    key = _text(entry_id, KEY_MAX, 'entry_id')
    rx = _rx()
    if rx is None:
        raise JobFailed('pb_not_running')
    if not rx.forget(key):
        raise JobFailed('pb_no_key')


@command('pacsat.delete_received', role='admin', local_only=True, slow=True, key='name',
         args={'call': str, 'name': str})
def _delete_received(core, call, name):
    """ PACSAT: deletes a received file (and its header file) by the sender's call and its name in the index """
    call = _text(call, 12, 'call')
    name = _text(name, NAME_MAX, 'name')
    rx = _rx()
    if rx is None:
        raise JobFailed('pb_not_running')
    if not rx.delete_received(call, name):
        raise JobFailed('pb_no_file')


@command('pacsat.request_now', role='admin', local_only=True, key='entry_id', args={'entry_id': str})
def _request_now(core, entry_id):
    """ PACSAT: asks the server for the holes of a key now; the gap, the hourly limit and the channel rules stay """
    key = _text(entry_id, KEY_MAX, 'entry_id')
    rx = _rx()
    if rx is None:
        raise JobFailed('pb_not_running')
    reason = rx.request_now(key)
    if reason:
        raise JobFailed(reason)


@command('pacsat.out_add', role='admin', local_only=True, slow=True, key='', result=True, args={'path': str})
def _out_add(core, path):
    """ PACSAT: copies a file into the out folder of the own server (never a link, nothing from data/); answers the
        name it got. A path on the core machine: from the net only with remote_system (net_admin, DEV-Core) """
    from ax25.ax25_ft.pacsat import pb_tx
    from ax25.ax25_ft.pacsat.pb_tx import effective_cfg
    path = _text(path, PATH_MAX, 'path')
    try:
        return pb_tx.out_add(path, effective_cfg(_cfg())['pb_tx_max_size'])
    except (ValueError, OSError) as ex:
        raise JobFailed(str(ex) if isinstance(ex, ValueError) else 'pb_out_error')


@command('pacsat.out_remove', role='admin', local_only=True, slow=True, key='name', args={'name': str},
         with_client=True)
def _out_remove(core, name, client=None):
    """ PACSAT: deletes a file of the out folder of the own server by its name """
    from ax25.ax25_ft.pacsat import pb_tx
    name = _text(name, NAME_MAX, 'name')
    from ax25.ax25_ft.pacsat import pb_user
    owner = pb_user.owner_of(name)
    if not pb_tx.out_remove(name):
        raise JobFailed('pb_no_file')
    pb_user.forget(name)                        # R72 PRIO 110: a user's broadcast leaves the book too
    if owner:
        from cfg.log_helpers import safe_text
        from cfg.logger_config import logger
        logger.info(f"PACSAT: sysop removed {safe_text(name)!r} of {owner}")
        from ax25.ax25_ft.ft_ui_port import who
        caller = who(core, client)
        pb_user.audit('pacsat_withdraw', '', name=safe_text(name)[:pb_user.DETAIL_NAME_MAX], by=caller['by'],
                      ip=caller['ip'], owner=owner, sysop=True)

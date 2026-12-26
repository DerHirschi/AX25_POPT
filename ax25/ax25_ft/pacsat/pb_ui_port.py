"""
S2 facade of PACSAT (core/ui_port/REGISTRIEREN.md; doc/protokolle/PACSAT_BROADCAST.md 4.1, stage 4).

Everything is local only (no network release, DEV-Security). The receiver and the server live in the PACSAT worker
(pb_rx.receiver / pb_rx.server); this module never creates them: before the worker ran, the snapshot shows the
switches and the out folder only and the commands that need them fail with 'pb_not_running'.

  pacsat.state            snapshot (operator): switches, keys in work, received files, heard servers, the server's
                          rotation and air time per port, counters
  pacsat.forget           (admin) a key in work or a refused key is dropped
  pacsat.delete_received  (admin) a received file by call and name from the index (never a free path)
  pacsat.request_now      (admin) a hole request for a key now, still under the limits and the channel rules
  pacsat.out_add          (admin) copies a file into data/ft_pacsat/out/ (no link, size <= pb_tx_max_size)
  pacsat.out_remove       (admin) deletes a file of the out folder by its name
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import snapshot

KEY_MAX = 64
NAME_MAX = 255
PATH_MAX = 4096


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


def _text(value, size: int, what: str) -> str:
    if not isinstance(value, str) or not value or len(value) > size or '\x00' in value:
        raise ValueError(f'{what}: 1..{size} characters')
    return value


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
               out=pb_tx.out_files(), rotation=[], air={}, tx_counters={}, tx_in_window=True)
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


@command('pacsat.forget', role='admin', local_only=True, key='key', args={'key': str})
def _forget(core, key):
    """ PACSAT: drops a key in work or a refused key (its part file goes; a later frame starts it again) """
    key = _text(key, KEY_MAX, 'key')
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


@command('pacsat.request_now', role='admin', local_only=True, key='key', args={'key': str})
def _request_now(core, key):
    """ PACSAT: asks the server for the holes of a key now; the gap, the hourly limit and the channel rules stay """
    key = _text(key, KEY_MAX, 'key')
    rx = _rx()
    if rx is None:
        raise JobFailed('pb_not_running')
    reason = rx.request_now(key)
    if reason:
        raise JobFailed(reason)


@command('pacsat.out_add', role='admin', local_only=True, slow=True, key='', result=True, args={'path': str})
def _out_add(core, path):
    """ PACSAT: copies a file into the out folder of the own server (never a link); answers the name it got """
    from ax25.ax25_ft.pacsat import pb_tx
    from ax25.ax25_ft.pacsat.pb_tx import effective_cfg
    path = _text(path, PATH_MAX, 'path')
    try:
        return pb_tx.out_add(path, effective_cfg(_cfg())['pb_tx_max_size'])
    except (ValueError, OSError) as ex:
        raise JobFailed(str(ex) if isinstance(ex, ValueError) else 'pb_out_error')


@command('pacsat.out_remove', role='admin', local_only=True, slow=True, key='name', args={'name': str})
def _out_remove(core, name):
    """ PACSAT: deletes a file of the out folder of the own server by its name """
    from ax25.ax25_ft.pacsat import pb_tx
    name = _text(name, NAME_MAX, 'name')
    if not pb_tx.out_remove(name):
        raise JobFailed('pb_no_file')

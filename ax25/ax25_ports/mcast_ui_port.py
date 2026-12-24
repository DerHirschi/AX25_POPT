"""
S2 facade of the MCast server (ax25/ax25_ports/ax25Multicast.py; core/ui_port/REGISTRIEREN.md). The MCast window
and the config import work on the running server (gui/settings/guiMCastSettings.py, cfg_transfer;
CONFIG>KOORDINATION-140 F 13-15):

    mcast.state    query, admin: {active, port_id, cfgs, member_channel}; cfgs is the running state as the
                   server keeps it (get_mcast_cfgs(): channels, member addresses, settings), member_channel the
                   channel of member_call (None: no member or no call asked)
    mcast.reload   command, admin: the server takes the stored config again (reinit_mcast_cfgs)
    mcast.fetch    command, admin: the running state goes into the config (mcast_save_cfgs, for the import)

admin: member addresses. Everything local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import plain
from core.ui_port.queries import query


def _server(core):
    get = getattr(core, 'get_mcast_server', None)
    return get() if callable(get) else None


@query('mcast.state', role='admin', args={'member_call': (str, '')}, local_only=True)
def _state(core, member_call):
    """ the running MCast server: active, MCast port id, its config state (channels, members, addresses,
        settings) and the channel of member_call """
    srv = _server(core)
    if srv is None:
        return {'active': False, 'port_id': None, 'cfgs': {}, 'member_channel': None}
    snap = srv.mcast_snapshot() if hasattr(srv, 'mcast_snapshot') else {}
    call = str(member_call or '').strip().upper()
    return {
        'active': bool(snap.get('active', False)),
        'port_id': srv.get_mcast_port_id(),
        'cfgs': plain(srv.get_mcast_cfgs()),
        'member_channel': srv.get_member_channel(call) if call else None,
    }


@command('mcast.reload', role='admin', local_only=True, key='')
def _reload(core):
    """ the running server takes the stored MCast config again (channels, members, settings) """
    srv = _server(core)
    if srv is None:
        raise JobFailed('no MCast server')
    srv.reinit_mcast_cfgs()


@command('mcast.fetch', role='admin', local_only=True, key='')
def _fetch(core):
    """ the running server state (members registered meanwhile, channel moves) goes into the stored config """
    srv = _server(core)
    if srv is None:
        raise JobFailed('no MCast server')
    srv.mcast_save_cfgs()

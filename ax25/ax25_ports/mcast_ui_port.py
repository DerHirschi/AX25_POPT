"""
S2 facade of the MCast server (ax25/ax25_ports/ax25Multicast.py; core/ui_port/REGISTRIEREN.md). The MCast window
and the config import work on the running server (gui/settings/guiMCastSettings.py, cfg_transfer;
CONFIG>KOORDINATION-140 F 13-15):

    mcast.state    query, admin: {active, port_id, cfgs, member_channel, timeouts, fixed}; cfgs is the running
                   state as the server keeps it (get_mcast_cfgs(): channels, member addresses, settings),
                   member_channel the channel of member_call (None: no member or no call asked), timeouts
                   {member: last heard, epoch s}, fixed the members with a fixed address
    mcast.reload   command, admin: the server takes the stored config again (reinit_mcast_cfgs)
    mcast.fetch    command, admin: the running state goes into the config (mcast_save_cfgs, for the import)

    R56 (DEV-Config, the MCast settings window without the live server; each answers with job_done):
    mcast.del_channel(channel)              delete a channel; its members move to the default channel (that one stays)
    mcast.del_member(member_call)           a member leaves every channel
    mcast.move_member(member_call, channel) a member to another channel
    mcast.release_fixed(member_call)        the address of a member follows it again (not fixed)
    mcast.add_member(member_call, host, port)   a member with a fixed address, in the default channel (slow: the host
                                                name is resolved first)

admin: member addresses. Everything local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import plain
from core.ui_port.queries import query
from fnc.ax25_fnc import validate_ax25Call


def _server(core):
    get = getattr(core, 'get_mcast_server', None)
    return get() if callable(get) else None


@query('mcast.state', role='admin', args={'member_call': (str, '')}, local_only=True)
def _state(core, member_call):
    """ the running MCast server: active, MCast port id, its config state (channels, members, addresses,
        settings) and the channel of member_call """
    srv = _server(core)
    if srv is None:
        return {'active': False, 'port_id': None, 'cfgs': {}, 'member_channel': None, 'timeouts': {}, 'fixed': []}
    snap = srv.mcast_snapshot() if hasattr(srv, 'mcast_snapshot') else {}
    call = str(member_call or '').strip().upper()
    cfgs = srv.get_mcast_cfgs()
    members = sorted({str(m) for ch in dict(cfgs.get('mcast_ch_conf') or {}).values() if isinstance(ch, dict)
                      for m in ch.get('ch_members') or ()})
    is_fixed = getattr(srv, 'is_fixed', None)
    timeouts = srv.get_mcast_timeout_list() if hasattr(srv, 'get_mcast_timeout_list') else {}
    return {
        'active': bool(snap.get('active', False)),
        'port_id': srv.get_mcast_port_id(),
        'cfgs': plain(cfgs),
        'member_channel': srv.get_member_channel(call) if call else None,
        'timeouts': {str(k): float(v) for k, v in dict(timeouts or {}).items() if isinstance(v, (int, float))},
        'fixed': [m for m in members if callable(is_fixed) and is_fixed(m)],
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


def _running(core):
    srv = _server(core)
    if srv is None:
        raise JobFailed('no MCast server')
    return srv


def _member(call: str) -> str:
    call = str(call or '').strip().upper()
    if not call or not validate_ax25Call(call):
        raise ValueError('member_call: not a call')
    return call


@command('mcast.del_channel', role='admin', local_only=True, args={'channel': int}, key='channel')
def _del_channel(core, channel):
    """ deletes a channel of the running server; its members move to the default channel, which cannot go """
    error = _running(core).del_channel(channel)
    if error:
        raise JobFailed(f'CH {channel}: {error}')


@command('mcast.del_member', role='admin', local_only=True, args={'member_call': str}, key='member_call')
def _del_member(core, member_call):
    """ a member leaves every channel of the running server """
    if not _running(core).del_member(member_call=_member(member_call)):
        raise JobFailed(f'{member_call}: no member')


@command('mcast.move_member', role='admin', local_only=True, args={'member_call': str, 'channel': int},
         key='member_call')
def _move_member(core, member_call, channel):
    """ moves a member to another channel of the running server """
    if not _running(core).move_member_to_channel(member_call=_member(member_call), channel_id=channel):
        raise JobFailed(f'{member_call}: not moved to CH {channel}')


@command('mcast.release_fixed', role='admin', local_only=True, args={'member_call': str}, key='member_call')
def _release_fixed(core, member_call):
    """ the address of a member is no longer fixed: it follows the member again (question 3) """
    if not _running(core).release_fixed(_member(member_call)):
        raise JobFailed(f'{member_call}: no fixed address')


@command('mcast.add_member', role='admin', slow=True, local_only=True,
         args={'member_call': str, 'host': str, 'port': int}, key='member_call')
def _add_member(core, member_call, host, port):
    """ a member with a fixed address (host name or address, UDP port) in the default channel of the running server;
        slow: the host name is resolved first """
    from fnc.socket_fnc import get_ip_by_hostname
    call = _member(member_call)
    if not 0 < port < 65536:
        raise ValueError('port: 1..65535')
    host = str(host or '').strip()
    if not host or len(host) > 253 or not get_ip_by_hostname(host):
        raise JobFailed(f'{host!r}: no address')
    srv = _running(core)
    if not srv.set_member_ip(call, (host, port)):
        raise JobFailed(f'{call}: address not taken')
    default_ch = (srv.get_mcast_cfgs() or {}).get('mcast_default_ch')
    if default_ch is None or not srv.move_member_to_channel(member_call=call, channel_id=default_ch):
        raise JobFailed(f'{call}: not added to the default channel')

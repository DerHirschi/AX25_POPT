"""
S2 (Fern-GUI), order 3 (KOORDINATION>CORE-61, GUI-2>KOORDINATION-112/113): the connect dialog and the Priv login
window through the facade.

    query   free_ssids(call)          -> [int]: SSIDs of an own call without a connection
    query   mh_axip(call)             -> [host, port] from the UserDB, else the MH list; ['', 0] when unknown
    command userdb.set_axip(call, host, port)    the AXIP address of an existing UserDB entry
    command userdb.set_typ(call, typ)            the station type, set by the sysop (rank M); '' clears it
    command userdb.set_encoding(call, encoding)  the text encoding of a station (cfg.constant.ENCODINGS)
    command chan.connect(ch_id, dest_call, own_call, via, port_id, axip_host, axip_port, local)
                                      an outgoing connection on a channel (exclusive: no MH lookup);
                                      a refusal is JobFailed with the core's text (job_done error).
                                      local=True (N191 'local (internal)'): own_call -> dest_call, both stations
                                      of this PoPT, over the local interlink (no port, no frame on air, no MH);
                                      port_id -1, via and axip empty
    query   local_stations()          -> [{call, alias, cli, enabled, hidden, target}] the stations of this PoPT;
                                      target: a local connect can reach it (switched on, with a CLI)
    query   chan_priv(ch_id)          -> None | {to_call, sys_pw, attempts, fill, login_cmd}
    command chan.priv_login(ch_id, sys_pw, attempts, fill, login_cmd)
                                      stores the Priv data in the UserDB entry, then starts the login (with a
                                      password), in one job: store first, then log in

All of them are local only for now, but chan.connect (PRIO 108 c, below admin only the account's own call):
addresses and passwords from the network are Security's decision for S3. Tk-free (Python >= 3.8).
"""
import contextlib

from core.ui_port.commands import command

_no_gate = contextlib.nullcontext   # Python 3.8: nullcontext exists since 3.7
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

MAX_VIA = 8     # AX.25: at most 8 digipeaters
PRIV_DEFAULTS = [5, 80, 'SYS']      # attempts, fill characters, login command (UserDB sys_pw_parm)


def _conn(core, ch_id: int):
    return core.get_all_connections().get(ch_id)


@query('free_ssids', role='operator', args={'call': str}, local_only=True)
def _free_ssids(core, call):
    """ the SSIDs (0-15) of an own call that no connection uses; [] for a call that is not an own call """
    return [int(ssid) for ssid in core.connection_manager.get_free_ssid_s_fm_call(call)]


@query('mh_axip', role='operator', args={'call': str}, local_only=True)
def _mh_axip(core, call):
    """ [host, port]: the AXIP address of a call from the UserDB, else from the MH list; ['', 0] when unknown """
    host, port = core.get_MH.get_AXIP_fm_DB_MH(call)
    return [str(host or ''), int(port or 0)]


@command('userdb.set_axip', role='operator', local_only=True, args={'call': str, 'host': str, 'port': int})
def _userdb_set_axip(core, call, host, port):
    """ the AXIP address of an existing UserDB entry (as the connect dialog did it: no new entry) """
    from UserDB.UserDBmain import USER_DB
    if not call or not host:
        raise ValueError('call and host needed')
    if not 0 <= port <= 65535:
        raise ValueError(f'port {port} out of range')
    if not USER_DB.set_AXIP(call, (host, port)):
        raise JobFailed(f'{call}: no UserDB entry')


@command('userdb.set_typ', role='operator', local_only=True, args={'call': str, 'typ': str})
def _userdb_set_typ(core, call, typ):
    """ the station type of an existing UserDB entry, as the sysop sets it (rank M: learned types never
        overwrite it); '' clears it """
    from UserDB.UserDBmain import USER_DB
    ent = USER_DB.get_entry(call, False) if call else None
    if not ent:
        raise JobFailed(f'{call}: no UserDB entry')
    if str(getattr(ent, 'TYP', '') or '') == typ:
        return
    if 'typ' not in USER_DB.update(ent.call_str, {'typ': typ}, 'M'):
        raise JobFailed(f'{call}: station type {typ!r} not taken')


@command('userdb.set_encoding', role='operator', local_only=True, args={'call': str, 'encoding': str})
def _userdb_set_encoding(core, call, encoding):
    """ the text encoding of an existing UserDB entry (one of cfg.constant.ENCODINGS) """
    from cfg.constant import ENCODINGS
    from UserDB.UserDBmain import USER_DB
    if encoding not in ENCODINGS:
        raise ValueError(f'unknown encoding {encoding!r}')
    ent = USER_DB.get_entry(call, False) if call else None
    if not ent:
        raise JobFailed(f'{call}: no UserDB entry')
    ent.Encoding = encoding
    ent.encoding_src = 'manual'         # GCV-55: a hand value, the automatic finding never changes it


@command('chan.connect', role='operator', local_only=False,
         args={'ch_id': int, 'dest_call': str, 'own_call': str, 'via': (list, []), 'port_id': int,
               'axip_host': (str, ''), 'axip_port': (int, 0), 'local': (bool, False)}, with_client=True)
def _chan_connect(core, client, ch_id, dest_call, own_call, via, port_id, axip_host, axip_port, local):
    """ outgoing connection on a channel, path as given (exclusive: no MH lookup), like the connect dialog.
        A refusal ('Busy', invalid port, no AXIP address, a digi twice ...) is JobFailed with the core's text.
        local: over the local interlink to another station of this PoPT (N191), same role as any connect.
        Every way (KOORDINATION R71, SECURITY>CORE-84): only the GUI role admin lets the new connection send a stored
        SYS password (auto login); an operator or an unknown role logs in by hand at the target.
        PRIO 108 c (SECURITY>CORE-106): from the net below admin only with gui.remote_system, the login account's
        own call on a port where it is a station (core/ui_port/net_chan.connect_refusal), no local connect, at most
        NET_MAX_CONNS at once; the connection belongs to the account (auto_login_gate.mark) """
    admin = _client_role(core, client) == 'admin'
    if ch_id < 1:
        raise ValueError(f'channel {ch_id}: from 1')
    from core.ui_port import net_chan
    rec = net_chan.client_rec(core, client)
    if net_chan.net_below_admin(rec):      # an unknown client too (fail closed, as commands.check_writable)
        why = net_chan.connect_refusal(core, rec, ch_id, own_call, port_id, local=local, dest_call=dest_call,
                                       axip_host=axip_host, axip_port=axip_port)
        if why:
            raise JobFailed(f'chan.connect: {why}')
        key = net_chan.account_key(rec.account)
        if not net_chan.take_action(key):
            # R78 F3: the text of REFUSAL_KEYS (the GUI translates it) and the wait time, as the other chan commands
            from core.ui_port.commands import RETRY_MARK, SEND_LIMIT_DENIED
            raise JobFailed(f'chan.connect: {SEND_LIMIT_DENIED} ({RETRY_MARK}{net_chan.retry_s(key)})')
    if local:
        if via or axip_host or axip_port or port_id != -1:
            raise ValueError('local connect: no port, via or AXIP address (port_id -1)')
        from core.routing.local_link import connect_outgoing
        engine = getattr(core, 'get_routing_engine', lambda: None)()
        from core.auto_login_gate import blocked
        # both ends marked built_by_client (CORE-89)
        with blocked(_owner(core, client)) if not admin else _no_gate():
            uplink, msg = connect_outgoing(engine, own_call, channel=ch_id, dest=dest_call, popt=core,
                                           auto_login=admin)
        if uplink is None:
            raise JobFailed(str(msg or 'local connect refused').strip())
        return
    if len(via) > MAX_VIA or not all(type(call) is str and call for call in via):
        raise ValueError(f'via: up to {MAX_VIA} calls')
    from core.auto_login_gate import blocked
    with blocked(_owner(core, client)) if not admin else _no_gate():
        conn, msg = core.connection_manager.new_outgoing_connection(
            dest_call=dest_call, own_call=own_call, via_calls=list(via), port_id=port_id,
            axip_add=(axip_host, axip_port) if axip_host else ('', 0), exclusive=True, link_conn=None, channel=ch_id)
    if conn and not admin:
        from core.auto_login_gate import mark
        mark(conn, _owner(core, client))    # also for a CLI built later (cliMain._auto_login_allowed reads it)
    if not conn:
        raise JobFailed(str(msg or 'connect refused').strip())


def _owner(core, client) -> str:
    """ the owner key the connection gets (commands.owner_key: the login account, R72) """
    from core.ui_port.commands import owner_key
    return owner_key(core, client)


def _client_role(core, client) -> str:
    """ the role the core gave the calling client ('' if unknown: then no auto login, fail closed) """
    try:
        from core.ui_port.clients import registry
        rec = registry(core).get(client)
        return str(getattr(rec, 'role', '') or '') if rec is not None else ''
    except Exception:     # noqa: BLE001  fail closed: no role known means no stored password goes out
        return ''


@query('local_stations', role='operator', local_only=True)
def _local_stations(core):
    """ N191: the stations of this PoPT for 'local (internal)'; target = a local connect can reach it """
    from cfg.popt_config import POPT_CFG
    from core.routing.local_link import NO_TARGET_CLI, local_stations, node_routing_cfg
    engine = getattr(core, 'get_routing_engine', lambda: None)()      # None: no routing (no node)
    stations = local_stations(POPT_CFG, node_routing_cfg(POPT_CFG), getattr(engine, 'node_call', '') or '',
                              getattr(engine, 'alias', '') or '')
    return [dict(call=st['call'], alias=st['alias'], cli=st['cli'], enabled=st['enabled'], hidden=st['hidden'],
                 target=bool(st['enabled'] and st['cli'] not in NO_TARGET_CLI)) for st in stations]


@query('chan_priv', role='admin', args={'ch_id': int}, local_only=True)
def _chan_priv(core, ch_id):
    """ the Priv login data of the station on a channel (UserDB); None without a connection or entry """
    conn = _conn(core, ch_id)
    ent = getattr(conn, 'user_db_ent', None) if conn is not None else None
    if not ent:
        return None
    parm = list(getattr(ent, 'sys_pw_parm', None) or [])
    parm += PRIV_DEFAULTS[len(parm):]
    return {'to_call': str(getattr(conn, 'to_call_str', '') or ''), 'sys_pw': str(ent.sys_pw or ''),
            'attempts': int(parm[0]), 'fill': int(parm[1]), 'login_cmd': str(parm[2])}


@command('chan.priv_login', role='admin', local_only=True,
         args={'ch_id': int, 'sys_pw': str, 'attempts': int, 'fill': int, 'login_cmd': str})
def _chan_priv_login(core, ch_id, sys_pw, attempts, fill, login_cmd):
    """ stores the Priv data in the UserDB entry of the station on a channel; with a password the login starts """
    conn = _conn(core, ch_id)
    ent = getattr(conn, 'user_db_ent', None) if conn is not None else None
    if not ent:
        raise JobFailed(f'channel {ch_id}: no connection with a UserDB entry')
    if not 1 <= attempts <= 10 or not 0 <= fill <= 120:
        raise ValueError('attempts 1-10, fill 0-120')
    ent.sys_pw = sys_pw
    ent.sys_pw_parm = [attempts, fill, login_cmd]
    if sys_pw:
        conn.cli.start_baycom_login()

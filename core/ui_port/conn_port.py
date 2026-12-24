"""
S2 (Fern-GUI), order 3 (KOORDINATION>CORE-61, GUI-2>KOORDINATION-112/113): the connect dialog and the Priv login
window through the facade.

    query   free_ssids(call)          -> [int]: SSIDs of an own call without a connection
    query   mh_axip(call)             -> [host, port] from the UserDB, else the MH list; ['', 0] when unknown
    command userdb.set_axip(call, host, port)    the AXIP address of an existing UserDB entry
    command userdb.set_typ(call, typ)            the station type, set by the sysop (rank M); '' clears it
    command userdb.set_encoding(call, encoding)  the text encoding of a station (cfg.constant.ENCODINGS)
    command chan.connect(ch_id, dest_call, own_call, via, port_id, axip_host, axip_port)
                                      an outgoing connection on a channel (exclusive: no MH lookup);
                                      a refusal is JobFailed with the core's text (job_done error)
    query   chan_priv(ch_id)          -> None | {to_call, sys_pw, attempts, fill, login_cmd}
    command chan.priv_login(ch_id, sys_pw, attempts, fill, login_cmd)
                                      stores the Priv data in the UserDB entry, then starts the login (with a
                                      password), in one job: store first, then log in

All of them are local only for now: addresses, passwords and connects from the network are Security's decision
for S3. Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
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


@command('chan.connect', role='operator', local_only=True,
         args={'ch_id': int, 'dest_call': str, 'own_call': str, 'via': (list, []), 'port_id': int,
               'axip_host': (str, ''), 'axip_port': (int, 0)})
def _chan_connect(core, ch_id, dest_call, own_call, via, port_id, axip_host, axip_port):
    """ outgoing connection on a channel, path as given (exclusive: no MH lookup), like the connect dialog.
        A refusal ('Busy', invalid port, no AXIP address, a digi twice ...) is JobFailed with the core's text """
    if ch_id < 1:
        raise ValueError(f'channel {ch_id}: from 1')
    if len(via) > MAX_VIA or not all(type(call) is str and call for call in via):
        raise ValueError(f'via: up to {MAX_VIA} calls')
    conn, msg = core.connection_manager.new_outgoing_connection(
        dest_call=dest_call, own_call=own_call, via_calls=list(via), port_id=port_id,
        axip_add=(axip_host, axip_port) if axip_host else ('', 0), exclusive=True, link_conn=None, channel=ch_id)
    if not conn:
        raise JobFailed(str(msg or 'connect refused').strip())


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

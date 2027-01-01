"""
S2 (Fern-GUI), order 3 part 3 (KOORDINATION>CORE-62, GUI>KOORDINATION-294 C1-C6): the commands of the main window.

    chan.send(ch_id, text, encoding='', use_prp=True)  text to the station of a channel ('\\n' -> '\\r'); encoding ''
                                                      = the station's UserDB encoding, else UTF-8
    ui.send(port_id, own_call, dest, text, cmd=True, poll=False, pid=0xF0)    UI frames (256 bytes each)
    chan.disconnect(ch_id), chan.disconnect_all()
    chan.set_t2(ch_id, ms=0, auto=False), chan.set_paclen(ch_id, pac_len), chan.set_maxframe(ch_id, max_frame)
    chan.linkholder(ch_id, on, interval_min=0, text=None)    interval_min 0 / text None: unchanged
    chan.cli_remote(ch_id, on)
    port.unblock_all(), port.block_all(state=1)       the start and the end of the local window (net: GCV-4)
    monitor.rx_echo(on)
    core.quit(), core.restart()                       admin: the normal end (as a stop signal), end and new start
    alarm.reset('bell') is in commands.py

PRIO 108 (N196): the chan.* commands of a QSO reach the net; below admin there with the rule and limits of
core/ui_port/net_chan.py. The four link setters (t2, paclen, maxframe, courtesy) stay local only (KOORDINATION:
for the release grey in the remote GUI, a net admin reaches them as any local_only name); ui.send, port.*,
monitor.* and core.* too.
The sound stays in the window (point 5): no sound command here. Tk-free (Python >= 3.8).
"""
from cfg.logger_config import logger
from core.ui_port import net_chan
from core.ui_port.commands import (RETRY_MARK, SEND_LIMIT_DENIED, WRITE_DENIED, CommandRefused, _live_conn,
                                   check_writable, client_is_admin, command, net_live_conn, owner_key, write_refusal)
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query
from fnc.conn_charset import ATTR as CHARSET_MANUAL, conn_encoding

UI_CHUNK = 256          # bytes per UI frame (as the window sent them)
MAX_TEXT = 64 * 1024    # characters per chan.send / ui.send


def _encoding(conn, encoding: str) -> str:
    if encoding:
        return encoding
    return conn_encoding(conn, 'UTF-8')         # R83-1 B6: the hand choice of the channel first


NOT_ENCODABLE = 'characters the encoding does not hold'     # R78 F5: chan.send refuses, never drops them
NOT_ENCODABLE_SHOWN = 8


def _encode(text: str, enc: str) -> bytes:
    try:
        return text.encode(enc)
    except UnicodeEncodeError:
        bad = []
        for char in text:
            try:
                char.encode(enc)
            except UnicodeEncodeError:
                if char not in bad:
                    bad.append(char)
                    if len(bad) >= NOT_ENCODABLE_SHOWN:
                        break
        shown = ' '.join(f'U+{ord(c):04X}' for c in bad)
        raise JobFailed(f'chan.send: {NOT_ENCODABLE} ({enc}): {shown}') from None


def _check_encoding(name: str):
    import codecs
    try:
        codecs.lookup(name)
    except LookupError:
        raise ValueError(f'unknown encoding {name!r}') from None


# PRIO 108 (N196): send, disconnect(_all), linkholder, cli_remote reach the net (local_only=False; the setters
# not); a client below admin gets the
# stricter rule and the limits of core/ui_port/net_chan.py there (commands.check_writable), admin as before
@command('chan.send', role='operator', local_only=False,
         args={'ch_id': int, 'text': str, 'encoding': (str, ''), 'use_prp': (bool, True), 'uid': (str, ''),
               'gen': (int, 0)}, with_client=True)
def _chan_send(core, client, ch_id, text, encoding, use_prp, uid='', gen=0):
    """ text from the input field to the station of a channel, in its encoding (UserDB); below admin only on its
    own or incoming connections (commands.check_writable; from the net: net_chan, with the byte limit). The text
    goes out as it is: no variables or macros are expanded here. uid / gen (P151): the connection the text was
    typed for (channels snapshot); another one on the channel by now - refused, never sent to it. R78 F5: from
    the net below admin the rights come before the lookup (commands.net_live_conn); characters the encoding does
    not hold are refused with their names, nothing sent (before: dropped without a word) """
    if len(text) > MAX_TEXT:
        raise ValueError(f'text longer than {MAX_TEXT}')
    conn = net_live_conn(core, client, ch_id, uid, 'chan.send', gen)
    enc = _encoding(conn, encoding)
    _check_encoding(enc)
    data = _encode(text.replace('\n', '\r'), enc)
    check_writable(core, client, conn, ch_id, 'chan.send', send_bytes=len(data))
    net_chan.audit_send(core, client, ch_id, len(data))
    conn.send_data(data, use_prp=use_prp)


@command('ui.send', role='operator', local_only=True,
         args={'port_id': int, 'own_call': str, 'dest': str, 'text': str, 'cmd': (bool, True), 'poll': (bool, False),
               'pid': (int, 0xF0)})
def _ui_send(core, port_id, own_call, dest, text, cmd, poll, pid):
    """ UI frames with the text on a port (dest: 'CALL' or 'CALL VIA1 VIA2' as the window takes it) """
    if len(text) > MAX_TEXT:
        raise ValueError(f'text longer than {MAX_TEXT}')
    if not 0 <= pid <= 0xFF:
        raise ValueError(f'pid {pid} out of range')
    port = core.port_manager.ax25_ports.get(port_id)
    if port is None:
        raise JobFailed(f'no port {port_id}')
    data = text.replace('\n', '\r').encode()
    if not (dest and own_call and data):
        raise ValueError('own call, destination and text needed')
    for i in range(0, len(data), UI_CHUNK):
        port.send_UI_frame(own_call=own_call, add_str=dest.upper(), text=data[i:i + UI_CHUNK], cmd_poll=(cmd, poll),
                           pid=pid)


@command('chan.disconnect', role='operator', local_only=False, args={'ch_id': int, 'uid': (str, ''), 'gen': (int, 0)},
         with_client=True)
def _chan_disconnect(core, client, ch_id, uid='', gen=0):
    """ disconnects the connection of a channel; below admin only its own or incoming connections (ending a
    forward or sysop session were sabotage, KOORDINATION R71). uid (P151): only that connection - a newer one on
    the channel is refused, never ended """
    conn = net_live_conn(core, client, ch_id, uid, 'chan.disconnect', gen)
    check_writable(core, client, conn, ch_id, 'chan.disconnect')
    conn.conn_disco()


@command('chan.disconnect_all', role='operator', local_only=False, args={}, with_client=True)
def _chan_disconnect_all(core, client):
    """ disconnects every connection (also those without a channel); below admin only the channels it may use
    (commands.write_refusal; from the net net_chan, one action of the limit), the others stay """
    if client_is_admin(core, client):
        core.connection_manager.disco_all_Conn()
        return
    owner = owner_key(core, client)
    rec = net_chan.client_rec(core, client)
    net = rec is None or rec.origin != 'local'
    key = owner or f'client:{client}'
    if net and not net_chan.take_action(key):
        # R78 F3: the wait time as the other chan commands (G3)
        raise JobFailed(f'chan.disconnect_all: {SEND_LIMIT_DENIED} ({RETRY_MARK}{net_chan.retry_s(key)})')
    for ch_id, conn in sorted(dict(core.get_all_connections()).items()):
        why = net_chan.net_chan_refusal(core, rec, conn, ch_id) if net else write_refusal(conn, ch_id, owner)
        if not why:
            conn.conn_disco()


# The setters of a connection below: below admin only its own or incoming connections, as chan.send
# (SECURITY>CORE-94 KANN, KOORDINATION R72): T2, PacLen, MaxFrame, RNR courtesy (and conn.comp_set)
@command('chan.set_t2', role='operator', local_only=True, args={'ch_id': int, 'ms': (int, 0), 'auto': (bool, False)},
         with_client=True)
def _chan_set_t2(core, client, ch_id, ms, auto):
    """ T2 of a channel: automatic, or ms (10-5000, kept in range by the connection) """
    conn = _live_conn(core, ch_id)
    check_writable(core, client, conn, ch_id, 'chan.set_t2')
    conn.set_T2auto(bool(auto))
    if not auto:
        if ms <= 0:
            raise ValueError('ms needed without auto')
        conn.set_T2var(ms)
    conn.calc_irtt()


@command('chan.set_paclen', role='operator', local_only=True, args={'ch_id': int, 'pac_len': int}, with_client=True)
def _chan_set_paclen(core, client, ch_id, pac_len):
    """ PacLen of a channel (1-256) """
    conn = _live_conn(core, ch_id)
    check_writable(core, client, conn, ch_id, 'chan.set_paclen')
    conn.parm_PacLen = min(max(pac_len, 1), 256)
    conn.calc_irtt()


@command('chan.set_maxframe', role='operator', local_only=True, args={'ch_id': int, 'max_frame': int},
         with_client=True)
def _chan_set_maxframe(core, client, ch_id, max_frame):
    """ MaxFrame of a channel (1-7, with modulo 128 up to 127) """
    conn = _live_conn(core, ch_id)
    check_writable(core, client, conn, ch_id, 'chan.set_maxframe')
    top = 127 if getattr(conn, 'modulo', 8) == 128 else 7
    if not 1 <= max_frame <= top:
        raise ValueError(f'max_frame 1-{top}')
    conn.parm_MaxFrame = max_frame


COURTESY_MODES = ('on', 'off', 'port')


@command('chan.set_courtesy', role='operator', local_only=True, args={'ch_id': int, 'mode': str}, with_client=True)
def _chan_set_courtesy(core, client, ch_id, mode):
    """ RNR courtesy of a channel's link (AX25_RNR_HOEFLICHKEIT 9): on, off, or port (the port's setting again) """
    if mode not in COURTESY_MODES:
        raise ValueError(f"mode {'/'.join(COURTESY_MODES)}")
    conn = _live_conn(core, ch_id)
    check_writable(core, client, conn, ch_id, 'chan.set_courtesy')
    on = {'on': True, 'off': False}.get(mode)
    job = getattr(conn, '_port_job', None)
    if callable(job):
        job(conn.set_courtesy, (on,), key='courtesy')       # its RR (switched off) goes out in the port loop
    else:
        conn.set_courtesy(on)


@query('port.courtesy', role='operator', local_only=True, args={})
def _port_courtesy(core):
    """ RNR courtesy per port since its start (AX25_RNR_HOEFLICHKEIT 7, port statistics):
        {'<port_id>': {time_s, starts, max_ends, links, holding}} (keys as text, as on the wire); ports without the
        counters are left out """
    out = {}
    get_ports = getattr(core, 'get_all_ports', None)
    for port_id, port in dict((get_ports() if callable(get_ports) else None) or {}).items():
        totals = getattr(port, 'courtesy_totals', None)
        got = totals() if callable(totals) else None
        if not isinstance(got, dict):
            continue
        out[str(port_id)] = {k: (round(float(got.get(k) or 0.0), 1) if k == 'time_s' else int(got.get(k) or 0))
                             for k in ('time_s', 'starts', 'max_ends', 'links', 'holding')}
    return out


CLI_REMOTE_NEEDS_UID = 'on from the net only with the uid of the connection (P151)'     # R78 F2
LINK_HOLDER_TEXT_MAX = 512     # characters of the link holder text (GUI>KOORDINATION-309 2)


@command('chan.linkholder', role='operator', local_only=False,
         args={'ch_id': int, 'on': bool, 'interval_min': (int, 0), 'text': (str, None), 'uid': (str, ''),
               'gen': (int, 0)}, with_client=True)
def _chan_linkholder(core, client, ch_id, on, interval_min, text, uid='', gen=0):
    """ the link holder of a channel on/off (on: the first text goes out in the next round, as the old window and
        the side frame did - KOORDINATION>CORE-93 a); interval_min > 0 sets it,
        text (1..512 characters, '\\n' -> '\\r' as the window's text field did) sets the text sent; below admin only
        on its own or incoming connections (commands.check_writable); uid / gen (R78 F2, P151): only that
        connection """
    conn = net_live_conn(core, client, ch_id, uid, 'chan.linkholder', gen)
    check_writable(core, client, conn, ch_id, 'chan.linkholder')
    if interval_min < 0 or interval_min > 24 * 60:
        raise ValueError('interval_min 0-1440')
    if on and net_chan.net_below_admin(net_chan.client_rec(core, client)):
        # SECURITY>CORE-106 SOLL 8: periodic sending from the net not more often than NET_LINKHOLDER_MIN_MIN
        now = interval_min or int(getattr(conn, 'link_holder_interval', 0) or 0)
        interval_min = max(now, net_chan.NET_LINKHOLDER_MIN_MIN)
    if text is not None and not 0 < len(text) <= LINK_HOLDER_TEXT_MAX:
        raise ValueError(f'text 1-{LINK_HOLDER_TEXT_MAX} characters')
    if interval_min:
        conn.link_holder_interval = interval_min
    if text is not None:
        conn.link_holder_text = text.replace('\r\n', '\r').replace('\n', '\r')
    conn.link_holder_on = bool(on)
    if on:
        conn.link_holder_timer = 0
    events = getattr(core, 'ui_events', None)
    if events is not None:
        events.publish('channel_changed', what='status')        # the window's status line (as before)


@command('chan.set_encoding', role='operator', local_only=True,
         args={'ch_id': int, 'encoding': str, 'uid': (str, ''), 'gen': (int, 0)}, with_client=True)
def _chan_set_encoding(core, client, ch_id, encoding, uid='', gen=0):
    """ R83-1 B6 (KOORDINATION>CORE-346): the text encoding of the running connection, chosen by hand in the
        status bar - at once for the QSO window, sending, the link holder and the CLI, also without a UserDB
        entry, before the automatic finding (GCV-55: it never changes it). A UserDB entry keeps it as before
        (encoding_src 'manual'; not a volatile guest entry, not an only claimed call). Only a display / text
        setting of that link, local only like the link setters (no new net name without DEV-Security; a remote
        admin reaches it by S4, net_admin.refusal - a remote operator not); check_writable as chan.linkholder;
        uid / gen: only that connection """
    from cfg.constant import ENCODINGS
    if encoding not in ENCODINGS:
        raise ValueError(f'unknown encoding {encoding!r}')
    conn = net_live_conn(core, client, ch_id, uid, 'chan.set_encoding', gen)
    check_writable(core, client, conn, ch_id, 'chan.set_encoding')
    setattr(conn, CHARSET_MANUAL, encoding)
    cli = getattr(conn, 'cli', None)
    old = getattr(cli, '_encoding', None)
    if isinstance(old, tuple) and len(old) == 2:
        cli._encoding = encoding, old[1]
    ent = getattr(conn, 'user_db_ent', None)
    if ent is not None and not getattr(ent, 'volatile', False) and getattr(conn, 'call_unproven', False) is not True:
        ent.Encoding = encoding
        ent.encoding_src = 'manual'
    events = getattr(core, 'ui_events', None)
    if events is not None:
        events.publish('channel_changed', what='status')


@command('chan.cli_remote', role='operator', local_only=False,
         args={'ch_id': int, 'on': bool, 'uid': (str, ''), 'gen': (int, 0)}, with_client=True)
def _chan_cli_remote(core, client, ch_id, on, uid='', gen=0):
    """ remote commands of the station on a channel allowed or not; below admin only on its own or incoming
    connections (commands.check_writable); from the net below admin only off (SECURITY>CORE-106 SOLL 6: on opens
    our CLI to the other station). uid / gen (R78 F2, P151): only that connection; switching on from the net
    needs the uid - it must never reach a station that came onto the channel after the click """
    conn = net_live_conn(core, client, ch_id, uid, 'chan.cli_remote', gen)
    check_writable(core, client, conn, ch_id, 'chan.cli_remote')
    if on and not getattr(conn, 'cli_remote', False):
        rec = net_chan.client_rec(core, client)
        if net_chan.net_below_admin(rec):
            raise JobFailed(f'chan.cli_remote: {WRITE_DENIED}')
        if not uid and (rec is None or getattr(rec, 'origin', '') != 'local'):
            raise JobFailed(f'chan.cli_remote: {CLI_REMOTE_NEEDS_UID}')
    conn.cli_remote = bool(on)


START_BLOCK_CONFIRM_TEXT = 'ports held closed by --start-blocked: release them only with confirm'
REMOTE_UNKNOWN_TEXT = 'unknown client'


@command('port.unblock_all', role='operator', args={'confirm': (bool, False)}, with_client=True)
def _port_unblock_all(core, client=None, confirm=False):
    """ releases the ports: every port takes the saved incoming mode of the security center (the local window's
    start, after a port reinit). GCV-4 (KOORDINATION>CORE-270): from the net only an admin with gui.remote_system
    (net_admin.REMOTE_SYSTEM) gets here, never silently - while the start block of --start-blocked holds only with
    confirm=True (the remote GUI asks in a warning dialog), then the same release as the console's --release-ports
    with its own audit line 'ports_release_remote' and a notice at the core (popt_core.release_start_block_remote).
    Without the start block the ports are released already: the saved mode is applied again and audited.
    client None: a direct call in this process (no dispatcher - it always gives the id): the local way """
    rec = net_chan.client_rec(core, client) if client is not None else None
    if client is None or (rec is not None and rec.origin == 'local'):
        core.port_manager.unblock_all_ports()
        return
    if rec is None:
        raise CommandRefused(REMOTE_UNKNOWN_TEXT)       # fail closed: no record, no release
    if getattr(core, '_start_block', False):
        if confirm is not True:
            raise CommandRefused(START_BLOCK_CONFIRM_TEXT)
        core.release_start_block_remote(rec)
        return
    core.port_manager.unblock_all_ports()
    _audit_remote_ports(rec, 'ports_unblock_remote')


@command('port.block_all', role='operator', args={'state': (int, 1)}, with_client=True)
def _port_block_all(core, client=None, state=1):
    """ holds every port closed (the local window's end; state as port_manager.block_all_ports). GCV-4: from the
    net only an admin with gui.remote_system (REMOTE_SYSTEM), audited; a remote window's end never sends it """
    if client is None:                                  # a direct call in this process: as _port_unblock_all
        core.port_manager.block_all_ports(state)
        return
    rec = net_chan.client_rec(core, client)
    if rec is None:
        raise CommandRefused(REMOTE_UNKNOWN_TEXT)       # fail closed
    core.port_manager.block_all_ports(state)
    if rec.origin != 'local':
        _audit_remote_ports(rec, 'ports_block_remote', state=int(state))


def _audit_remote_ports(rec, action: str, **extra):
    """ GCV-4: the security audit line of a port release / block from the net (service 'port' as ports_release);
    never raises - the audit never undoes the command """
    try:
        from cfg.log_helpers import safe_text
        from core.security import get_security
        get_security().audit('port', action, by=safe_text(str(getattr(rec, 'account', '') or '?'), 12),
                             login=str(getattr(rec, 'id', '') or ''), **extra)
    except Exception as ex:     # noqa: BLE001
        logger.error(f'UI port: {action} audit not written: {ex!r}')


@command('monitor.rx_echo', role='operator', local_only=True, args={'on': bool})
def _monitor_rx_echo(core, on):
    """ RX echo of the ports on/off (the window keeps its setting in its own config) """
    core.port_manager.rx_echo_on = bool(on)


@command('core.quit', role='admin', local_only=True, args={})
def _core_quit(core):
    """ the normal end of PoPT, as a stop signal (systemctl stop): data saved, links and ports closed """
    stop = getattr(core, '_stop_request', None)
    if stop is None:
        raise JobFailed('PoPT cannot end on its own here (no stop request attached)')
    if stop.is_set():
        return
    stop.request('quit by the user interface')


@command('core.restart', role='admin', local_only=True, args={'remote': (bool, False)})
def _core_restart(core, remote=False):
    """ the normal end and a new start of PoPT; remote (N200): the new start asks for the remote login """
    from core import restart
    restart.next_start(remote=remote)
    if not core.request_restart(by='ui_remote' if remote else 'ui'):
        restart.next_start(remote=False)
        raise JobFailed('no restart now (PoPT is ending or cannot end on its own)')


@command('core.save_declined', role='viewer', local_only=True, args={})
def _core_save_declined(core):
    """ the window got save_all but stores nothing now (it is quitting): the core decides whether the config is
    written anyway (GUI>KOORDINATION-295 b) """
    core.ui_save_declined()


@command('gui.own_password_set', role='viewer', local_only=False, slow=True, key='', with_client=True,
         args={'old_password': str, 'new_password': str})
def _own_password_set(core, client, old_password, new_password):
    """ S4 (SKIZZE §4, RECHTE>CORE-9 D): the logged-in remote GUI account changes its own password with the old one
    (instead of a step-up). The account is the login's (never an argument); behind the login brake of 'gui'.
    Fails with the error key of UserDB.rights_manager.change_own_gui_password. The audit gets its name only
    (commands.ARGS_NOT_AUDITED). After a change the listener's hook ends the account's other logins (KANN 4) """
    from core.security import get_security
    from core.ui_port.clients import registry
    from UserDB import rights_manager
    rec = registry(core).get(client)
    account = str(getattr(rec, 'account', '') or '') if rec is not None and rec.origin == 'net' else ''
    if not account:
        raise JobFailed('gui_err_old')
    sec = get_security()
    if sec.login_wait('gui', account) > 0:
        raise JobFailed('gui_err_old')
    err = rights_manager.change_own_gui_password(account, old_password, new_password, by=f'net:{account}')
    if err == 'gui_err_old':
        sec.report('gui', getattr(rec, 'peer', '') or '', 'login_fail', call=account)
    if err:
        raise JobFailed(str(err))
    from core.ui_port.clients import password_changed
    password_changed(account, client)

"""
S2 facade of PRP (core/ui_port/REGISTRIEREN.md; KOORDINATION>PRP-57, wish of DEV-GUI): what the PRP admin window
and the PRP side bar (gui/prp/guiPRP_control.py) read instead of conn.prp / get_PH_mainGUI.

    prp.chan       query, operator: the PRP link of one channel {ch_id, uid, call, station, state}, None for a
                   channel without one
    prp.stations   query, operator: the station list of the admin window [{ch_id, uid, call, state}, ...],
                   sorted by channel; the same rule as the window (prp/prp_station_view.py)

R56 step 1 (KOORDINATION>PRP-58): the admin window runs on these, not on conn.prp / get_PH_mainGUI / get_conn.

    prp.station_states  snapshot, admin: {uid: row} of the station list with what window, header and lights
                        read (rem / own states of a white list, pending keys, handshake, login, link rate ...)
    prp.handshake       command, operator: starts the PRP handshake
    prp.disco           command, operator: the PRP disconnect of the link
    prp.login           command, admin: login with the password of the own config - never in the arguments,
                        the job_done or the log; nothing sent (no password stored) -> JobFailed
    prp.logout          command, admin
    prp.rem_mon_wish    command, admin: the monitor filter the side bar sends with its next start
    prp.state_update    command, admin: state update to the remote (white list), own=True sets the own states
                        first (cli_esc: both sides); nothing sent -> JobFailed; own_only=True: the own states only;
                        expect {key: the remote value the GUI showed} (GCV-38, as cfg.patch GCV-13): another value
                        at the core now -> JobFailed 'conflict', nothing sent (a remote GUI must not write back a
                        value it showed after the link changed)

R56 step 2b: the side bar of the main window (gui/prp/guiPRP_control.py) shows the PRP link of the channel - any,
not only a station of the list - and may start its handshake by hand (KOORDINATION, option b):

    prp.chan_states     snapshot, admin: {str(ch_id): row} of every PRP link on a user channel - handshake, rem /
                        own states of the white list, pending, login, 'listed' (a station of the list: only then
                        do the other prp.* commands take it)
    prp.chan_handshake  command, operator: starts the handshake of the channel's link - a user channel only, no
                        link that has one or is starting it, at most every CHAN_HS_MIN_S per channel, no auto
                        login after it (DEV-Security 25.12.); the side bar uses it for an unlisted link only

Every command names ch_id and uid: a channel whose PRP uid changed (quick reconnect) gives JobFailed, nothing is
sent to another station.

state: 'none' (no handshake), 'handshake' (PRP up, not logged in at the remote), 'admin' (logged in there).
A query here, not a field in channel_states: the PRP state is PRP's, channel_states stays the core's.
No secrets, no addresses: calls and states only. local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
import itertools
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import check_writable, command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot
from prp.prp_const import PRP_OPT_LOGIN_RESP, PRP_OPT_STATE_UPDATE
from prp.prp_station_view import is_station, link_prp, station_state, user_channel

MAX_CH = 10000          # a channel number beyond any real one is refused, not looked up


def _conns(core) -> dict:
    try:
        conns = core.get_all_connections()
    except (AttributeError, TypeError, RuntimeError) as ex:
        log_throttled(logger, logging.WARNING, 'prp_ui_port_conns',
                      f'PRP facade: no connections ({type(ex).__name__})')
        return {}
    return conns if isinstance(conns, dict) else {}


def _row(ch_id, conn, prp) -> dict:
    """ plain data of one PRP link; a link that cannot be read is 'none' (fail closed: never 'admin') """
    try:
        state = station_state(prp)
    except (AttributeError, TypeError, KeyError, ValueError) as ex:
        log_throttled(logger, logging.WARNING, 'prp_ui_port_state',
                      f'PRP facade: state of channel {ch_id} unreadable ({type(ex).__name__})')
        state = 'none'
    try:
        station = bool(is_station(conn, prp))
    except (AttributeError, TypeError, KeyError, ValueError) as ex:
        log_throttled(logger, logging.WARNING, 'prp_ui_port_station',
                      f'PRP facade: channel {ch_id} not checkable ({type(ex).__name__})')
        station = False
    return {'ch_id': int(ch_id), 'uid': str(prp.uid), 'call': str(prp.to_call_str or ''), 'station': station,
            'state': state}


@query('prp.chan', role='operator', args={'ch_id': int}, local_only=True)
def _chan(core, ch_id):
    """ the PRP link of a channel: {ch_id, uid, call, station, state}; None for a channel without PRP """
    if not 0 <= ch_id <= MAX_CH:
        raise ValueError('ch_id out of range')
    conn = _conns(core).get(ch_id)
    prp = link_prp(conn) if conn is not None else None
    if prp is None:
        return None
    return _row(ch_id, conn, prp)


@query('prp.stations', role='operator', args={}, local_only=True)
def _stations(core):
    """ the PRP stations of the admin window, sorted by channel: [{ch_id, uid, call, state}] """
    out = {}
    for ch_id, conn in sorted(_conns(core).items(), key=lambda kv: int(kv[0])):
        prp = link_prp(conn) if conn is not None else None
        if prp is None:
            continue
        row = _row(ch_id, conn, prp)
        if not row.pop('station'):
            continue
        # keyed by the PRP uid: on a loopback both links have the same connection uid, the PRP uid is unique
        out.setdefault(row['uid'], row)
    return list(out.values())


# ------------------------------------------------------------------------------------------------ R56 step 1
STATES_REFRESH_S = 0.2      # as channel_states: the lights of the window follow within one core round
# remote / own states the window may read and set (prp_state_manager); stat_identy and login_ok are private there:
# login_ok is read only (the login commands set it), stat_identy only as text
STATE_KEYS = ('cli_rem_mon', 'gui_rem_mon', 'rem_mon_port', 'rem_mon_incl', 'rem_mon_excl', 'batch_mode',
              'batch_wait', 'cli_esc', 'log_stream', 'log_level', 'log_src', 'log_wait')
READ_KEYS = STATE_KEYS + ('login_ok',)
WISH_KEYS = ('rem_mon_port', 'rem_mon_incl', 'rem_mon_excl', 'batch_mode', 'batch_wait')
LIST_MAX = 64               # calls in a monitor filter list

_INST = itertools.count(1)


def _inst_of(prp) -> int:
    """ a running number per PRP instance (a quick reconnect on the same uid gets a new one); not id(), no memory
    address leaves the core (SECURITY>KOORDINATION-266 K1) """
    inst = getattr(prp, '_facade_inst', None)
    if inst is None:
        inst = prp._facade_inst = next(_INST)
    return inst


def _plain(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value[:LIST_MAX]]
    return str(value)


def _ident_text(ident):
    if ident is None:
        return ''
    return ' '.join(str(getattr(ident, a, '') or '') for a in ('software', 'version', 'typ')).strip()


def _client_part(prp) -> dict:
    """ what the window header reads from the admin client (it lives as long as the link) """
    from prp.prp_admin.prpAdmin_client import get_admin_client
    client = get_admin_client(prp)
    rate, measured = client.link_rate()
    ver = client.remote_version()
    return {'admin_ok': client.admin_ok, 'link_rate': [float(rate), bool(measured)],
            'remote_version': str(ver) if ver is not None else None, 'remote_too_old': bool(client.remote_too_old()),
            'open_jobs': sum(1 for j in client.get_jobs() if not j.is_final)}


def _signs(prp) -> bool:
    try:
        from prp.prp_admin.prpAdmin_sig import remote_supports_sig
        return bool(prp.prp_auth.admin_sig.can_sign and
                    remote_supports_sig(prp.prp_state_manager.get_remote('stat_identy')))
    except (AttributeError, KeyError):
        return False        # no signing key or no remote identity: unsigned (the light says so)


def _log_supported(prp) -> bool:
    stream = getattr(prp, 'prp_log_stream', None)
    try:
        return bool(stream is not None and stream.remote_supports())
    except (AttributeError, TypeError):
        return False        # no stream object: the log light stays off


def _station_row(ch_id, conn, prp) -> dict:
    row = _row(ch_id, conn, prp)
    row.pop('station')
    rem, own = prp.get_rem_states, prp.get_own_states
    pending = dict(prp.prp_state_manager.pending_states)
    meta = getattr(getattr(prp, 'prp_rx_processor', None), 'last_pack_meta', None)
    row.update({
        'inst': _inst_of(prp), 'handshake': bool(prp.is_handshake), 'hs_pending': bool(prp.is_handshake_pending),
        'rem': {k: _plain(rem.get(k)) for k in READ_KEYS}, 'own': {k: _plain(own.get(k)) for k in READ_KEYS},
        'rem_ident': _ident_text(rem.get('stat_identy')),
        'pending': sorted(str(k) for k in (pending.get(PRP_OPT_STATE_UPDATE) or {})),
        'login_pending': PRP_OPT_LOGIN_RESP in pending,
        'login_refusal': str(getattr(prp.prp_auth, 'login_refusal', '') or ''),
        'signs': _signs(prp), 'log_supported': _log_supported(prp),
        'last_pack_meta': [int(x) for x in meta] if meta else None,
        'rem_mon_wish': {k: _plain(v) for k, v in dict(getattr(prp, 'rem_mon_wish', {}) or {}).items()
                         if k in WISH_KEYS},
    })
    row.update(_client_part(prp))
    return row


@snapshot('prp.station_states', role='admin', refresh_s=STATES_REFRESH_S, local_only=True)
def _station_states(core):
    """ the stations of the admin window with their PRP state: {uid: {ch_id, call, state, handshake, rem, own,
    pending, login_pending, admin_ok, link_rate, ...}}; a station that cannot be read is left out (logged) """
    out = {}
    for ch_id, conn in sorted(_conns(core).items(), key=lambda kv: int(kv[0])):
        prp = link_prp(conn) if conn is not None else None
        if prp is None or str(prp.uid) in out:
            continue
        try:
            if not is_station(conn, prp):
                continue
            row = _station_row(ch_id, conn, prp)
        except (AttributeError, TypeError, KeyError, ValueError) as ex:
            log_throttled(logger, logging.WARNING, 'prp_ui_port_row',
                          f'PRP facade: station on channel {ch_id} not readable ({type(ex).__name__})')
            continue
        out[row['uid']] = row
    return out


def _target(core, ch_id, uid):
    """ the PRPremote of the channel if it still has this PRP uid and is a station of the list; JobFailed else
    (SECURITY>KOORDINATION-266 S1: no handshake, login or state to a link the window does not list) """
    if not 0 <= ch_id <= MAX_CH:
        raise ValueError('ch_id out of range')
    conn = _conns(core).get(ch_id)
    prp = link_prp(conn) if conn is not None else None
    if prp is None:
        raise JobFailed('no PRP on this channel')
    if str(prp.uid) != uid:
        raise JobFailed('station changed')
    try:
        listed = is_station(conn, prp)
    except (AttributeError, TypeError, KeyError, ValueError) as ex:
        log_throttled(logger, logging.WARNING, 'prp_ui_port_target',
                      f'PRP facade: station on channel {ch_id} not readable ({type(ex).__name__})')
        listed = False                  # fail closed: unknown is not a station of the list
    if not listed:
        raise JobFailed('not a station of the list')
    return prp


# SECURITY>KOORDINATION-266 S2: the values the remote takes (prp_state_manager.set_own), checked before sending
BOOL_KEYS = ('cli_rem_mon', 'gui_rem_mon', 'cli_esc', 'log_stream')
INT_RANGE = {'rem_mon_port': (0, 19), 'log_src': (0, 0xFF), 'log_wait': (0, 600), 'batch_wait': (0, 600)}
LOG_LEVELS = (10, 20, 30, 40, 50)
BATCH_MODES = ('auto', 'on', 'off')
CALL_LIST_KEYS = ('rem_mon_incl', 'rem_mon_excl')


def _short(value, n: int = 24) -> str:
    """ a value for an error text: repr without control characters, cut """
    text = ''.join(c for c in repr(value) if c.isprintable())
    return text if len(text) <= n else text[:n] + '...'


def _checked_value(k, v):
    if k in BOOL_KEYS:
        if type(v) is not bool:
            raise ValueError(f'state {k!r}: true or false')
        return v
    if k in INT_RANGE or k == 'log_level':
        if type(v) is not int:
            raise ValueError(f'state {k!r}: a number')
        if k == 'log_level' and v not in LOG_LEVELS:
            raise ValueError(f"state 'log_level': one of {', '.join(map(str, LOG_LEVELS))}")
        if k in INT_RANGE and not INT_RANGE[k][0] <= v <= INT_RANGE[k][1]:
            raise ValueError(f'state {k!r}: {INT_RANGE[k][0]}..{INT_RANGE[k][1]}')
        return v
    if k == 'batch_mode':
        if v not in BATCH_MODES:
            raise ValueError(f"state 'batch_mode': one of {', '.join(BATCH_MODES)}")
        return v
    if k in CALL_LIST_KEYS:
        if not isinstance(v, (list, tuple)) or len(v) > LIST_MAX:
            raise ValueError(f'state {k!r}: at most {LIST_MAX} calls')
        from cli.cli_call_ok import call_ok
        bad = [x for x in v if not isinstance(x, str) or not call_ok(x)]
        if bad:
            raise JobFailed(f'not a call: {_short(bad[0])}')        # typed by the sysop: said, not logged
        return list(v)
    raise ValueError(f'state {k!r} not allowed')


def _checked_updates(updates) -> dict:
    out = {}
    for k, v in updates.items():
        if k not in STATE_KEYS:
            raise ValueError(f'state {_short(k)} not allowed')
        out[k] = _checked_value(k, v)
    return out


ARGS = {'ch_id': int, 'uid': str}


def _owned(core, client, ch_id, name):
    """ below admin only a connection of the caller's own account or an incoming one (R72, the channel lock of
    chan.*: SECURITY>CORE-94, KOORDINATION F2); no connection: the command's own check answers """
    conn = _conns(core).get(ch_id)
    if conn is not None:
        check_writable(core, client, conn, ch_id, name)


@command('prp.handshake', role='operator', local_only=True, args=dict(ARGS), with_client=True)
def _handshake(core, client, ch_id, uid):
    """ starts the PRP handshake of the link (done: prp.station_states) """
    prp = _target(core, ch_id, uid)
    _owned(core, client, ch_id, 'prp.handshake')
    if not prp.manual_handshake():
        raise JobFailed('handshake not started')


@command('prp.disco', role='operator', local_only=True, args=dict(ARGS), with_client=True)
def _disco(core, client, ch_id, uid):
    """ the PRP disconnect of the link (only after a handshake) """
    prp = _target(core, ch_id, uid)
    _owned(core, client, ch_id, 'prp.disco')
    if not prp.is_handshake:
        raise JobFailed('no handshake')
    prp.cmd_disco()


@command('prp.login', role='admin', local_only=True, args=dict(ARGS))
def _login(core, ch_id, uid):
    """ login at the remote with the password of the own config (never in arguments, job_done or log) """
    if not _target(core, ch_id, uid).cmd_login_request():
        raise JobFailed('login not sent (no password stored for this call?)')


@command('prp.logout', role='admin', local_only=True, args=dict(ARGS))
def _logout(core, ch_id, uid):
    """ logout at the remote; the admin answer state of the link is reset """
    prp = _target(core, ch_id, uid)
    prp.cmd_logout()
    from prp.prp_admin.prpAdmin_client import get_admin_client
    get_admin_client(prp).admin_ok = None


@command('prp.rem_mon_wish', role='admin', local_only=True, args=dict(ARGS, wish=dict))
def _rem_mon_wish(core, ch_id, uid, wish):
    """ the remote monitor filter (port, calls, batch) the side bar sends with its next start """
    bad = [k for k in wish if k not in WISH_KEYS]
    if bad:
        raise ValueError(f'wish {bad[0]!r} not allowed')
    _target(core, ch_id, uid).rem_mon_wish = _checked_updates(wish)


STATE_CONFLICT = 'conflict: the PRP state changed since it was shown - read it again'


def _check_state_expect(prp, updates: dict, expect):
    """ GCV-38: expect {key: the remote value the client showed}, each key one of updates; None: not checked (old
    clients). Another value at the core (the link went down, a new handshake, another GUI) -> JobFailed """
    if expect is None:
        return
    if not isinstance(expect, dict) or any(k not in updates for k in expect):
        raise ValueError('expect: keys of updates only')
    rem = prp.get_rem_states or {}
    for key in sorted(expect, key=str):
        if _plain(rem.get(key)) != _plain(_checked_updates({key: expect[key]})[key]):
            raise JobFailed(STATE_CONFLICT)


@command('prp.state_update', role='admin', local_only=True,
         args=dict(ARGS, updates=dict, own=(bool, False), own_only=(bool, False), expect=(dict, None)))
def _state_update(core, ch_id, uid, updates, own, own_only, expect):
    """ state update to the remote (white list STATE_KEYS); own=True sets the own states first, own_only=True
    sets them and sends nothing (the side bar: cli_esc after the update it sent); expect: see _check_state_expect """
    updates = _checked_updates(updates)
    if not updates:
        raise ValueError('no state')
    prp = _target(core, ch_id, uid)
    _check_state_expect(prp, updates, expect)
    if own_only:
        if not prp.update_own_states(dict(updates)):
            raise JobFailed('own state refused')
        return
    if own and not prp.update_own_states(dict(updates)):
        raise JobFailed('own state refused')
    if not prp.send_remote_state_update(updates) and not own:      # own only: the remote may have it already
        raise JobFailed('nothing sent (no handshake, or the remote has these values)')


# ------------------------------------------------------------------------------------------------ R56 step 2b
CHAN_HS_MIN_S = 10.0            # a manual handshake per channel at most this often (a click is no flood)
_CHAN_HS = {}                   # ch_id -> monotonic time of the last handshake started from the side bar


def _hs_pending(prp):
    pending = prp.is_handshake_pending
    return None if pending is None else bool(pending)      # None: the handshake failed (the side bar says so)


def _chan_row(ch_id, conn, prp) -> dict:
    """ what the side bar reads of a PRP link; no admin client is made for it """
    rem, own = prp.get_rem_states, prp.get_own_states
    pending = dict(prp.prp_state_manager.pending_states)
    row = _row(ch_id, conn, prp)              # ch_id, uid, call, state; 'station' (fail closed) is 'listed' here
    row['listed'] = row.pop('station')
    row.update({
        'inst': _inst_of(prp), 'handshake': bool(prp.is_handshake), 'hs_pending': _hs_pending(prp),
        'rem': {k: _plain(rem.get(k)) for k in READ_KEYS}, 'own': {k: _plain(own.get(k)) for k in READ_KEYS},
        'pending': sorted(str(k) for k in (pending.get(PRP_OPT_STATE_UPDATE) or {})),
        'login_pending': PRP_OPT_LOGIN_RESP in pending,
        'rem_mon_wish': {k: _plain(v) for k, v in dict(getattr(prp, 'rem_mon_wish', {}) or {}).items()
                         if k in WISH_KEYS}})
    return row


@snapshot('prp.chan_states', role='admin', refresh_s=STATES_REFRESH_S, local_only=True)
def _chan_states(core):
    """ the PRP links of the user channels for the side bar: {str(ch_id): row}; one that cannot be read is
    left out (logged) """
    out = {}
    for ch_id, conn in sorted(_conns(core).items(), key=lambda kv: int(kv[0])):
        prp = link_prp(conn) if conn is not None else None
        if prp is None:
            continue
        try:
            if not user_channel(conn):
                continue
            out[str(int(ch_id))] = _chan_row(ch_id, conn, prp)
        except (AttributeError, TypeError, KeyError, ValueError) as ex:
            log_throttled(logger, logging.WARNING, 'prp_ui_port_chan_row',
                          f'PRP facade: link on channel {ch_id} not readable ({type(ex).__name__})')
    return out


@command('prp.chan_handshake', role='operator', local_only=True, args=dict(ARGS), with_client=True)
def _chan_handshake(core, client, ch_id, uid):
    """ the side bar's manual handshake: the PRP link of a user channel, listed or not (KOORDINATION option b);
    nothing else goes to a link that is not a station of the list """
    import time
    from cfg.constant import SERVICE_CH_START
    if not 0 <= ch_id <= MAX_CH:
        raise ValueError('ch_id out of range')
    if not 0 < ch_id < SERVICE_CH_START:
        raise JobFailed('not a user channel')            # the number itself, and below the link's own channel
    conn = _conns(core).get(ch_id)
    prp = link_prp(conn) if conn is not None else None
    if prp is None:
        raise JobFailed('no PRP on this channel')
    if str(prp.uid) != uid:
        raise JobFailed('station changed')
    check_writable(core, client, conn, ch_id, 'prp.chan_handshake')
    try:
        user = bool(user_channel(conn))
        busy = bool(prp.is_handshake) or _hs_pending(prp) is not False
    except (AttributeError, TypeError, ValueError) as ex:
        log_throttled(logger, logging.WARNING, 'prp_ui_port_chan_hs',
                      f'PRP facade: link on channel {ch_id} not checkable ({type(ex).__name__})')
        raise JobFailed('link not checkable') from None        # fail closed
    if not user:
        raise JobFailed('not a user channel')
    if busy:
        raise JobFailed('handshake done or running')
    now = time.monotonic()
    last = _CHAN_HS.get(ch_id)
    if last is not None and now - last < CHAN_HS_MIN_S:
        raise JobFailed(f'handshake: wait {CHAN_HS_MIN_S - (now - last):.0f} s')
    _CHAN_HS[ch_id] = now
    prp.no_auto_login_once = True           # no login after it (SECURITY 25.12.): a login is the user's own step
    if not prp.manual_handshake():
        prp.no_auto_login_once = False
        raise JobFailed('handshake not started')


# the admin jobs and the downloads of the window (R56 step 2a): registered with this module, they need its helpers
from prp import prp_ui_port_admin, prp_ui_port_files  # noqa: E402,F401

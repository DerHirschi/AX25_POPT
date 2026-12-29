"""
PRIO 104 K1b/K6: S2 facade, area prp, for the settings (spec prp.md D.2, D.3) and the admin window (D.12). All
local only and CORE_ONLY in core/ui_port/net_admin.py (also with gui.remote_system on, SECURITY>PRP-64 MUSS 2):

    prp.shell_state       (query)    {on, calls, root_ok, transcript, platform_ok, macos, root, warnings, usable,
                                      pairs, more, brake: [[base call or 'all', seconds left]], session: None
                                      or {owner, age_s, idle_s}}; warnings without the sudo check (that one is
                                      in shell_check)
    prp.shell_check       (command)  {warnings} with 'sudo -n true' (slow; may write auth.log, so only on demand)
    prp.shell_set         (command)  on, calls, root_ok, transcript (each optional) -> {on, warnings}
    prp.shell_key_new     (command)  own, peer -> {hex, b32}: a new random key, the ONE time it is handed out
                                     (secret_result); it replaces the pair's key and ends a running shell of it
    prp.shell_key_set     (command)  own, peer, secret: the key pasted from the other end (32 hex / 26 Base32)
    prp.shell_key_remove  (command)  own, peer -> {removed, reason}
    prp.shell_brake_lift  (command)  -> {lifted}: every block of the brake and its global pause (D.8: local only)
    prp.shell_end         (command)  -> {ended, owner}: ends the running shell, reason 'local' (D.10, audit B17)
    prp.shell_client      (query)    K6: the console of the PRP admin window (rows of prp/prp_shell/client.py)
    prp.shell_client_send (command)  K6: open / line / intr / close / poll to the remote, signed in the core

No query, result or audit line holds a key except the result of shell_key_new (D.3). The audit writes '***'.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query
from prp.prp_shell import host, keys, limits, root_allowed, shell_enabled, transcript_on
from prp.prp_shell import switch

AREA = 'prp_cfg'
PAIRS_MAX = 200
SECRET_MAX = 80


def _store():
    return keys.get_shell_store()


def _cfg():
    from core.ui_port.cfg_port import _cfg as cfg
    return cfg()


def _audit(action: str, **detail):
    """ security audit of a local change; never stops it, never silent """
    try:
        from core.security import get_security
        get_security().audit('prp', action, by='gui', **detail)
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_shell_ui_audit', type(ex).__name__),
                      f'PRP shell: no audit entry for {action} ({type(ex).__name__})')


def _pair(name, own, peer):
    from prp.prp_ui_port_keys import _pair as check
    return check(name, own, peer)


def _store_failed(name: str, ex) -> JobFailed:
    log_throttled(logger, logging.WARNING, ('prp_shell_ui_store', name, type(ex).__name__),
                  f'{name}: shell key store failed ({type(ex).__name__})')
    return JobFailed(f'{name}: shell key store failed ({type(ex).__name__})')


def _warnings(check_sudo: bool) -> list:
    try:
        return [[str(k), str(a)] for k, a in host.privilege_warnings(check_sudo=check_sudo)]
    except Exception as ex:             # the page shows the check failed (never 'all fine')
        log_throttled(logger, logging.WARNING, ('prp_shell_ui_host', type(ex).__name__),
                      f'PRP shell: host check failed ({type(ex).__name__})')
        return [['prp_sh_warn_check', type(ex).__name__]]


@query('prp.shell_state', role='admin', local_only=True)
def shell_state(core):
    """ the console settings, what the host allows and the pairs with a shell key; never a key """
    _version, cfg = _cfg().get_area(AREA)
    out = {'on': shell_enabled(cfg), 'calls': [str(c) for c in (cfg.get('admin_shell_calls') or [])
                                               if isinstance(c, str)],
           'root_ok': root_allowed(cfg), 'transcript': transcript_on(cfg), 'platform_ok': host.platform_ok(),
           'macos': host.is_macos(), 'root': host.is_root(), 'warnings': _warnings(False),
           'limits': limits(cfg)}
    try:
        store = _store()
        out['usable'] = bool(store.usable)
        pairs = [[str(a), str(b)] for a, b in store.pairs()]
    except Exception as ex:
        raise _store_failed('prp.shell_state', ex) from None
    out['pairs'], out['more'] = pairs[:PAIRS_MAX], len(pairs) > PAIRS_MAX
    out['brake'] = _brake_state()
    out['session'] = _session_state()
    return out


def _session_state():
    """ the running shell: who has it and for how long (D.10 'local': the settings show it with an end button);
    None without one. Never a line, never output """
    try:
        from prp.prp_shell.server import active_server
        server = active_server()
        session = getattr(server, 'session', None)
        if session is None:
            return None
        now = session._clock()
        return {'owner': str(session.owner), 'age_s': max(0, int(now - session.started)),
                'idle_s': max(0, int(now - session.last_input))}
    except Exception as ex:             # the page shows no session; the shell and its limits keep working
        log_throttled(logger, logging.WARNING, ('prp_shell_ui_session', type(ex).__name__),
                      f'PRP shell: session state not read ({type(ex).__name__})')
        return None


def _brake_state() -> list:
    try:
        from prp.prp_shell.brake import get_brake
        items = sorted(get_brake().state().items())
        return [[str(k), int(v)] for k, v in items[:PAIRS_MAX]]
    except Exception as ex:             # the page shows no block; the brake itself keeps working
        log_throttled(logger, logging.WARNING, ('prp_shell_ui_brake', type(ex).__name__),
                      f'PRP shell: brake state not read ({type(ex).__name__})')
        return []


@command('prp.shell_brake_lift', role='admin', slow=True, local_only=True, key='', result=True)
def shell_brake_lift(core):
    """ lifts every block of the brake and its global pause (D.8: only here, at the core's computer) """
    from prp.prp_shell.brake import get_brake
    brake = get_brake()
    lifted = len(brake.state())
    brake.lift()
    _audit('shell_brake_lift', n=lifted)
    return {'lifted': lifted}


@command('prp.shell_end', role='admin', slow=True, local_only=True, key='', result=True)
def shell_end(core):
    """ D.10 'local': ends the running shell from the settings (SIGKILL to its group, audit shell_end, notice
    done); nothing to end is no error """
    from prp.prp_shell.server import active_server
    from prp.prp_shell.session import END_LOCAL
    server = active_server()
    session = getattr(server, 'session', None)
    if session is None:
        return {'ended': False, 'owner': ''}
    owner = str(session.owner)
    server.close(END_LOCAL)
    return {'ended': True, 'owner': owner}


@command('prp.shell_check', role='admin', slow=True, local_only=True, key='', result=True)
def shell_check(core):
    """ the host warnings with the sudo check """
    return {'warnings': _warnings(True)}


@command('prp.shell_set', role='admin', slow=True, local_only=True, key='', result=True,
         args={'on': (bool, None), 'calls': (list, None), 'root_ok': (bool, None), 'transcript': (bool, None),
               'idle_min': (int, None), 'session_h': (int, None), 'out_kb': (int, None), 'rate_pct': (int, None)})
def shell_set(core, on=None, calls=None, root_ok=None, transcript=None, idle_min=None, session_h=None, out_kb=None,
              rate_pct=None):
    """ the console switches, the call list and the four limits (D.2: only here); audit prp_shell """
    from core.ui_port.cfg_port import _cfg_set
    version, old = _cfg().get_area(AREA)
    given = {'admin_shell_idle_min': idle_min, 'admin_shell_session_h': session_h, 'admin_shell_out_kb': out_kb,
             'admin_shell_rate_pct': rate_pct}
    try:
        new = switch.changed(old, on=on, calls=calls, root_ok=root_ok, transcript=transcript,
                             limits={k: v for k, v in given.items() if v is not None})
    except ValueError as ex:
        raise JobFailed(f'prp.shell_set: {ex}') from None
    _cfg_set(core, AREA, new, version)
    detail = switch.audit_detail(new)
    _audit('prp_shell', **detail)
    if new.get('admin_shell') is True and old.get('admin_shell') is not True:
        logger.warning(f"PRP shell: console switched ON locally ({detail['calls']} call(s))")
    return {'on': detail['state'] == 'on', 'warnings': _warnings(False)}


@command('prp.shell_key_new', role='admin', slow=True, local_only=True, key='', result=True,
         args={'own': str, 'peer': str}, secret_result=True)
def shell_key_new(core, own, peer):
    """ a new random key for the pair: shown once, to be pasted at the other end (never sent over the air) """
    own, peer = _pair('prp.shell_key_new', own, peer)
    key = keys.new_key()
    try:
        _store().set_key(own, peer, key)
        texts = keys.key_texts(key)
    except Exception as ex:
        raise _store_failed('prp.shell_key_new', ex) from None
    finally:
        key = None      # noqa: F841  (no reference left in this frame)
    _audit('shell_key_new', own=own, peer=peer, value='***')
    return texts


@command('prp.shell_key_set', role='admin', slow=True, local_only=True, key='', result=True,
         args={'own': str, 'peer': str, 'secret': str})
def shell_key_set(core, own, peer, secret):
    """ stores the key pasted from the other end; anything but 32 hex / 26 Base32 is refused, nothing stored """
    own, peer = _pair('prp.shell_key_set', own, peer)
    if not isinstance(secret, str) or len(secret) > SECRET_MAX:
        raise ValueError(f'prp.shell_key_set: the key is text of at most {SECRET_MAX} characters')
    try:
        key = keys.parse_pasted(secret)
    except ValueError:
        raise ValueError('prp.shell_key_set: the key needs 32 hex or 26 Base32 characters') from None
    finally:
        secret = None   # noqa: F841
    try:
        _store().set_key(own, peer, key)
    except Exception as ex:
        raise _store_failed('prp.shell_key_set', ex) from None
    finally:
        key = None      # noqa: F841
    _audit('shell_key_set', own=own, peer=peer, value='***')
    return {'own': own, 'peer': peer}


@command('prp.shell_key_remove', role='admin', slow=True, local_only=True, key='', result=True,
         args={'own': str, 'peer': str})
def shell_key_remove(core, own, peer):
    """ removes the key of a pair (a running shell of it ends, D.10 revoked) """
    own, peer = _pair('prp.shell_key_remove', own, peer)
    try:
        store = _store()
        if not store.has_key(own, peer):
            return {'removed': False, 'reason': 'no key for this pair'}
        store.remove_key(own, peer)
    except Exception as ex:
        raise _store_failed('prp.shell_key_remove', ex) from None
    _audit('shell_key_remove', own=own, peer=peer)
    return {'removed': True, 'reason': ''}


# ------------------------------------------------------------------ K6: the client of the PRP admin window
def _shell_client(core, ch_id, uid):
    from prp.prp_admin.prpAdmin_client import get_admin_client
    from prp.prp_shell.client import get_shell_client
    from prp.prp_ui_port import _target
    return get_shell_client(get_admin_client(_target(core, ch_id, uid)))


@query('prp.shell_client', role='admin', local_only=True,
       args={'ch_id': int, 'uid': str, 'since': (int, 0)})
def shell_client(core, ch_id, uid, since):
    """ the console of the PRP admin window (spec D.12): {state, end, busy, rate, warn, too_old, key_set, own,
    peer, entries: [[n, kind, text]] after since, last}. In the output only secrets ('password=...') are masked,
    no addresses: the console belongs to the admin - remotely only with gui.remote_system on (REMOTE_SYSTEM,
    prp.md D.11, R80). The entries live in the client object only, never in a store other roles read; audit and
    exported logs stay masked as before """
    from prp.prp_admin.prp_admin_modules.prpAdminMod_log import scrub_secrets
    try:
        shell = _shell_client(core, ch_id, uid)
    except JobFailed:               # no PRP on the channel, another station: nothing to show, nothing to send
        return {'state': 'none', 'end': '', 'busy': False, 'rate': 0, 'warn': '', 'too_old': False,
                'key_set': False, 'own': '', 'peer': '', 'entries': [], 'last': since}
    rows = shell.rows(since)
    rows['entries'] = [[n, kind, scrub_secrets(text.encode('utf-8'))[0].decode('utf-8', 'replace')
                        if kind == 'out' else text] for n, kind, text in rows['entries']]
    return rows


@command('prp.shell_client_send', role='admin', local_only=True,
         args={'ch_id': int, 'uid': str, 'op': str, 'line': (str, '')},
         choices={'op': ('open', 'line', 'intr', 'close', 'poll')})
def shell_client_send(core, ch_id, uid, op, line):
    """ one op of the console to the remote (signed in the core with the pair's shell key); the answer comes in
    prp.shell_client. Refused with the reason when nothing is sent (no key, no login, peer too old, busy) """
    try:
        _shell_client(core, ch_id, uid).send(op, line)
    except ValueError as ex:
        raise JobFailed(str(ex))

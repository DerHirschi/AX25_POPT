"""
S2 facade of the security window (R63 step C, KOORDINATION>SECURITY): what the window changes. Every command is
role admin, local_only (S4 net_admin: open for a remote admin, shut below admin) and slow (worker thread, its answer
as job_done.result).
Tk-free.

Rules of this module:
- Every argument has a type (core/ui_port checks it) and a bound here; a value out of bounds is refused with
  JobFailed and its reason (job_done ok False, logged INFO), nothing changes.
- An expected refusal of the security system itself (protected address, bad entry, invalid config) is no
  exception: it comes back in the result as 'error' / 'errors', as the window showed it before.
- Without a running security system a command refuses (JobFailed 'security not running'), never 'done'.
- The audit is the one of SecurityAdmin, as before: who = 'GUI' for the local window, 'NET <call>' for a remote
  admin (R80, SECURITY>KOORDINATION-770; step-up for the weakening ones in net_admin.STEP_UP, notices there).
- From the network an address arrives as the token of the window the admin read (net_mask): resolved here, an
  unknown one refused; cfg_set resolves them too and refuses an edited value that is still masked ('***').
- security.cfg_set merges in the core under the admin's lock: only what the window edited (base -> edit) overwrites
  the config in force (changes made meanwhile by the CLI stay), with the fields of security.cfg only; incoming_mode,
  version and cli_rights are never set there (CFG_SET_KEEP).

    command security.ban(target, duration, reason, note, force)   -> {'ban': {...} | None, 'error': text}
    command security.unban(target)                                 -> {'done': bool}
    command security.reset_history(target)                         -> {'done': bool}
    command security.ban_note(target, note)                        -> {'done': bool}
    command security.login_unlock(service, call)                   -> {'done': bool}
    command security.call_block(call, state, ports, duration, reason) -> {'ports': [port_id]}
    command security.call_unblock(call, ports)                     -> {'ports': [port_id]}
    command security.notice_state(ids, state)                      -> {'ids': [id]}
    command security.fix_hint(kind, obj)                           -> {'done': bool}
    command security.run_checks()                                  -> {'hints': n}
    command security.own_call_known(call, path, hours, note)       -> {'errors': [[path, text]]}
    command security.own_call_known_remove(call, path)             -> {'done': bool}
    command security.port_allow_set(port_id, fields)               -> {'errors': [[path, text]]}
    command security.port_allow_add(port_id, entry)                -> {'errors': [[path, text]]}
    command security.port_allow_remove(port_id, entry)             -> {'done': bool}
    command security.cfg_set(base, edit)                           -> {'errors': [[path, text]], 'overwritten': [path]}
    ports None: every port.
"""
from collections.abc import Mapping

from core.security import net_mask
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed

WHO = 'GUI'
TARGET_MAX = 64             # an address or a net in text (IPv6 with prefix fits)
TEXT_MAX = 200              # reason, note
CALL_MAX = 12               # core.security.calls.MAX_CALL_LEN: longer 'calls' never reach the matcher
PATH_MAX = 80               # own call path (SecurityAdmin.own_call_known keeps 80)
SERVICE_MAX = 32            # core.security.rules.SERVICE_NAME_LEN
OBJ_MAX = 64
ENTRY_MAX = 20              # an allow list entry (call or pattern)
DURATION_MAX = 3650 * 86400     # seconds; 0 = permanent, None = the next step of the increasing ban time
HOURS_MAX = 10 * 8760.0     # own call 'known' for at most 10 years (0 = for good)
PORT_MAX = 255
PORTS_MAX = 64
IDS_MAX = 500               # notices of one click (the window lists at most 500)
ID_MAX = 80
CFG_BYTES_MAX = 256 * 1024  # base / edit of cfg_set in the wire form
ALLOW_FIELDS = ('on', 'action', 'calls', 'stations', 'digi', 'netrom')


def _security(core):
    get = getattr(core, 'get_security', None)
    try:
        security = get() if callable(get) else None
    except Exception as ex:                 # B-0318: a broken getter is 'not running', never 'done'
        raise JobFailed(f'security not running ({type(ex).__name__})') from None
    if security is None or getattr(security, 'admin', None) is None:
        raise JobFailed('security not running')
    return security


def _who(core, client) -> str:
    return net_mask.who(core, client)


def _target(core, client, target) -> str:
    """ an address / net; from the network also as the token of the window it read (net_mask), never '***' """
    target = _text('target', target, TARGET_MAX, empty=False)
    return _text('target', net_mask.resolve(target), TARGET_MAX, empty=False) if net_mask.is_remote(core, client) \
        else target


def _text(name: str, value, limit: int, empty: bool = True) -> str:
    text = str(value if value is not None else '').strip()
    if not empty and not text:
        raise JobFailed(f'{name}: empty')
    if len(text) > limit:
        raise JobFailed(f'{name}: at most {limit} characters')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise JobFailed(f'{name}: no control characters')
    return text


def _duration(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= DURATION_MAX:
        raise JobFailed(f'duration: None, 0 (permanent) or 1 .. {DURATION_MAX} s')
    return value


def _port_id(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= PORT_MAX:
        raise JobFailed(f'port_id: 0 .. {PORT_MAX}')
    return value


def _ports(value):
    if value is None:
        return 'all'
    if len(value) > PORTS_MAX:
        raise JobFailed(f'ports: at most {PORTS_MAX}')
    return [_port_id(p) for p in value]


def _errors(errors) -> list:
    return [[str(p)[:80], str(m)[:200]] for p, m in (errors or [])]


def _plain_ban(ban):
    if not isinstance(ban, Mapping):
        return None
    from core.ui_port.plain import plain
    return plain(dict(ban))


# ------------------------------------------------------------------ bans
@command('security.ban', role='admin', local_only=True, with_client=True, slow=True, key='target', result=True,
         args={'target': str, 'duration': (int, None), 'reason': (str, ''), 'note': (str, ''), 'force': (bool, False)})
def _ban(core, target, duration, reason, note, force, client=None):
    """ ban or extend an address / net (duration None: next step, 0: permanent, else seconds); a protected
        address needs force -> {'ban', 'error'} """
    target = _target(core, client, target)
    duration = _duration(duration)
    reason, note = _text('reason', reason, TEXT_MAX), _text('note', note, TEXT_MAX)
    ban, error = _security(core).ban(target, duration, reason=reason, note=note, force=bool(force),
                                     who=_who(core, client))
    return {'ban': _plain_ban(ban), 'error': str(error or '')[:200]}


@command('security.unban', role='admin', local_only=True, with_client=True, slow=True, key='target', result=True,
         args={'target': str})
def _unban(core, target, client=None):
    """ lift the ban of an address / net -> {'done'} """
    return {'done': bool(_security(core).unban(_target(core, client, target), who=_who(core, client)))}


@command('security.reset_history', role='admin', local_only=True, with_client=True, slow=True, key='target',
         result=True,
         args={'target': str})
def _reset_history(core, target, client=None):
    """ forget the ban history of an address (the next ban starts at the base time) -> {'done'} """
    target = _target(core, client, target)
    return {'done': bool(_security(core).admin.reset_history(target, who=_who(core, client)))}


@command('security.ban_note', role='admin', local_only=True, with_client=True, slow=True, key='target',
         result=True,
         args={'target': str, 'note': str})
def _ban_note(core, target, note, client=None):
    """ the sysop's note of a ban -> {'done'} """
    target, note = _target(core, client, target), _text('note', note, TEXT_MAX)
    return {'done': bool(_security(core).admin.set_ban_note(target, note, who=_who(core, client)))}


@command('security.login_unlock', role='admin', local_only=True, with_client=True, slow=True, result=True,
         args={'service': str, 'call': str})
def _login_unlock(core, service, call, client=None):
    """ lift the login wait of a call at a service -> {'done'} (False: the call had no failed logins) """
    service = _text('service', service, SERVICE_MAX, empty=False)
    call = _text('call', call, CALL_MAX, empty=False)
    return {'done': bool(_security(core).admin.login_unlock(service, call, source=_who(core, client)))}


# ------------------------------------------------------------------ calls
@command('security.call_block', role='admin', local_only=True, with_client=True, slow=True, result=True,
         args={'call': str, 'state': int, 'ports': (list, None), 'duration': (int, None), 'reason': (str, '')},
         choices={'state': (1, 2)})
def _call_block(core, call, state, ports, duration, reason, client=None):
    """ block a call or pattern (state 1 ignore, 2 reject) on ports (None: all) -> {'ports'} (empty: refused) """
    call = _text('call', call, CALL_MAX, empty=False).upper()
    ports, duration = _ports(ports), _duration(duration)
    reason = _text('reason', reason, TEXT_MAX)
    done = _security(core).block_call(call, state, ports, duration or None, reason, who=_who(core, client))
    return {'ports': [int(p) for p in (done or [])]}


@command('security.call_unblock', role='admin', local_only=True, with_client=True, slow=True, result=True,
         args={'call': str, 'ports': (list, None)})
def _call_unblock(core, call, ports, client=None):
    """ lift the block of a call on ports (None: all) -> {'ports'} """
    call = _text('call', call, CALL_MAX, empty=False).upper()
    done = _security(core).unblock_call(call, _ports(ports), who=_who(core, client))
    return {'ports': [int(p) for p in (done or [])]}


# ------------------------------------------------------------------ notices, checks
@command('security.notice_state', role='admin', local_only=True, with_client=True, slow=True, key='', result=True,
         args={'ids': list, 'state': str}, choices={'state': ('open', 'seen', 'done')})
def _notice_state(core, ids, state, client=None):
    """ set notices to seen / done / open again -> {'ids'} changed """
    if not ids or len(ids) > IDS_MAX:
        raise JobFailed(f'ids: 1 .. {IDS_MAX}')
    ids = [_text('id', i, ID_MAX, empty=False) for i in ids]
    return {'ids': [str(i) for i in (_security(core).admin.notice_state(ids, state, who=_who(core, client)) or [])]}


@command('security.fix_hint', role='admin', local_only=True, with_client=True, slow=True, key='', result=True,
         args={'kind': str, 'obj': (str, '')}, choices={'kind': ('off', 'host_key', 'mail_key_mode')})
def _fix_hint(core, kind, obj, client=None):
    """ the one-click fix of a setup hint (the window asks first) -> {'done'} """
    obj = _text('obj', obj, OBJ_MAX)
    return {'done': bool(_security(core).admin.fix_hint(kind, who=_who(core, client), obj=obj))}


@command('security.run_checks', role='admin', local_only=True, with_client=True, slow=True, key='', result=True)
def _run_checks(core, client=None):
    """ run the setup check now -> {'hints'} """
    return {'hints': int(_security(core).admin.run_checks() or 0)}


# ------------------------------------------------------------------ own calls
@command('security.own_call_known', role='admin', local_only=True, with_client=True, slow=True, result=True,
         args={'call': str, 'path': (str, ''), 'hours': (float, 0.0), 'note': (str, '')})
def _own_call_known(core, call, path, hours, note, client=None):
    """ mark an own call (on a path, '' every path) as a known device for hours (0: for good) -> {'errors'} """
    call = _text('call', call, CALL_MAX, empty=False)
    path, note = _text('path', path, PATH_MAX), _text('note', note, TEXT_MAX)
    hours = float(hours)
    if not 0.0 <= hours <= HOURS_MAX:
        raise JobFailed(f'hours: 0 .. {HOURS_MAX:g}')
    return {'errors': _errors(_security(core).admin.own_call_known(call, path, hours, note, who=_who(core, client)))}


@command('security.own_call_known_remove', role='admin', local_only=True, with_client=True, slow=True,
         result=True,
         args={'call': str, 'path': (str, '')})
def _own_call_known_remove(core, call, path, client=None):
    """ remove a known device entry -> {'done'} """
    call, path = _text('call', call, CALL_MAX, empty=False), _text('path', path, PATH_MAX)
    return {'done': bool(_security(core).admin.own_call_known_remove(call, path, who=_who(core, client)))}


# ------------------------------------------------------------------ port allow lists
@command('security.port_allow_set', role='admin', local_only=True, with_client=True, slow=True, result=True,
         args={'port_id': int, 'fields': dict})
def _port_allow_set(core, port_id, fields, client=None):
    """ settings of the allow list of a port (on, action, calls, stations, digi, netrom) -> {'errors'} """
    port_id = _port_id(port_id)
    unknown = sorted(str(k) for k in fields if k not in ALLOW_FIELDS)
    if unknown or not fields:
        raise JobFailed(f'fields: some of {", ".join(ALLOW_FIELDS)}')
    _bounded('fields', fields)
    from core.ui_port.plain import thaw
    fields = {k: thaw(v) for k, v in fields.items()}
    return {'errors': _errors(_security(core).admin.port_allow_set(port_id, who=_who(core, client), **fields))}


@command('security.port_allow_add', role='admin', local_only=True, with_client=True, slow=True, result=True,
         args={'port_id': int, 'entry': str})
def _port_allow_add(core, port_id, entry, client=None):
    """ add a call / pattern to the allow list of a port -> {'errors'} """
    from core.security.port_allow import norm_entry
    port_id, entry = _port_id(port_id), _text('entry', entry, ENTRY_MAX, empty=False)
    return {'errors': _errors(_security(core).admin.port_allow_add(port_id, norm_entry(entry), who=_who(core, client)))}


@command('security.port_allow_remove', role='admin', local_only=True, with_client=True, slow=True, result=True,
         args={'port_id': int, 'entry': str})
def _port_allow_remove(core, port_id, entry, client=None):
    """ remove a call / pattern from the allow list of a port -> {'done'} """
    from core.security.port_allow import norm_entry
    port_id, entry = _port_id(port_id), _text('entry', entry, ENTRY_MAX, empty=False)
    return {'done': bool(_security(core).admin.port_allow_remove(port_id, norm_entry(entry), who=_who(core, client)))}


# ------------------------------------------------------------------ config
def _bounded(name: str, value):
    from core.ui_port import wire
    from core.ui_port.plain import plain
    try:
        size = len(wire.dumps(plain(value)).encode('utf-8'))
    except (TypeError, ValueError):
        raise JobFailed(f'{name}: not plain data') from None
    if size > CFG_BYTES_MAX:
        raise JobFailed(f'{name}: at most {CFG_BYTES_MAX} bytes')


def _net_cfg(value):
    """ cfg_set from the network: the tokens of the addresses it read back to the addresses (net_mask.resolve);
    an unknown token refuses the save. A bare '***' (a value leaks.redact_result masked by its key) stays """
    if isinstance(value, str):
        return net_mask.resolve(value) if net_mask.TOKEN_HEAD in value else value
    if isinstance(value, dict):
        return {k: _net_cfg(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_net_cfg(v) for v in value]
    return value


def _masked_changes(base, edit, path='') -> str:
    """ the first path edited (base -> edit) whose new value still holds '***' (a masked value sent back), '' none:
    unchanged masked values are no change (merge_cfg keeps the value in force) """
    if base == edit:
        return ''
    if isinstance(base, dict) and isinstance(edit, dict):
        for k in edit:
            found = _masked_changes(base.get(k), edit[k], f'{path}.{k}' if path else str(k))
            if found:
                return found
        return ''
    return (path or 'cfg') if net_mask.has_token(edit) else ''


# fields of security.cfg the rules tab may not set (RECHTE>KOORDINATION-85): incoming_mode only over
# security.incoming_set (closing saved at once, the ports follow through the applier); version and cli_rights are
# migration marks. Their values in base and edit must be equal; the value in force always stays.
CFG_SET_KEEP = ('incoming_mode', 'version', 'cli_rights')


@command('security.cfg_set', role='admin', local_only=True, with_client=True, slow=True, key='', result=True,
         args={'base': dict, 'edit': dict})
def _cfg_set(core, base, edit, client=None):
    """ save the rules tab: base = the config the window loaded, edit = as edited; merged in the core over the
        config in force under the admin's lock (fields of security.cfg only, the same in both; incoming_mode,
        version and cli_rights are never set here), checked and audited -> {'errors', 'overwritten'} """
    from core.security.config import merge_cfg
    from core.security.security_ui_window import CFG_FIELDS
    from core.ui_port.plain import thaw
    for name, value in (('base', base), ('edit', edit)):
        unknown = sorted(str(k) for k in value if k not in CFG_FIELDS)
        if unknown:
            raise JobFailed(f'{name}: unknown fields {unknown[:5]}')
        _bounded(name, value)
    if set(base) != set(edit):
        raise JobFailed('base and edit: the same fields')
    base, edit = thaw(base), thaw(edit)
    if net_mask.is_remote(core, client):
        base, edit = _net_cfg(base), _net_cfg(edit)
        bad = _masked_changes(base, edit)
        if bad:
            raise JobFailed(f'{bad}: a masked value cannot be saved - set it in full, or at the core computer')
    for key in CFG_SET_KEEP:
        if key in edit and edit[key] != base.get(key):
            via = ' (security.incoming_set)' if key == 'incoming_mode' else ''
            raise JobFailed(f'{key}: not set here{via}')
        base.pop(key, None)
        edit.pop(key, None)
    admin = _security(core).admin

    def change(current):
        merged, overwritten = merge_cfg(base, edit, current)
        for key in CFG_SET_KEEP:            # the value in force, whatever the merge did
            if key in current:
                merged[key] = current[key]
        return merged, overwritten

    errors, overwritten = admin.update_cfg(change, who=_who(core, client))
    return {'errors': _errors(errors), 'overwritten': [str(p) for p in (overwritten or [])][:50]}

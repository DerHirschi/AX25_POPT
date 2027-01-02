"""Status icons of the main window for security, router and web server (PRIO 36) - Tk-free.

Cheap reads only (GUI tasker, Tk thread, about once a second):
* security: sec.state() of the Security Center (SECURITY>GUI-8, doc/specs/security_api.txt): level
  off|ok|warn|alarm|none and the number of open notices - cheap, any thread, never raises. Older cores
  without state(): SecurityAPI.snapshot() (the engine's published dict), on while it runs and is switched on
  (the rule of gui/security/model.state_sentence);
* router:   RoutingEngine.enabled (routing switched on and a node call set); router_health(): links and the
            problem code of the published snapshot part 'status' (NETROM>GUI-14, no routing logic here);
* web:      web.service.get_web_service().status() (short lock): active when one area listens. Without the
            web package (DEV-Web, feature/web) the icon stays off.
Every read is guarded: an error or a missing part reads as 'off', never as an exception.
"""
from collections.abc import Mapping
from typing import Dict, Optional

SERVICES = ('security', 'router', 'web')
# icon -> (string key of the tooltip, opener in the GUI)
SERVICE_TIPS = {'security': 'svc_icon_security', 'router': 'svc_icon_router', 'web': 'svc_icon_web'}


def _call(obj, name: str):
    fnc = getattr(obj, name, None)
    return fnc() if callable(fnc) else None


def security_active(core) -> bool:
    snap = _call(_call(core, 'get_security'), 'snapshot') or {}
    status = snap.get('status') if isinstance(snap, dict) else None
    if not status:
        return False
    return bool(status.get('running', True)) and bool(status.get('enabled', True))


SEC_LEVELS = ('off', 'ok', 'warn', 'alarm')


def security_level(core) -> tuple:
    """ (level, open notices): level off|ok|warn|alarm ('none'/unknown -> 'off') """
    sec = _call(core, 'get_security')
    if hasattr(sec, 'state'):
        st = sec.state() or {}
        level = str(st.get('level', 'off'))
        try:
            notices = max(0, int(st.get('notices_open', 0) or 0))
        except (TypeError, ValueError):
            notices = 0
        return (level if level in SEC_LEVELS else 'off'), notices
    return ('ok' if security_active(core) else 'off'), 0


def router_active(core) -> bool:
    return bool(getattr(_call(core, 'get_routing_engine'), 'enabled', False))


ROUTER_PROBLEMS = ('not_running', 'no_links_up', 'neighbour_lost')


def router_health(core) -> dict:
    """ {'level': off|ok|warn, 'links_up', 'links_total', 'problem'} for the router icon (NETROM>GUI-14).
    Reads only the snapshot the routing worker publishes (want_snapshot + latest_snapshot: no lock, Tk-safe).
    Not published yet or an older core without the fields: ok without counts (never a guessed yellow). """
    engine = _call(core, 'get_routing_engine')
    out = {'level': 'off', 'links_up': None, 'links_total': None, 'problem': None}
    if not getattr(engine, 'enabled', False):
        return out
    out['level'] = 'ok'
    want = getattr(engine, 'want_snapshot', None)
    if callable(want):
        want('status')
    snap = _call(engine, 'latest_snapshot')
    status = snap.get('status') if isinstance(snap, dict) else None
    if not isinstance(status, dict):
        return out
    for key in ('links_up', 'links_total'):
        value = status.get(key)
        out[key] = value if isinstance(value, int) and not isinstance(value, bool) else None
    problem = status.get('problem')
    if problem:
        out['problem'] = str(problem)
        out['level'] = 'warn'
    return out


def router_tip(health: dict, tr) -> str:
    """ Tooltip of the router icon: base text, links up / total, the problem in words """
    tip = tr('svc_icon_router')
    if health.get('links_total') is not None and health.get('links_up') is not None:
        tip += '\n' + tr('svc_router_links').format(health['links_up'], health['links_total'])
    problem = health.get('problem')
    if problem:
        tip += '\n' + (tr('svc_router_' + problem) if problem in ROUTER_PROBLEMS
                       else tr('svc_router_problem').format(problem))
    return tip


# R83-1 C13 (user 02.01.): the web cloud means the web areas only (web.service.AREAS) - the remote GUI listener
# ('gui') has its own icon 'rgui'; counted here it made the cloud green with BBS web and system web off
WEB_AREAS = ('bbs', 'sys')


def web_running(service=None) -> list:
    """ the web areas (WEB_AREAS) that run, in that order; [] without web package or status """
    if service is None:
        try:
            from web.service import get_web_service
        except ImportError:
            return []
        service = get_web_service()
    status = _call(service, 'status') or {}
    if not isinstance(status, Mapping):
        return []
    return [area for area in WEB_AREAS if bool((status.get(area) or {}).get('running'))]


def web_active(service=None) -> bool:
    return bool(web_running(service))


def web_tip(running, problems, tr) -> str:
    """ tooltip of the web icon: base text, the areas that run, why a switched-on area does not (WEB-7) """
    tip = tr('svc_icon_web')
    if running:
        tip += '\n' + tr('svc_icon_web_running').format(', '.join(running))
    for area in sorted(problems or {}):
        tip += '\n' + tr('svc_icon_web_problem').format(area, problems[area])
    return tip


def web_problems(service=None) -> Dict[str, str]:
    """ {area: reason} of web areas switched on but not listening (tooltip of the web icon, WEB-7). """
    try:
        from web.service import area_problems
    except ImportError:
        return {}
    try:
        return dict(area_problems(service))
    except Exception:
        return {}


def service_states(core, web_service=None) -> Dict[str, Optional[bool]]:
    """ {'security': bool, 'router': bool, 'web': bool}; a failing read is False """
    out = {}
    for name, fnc in (('security', lambda: security_active(core)), ('router', lambda: router_active(core)),
                      ('web', lambda: web_active(web_service))):
        try:
            out[name] = bool(fnc())
        except Exception:
            out[name] = False
    return out


# GUI-177 (B3/B4): the icons over snapshots of the specialists - security.icon (DEV-Security) and routing.health
# (DEV-NetRom); the names and fields as proposed to them. Plain data in, the values of the direct reads out.
def security_of(snap) -> tuple:
    """ (active, (level, open notices)) of security.icon {active, level, notices_open} """
    snap = snap if isinstance(snap, Mapping) else {}     # snapshots are frozen (mappingproxy)
    level = str(snap.get('level', 'off'))
    try:
        notices = max(0, int(snap.get('notices_open', 0) or 0))
    except (TypeError, ValueError):
        notices = 0
    return bool(snap.get('active')), ((level if level in SEC_LEVELS else 'off'), notices)


def router_health_of(snap) -> dict:
    """ router_health() of routing.health {enabled, links_up, links_total, problem} """
    snap = snap if isinstance(snap, Mapping) else {}
    out = {'level': 'off', 'links_up': None, 'links_total': None, 'problem': None}
    if not snap.get('enabled'):
        return out
    out['level'] = 'ok'
    for key in ('links_up', 'links_total'):
        value = snap.get(key)
        out[key] = value if isinstance(value, int) and not isinstance(value, bool) else None
    if snap.get('problem'):
        out['problem'] = str(snap['problem'])
        out['level'] = 'warn'
    return out


# PRIO 173 (user 29.12.): the remote GUI icon of the main window. GUI-287 (user 29.12.): grey = access off,
# green = listener on, orange = at least one remote GUI logged in; the tooltip says who (call, role, since).
# rgui.status (DEV-Core, network open, viewer): {'listener', 'count'} for everybody, 'logins' only for an admin
# (the core filters by the asking client's role, SECURITY). The local window adds web.status (local only) for
# port and TLS - the same data as the box REMOTE GUI of the system schema. Never an address. Asked over
# query_async, every RGUI_POLL_S; a core without rgui.status: web.status alone, as before.
RGUI_POLL_S = 2.0
RGUI_TIP_LOGINS = 8             # login lines in the tooltip at most, then '+n'
RGUI_ROLES = ('admin', 'operator', 'viewer')


def _rgui_count(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _rgui_logins(rows) -> Optional[list]:
    """ the 'logins' of rgui.status as plain (call, role, since) - None when the answer has none (not admin) """
    if not isinstance(rows, (list, tuple)):
        return None
    out = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        since = row.get('since')
        since = since if isinstance(since, (int, float)) and not isinstance(since, bool) else None
        role = row.get('role')
        out.append((str(row.get('call') or '')[:12], role if role in RGUI_ROLES else '', since))
    return out


def rgui_of(status, rstat=None) -> dict:
    """ web.status (or None) and rgui.status (or None) -> {'known', 'running', 'n', 'port', 'tls', 'logins'};
        known False: no answer to read. rgui.status decides listener and count when it came """
    out = {'known': False, 'running': False, 'n': 0, 'port': None, 'tls': False, 'logins': None}
    st = status.get('gui') if isinstance(status, Mapping) else None
    if isinstance(status, Mapping):
        st = st if isinstance(st, Mapping) else {}
        out['known'] = True
        out['running'] = bool(st.get('running'))
        out['n'] = _rgui_count(st.get('sessions')) if out['running'] else 0
        out['tls'] = bool(st.get('tls'))
    if isinstance(rstat, Mapping):
        out['known'] = True
        out['running'] = rstat.get('listener') == 'on'
        out['n'] = _rgui_count(rstat.get('count')) if out['running'] else 0
        out['logins'] = _rgui_logins(rstat.get('logins')) if out['running'] else None
    addr = st.get('address') if isinstance(st, Mapping) else None
    if out['running'] and isinstance(addr, (list, tuple)) and len(addr) >= 2:
        out['port'] = addr[1]
    return out


def rgui_level(rg: dict) -> str:
    """ GUI-287: 'off' (grey), 'on' (green, listener on, nobody there) or 'busy' (orange, someone logged in) """
    if not rg.get('known') or not rg.get('running'):
        return 'off'
    return 'busy' if rg.get('n') else 'on'


def pre_note_wanted(local: bool, rg) -> bool:
    """ R83-1 C16 (user 02.01.): the pre-text 'too long to share' line only where the text is shared - always in
        the remote GUI, in the local window only while the remote GUI access is on (icon green or orange); off,
        grey or not known yet: no line (it took the height of the input field for nothing) """
    if not local:
        return True
    return rgui_level(rg if isinstance(rg, dict) else {}) != 'off'


def _rgui_since(since) -> str:
    if since is None:
        return ''
    import time
    try:
        return time.strftime('%H:%M', time.localtime(since))
    except (OverflowError, OSError, ValueError):
        return ''


def rgui_tip(rg: dict, tr) -> str:
    """ the tooltip: what the icon means, then the count with who is logged in (admin), port and TLS (local) -
        or that the listener is off """
    tip = tr('svc_icon_rgui')
    if not rg.get('known'):
        return tip
    if not rg.get('running'):
        return tip + '\n' + tr('svc_icon_rgui_off')
    tip += '\n' + tr('svc_icon_rgui_clients').format(rg.get('n', 0))
    logins = rg.get('logins') or ()
    for call, role, since in logins[:RGUI_TIP_LOGINS]:
        role_txt = tr(f'rcon_role_{role}') if role else '-'
        line = f'  {call or "-"} {role_txt}'
        when = _rgui_since(since)
        if when:
            line += ' · ' + tr('svc_icon_rgui_since').format(when)
        tip += '\n' + line
    if len(logins) > RGUI_TIP_LOGINS:
        tip += f'\n  +{len(logins) - RGUI_TIP_LOGINS}'
    if rg.get('port'):
        yes_no = tr('svc_icon_rgui_yes') if rg.get('tls') else tr('svc_icon_rgui_no')
        tip += '\n' + tr('svc_icon_rgui_port').format(rg['port'], yes_no)
    return tip


def rgui_change_msg(before, now: int, tr) -> str:
    """ the status line when the number of remote GUIs changes ('' for none); before None: the first answer -
    a line only when someone is already logged in """
    if before == now or (before is None and not now):
        return ''
    if now > (before or 0):
        return tr('svc_rgui_msg_more').format(now)
    return tr('svc_rgui_msg_less').format(now)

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


def web_active(service=None) -> bool:
    if service is None:
        try:
            from web.service import get_web_service
        except ImportError:
            return False
        service = get_web_service()
    status = _call(service, 'status') or {}
    return any(bool((area or {}).get('running')) for area in status.values())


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

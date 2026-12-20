"""Status icons of the main window for security, router and web server (PRIO 36) - Tk-free.

Cheap reads only (GUI tasker, Tk thread, about once a second):
* security: SecurityAPI.snapshot() returns the engine's published dict (no copy, no lock); active while it
  runs and is switched on - the same rule as the security window (gui/security/model.state_sentence);
* router:   RoutingEngine.enabled (routing switched on and a node call set);
* web:      web.service.get_web_service().status() (short lock): active when one area listens. Without the
            web package (DEV-Web, feature/web) the icon stays off.
Every read is guarded: an error or a missing part reads as 'off', never as an exception.
"""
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


def router_active(core) -> bool:
    return bool(getattr(_call(core, 'get_routing_engine'), 'enabled', False))


def web_active(service=None) -> bool:
    if service is None:
        try:
            from web.service import get_web_service
        except ImportError:
            return False
        service = get_web_service()
    status = _call(service, 'status') or {}
    return any(bool((area or {}).get('running')) for area in status.values())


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

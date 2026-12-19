"""
PoPT security system: IP bans (manual and automatic with increasing ban time), detection of
attacks on the IP services, traffic monitor per IP service, integrated call block list.

No tkinter, no GUI imports (PoPT core must run without GUI). Entry point for every IP application:

    from core.security import get_security
    if not get_security().allow('axip', ip): ...

See core/security/api.py and doc/specs/security_api.txt.
"""
from core.security.api import NullSecurity, SecurityAPI

_NULL = NullSecurity()
_instance = _NULL


def get_security():
    """ The running security system, or a NullSecurity that allows everything (never None). """
    return _instance


def conn_ip(conn) -> str:
    """ IP of an AX.25 connection that came in DIRECTLY over AXIP ('' otherwise).
        Over digipeaters the address is the last hop's, not the user's: such connections get no IP,
        so a failed login can never ban a digi. (A node that connects on with the user's call and no
        via path still shows its own IP - routing partners are on the protection list.) """
    axip_add = getattr(conn, 'axip_add', None) or ()
    if not axip_add or not axip_add[0] or getattr(conn, 'via_calls', None):
        return ''
    return str(axip_add[0])


def report_conn(conn, service: str, kind: str, **detail):
    """ Report an event of an AX.25 connection (login_fail, login_ok ...) with its call and, if it
        came in directly over AXIP, its IP. Never blocks. """
    port_id = getattr(conn, 'port_id', -1)
    try:
        port_id = int(port_id)
    except (TypeError, ValueError):
        port_id = -1
    _instance.report(service, conn_ip(conn), kind, port_id=port_id,
                     call=str(getattr(conn, 'to_call_str', '') or ''), **detail)


def install(api):
    global _instance
    _instance = api if api is not None else _NULL


def uninstall():
    global _instance
    _instance = _NULL


def create_security(popt_cfg, data_path: str, user_db=None, port_ids=None, clock=None):
    """ Build engine + admin + API for the running PoPT (core/popt_core.py). """
    import time
    from core.security.admin import SecurityAdmin, partner_sources_from_popt
    from core.security.engine import SecurityEngine
    from fnc.socket_fnc import get_ip_by_hostname

    engine = SecurityEngine(popt_cfg.get_security_cfg(), data_path,
                            call_cfg_get=popt_cfg.get_block_list,
                            call_cfg_set=popt_cfg.set_block_list,
                            port_ids=port_ids or (lambda: list(popt_cfg.get_port_CFGs().keys())),
                            clock=clock or time.time)
    admin = SecurityAdmin(engine,
                          cfg_get=popt_cfg.get_security_cfg,
                          cfg_set=popt_cfg.set_security_cfg,
                          cfg_save=popt_cfg.save_MAIN_CFG_to_file,
                          partner_sources=partner_sources_from_popt(popt_cfg, user_db),
                          resolver=get_ip_by_hostname)
    return SecurityAPI(engine, admin)

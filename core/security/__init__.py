"""
PoPT security system: IP bans (manual and automatic with increasing ban time), detection of
attacks on the IP services, traffic monitor per IP service, integrated call block list.

No tkinter, no GUI imports (PoPT core must run without GUI). Entry point for every IP application:

    from core.security import get_security
    if not get_security().allow('axip', ip): ...

See core/security/api.py and doc/specs/security_api.txt.

R63 (KOORDINATION>SECURITY, Fern-GUI S2): the package loads no runtime at import (PEP 562, as prp R61): its pure
submodules (rules, stats, cli_view, lines, ...) can be imported by the GUI without api / engine. The API comes with
the first get_security() / install() / create_security(); NullSecurity and SecurityAPI stay reachable as package
names (__getattr__). Before install get_security() is the NullSecurity, as before.

Old module attributes stay (KOORDINATION>SECURITY-149): NullSecurity, SecurityAPI, _NULL and _instance (the API
get_security() gives). A value set on the module as _instance (mock.patch.object(core.security, '_instance', x)
in tests) is what get_security() gives while it is set; the patch's end takes it away again.
"""
# 'null': the NullSecurity, built at the first use; 'api': the installed API (absent: the NullSecurity). A holder
# instead of rebinding globals (purity proof: no `global` in the package)
_HOLD = {}


def _null():
    null = _HOLD.get('null')
    if null is None:
        from core.security.api import NullSecurity
        null = _HOLD.setdefault('null', NullSecurity())
    return null


def __getattr__(name):
    if name in ('NullSecurity', 'SecurityAPI'):
        from core.security import api
        return getattr(api, name)
    if name == '_NULL':
        return _null()
    if name == '_instance':
        return get_security()
    raise AttributeError(f"module 'core.security' has no attribute {name!r}")


def get_security():
    """ The running security system, or a NullSecurity that allows everything (never None). """
    instance = globals().get('_instance')     # set on the module (old attribute, tests): it wins
    if instance is None:
        instance = _HOLD.get('api')
    return instance if instance is not None else _null()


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
    get_security().report(service, conn_ip(conn), kind, port_id=port_id,
                     call=str(getattr(conn, 'to_call_str', '') or ''), **detail)


# CLI command log (cli/cli_cmd_log.py, DEV-CLI B5a): result of the command resolution -> event kind
CMD_EVENT_KINDS = {'unknown': 'cmd_unknown', 'denied': 'cmd_denied'}


def looks_like_command(word) -> bool:
    """ R47 (NETROM-104 point 3): a command word is printable ASCII without spaces (0x21..0x7E). Binary data
        that reached a CLI (frames of a neighbour node) is no probing: it never runs as a command. """
    word = str(word or '')
    return bool(word) and all('!' <= char <= '~' for char in word)


def on_cli_command(event: dict):
    """ Listener of the CLI command log (CLI thread, must be cheap): unknown and not allowed commands
        become events of the service 'cli' (rule cmd_probe). Commands and ambiguous abbreviations
        that worked are ignored; arguments are never stored. An unknown 'command' that is no printable
        text becomes cmd_binary (recorded only, no rule, the word itself not stored). """
    kind = CMD_EVENT_KINDS.get(event.get('res'))
    if kind is None:
        return
    cmd = str(event.get('cmd') or '')[:20]
    if kind == 'cmd_unknown' and not looks_like_command(cmd):
        kind, cmd = 'cmd_binary', ''
    try:
        port_id = int(event.get('port', -1))
    except (TypeError, ValueError):
        port_id = -1
    get_security().report('cli', event.get('ip') or '', kind, port_id=port_id,
                     call=str(event.get('peer') or ''), cmd=cmd,
                     cli=str(event.get('cli_type') or ''))


def _cmd_log_listener(attach: bool) -> bool:
    """ (Un)register on_cli_command. Without cli/cli_cmd_log.py (older branch) nothing happens. """
    try:
        from cli import cli_cmd_log
    except Exception:
        return False
    if attach:
        cli_cmd_log.add_listener(on_cli_command)
    else:
        cli_cmd_log.remove_listener(on_cli_command)
    return True


def install(api):
    if api is None:
        _HOLD.pop('api', None)      # None: the NullSecurity again
    else:
        _HOLD['api'] = api
    _cmd_log_listener(api is not None)


def uninstall():
    _HOLD.pop('api', None)
    _cmd_log_listener(False)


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
    try:
        from core.security.own_calls import popt_providers
        for area, fnc in popt_providers(popt_cfg).items():
            engine.own_calls.register(area, fnc)
    except Exception as ex:                 # O1 measuring must never stop the security system from starting
        import logging
        logging.getLogger('PoPT').error(f'Security: own call providers: {ex!r}')
    from core.security.api import SecurityAPI     # lazy package (R63): no module name of api here
    return SecurityAPI(engine, admin)

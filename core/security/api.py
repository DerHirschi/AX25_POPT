"""
PoPT security: the public API for every IP application of PoPT (spec: doc/specs/security_api.txt).

    from core.security import get_security
    sec = get_security()                    # never None; NullSecurity until the core started it

Service side (port and server threads – all calls are non-blocking):
    sec.register_service('axip', proto='udp', port_id=3, local=('0.0.0.0', 10093))
    sec.allow('axip', ip)          -> bool  receive: False = banned (or not on the service whitelist)
    sec.allow_tx('axip', ip)       -> bool  send:    False = banned, do not send (decision 5)
    sec.is_whitelisted('tnc_emu', ip) -> bool  (True if the service has no active whitelist)
    sec.accept('tnc_emu', ip, port_id=2) -> bool  TCP server after accept(): False = close at once
    sec.check_data('tnc_emu', ip, first_bytes, expect='kiss', port_id=2) -> bool  False = foreign protocol
    sec.report('axip', ip, 'crc_error', port_id=3, detail='...')
    sec.count('axip', ip, rx=123, port_id=3)          # or tx=..., packets=n
    sec.audit('web_sys', 'cfg_set', call='MD1ABC', ip=ip, path='security.rules')   # audit channel (A5)
    sec.login_wait('prp', call) -> float   seconds before the next login attempt may be checked (L25);
    sec.login_wait_ip('telnet', ip) -> float   the same per address (R38 T-b);
                                          # raises on an internal error: then use an own lock or refuse
                                          # the attempt, never treat it as 0.0 (fail closed, AP-10 A2)
    sec.call_allowed(port_id, call, kind='sabm', station='') -> '' | 'reject' | 'ignore'   (R39)
                                          # allow list per port, AFTER the block list: '' = accept, 'reject' =
                                          # DM, 'ignore' = nothing (kind 'digi': both drop). Never raises; logs
                                          # and records refused connects itself. kind 'sabm'|'digi'|'l4'
    sec.port_allow_state(port_id) -> dict   {'on', 'action', 'calls', 'stations', 'digi', 'netrom', 'refused',
                                           'global'}   (global: incoming_mode, R43)
    sec.incoming_mode() -> 'allow' | 'ignore' | 'reject'    global mode of all ports (R43, incoming.py); never raises
    sec.set_incoming_mode(mode, who='GUI') -> errors        stores (closing: at once), audits, the ports follow
    sec.register_incoming_applier(fnc)    # port manager: fnc(port_state 0|1|2) puts the mode on every port
    sec.reload_stored_cfg(who='...')      # after a config import wrote POPT_CFG['security']: engine + ports take
                                          # it, never written back (an import must not be overwritten)
    sec.notice('bbs', 'login_fail', text='…', severity='warn', ref='call:MD1ABC') -> id
                                          # notice for the sysop, stays until acknowledged (C2)
    sec.register_check('web', fnc)        # own setup check, fnc() -> [setup_check.hint(...)] (C3)
    sec.register_lock_provider('bbs_call', rows_fnc, unlock_fnc)   # own login lock shown with the login
                                          # waits: rows_fnc() -> [{'call', 'fails', 'left'}], unlock_fnc(call) -> bool
    sec.unregister_lock_provider('bbs_call')
    sec.state() / sec.is_active()         # cheap state for status icons: level off|ok|warn|alarm|none
    sec.own_calls.on / .tx(frame, port_id) / .rx(frame, port_id, port_typ)   # O1 hooks in ax25Port
    sec.own_calls.register('converse', fnc)   # own calls of an area, fnc() -> ['MD2SAW-3', …]

Admin side (GUI, CLI – short locks, no file I/O in the caller's thread):
    sec.ban(target, duration=None, reason='', note='', force=False) -> (ban | None, error)
    sec.unban(target); sec.block_call(call, state, ports, duration, reason); sec.unblock_call(call, ports)
    sec.call_state(port_id, call) -> 0|1|2; sec.call_match(port_id, call) -> (state, exact call or pattern)
    sec.admin -> SecurityAdmin (config, rules, protection list, whitelists)
    sec.snapshot() -> dict  (published by the worker once a second; read without lock)
    sec.load_archive(name, since, until, match) -> list  (blocking file I/O: worker/background only)
"""
from cfg.logger_config import logger
from core.security.incoming import port_state as incoming_port_state
from core.security.own_calls import NullOwnCalls


class NullSecurity:
    """ Stand-in before the core started the security system (and in unit tests): allows all. """
    active = False
    admin = None
    own_calls = NullOwnCalls()

    def register_service(self, *args, **kwargs):
        pass

    def unregister_service(self, *args, **kwargs):
        pass

    def set_service_state(self, *args, **kwargs) -> bool:
        return False

    def allow(self, service, ip) -> bool:
        return True

    def allow_tx(self, service, ip) -> bool:
        return True

    def is_whitelisted(self, service, ip) -> bool:
        return True

    def is_banned(self, ip) -> bool:
        return False

    def accept(self, service, ip, port_id=-1, **detail) -> bool:
        return True

    def check_data(self, service, ip, data, expect='any', port_id=-1, **detail) -> bool:
        return True

    def is_protected(self, ip) -> bool:
        return False

    def is_trusted_proxy(self, service, ip) -> bool:
        return False

    def report(self, *args, **kwargs):
        pass

    def count(self, *args, **kwargs):
        pass

    def audit(self, *args, **kwargs):
        pass

    def audit_healthy(self) -> bool:
        return False            # nothing is written anywhere: a fail-closed caller refuses

    def notice(self, *args, **kwargs) -> int:
        return 0

    def register_check(self, *args, **kwargs):
        return None

    def register_lock_provider(self, *args, **kwargs):
        return None

    def unregister_lock_provider(self, *args, **kwargs):
        return None

    def login_wait(self, service, call) -> float:
        return 0.0

    def login_wait_ip(self, service, ip) -> float:
        return 0.0

    def call_state(self, port_id, call) -> int:
        return 0

    def call_match(self, port_id, call) -> tuple:
        return 0, ''

    def call_allowed(self, port_id, call, kind='sabm', station='') -> str:
        return ''

    def port_allow_state(self, port_id) -> dict:
        return {'on': False, 'action': 'reject', 'calls': 0, 'stations': [], 'digi': True, 'netrom': False,
                'refused': 0, 'global': 'allow'}

    def incoming_mode(self) -> str:
        return 'allow'          # no security system (tests, before the start): the ports as before R43

    def set_incoming_mode(self, mode, who: str = '', save: bool = True) -> list:
        return [('incoming_mode', 'security system not running')]

    def register_incoming_applier(self, fnc):
        pass

    def reload_stored_cfg(self, who: str = '', **detail) -> list:
        return [('security', 'security system not running')]

    def snapshot(self) -> dict:
        return {}

    def state(self) -> dict:
        from core.security.engine import NULL_STATE
        return dict(NULL_STATE)

    def is_active(self) -> bool:
        return False

    def ban(self, *args, **kwargs):
        return None, 'security not running'

    def unban(self, *args, **kwargs) -> bool:
        return False

    def block_call(self, *args, **kwargs) -> list:
        return []

    def unblock_call(self, *args, **kwargs) -> list:
        return []

    def load_archive(self, *args, **kwargs) -> list:
        return []

    def iter_archive_newest(self, *args, **kwargs):
        return iter(())


class SecurityAPI:
    # True: the security system is installed (not NullSecurity). It does NOT say the system is switched on:
    # that is is_active(). The login brake (login_wait, login_wait_ip, report login_fail/login_ok) works
    # in both states (HAERTE R40), so a service asking only `active` keeps its brake.
    active = True

    def __init__(self, engine, admin):
        self._engine = engine
        self.admin = admin
        # hot path: bound methods of the engine (no extra call level)
        self.allow = engine.allow
        self.allow_tx = engine.allow_tx
        self.report = engine.report
        self.count = engine.count
        self.audit = engine.audit
        self.audit_healthy = engine.audit_healthy      # SECURITY>PRP-67 SOLL 1
        self.notice = engine.notice
        self.register_check = engine.register_check
        self.register_lock_provider = engine.register_lock_provider
        self.unregister_lock_provider = engine.unregister_lock_provider
        self.own_calls = engine.own_calls           # O1 hooks in ax25Port: if oc.on: oc.tx()/oc.rx()
        self.state = engine.state
        self.is_active = engine.is_active
        self.login_wait = engine.login_wait
        self.login_wait_ip = engine.login_wait_ip
        self.call_allowed = engine.call_allowed
        self.port_allow_state = engine.port_allow_state
        self.incoming_mode = engine.incoming_mode
        self._incoming_applier = None
        self.is_whitelisted = engine.is_whitelisted
        self.accept = engine.accept
        self.check_data = engine.check_data
        self.register_service = engine.register_service
        self.unregister_service = engine.unregister_service
        self.set_service_state = engine.set_service_state

    @property
    def engine(self):
        return self._engine

    # ------------------------------------------------------------------ incoming mode (R43)
    def register_incoming_applier(self, fnc):
        """ The port manager registers fnc(port_state) when it releases the ports; set_incoming_mode calls it. """
        self._incoming_applier = fnc

    def reload_stored_cfg(self, who: str = '', **detail) -> list:
        """ After someone else wrote POPT_CFG['security'] (config import): the running engine takes it, the ports
            follow the incoming mode. Never writes the config back. Errors [(path, msg)]. """
        errors = self.admin.reload_stored(who=who, **detail)
        if errors:
            return errors
        return self._apply_incoming()

    def _apply_incoming(self) -> list:
        fnc = self._incoming_applier
        if fnc is None:
            return []
        try:
            fnc(incoming_port_state(self._engine.incoming_mode()))
        except Exception as ex:
            logger.error(f'Security: incoming mode not put on the ports: {ex!r}')
            return [('incoming_mode', 'ports not set')]
        return []

    def set_incoming_mode(self, mode, who: str = '', save: bool = True) -> list:
        """ Store the global mode (admin: audit, closing saved at once), then put it on the ports. A failing
            applier is logged; the stored mode holds and the port manager takes it at the next reinit/start. """
        errors = self.admin.set_incoming_mode(mode, save=save, who=who)
        if errors and errors != [('incoming_mode', 'not saved')]:
            return errors
        return list(errors) + self._apply_incoming()

    def start(self):
        self._engine.add_tick_callback(self.admin.refresh_partners)     # rate limited, background thread
        self._engine.start()
        self.admin.refresh_partners(force=True)

    def stop(self):
        self._engine.stop()

    # ------------------------------------------------------------------ reading
    def is_banned(self, ip) -> bool:
        return self._engine.bans.is_banned(ip)

    def is_protected(self, ip) -> bool:
        return self._engine.is_protected(ip)

    def is_trusted_proxy(self, service, ip) -> bool:
        return self._engine.is_trusted_proxy(service, ip)

    def call_state(self, port_id, call) -> int:
        return self._engine.calls.state(port_id, call)

    def call_match(self, port_id, call) -> tuple:
        """ (state, entry) of the call block list (R41 S6): entry = exact base call or the pattern that blocks;
            (0, '') if not blocked. Never raises. Report a hit with detail pattern=entry when it is a pattern. """
        return self._engine.calls.match(port_id, call)

    def snapshot(self) -> dict:
        return self._engine.snapshot_data

    def load_archive(self, name: str, since: float, until=None, match=None, limit: int = 200000) -> list:
        return self._engine.store.load_range(name, since, until, match, limit)

    def iter_archive_newest(self, name: str, since: float, until=None, match=None):
        """ Archive records newest first, as a generator (see SecurityStore.iter_newest) """
        return self._engine.store.iter_newest(name, since, until, match)

    # ------------------------------------------------------------------ admin
    # who: 'GUI', 'CLI <call>', 'PRP <call>', 'WEB <call>' ... - every change is written to the audit (C1)
    def ban(self, target, duration=None, reason='', note='', source='manual', force=False, who=''):
        return self.admin.ban(target, duration, reason=reason, note=note, source=source, force=force, who=who)

    def unban(self, target, source='manual', who='') -> bool:
        return self.admin.unban(target, source=source, who=who)

    def block_call(self, call, state=1, ports='all', duration=None, reason='', source='manual', note='', who=''):
        return self.admin.block_call(call, state, ports, duration, reason, source, note, who=who)

    def unblock_call(self, call, ports='all', source='manual', who=''):
        return self.admin.unblock_call(call, ports, source, who=who)

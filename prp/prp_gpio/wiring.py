"""
PRIO 106: the GPIO service in the running PoPT - switch, rights, audit, notices and the hub registration.

    prp_cfg 'ui_gpio_enabled'   False from the factory; local only like every 'ui_*' key (SET_CONFIG of the remote
                                admin refuses it, cfg_transfer: a file may switch it off, never on)
    get_service(core)           one GpioService per core for the hub handler (its rate limit per peer)
    switch_on()                 the switch alone; the UI service also needs UI_AVAILABLE (gpio_enabled), the
                                CLI command GPIO only the switch (it uses no PRP-UI transport)
    make_audit(by), notice      for the CLI command: its own GpioService with the CLI's rights, same audit
    register(hub, core)         called once when the core's hub is made (prp/prp_ui/service.py)

Rights: UserDB.rights_manager.PRPRightsManager.is_cli_right(call, 'gpio_read' | 'gpio_set', True) - the valid tag
of the pair key counts as the login (SECURITY>PRP-74 O4), on the CLI the SYS login (DEV-Rechte RECHTE>PRP-7).
While remote control is locked (core.security.remote_lock) no right counts, on the CLI sysop_right says so.
Tk-free.
"""
import logging
import threading
import time
import types
import weakref

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.security.remote_lock import is_remote_locked, refused as remote_lock_refused
from prp.prp_gpio import proto as P
from prp.prp_gpio.backend import get_backend
from prp.prp_gpio.server import GpioService
from prp.prp_ui.ui_const import UI_AVAILABLE

CFG_KEY = 'ui_gpio_enabled'
AUDIT_SERVICE = 'prp'

_SERVICES = weakref.WeakKeyDictionary()
_LOCK = threading.Lock()


def gpio_enabled() -> bool:
    """ the PRP-UI GPIO service counts: PRP over UI available (R43 switch) and ui_gpio_enabled on """
    return UI_AVAILABLE is True and switch_on()


def switch_on() -> bool:
    """ prp_cfg ui_gpio_enabled is exactly True; unreadable = off """
    try:
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG.prp_cfg
        return isinstance(cfg, dict) and cfg.get(CFG_KEY, False) is True
    except Exception as ex:      # fail closed: the service is not there
        log_throttled(logger, logging.WARNING, ('prp_gpio_cfg', type(ex).__name__),
                      f"PRP GPIO: switch not readable ({type(ex).__name__}), off")
        return False


def _user_db(core):
    get = getattr(core, 'get_userDB', None)
    return get() if callable(get) else getattr(core, 'userDB', None)


# SECURITY>KOORDINATION-540 SOLL 4 (DEV-Direwolf's RemoteGpio.release_all): a running time of a SET or PULSE over
# PRP ends when the service is switched off and when the caller loses gpio_set (also by the remote lock)
RELEASE_CHECK_S = 2.0
WAY_PRP = 'prp'                 # poptGPIO.remote_gpio.WAY_PRP: the times of SET/PULSE over PRP


class ReleaseWatch:
    """ hub ticker: ui_gpio_enabled off -> release_all(way='prp'); remote lock on -> the times of every call
    that switched over PRP (both checked every hub round); a call that switched over PRP and has no gpio_set
    any more -> release_all(way='prp', call=call) (checked every RELEASE_CHECK_S). Hub stop: all PRP times end.
    Every release is audited ('gpio_release'). Never raises. """

    def __init__(self, backend, has_right, enabled, audit, clock=time.monotonic, locked=is_remote_locked):
        self._backend = backend         # () -> RemoteGpio or None
        self._has_right = has_right
        self.enabled = enabled          # () -> the service is reachable (register() adds: PRP-UI itself on)
        self._audit = audit
        self._clock = clock
        self._locked = locked           # () -> remote control locked (an error counts as locked)
        self._lock = threading.Lock()
        self._callers = set()           # calls with a granted gpio_set since the last release
        self._was_on = None
        self._next = 0.0

    def note(self, call):
        with self._lock:
            self._callers.add(str(call))

    def tick(self):
        """ every hub round (0.2 s): the switch and the remote lock (cheap reads, SECURITY>PRP-81 KANN 1: at
        once instead of up to 2 s); the rights of the callers every RELEASE_CHECK_S """
        try:
            on = self.enabled() is True
        except Exception as ex:         # fail closed: unreadable counts as off, the times end
            log_throttled(logger, logging.WARNING, ('prp_gpio_release_on', type(ex).__name__),
                          f"PRP GPIO: switch not readable ({type(ex).__name__}), PRP times end")
            on = False
        if not on:
            if self._was_on is not False:
                self._release('switched off')
                with self._lock:
                    self._callers.clear()
            self._was_on = False
            return
        self._was_on = True
        with self._lock:
            callers = sorted(self._callers)
        if callers and self._is_locked():
            for call in callers:        # no right counts while locked; local times (no caller noted) stay
                self._release('remote lock', call)
            with self._lock:
                self._callers.difference_update(callers)
            return
        now = self._clock()
        if now < self._next:
            return
        self._next = now + RELEASE_CHECK_S
        for call in callers:
            try:
                keep = self._has_right(call, 'gpio_set') is True
            except Exception as ex:     # fail closed: an unreadable right counts as withdrawn
                log_throttled(logger, logging.WARNING, ('prp_gpio_release_right', type(ex).__name__),
                              f"PRP GPIO: right of {call} not readable ({type(ex).__name__}), its times end")
                keep = False
            if not keep:
                self._release('right withdrawn', call)
                with self._lock:
                    self._callers.discard(call)

    def _is_locked(self) -> bool:
        try:
            return self._locked() is not False
        except Exception as ex:         # fail closed: unreadable counts as locked
            log_throttled(logger, logging.WARNING, ('prp_gpio_release_lock', type(ex).__name__),
                          f"PRP GPIO: remote lock not readable ({type(ex).__name__}), PRP times end")
            return True

    def stop(self):
        self._release('stopped')

    def _release(self, why, call=None):
        gpio = self._backend()
        release = getattr(gpio, 'release_all', None)
        if not callable(release):
            return                      # no GPIO side (or an older one): nothing PRP could have started
        try:
            out = release(way=WAY_PRP, call=call) or []
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('prp_gpio_release', type(ex).__name__),
                          f"PRP GPIO: running times not ended ({type(ex).__name__})")
            return
        for pin, way, by, outcome in out:
            logger.warning(f"PRP GPIO: pin {pin} back to rest ({why}, {by or '-'}: {outcome})")
            try:
                self._audit('gpio_release', str(by or ''), way=way, pin=int(pin), why=why, outcome=outcome)
            except Exception as ex:     # the pin is at rest already; only the record is missing
                log_throttled(logger, logging.WARNING, ('prp_gpio_release_audit', type(ex).__name__),
                              f"PRP GPIO: release not audited ({type(ex).__name__})")


def make_has_right(core, watch=None):
    def has_right(call, name) -> bool:
        # SECURITY>KOORDINATION-540 SOLL 2: the remote lock counts first - while remote control is locked nobody
        # reads or switches GPIO from remote (is_remote_locked never raises: an unreadable state is locked)
        if is_remote_locked():
            remote_lock_refused(f'PRP GPIO {name}', str(call))
            return False
        from UserDB.rights_manager import PRPRightsManager
        rights = PRPRightsManager(types.SimpleNamespace(userDB=_user_db(core)))
        granted = rights.is_cli_right(str(call), name, True) is True
        if granted and name == 'gpio_set' and watch is not None:
            watch.note(call)            # SOLL 4: its times end when the right goes
        return granted
    return has_right


def _security():
    from core.security import get_security
    return get_security()


class _Audit:
    """ audit(action, call, **detail) -> True only when written; healthy() for SET/PULSE (SOLL 2) """

    def __init__(self, sec_getter=_security, by='prp-ui'):
        self._sec = sec_getter
        self._by = by

    def healthy(self) -> bool:
        sec = self._sec()
        check = getattr(sec, 'audit_healthy', None)
        return bool(getattr(sec, 'active', False)) and callable(check) and check() is True

    def __call__(self, action, call, **detail) -> bool:
        sec = self._sec()
        if not self.healthy():
            return False
        engine = getattr(sec, '_engine', None)
        before = getattr(engine, 'errors', None)
        if not isinstance(before, int):
            return False
        base = str(call or '').split('-')[0].upper()
        sec.audit(AUDIT_SERVICE, action, call=base, by=f"{self._by}:{str(call or '').upper()}",
                  **{k: ('' if v is None else v) for k, v in detail.items()})
        return getattr(engine, 'errors', None) == before


def make_audit(by='cli') -> _Audit:
    """ the audit of the GPIO switching for another way (the CLI command): by '<way>:<call>' """
    return _Audit(by=by)


def notice(kind, call, text):
    """ the security notice of a missing GPIO right (warn, one key per call) """
    _notice(kind, call, text)


def _notice(kind, call, text):
    base = str(call or '').split('-')[0].upper()
    _security().notice('prp', kind, text=str(text), args={'call': str(call or '')}, severity='warn',
                       ref=f'call:{base}', key=f'{kind}:{base}')


def get_service(core) -> GpioService:
    with _LOCK:
        try:
            svc = _SERVICES.get(core)
        except TypeError:
            svc = None
        if svc is None:
            watch = ReleaseWatch(lambda: get_backend(core), make_has_right(core), gpio_enabled, _Audit())
            svc = GpioService(lambda: get_backend(core), make_has_right(core, watch), _Audit(), notice=_notice)
            svc.release_watch = watch
            try:
                _SERVICES[core] = svc
            except TypeError:
                pass             # not weak-referenceable (tests): a new service each time
        return svc


def register(hub, core):
    """ service 1 at the hub; it counts only while ui_gpio_enabled is on (enabled=), so the switch works
    without a restart. Never raises (a hub without GPIO is still a hub). """
    try:
        svc = get_service(core)
        hub.register_service(P.SERVICE_ID, P.SERVICE_NAME, svc.handle, max_digis=P.MAX_DIGIS,
                             enabled=gpio_enabled, keep=switches, refusal=busy_answer)
        watch = getattr(svc, 'release_watch', None)
        if watch is not None:
            # SOLL 4: PRP-UI itself off counts like ui_gpio_enabled off (the service is not reachable then)
            watch.enabled = lambda: gpio_enabled() and _hub_on(hub)
            hub.add_ticker(watch.tick, on_stop=watch.stop)
    except Exception as ex:      # the GPIO service is missing then, the rest of PRP-UI runs
        logger.warning(f"PRP GPIO: service not registered ({type(ex).__name__}: {ex})")


def switches(data) -> bool:
    """ L1 (KOORDINATION): SET and PULSE switch - their answers survive a restart (prp_ui/answer_keep.py);
    a request that cannot be read is not kept (it is answered FORMAT / UNKNOWN_TYPE, nothing switches) """
    data = bytes(data or b'')
    return bool(data) and data[0] in (P.T_SET, P.T_PULSE)


def busy_answer(data) -> bytes:
    data = bytes(data or b'')
    return P.ans_error(data[0] if data else P.T_SET, P.ST_BUSY)


def _hub_on(hub) -> bool:
    is_on = getattr(hub, '_is_on', None)
    return bool(is_on()) if callable(is_on) else False

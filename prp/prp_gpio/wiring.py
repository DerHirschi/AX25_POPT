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


def make_has_right(core):
    def has_right(call, name) -> bool:
        # SECURITY>KOORDINATION-540 SOLL 2: the remote lock counts first - while remote control is locked nobody
        # reads or switches GPIO from remote (is_remote_locked never raises: an unreadable state is locked)
        if is_remote_locked():
            remote_lock_refused(f'PRP GPIO {name}', str(call))
            return False
        from UserDB.rights_manager import PRPRightsManager
        rights = PRPRightsManager(types.SimpleNamespace(userDB=_user_db(core)))
        return rights.is_cli_right(str(call), name, True) is True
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
            svc = GpioService(lambda: get_backend(core), make_has_right(core), _Audit(), notice=_notice)
            try:
                _SERVICES[core] = svc
            except TypeError:
                pass             # not weak-referenceable (tests): a new service each time
        return svc


def register(hub, core):
    """ service 1 at the hub; it counts only while ui_gpio_enabled is on (enabled=), so the switch works
    without a restart. Never raises (a hub without GPIO is still a hub). """
    try:
        hub.register_service(P.SERVICE_ID, P.SERVICE_NAME, get_service(core).handle, max_digis=P.MAX_DIGIS,
                             enabled=gpio_enabled)
    except Exception as ex:      # the GPIO service is missing then, the rest of PRP-UI runs
        logger.warning(f"PRP GPIO: service not registered ({type(ex).__name__}: {ex})")

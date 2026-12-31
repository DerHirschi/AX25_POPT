"""
Start and stop of the web interface inside PoPT (DEV-Web W2b; PLAN_WEB §3.2, §3.9).

The core hooks in with two calls (DEV-Core, after its approval):
    start_web(popt_core)    at the end of the core start (security system already running)
    stop_web()              at the beginning of the core shutdown
The GUI calls apply_web() after saving the web settings (areas switched on/off or changed restart at
once, no PoPT restart) and area_problems() for the reasons shown in the settings tab and at the status
icon (KOORDINATION>WEB-7). Each area logs one line at start: listening / off / the reason.
Nothing else of PoPT is changed here. Without the config section 'web' (DEV-Config) or with every
area off - the default - nothing listens and nothing is imported beyond this module.

Per area (cfg['bbs'], cfg['sys']):
    enabled False           -> not started ('off')
    start_problem(...)      -> not started, the reason is logged and kept in status()
    'sys'                   -> stage A, read only (api_sys.py, sys_facade.py), loopback host only, no proxy
The BBS area gets the BBS API (api_bbs.py): accounts from the user DB, mailbox through the read
facade on the PoPT database (DEV-DB queries; missing queries -> mailbox routes answer 503).

The remote GUI listener 'gui' (S3.1, web/gui_listener.py, doc/protokolle/fern_gui.md) is started here as well,
from cfg['gui']: off by default, 127.0.0.1, another address only with TLS. It has no web page and no API of the
web areas; its ways go to core/ui_port/net (the core's facade, origin 'net').

Thread model: the listeners run their own threads (server.py). start/stop/apply are called from
the core or the GUI; a lock keeps them apart.
"""
import ipaddress
import logging
import threading

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

AREAS = ('bbs', 'sys')
GUI_AREA = 'gui'                # S3.1 remote GUI listener (started after the web areas)
SYS_AVAILABLE = True            # System-Web stage A (read only); False would grey the GUI switch out
SYS_NOT_BUILT = 'System-Web comes with W4 (after C2)'
SYS_STAGE = 'A'                 # System-Web stage: 'A' read only, this computer only; 'B' after DEV-Security
SYS_STAGE_A = SYS_STAGE == 'A'
SYS_LOOPBACK_ONLY = 'System-Web is for this computer only (loopback host) while web.sys.net is off'
# greyed out in the GUI while stage A (gui/settings/web_model.SYS_STAGE_A_FIXED): old values are ignored and
# cleared once with a note - else a System-Web with an old behind_proxy could never start again (KOORDINATION>WEB-17)
# PRIO 100 W3-1 (PLAN_P100_W2W3_R83): TLS is free - System-Web on this computer may run with tls_cert / tls_key
# (the listener's own checks: TLS 1.2 at least, the key not readable by others); proxy and allowed hosts follow
# with W3-3, the net (a host outside loopback) with W3-2 (web.sys.net)
# PRIO 100 W3-2/W3-3: with web.sys.net on (home or public) allowed_hosts and behind_proxy are free (the Host check
# needs the names the listener is reached by; a reverse proxy only with TLS at the proxy, web/server.py); off: the
# listener ignores both - they stay in the config, switching the net on again finds them there
SYS_STAGE_A_IGNORED = ('behind_proxy', 'allowed_hosts')
SYS_NET_IGNORED = ()
FACADE_QUERIES = ('bbs_web_in_page', 'bbs_web_in_count', 'bbs_web_in_get', 'bbs_web_out_page', 'bbs_web_rubrics')


def _config_web_cfg() -> dict:
    """ Section 'web' of POPT_CFG (DEV-Config, cfg/web_cfg.py); {} while it does not exist. """
    try:
        from cfg.popt_config import POPT_CFG
    except ImportError:         # pragma: no cover
        return {}
    getter = getattr(POPT_CFG, 'get_web_cfg', None)
    if getter is None:
        return {}
    try:
        cfg = getter()
    except Exception as ex:
        logger.error(f'Web: config section web not readable: {ex}', exc_info=True)
        return {}
    return cfg if isinstance(cfg, dict) else {}


def _config_clear(area: str, values: dict):
    """ Writes values into section web of POPT_CFG (local settings, set_web_cfg normalizes) and asks for a save """
    from cfg.popt_config import POPT_CFG
    web = POPT_CFG.get_web_cfg()
    web[area].update(values)
    POPT_CFG.set_web_cfg(web)
    POPT_CFG.request_save()


def _is_loopback(host) -> bool:
    try:
        return ipaddress.ip_address(str(host).split('%', 1)[0]).is_loopback
    except ValueError:
        return False


# C5: (config key of an area, audit action prefix) - action e.g. 'area_on', 'plain_off' with detail area
AUDIT_SWITCHES = (('enabled', 'area'), ('allow_plain', 'plain'))


def _effective(cfg) -> dict:
    """ GUI-247 (CORE-180): the section web as the listeners take it - with the remote GUI switched on for this
        start only (web/gui_runtime, memory only, never saved) """
    from web import gui_runtime
    return gui_runtime.effective_web_cfg(cfg or {})


def _area_cfg(cfg: dict, area: str) -> dict:
    raw = cfg.get(area) if isinstance(cfg, dict) else None
    return raw if isinstance(raw, dict) else {}


class WebService:
    """ get_cfg: callable -> {'bbs': {...}, 'sys': {...}}; popt_core: for the database (facade);
    accounts/facade/notify/get_bbs/sys_accounts: injected in tests (None = the real ones). """

    def __init__(self, popt_core=None, get_cfg=None, accounts=None, facade=None, notify=None,
                 listener_factory=None, get_bbs=None, sys_accounts=None, get_security=None, clear_cfg=None):
        self.popt_core = popt_core
        self._get_security = get_security       # tests; else core.security.get_security (C5 audit)
        self._sys_accounts = sys_accounts
        self._get_cfg = get_cfg or _config_web_cfg
        # clear_cfg(area, values): writes values into the config (stage A cleanup); only with the real config
        self._clear_cfg = clear_cfg if clear_cfg is not None else (_config_clear if get_cfg is None else None)
        self._accounts = accounts
        self._facade = facade
        self._get_bbs = get_bbs
        self._notify = notify
        self._listener_factory = listener_factory
        self._lock = threading.RLock()
        self.listeners = {}         # area -> WebListener (running)
        self.problems = {}          # area -> '' | 'off' | reason
        self.apis = {}              # area -> API object
        self.radio = None           # web/radio_bbs.RadioBbs while the area bbs runs (PRIO 105, /lite over NET/ROM IP)
        self._cfg = {}

    # ------------------------------------------------------------------ parts
    def _new_listener(self, area: str, area_cfg: dict):
        if self._listener_factory is not None:
            return self._listener_factory(area, area_cfg)
        if area == GUI_AREA:
            from web.gui_listener import GuiListener
            return GuiListener(area_cfg, core=self.popt_core)
        from web.server import WebListener
        return WebListener(area, area_cfg)

    def _facade_for_bbs(self):
        if self._facade is not None:
            return self._facade
        get_db = getattr(self.popt_core, 'get_database', None)
        if get_db is None:
            return None
        try:
            db = get_db()
        except Exception as ex:
            logger.warning(f'Web: no database for the BBS mailbox: {ex}', exc_info=True)
            return None
        missing = [q for q in FACADE_QUERIES if not callable(getattr(db, q, None))]
        if db is None or missing:
            logger.warning('Web: BBS mailbox not available (database queries missing: %s)' % ', '.join(missing))
            return None
        from bbs.bbs_web_facade import BbsWebFacade
        return BbsWebFacade(db)

    def _install(self, area: str, listener):
        if area == 'bbs':
            from web.api_bbs import install_bbs_api
            api = install_bbs_api(listener, self._accounts, self._facade_for_bbs(), self._notify_hook())
            self.apis[area] = api
            if getattr(listener, 'cfg', {}).get('converse') is True:     # PRIO 42, default off
                self._install_converse(listener, api)
            if getattr(listener, 'cfg', {}).get('aprs_map') is True:     # PRIO 66, default off
                self._install_map(listener, api)
            self._install_mail(listener, api)
        elif area == GUI_AREA:
            return                      # no web API: the ways are the listener's own (core/ui_port/net)
        elif area == 'sys':
            from web.api_sys import install_sys_api
            from web.sys_facade import SysFacade
            self.apis[area] = install_sys_api(listener, self._sys_accounts, SysFacade(self.popt_core))

    def _install_mail(self, listener, api):
        """ Webmail stages 2/3: read mark, delete own, write (switches checked on every request). """
        from web.api_mail import install_mail_api
        core = self.popt_core

        def get_bbs():
            fn = getattr(core, 'get_bbs', None) if core is not None else None
            return fn() if callable(fn) else None
        api.mail_api = install_mail_api(listener, api.accounts, self._get_bbs or get_bbs)

    def _install_map(self, listener, api):
        """ APRS map on the BBS page; data from DEV-APRS (APRSmain.map_snapshot). """
        from web.api_map import install_map_api
        core = self.popt_core

        def aprs():
            get_ais = getattr(core, 'get_aprs_ais', None) if core is not None else None
            return get_ais() if callable(get_ais) else None

        def snapshot(bbox, max_age_s, limit):
            fn = getattr(aprs(), 'map_snapshot', None)
            return fn(bbox=bbox, max_age_s=max_age_s, limit=limit) if callable(fn) else None

        def track(ident, max_age_s, max_points):
            # DEV-APRS map_track (WEB>APRS-6, 3151bf4b): {'call', 'points': [(ts, lat, lon)], 'truncated'}
            fn = getattr(aprs(), 'map_track', None)
            return fn(ident, max_age_s=max_age_s, max_points=max_points) if callable(fn) else None
        install_map_api(listener, snapshot, listener.cfg.get('map_max_age_min', 120),
                        tiles=listener.cfg.get('map_tiles', 'off'), get_track=track)
        api.aprs_map = True
        logger.info('Web bbs: APRS map on')

    def _install_converse(self, listener, api):
        """ Converse over the BBS page: web users join the converse of this PoPT as bridge users. """
        from web.api_conv import install_conv_api
        from web.conv_hub import ConvHub
        core = self.popt_core
        get_conv = getattr(core, 'get_loConverse', None) if core is not None else None
        hub = ConvHub(get_conv, api.accounts, listener.security, lang=_core_lang())
        install_conv_api(listener, hub)
        api.converse = True
        logger.info(f'Web bbs: converse over the web page on ({"converse ready" if callable(get_conv) else "no converse yet"})')

    def _notify_hook(self):
        """ PN to the owner of a web account (R21c): injected, or the BBS's web_notify(call, event, info)
        once DEV-BBS provides it. Without it account changes are audited only - logged once. """
        if self._notify is not None:
            return self._notify
        get_bbs = getattr(self.popt_core, 'get_bbs', None)
        try:
            bbs = get_bbs() if callable(get_bbs) else None
        except Exception:
            bbs = None
        hook = getattr(bbs, 'web_notify', None)
        if callable(hook):
            return hook
        logger.info('Web: no owner PN for web account changes (BBS web_notify missing); audit only')
        return None

    # ------------------------------------------------------------------ control
    def start(self) -> dict:
        """ Starts every enabled area that is not running. -> area -> '' (running) | 'off' | reason """
        with self._lock:
            self._cfg = _effective(self._get_cfg())
            for area in AREAS + (GUI_AREA,):
                if area not in self.listeners:
                    self._start_area(area)
            return dict(self.problems)

    def _start_area(self, area: str):
        if area == GUI_AREA and not _area_cfg(self._cfg, area):
            return                      # S3.1: not configured - nothing to say (no line, no problem entry)
        area_cfg = _area_cfg(self._cfg, area)
        if area_cfg.get('enabled') is not True:
            self.problems[area] = 'off'
            logger.info(f'Web {area}: off')
            return
        if area == 'sys' and not SYS_AVAILABLE:
            self.problems[area] = SYS_NOT_BUILT
            logger.info(f'Web {area}: not started: {SYS_NOT_BUILT}')
            return
        if area == 'sys' and SYS_STAGE_A:
            # user decision 22.12. (F5): stage A without C2 only on this computer - also not with TLS, and not
            # through a reverse proxy on this computer that forwards to the loopback port (SECURITY>WEB-15)
            from web.web_cfg import sys_net
            if not _is_loopback(area_cfg.get('host')) and sys_net(area_cfg) == 'off':
                self.problems[area] = SYS_LOOPBACK_ONLY
                logger.warning(f'Web {area}: not started: {SYS_LOOPBACK_ONLY}')
                return
            area_cfg = self._stage_a_cfg(area_cfg)
        try:
            listener = self._new_listener(area, area_cfg)
            self._install(area, listener)
            problem = listener.start()
        except Exception as ex:
            logger.error(f'Web {area}: start failed: {ex}', exc_info=True)
            problem = f'start failed: {ex}'
            listener = None
        if problem:
            self.problems[area] = problem
            self.apis.pop(area, None)
            if area == 'bbs':
                self._unset_registrations()
            return
        self.listeners[area] = listener
        self.problems[area] = ''
        if area == 'bbs':
            self._start_radio(area_cfg)

    # ------------------------------------------------------------------ BBS-Web over the NET/ROM IP (PRIO 105)
    def _start_radio(self, area_cfg: dict):
        """ the second listener of the BBS area at ip.kernel.ip (/lite); it opens only while its switch
        routing.ip.servers['web.bbs'] is on and popt0 is there (the helper retries every 10 s) """
        try:
            from web.radio_bbs import RadioBbs
            self.radio = RadioBbs(self, area_cfg)
            self.radio.start()
        except Exception as ex:     # noqa: BLE001 - the LAN listener runs anyway; no radio listener
            logger.error(f'Web bbs: NET/ROM IP listener not set up ({ex.__class__.__name__})', exc_info=True)

    def _stop_radio(self):
        radio, self.radio = self.radio, None
        if radio is not None:
            try:
                radio.stop()
            except Exception as ex:     # noqa: BLE001 - stopping a listener that is gone
                logger.error(f'Web bbs: NET/ROM IP listener stop failed ({ex.__class__.__name__})', exc_info=True)

    def accounts_for_radio(self):
        return self._accounts

    def facade_for_radio(self):
        return self._facade_for_bbs()

    def notify_for_radio(self):
        return self._notify_hook()

    def sysop_checks_for_radio(self):
        """ (cli_sysop, user_db) for ip_servers.radio_login_refused: the CLI rights and user DB of the core;
        without a core (tests) no CLI rights step and the default user DB """
        from core.routing.ip import ip_servers
        core = self.popt_core
        if core is None:
            return None, None
        return ip_servers.cli_sysop_check(core), getattr(core, 'userDB', None)

    def install_mail_for_radio(self, listener, api):
        self._install_mail(listener, api)

    def _stage_a_cfg(self, area_cfg: dict) -> dict:
        """ System-Web: with web.sys.net off the listener takes neither behind_proxy nor allowed_hosts (W3-3: both
        free with the net on); they stay in the config - switching the net on again finds them there.
        SYS_NET_IGNORED (empty since W3-3): keys cleared once in the config, with a note """
        from cfg.web_cfg import getNew_web_area_cfg
        from web.web_cfg import sys_net
        default = getNew_web_area_cfg('sys')
        old = sorted(key for key in SYS_NET_IGNORED if area_cfg.get(key) and area_cfg.get(key) != default[key])
        listener_cfg = dict(area_cfg)
        if sys_net(area_cfg) == 'off':
            listener_cfg.update({key: default[key] for key in SYS_STAGE_A_IGNORED if key not in SYS_NET_IGNORED})
        if not old:
            return listener_cfg
        clean = dict(area_cfg)
        clean.update({key: default[key] for key in SYS_NET_IGNORED})
        listener_cfg.update({key: default[key] for key in SYS_NET_IGNORED})
        logger.warning(f"Web sys: old {', '.join(old)} ignored and cleared")
        try:                            # also in the monitor, not only in the log (KOORDINATION>WEB-18)
            from cfg import cfg_notices
            cfg_notices.add('web_note_stage_a_cleared', ', '.join(old))
        except Exception as ex:     # noqa: BLE001 - the log line is written
            logger.warning(f'Web sys: monitor note not shown ({ex.__class__.__name__})')
        self._cfg = dict(self._cfg)
        self._cfg['sys'] = clean        # apply() sees no change from the cleared config
        if self._clear_cfg is not None:
            try:
                self._clear_cfg('sys', {key: default[key] for key in SYS_NET_IGNORED})
            except Exception as ex:     # noqa: BLE001 - ignored anyway; next start clears again
                logger.error(f'Web sys: old stage A values not cleared in the config ({ex.__class__.__name__})')
        return listener_cfg

    def stop(self):
        with self._lock:
            for area in list(self.listeners):
                self._stop_area(area)

    def _stop_area(self, area: str):
        listener = self.listeners.pop(area, None)
        self.apis.pop(area, None)
        if area == 'bbs':
            self._stop_radio()
            self._unset_registrations()
        if listener is None:
            return
        try:
            listener.stop()
        except Exception as ex:
            logger.error(f'Web {area}: stop failed: {ex}', exc_info=True)
        self.problems[area] = 'off'

    @staticmethod
    def _unset_registrations():
        from web import register
        register.set_active(None)

    def apply(self, who: str = '') -> dict:
        """ After a config change (GUI): areas whose settings changed are restarted, others keep
        running (their sessions stay). who: who switched, for the audit (C5). -> like start() """
        with self._lock:
            new = _effective(self._get_cfg())
            self._audit_switches(self._cfg, new, who)
            for area in AREAS + (GUI_AREA,):
                if _area_cfg(new, area) != _area_cfg(self._cfg, area):
                    self._stop_area(area)
                    self.problems.pop(area, None)
            self._cfg = new
            for area in AREAS + (GUI_AREA,):
                if area not in self.listeners:
                    self._start_area(area)
            return dict(self.problems)

    def _audit_net(self, before: dict, after: dict, who: str = ''):
        """ PRIO 100 W3-2 (review): web.sys.net changed (off / home / public) - one audit line sysweb_net_<new> """
        from web.web_cfg import sys_net
        was, now = sys_net(before), sys_net(after)
        if was == now:
            return
        try:
            get_security = self._get_security
            if get_security is None:
                from core.security import get_security
            get_security().audit('web', f'sysweb_net_{now}', call=str(who or ''), area='sys', was=was)
        except Exception as ex:     # noqa: BLE001 - the switch holds; the audit is best effort
            log_throttled(logger, logging.ERROR, ('web_audit', 'net', ex.__class__.__name__),
                          f'Web: switch web.sys.net not audited ({ex.__class__.__name__})')

    def _audit_switches(self, old: dict, new: dict, who: str = ''):
        """ C5 (SECURITY>WEB-16): switching an area on/off and allow_plain (web_plain) goes into the security
        audit, as DEV-Converse does. The switch holds anyway; a failing audit is one throttled ERROR line. """
        for area in AREAS + (GUI_AREA,):
            before, after = _area_cfg(old, area), _area_cfg(new, area)
            if area == 'sys':
                self._audit_net(before, after, who)
            for key, name in AUDIT_SWITCHES:
                was, now = before.get(key) is True, after.get(key) is True
                if was == now:
                    continue
                try:
                    get_security = self._get_security
                    if get_security is None:
                        from core.security import get_security
                    get_security().audit('web', f'{name}_{"on" if now else "off"}', call=str(who or ''), area=area)
                except Exception as ex:     # noqa: BLE001 - the switch holds; the audit is best effort
                    log_throttled(logger, logging.ERROR, ('web_audit', 'switch', ex.__class__.__name__),
                                  f'Web: switch {name} of area {area} not audited ({ex.__class__.__name__})')

    def status(self) -> dict:
        """ For the GUI and the sysop: per area running, address, sessions, problem; for the system schema
        (GUI>WEB-3 W1) also tls (encrypted listener), loopback (reachable from this computer only) and
        proxy (behind_proxy: TLS ends at the reverse proxy, GUI>WEB-4) - all False while the area does not
        run. The remote GUI listener 'gui' (S3.1) only once it is in the configuration or runs
        (KOORDINATION>CORE-116); its sessions are its logged-in remote GUIs; its 'runtime': '' or the variant of
        the remote GUI switched on for this start only (web/gui_runtime, CORE-180). """
        with self._lock:
            ret = {}
            areas = AREAS + ((GUI_AREA,) if GUI_AREA in self.listeners or _area_cfg(self._cfg, GUI_AREA) else ())
            for area in areas:
                listener = self.listeners.get(area)
                address = list(listener.address) if listener is not None and listener.address else None
                ret[area] = {
                    'running': listener is not None,
                    'address': address,
                    'sessions': _sessions(area, listener),
                    'problem': self.problems.get(area, 'off'),
                    'tls': listener is not None and getattr(listener, 'ssl_ctx', None) is not None,
                    'loopback': address is not None and _is_loopback(address[0]),
                    'proxy': listener is not None and bool(getattr(listener, 'cfg', {}).get('behind_proxy')),
                }
                if area == GUI_AREA:
                    # CORE-180 (SOLL 1 of 719): 'stored'/'loopback' = on for this start only, off after a restart
                    from web import gui_runtime
                    ret[area]['runtime'] = gui_runtime.current()
            return ret


def _core_lang() -> int:
    """ Language index of the station for /help in the converse (index as gui_lang: 0 = DE, 1 = EN, ...).
    Unreadable -> 1, the same default as gui_lang in popt_config (get_guiCFG_language). """
    try:
        from cfg.popt_config import POPT_CFG
        return int(POPT_CFG.get_guiCFG_language())
    except Exception as ex:     # noqa: BLE001 - only the /help language, the default of gui_lang is fine (AP-10)
        log_throttled(logger, logging.WARNING, ('web_lang', ex.__class__.__name__),
                      f'Web: station language not readable ({ex.__class__.__name__}) - converse help in the default language')
        return 1


# ---------------------------------------------------------------------- setup check (SECURITY>WEB-5)
SETUP_CHECK = 'web'
HINT_PLAIN = 'web_plain'


def setup_hints(service=None) -> list:
    """ Setup check for the Security Center (sec.register_check, runs hourly in its worker): one hint
    'web_plain' per area that really listens outside loopback without TLS and not behind a proxy
    (allow_plain) - 'alarm' for the system area, 'warn' for the BBS. Quick, never raises; a hint that is
    gone (TLS on, area off) closes its notice by itself. """
    try:
        from core.security.setup_check import hint
        from web.security_hook import SERVICES
        service = service if service is not None else get_web_service()
        if service is None:
            return []
        ret = []
        for area, st in sorted(service.status().items()):
            if not st.get('running') or st.get('loopback') or st.get('tls') or st.get('proxy'):
                continue
            host, port = (list(st.get('address') or []) + ['', 0])[:2]
            ret.append(hint(HINT_PLAIN, area,
                            f'Web area {area} listens on {host}:{port} outside loopback without TLS: '
                            f'passwords cross the network unencrypted.',
                            severity='alarm' if area == 'sys' else 'warn',
                            ref=f'service:{SERVICES.get(area, area)}', area=area, host=host, port=port))
        return ret
    except Exception as ex:
        logger.warning(f'Web: setup check failed: {ex.__class__.__name__}', exc_info=True)
        return []


def _register_setup_check(get_security=None):
    """ Hook setup_hints into the security system (once per start; same name replaces). Never raises. """
    try:
        if get_security is None:
            from core.security import get_security
        sec = get_security()
        if sec is not None:
            sec.register_check(SETUP_CHECK, setup_hints)
    except Exception as ex:
        logger.warning(f'Web: setup check not registered: {ex.__class__.__name__}', exc_info=True)


# ---------------------------------------------------------------------- core hook
_SERVICE = None
_SERVICE_LOCK = threading.Lock()


def start_web(popt_core=None, **kwargs) -> WebService:
    """ Called once by the core after the security system started. Never raises. """
    global _SERVICE
    get_security = kwargs.pop('get_security', None)     # tests; else core.security.get_security
    from web import gui_runtime
    gui_runtime.seal()          # CORE-180 MUSS 3: the remote GUI 'for this start' only from the start choice before
    with _SERVICE_LOCK:
        if _SERVICE is None:
            _SERVICE = WebService(popt_core, **kwargs)
        service = _SERVICE
    try:
        service.start()             # one log line per area: listening / off / the reason (listener or here)
    except Exception as ex:         # the web must never stop PoPT from starting
        logger.error(f'Web: start failed: {ex}', exc_info=True)
    _register_setup_check(get_security)
    return service


def stop_web():
    global _SERVICE
    with _SERVICE_LOCK:
        service, _SERVICE = _SERVICE, None
    if service is not None:
        try:
            service.stop()
        except Exception as ex:
            logger.error(f'Web: stop failed: {ex}', exc_info=True)


def apply_web(who: str = 'GUI'):
    """ After saving the web settings (GUI): restart changed areas without a PoPT restart. who: for the audit
    of switches (C5, SECURITY>WEB-17) - the local GUI is the only caller today.
    -> status() of the service, or None while the core has not started the web (start_web). Never raises. """
    service = get_web_service()
    if service is None:
        return None
    try:
        service.apply(who)
        return service.status()
    except Exception as ex:
        logger.error(f'Web: apply failed: {ex}', exc_info=True)
        return None


def _sessions(area: str, listener) -> int:
    """ open sessions of a running listener; the gui listener counts its remote GUI logins (its cookie store is
    unused), 0 when unreadable """
    if listener is None:
        return 0
    try:
        if area == GUI_AREA:
            store = getattr(getattr(listener, '_api', None), 'store', None)
            return len(store) if store is not None else 0
        return len(listener.sessions)
    except Exception:       # noqa: BLE001 - a count for the status line only
        return 0


def area_problems(service=None) -> dict:
    """ {area: reason} for every area that is switched on but does not listen (status icon, settings tab).
    {} without a service. Cheap: one short lock. """
    if service is None:
        service = get_web_service()
    if service is None:
        return {}
    try:
        status = service.status()
    except Exception:
        return {}
    return {area: st.get('problem') for area, st in status.items()
            if not st.get('running') and st.get('problem') not in ('', 'off', None)}


def get_web_service():
    with _SERVICE_LOCK:
        return _SERVICE

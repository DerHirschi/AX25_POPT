"""
PoPT notification interface (Headless S2, user decision H11): one way out for alarms and
events (sysop bell, new mail, port down, security alert, start/stop) to targets such as
the log and (S6) Telegram. Config: POPT_CFG section 'notify' (cfg/notify_cfg.py), off by default.

Entry points for the rest of PoPT (cheap, never block, no-op while nothing is installed):

    from core import notify
    notify.publish('sysop_bell', notify.message('sysop_bell', ch=3), detail='', key='3')
    notify.publish('pms_mail')              # text '' = the category's standard text
    notify.alarm('xyz', on)                 # state source: only the change to "on" is sent

No tkinter, no GUI imports. See core/notify/hub.py.
"""
from cfg.logger_config import logger

_instance = None


def get_notify():
    """ The running hub or None """
    return _instance


def install(hub):
    global _instance
    _instance = hub


def uninstall():
    global _instance
    _instance = None
    from core.notify import bbs_mail
    bbs_mail.set_bbs_provider(None)
    from core.notify import status_report
    status_report.set_current_job(None)


def publish(category: str, text: str = '', detail: str = '', key: str = '') -> bool:
    hub = _instance
    if hub is None:
        return False
    try:
        return hub.publish(category, text or message(category), detail, key)
    except Exception as ex:      # a notification must never break the caller
        logger.debug(f"Notify: publish {category}: {ex!r}")
        return False


def station_alarm_subscribed() -> bool:
    """ True if the running hub gets the MH's station alarm events (R41 D7) """
    return bool(getattr(_instance, 'station_alarm_on', False))


def alarm(category: str, on: bool, text: str = '', detail: str = '', key: str = '') -> bool:
    hub = _instance
    if hub is None:
        return False
    try:
        return hub.alarm(category, on, text or message(category), detail, key)
    except Exception as ex:
        logger.debug(f"Notify: alarm {category}: {ex!r}")
        return False


def lang() -> str:
    from cfg.popt_config import POPT_CFG
    from core.notify.texts import lang_key
    try:
        return lang_key(POPT_CFG.get_guiCFG_language())
    except Exception:
        return 'EN'


def message(key: str, **fmt) -> str:
    from core.notify.texts import text as _text
    return _text(key, lang(), **fmt)


def port_states(popt_core) -> dict:
    """ {port_id: running} of the configured ports (read only) """
    from cfg.popt_config import POPT_CFG
    ports = dict(getattr(getattr(popt_core, 'port_manager', None), 'ax25_ports', {}) or {})
    ret = {}
    for port_id, pcfg in POPT_CFG.get_port_CFGs().items():
        if not isinstance(pcfg, dict) or not pcfg.get('parm_PortTyp'):
            continue
        port = ports.get(port_id)
        ret[port_id] = bool(port is not None and getattr(port, 'device_is_running', False))
    return ret


def station_call() -> str:
    from cfg.popt_config import POPT_CFG
    try:
        calls = sorted(POPT_CFG.get_stat_CFG_keys())
    except Exception:
        return ''
    return calls[0] if calls else ''


def uptime_beat_s() -> float:
    """ PRIO 164 S4 (M6): the uptime journal's beat - the SD mode's notify_beat_s (1800 s from the factory) while it
        is active, else BEAT_S (cfg/sd_mode.effective) """
    from core.notify.uptime import BEAT_S
    try:
        from cfg import sd_mode
        return float(sd_mode.effective('notify_beat_s'))
    except Exception:       # noqa: BLE001 - today's beat
        return BEAT_S


def create_notify(popt_cfg, popt_core=None, security=None):
    """ Hub for the running PoPT (core/popt_core.py); start() separately """
    from core.notify.hub import NotifyHub
    probe = (lambda: port_states(popt_core)) if popt_core is not None else None
    status = None
    if popt_core is not None:
        import time as _time
        from core.headless_status import status_line
        t_start = _time.monotonic()
        status = lambda: status_line(popt_core, _time.monotonic() - t_start).replace('Headless: ', '')  # noqa: E731
    hub = NotifyHub(popt_cfg.get_notify_cfg, lang=lang, station_call=station_call, port_probe=probe,
                    status_fnc=status)
    from core.notify import bbs_mail, popup
    is_gui = getattr(popt_core, 'is_gui_app', None)
    popup.set_gui_app(bool(is_gui()) if callable(is_gui) else False)      # without GUI: popups dropped
    popup.set_events(getattr(popt_core, 'ui_events', None))                 # S3.4b: notify_waiting to the GUI
    get_bbs = getattr(popt_core, 'get_bbs', None)
    bbs_mail.set_bbs_provider(get_bbs if callable(get_bbs) else None)
    if popt_core is not None:                                   # monthly report (PRIO 54), off by default
        from core.notify import status_report
        from core.notify.uptime import UptimeJournal
        journal = UptimeJournal(beat_s=uptime_beat_s())
        hub.add_job(journal)
        hub.restart_down_s = journal.unclean_outage()               # R42 H1: start message after a crash
        job = status_report.StatusReportJob(popt_cfg.get_notify_cfg, popt_core,
                                            get_bbs if callable(get_bbs) else None, journal=journal)
        status_report.set_current_job(job)
        hub.add_job(job)
    engine = getattr(security, 'engine', None)
    if engine is not None and hasattr(engine, 'add_alert_callback'):
        engine.add_alert_callback(hub.on_security_alert)
    if engine is not None and hasattr(engine, 'add_action_callback'):
        engine.add_action_callback(hub.on_security_action)        # bans (once DEV-Security offers it)
    if engine is not None and hasattr(engine, 'add_own_call_callback'):
        engine.add_own_call_callback(hub.on_own_call)             # O2: own call from a foreign way
    mh = getattr(popt_core, 'get_MH', None)           # a property in core/popt_core.py, a method elsewhere
    if callable(mh) and not hasattr(mh, 'add_station_alarm_listener'):
        mh = mh()
    if mh is not None and hasattr(mh, 'add_station_alarm_listener'):
        mh.add_station_alarm_listener(hub.on_station_alarm)       # R41 D7: successor of notify 'dx_alarm'
        hub.station_alarm_on = True                                # core_api.set_dxAlarm: no 'dx_alarm' then
    return hub

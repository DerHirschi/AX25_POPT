"""
DX mode (PRIO 53, X-G): Tk-free view of the DX mode core for the GUI switch and the status line.

The core is core/dx_mode.DxMode (DEV-Core), reached with getattr through the port handler
(PoPTCore.get_dx_mode()) - missing or failing means "not available", never an error in the GUI.
Everything here is cheap and never raises: the status line is asked in the GUI tick.

    dx = get_dx(port_handler)
    status_line(dx)              ''  or  'DX bis 23:45'  (alarm bar of the main window, <= 20 chars)
    status_tip(dx)               tooltip: ports, since, by whom, time left
    stop_from_gui(dx)            stop(by='hand'), never raises
    status_long(dx, lang)        ''  or  'DX aktiv bis 23:45 (Port 1)'  (the DX mode window)
    hint_line(dx, lang)          ''  or  the hint after a restart (X8: never switched on again)
    start(dx, ports, max_min)    -> (ok, text)
    stop(dx)                     -> (ok, text)
    radio_ports(port_ids, cfg_of)  [(port_id, name, is_radio)]
    auto_state(dx)               B8: (can_set, on, reasons) of the automatic start at a station alarm
    set_auto(dx, on, reasons)    B8: -> (ok, string key) through dx.set_cfg (core 5acf2401)
"""
import time

from cfg.logger_config import logger

TXT = {
    'short_until':  ('DX bis {0}', 'DX until {0}'),
    'short_open':   ('DX aktiv', 'DX active'),
    'tip':          ('DX-Modus: {0}\nseit {1}, {2}\nnoch {3} min', 'DX mode: {0}\nsince {1}, {2}\n{3} min left'),
    'tip_open':     ('DX-Modus: {0}\nseit {1}, {2}\nohne Hoechstdauer', 'DX mode: {0}\nsince {1}, {2}\nwithout maximum time'),
    'title':        ('DX-Modus', 'DX mode'),
    'active_until': ('DX aktiv bis {0} ({1})', 'DX active until {0} ({1})'),
    'active_open':  ('DX aktiv ({0})', 'DX active ({0})'),
    'port':         ('Port {0}', 'port {0}'),
    'ports':        ('Ports {0}', 'ports {0}'),
    'off':          ('DX-Modus aus', 'DX mode off'),
    'na':           ('DX-Modus nicht verfuegbar', 'DX mode not available'),
    'was_active':   ('Hinweis: Der DX-Modus war beim letzten Ende von PoPT aktiv (seit {0}). '
                     'Er wird nach einem Neustart nicht wieder eingeschaltet.',
                     'Note: the DX mode was active when PoPT ended last time (since {0}). '
                     'It is not switched on again after a restart.'),
    'started':      ('DX-Modus an: {0}, Ende spaetestens {1}', 'DX mode on: {0}, ends at {1} at the latest'),
    'started_open': ('DX-Modus an: {0}, ohne Hoechstdauer', 'DX mode on: {0}, without maximum time'),
    'no_port':      ('Kein Funk-Port gewaehlt.', 'No radio port chosen.'),
    'not_started':  ('DX-Modus nicht gestartet (kein Funk-Port).', 'DX mode not started (no radio port).'),
    'stopped':      ('DX-Modus beendet.', 'DX mode ended.'),
    'not_active':   ('DX-Modus war nicht aktiv.', 'DX mode was not active.'),
    'failed':       ('DX-Modus: Fehler, siehe Log.', 'DX mode: error, see the log.'),
    'by_hand':      ('von Hand', 'by hand'),
    'by_alarm':     ('DX-Alarm', 'DX alarm'),
    'by_rule':      ('Regel', 'rule'),
    'by_cli':       ('CLI', 'CLI'),
    'by_other':     ('{0}', '{0}'),
    'no_radio':     ('kein Funk', 'no radio'),
}

MAX_MIN_DEFAULT = 120       # X7
MAX_MIN_LIMIT   = 24 * 60


def gui_lang() -> int:
    try:
        from cfg.popt_config import POPT_CFG
        return int(POPT_CFG.get_guiCFG_language())
    except Exception as ex:
        logger.debug(f"DX mode view: GUI language: {ex!r}")
        return 1


def _col(lang) -> int:
    try:
        return 0 if int(lang) == 0 else 1
    except (TypeError, ValueError):
        return 1


def t(key, lang, *args) -> str:
    text = TXT.get(key, (key, key))[_col(lang)]
    return text.format(*args) if args else text


def get_dx(port_handler):
    """ the DX mode core or None (no core, old core, error) """
    fnc = getattr(port_handler, 'get_dx_mode', None)
    if not callable(fnc):
        return None
    try:
        return fnc()
    except Exception as ex:
        logger.debug(f"DX mode view: core not reachable: {ex!r}")
        return None


def _status(dx) -> dict:
    fnc = getattr(dx, 'status', None)
    if not callable(fnc):
        return {}
    try:
        st = fnc()
    except Exception as ex:
        logger.debug(f"DX mode view: status: {ex!r}")
        return {}
    return st if isinstance(st, dict) else {}


def is_active(dx) -> bool:
    return bool(_status(dx).get('ports'))


def _ports_text(ports, lang) -> str:
    ports = [str(p) for p in ports]
    return t('port' if len(ports) == 1 else 'ports', lang, ', '.join(ports))


def _hhmm(ts) -> str:
    return time.strftime('%H:%M', time.localtime(ts))


def _end(st):
    """ the earlier of maximum time and tail after the DX alarm (0 = open) """
    ends = [x for x in (st.get('until') or 0, st.get('tail_until') or 0) if x]
    return min(ends) if ends else 0


def status_line(dx, lang=None) -> str:
    """ alarm bar of the main window: '' = off (or no core), else 'DX bis 23:45' (<= 20 chars) """
    st = _status(dx)
    if not st.get('ports'):
        return ''
    lang = gui_lang() if lang is None else lang
    end = _end(st)
    return t('short_until', lang, _hhmm(end)) if end else t('short_open', lang)


def status_tip(dx, lang=None, clock=time.time) -> str:
    """ tooltip of the alarm bar: ports, since, by whom, time left """
    st = _status(dx)
    ports = st.get('ports') or []
    if not ports:
        return ''
    lang = gui_lang() if lang is None else lang
    since = _hhmm(st['since']) if st.get('since') else '-'
    end = _end(st)
    if end:
        left = max(0, int((end - clock()) // 60))
        return t('tip', lang, _ports_text(ports, lang), since, by_text(st.get('by'), lang), left)
    return t('tip_open', lang, _ports_text(ports, lang), since, by_text(st.get('by'), lang))


def stop_from_gui(dx) -> bool:
    """ end button of the alarm bar: stop by hand; never raises """
    if dx is None:
        return False
    try:
        return bool(dx.stop(by='hand', reason='gui'))
    except Exception as ex:
        logger.error(f"DX mode view: stop failed: {ex!r}")
        return False


def status_long(dx, lang) -> str:
    """ '' when off or no core, else 'DX aktiv bis hh:mm (Port n)' - for the DX mode window """
    st = _status(dx)
    ports = st.get('ports') or []
    if not ports:
        return ''
    end = _end(st)
    if end:
        return t('active_until', lang, _hhmm(end), _ports_text(ports, lang))
    return t('active_open', lang, _ports_text(ports, lang))


def by_text(by, lang) -> str:
    by = str(by or '')
    if by == 'hand':
        return t('by_hand', lang)
    if by == 'dx_alarm':
        return t('by_alarm', lang)
    if by.startswith('rule:'):
        return t('by_rule', lang) + ' ' + by[5:]
    if by.startswith('cli:'):
        return t('by_cli', lang) + ' ' + by[4:]
    return t('by_other', lang, by)


def hint_line(dx, lang) -> str:
    """ X8: the mode was on when PoPT ended; it is not switched on again, only this hint """
    since = getattr(dx, 'was_active', 0) if dx is not None else 0
    try:
        since = float(since or 0)
    except (TypeError, ValueError):
        return ''
    if not since or is_active(dx):
        return ''
    return t('was_active', lang, time.strftime('%d.%m. %H:%M', time.localtime(since)))


def ack_hint(dx) -> bool:
    """ the hint was shown: acknowledge it in the core (dx.ack_was_active, DEV-Core b761daf2) """
    fnc = getattr(dx, 'ack_was_active', None)
    if not callable(fnc):
        return False
    try:
        fnc()
    except Exception as ex:
        logger.debug(f"DX mode view: ack hint: {ex!r}")
        return False
    return True


def max_min_of(dx) -> int:
    fnc = getattr(dx, 'cfg', None)
    try:
        value = int((fnc() if callable(fnc) else {}).get('max_min', MAX_MIN_DEFAULT))
    except Exception as ex:
        logger.debug(f"DX mode view: cfg: {ex!r}")
        return MAX_MIN_DEFAULT
    return value if 0 <= value <= MAX_MIN_LIMIT else MAX_MIN_DEFAULT


def start(dx, ports, max_min, lang):
    """ start by hand -> (ok, text). max_min 0 = without maximum time """
    if dx is None:
        return False, t('na', lang)
    ports = sorted({int(p) for p in ports or []})
    if not ports:
        return False, t('no_port', lang)
    try:
        max_min = max(0, min(MAX_MIN_LIMIT, int(max_min)))
    except (TypeError, ValueError):
        max_min = MAX_MIN_DEFAULT
    try:
        ok = bool(dx.start(ports, by='hand', max_min=max_min))
    except Exception as ex:
        logger.error(f"DX mode view: start failed: {ex!r}")
        return False, t('failed', lang)
    if not ok:
        return False, t('not_started', lang)
    st = _status(dx)
    until = st.get('until') or 0
    pt = _ports_text(st.get('ports') or ports, lang)
    return True, (t('started', lang, pt, _hhmm(until)) if until else t('started_open', lang, pt))


def stop(dx, lang):
    if dx is None:
        return False, t('na', lang)
    ok = stop_from_gui(dx)
    return ok, t('stopped' if ok else 'not_active', lang)


def _is_radio(port_cfg) -> bool:
    """ X2: only radio ports (DEV-Config 'port kind'); without it the core decides at start """
    try:
        from cfg.port_kind import port_kind
    except ImportError:
        return True
    try:
        return port_kind(port_cfg) == 'radio'
    except Exception as ex:
        logger.debug(f"DX mode view: port kind: {ex!r}")
        return False


def radio_ports(port_ids, cfg_of):
    """ [(port_id, name, is_radio)] for the port list of the window """
    res = []
    for port_id in sorted(port_ids or []):
        try:
            cfg = cfg_of(port_id) or {}
        except Exception as ex:
            logger.debug(f"DX mode view: port {port_id}: {ex!r}")
            cfg = {}
        name = str(cfg.get('parm_PortName', '') or '').strip()
        res.append((port_id, name, _is_radio(cfg)))
    return res


# ====================================================================== B8: automatic start (gap audit R42)
try:
    from cfg.dx_mode_cfg import AUTO_REASONS, AUTO_REASONS_DEFAULT
except ImportError:         # older cfg: the reasons of X-H written out
    AUTO_REASONS, AUTO_REASONS_DEFAULT = ('new', 'back', 'rare', 'dx', 'unknown', 'list'), ('dx',)


def _cfg(dx) -> dict:
    fnc = getattr(dx, 'cfg', None)
    try:
        got = fnc() if callable(fnc) else {}
    except Exception as ex:
        logger.debug(f"DX mode view: cfg: {ex!r}")
        return {}
    return got if isinstance(got, dict) else {}


def auto_state(dx):
    """ (can_set, on, reasons): can_set False without a core or with a core before 5acf2401 (no set_cfg): the
    switch is shown greyed. reasons in the order of AUTO_REASONS; none valid = the default ['dx'], like the core """
    cfg = _cfg(dx)
    raw = cfg.get('auto_reasons')
    raw = [raw] if isinstance(raw, str) else raw
    try:
        got = {str(r).strip().lower() for r in raw or ()}
    except TypeError:
        got = set()
    reasons = [r for r in AUTO_REASONS if r in got] or list(AUTO_REASONS_DEFAULT)
    can_set = dx is not None and callable(getattr(dx, 'set_cfg', None))
    return can_set, bool(cfg.get('auto_on_dx_alarm')), reasons


def set_auto(dx, on, reasons):
    """ switch the automatic start and its reasons -> (ok, key of STR_TABLE_AUTOMATION). At least one reason:
    an empty choice is refused (the core would fall back to 'dx' silently). by='GUI' for the core log. """
    if dx is None or not callable(getattr(dx, 'set_cfg', None)):
        return False, 'dx_auto_na'
    reasons = [r for r in AUTO_REASONS if r in set(reasons or ())]
    if not reasons:
        return False, 'dx_auto_no_reason'
    try:
        after = dx.set_cfg({'auto_on_dx_alarm': bool(on), 'auto_reasons': reasons}, by='GUI')
    except Exception as ex:
        logger.error(f"DX mode view: automatic start not set: {ex!r}")
        return False, 'dx_auto_failed'
    after = after if isinstance(after, dict) else {}
    if bool(after.get('auto_on_dx_alarm')) != bool(on):
        return False, 'dx_auto_failed'                  # not stored (the core logged why)
    return True, 'dx_auto_is_on' if on else 'dx_auto_is_off'

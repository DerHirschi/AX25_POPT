"""
Config section 'notify' in POPT_CFG: the notification interface (Headless S2,
planung/HEADLESS/PLAN_HEADLESS.md §3.5, user decision H11: one interface, Telegram first,
MQTT optional and off by default). Tk-free, standard library only.

    {
      'version':    1,
      'enabled':    False,        # master switch, off by default
      'window_s':   60,           # same event within the window -> one summary with the count
      'held_every_min': 60,       # B7: held mails ('bbs_held') at most once in this many minutes
      'details':    False,        # privacy: by default no foreign calls, no QSO/mail text
      'categories': {name: bool}, # which events are sent (CATEGORIES)
      'targets':    {name: {'enabled': bool, ...}},   # 'log'; 'telegram', 'pr_mail', 'popup' when set up
      'status_report': {'enabled': False, 'topic': 'POPTST', 'note': '', 'dist': '', 'interval': 'monthly'},   # monthly bulletin (PRIO 54)
    }

'status_report' does not depend on the master switch: it is its own feature (core/notify/status_report.py).

Per target 'details' and 'categories' may be set, too; missing = the global value.
Unknown keys are kept; invalid values fall back to the default.
Secrets of targets (e.g. a bot token) use key names that cfg/cfg_transfer.py treats as
secret ('token'): never exported without --with-secrets.
"""
import copy
import re

NOTIFY_CFG_VERSION = 1

# name: default on/off. Texts: core/notify/texts.py
CATEGORIES = {
    'sysop_bell': True,     # //BELL of a connected station
    'pms_mail':   True,     # new personal mail in the PMS/BBS
    'pms_fwd':    False,    # PMS forward activity
    'aprs_mail':  True,     # APRS message to the station
    # station alarm of the MH list (R41 S3/D7, core/station_alarm via ax25MHList); replaces 'dx_alarm', whose
    # switch is taken over on load (_categories)
    'station_alarm': False,
    'tracer':     False,    # APRS tracer alarm
    'port_down':  True,     # a port stopped / did not start
    'port_up':    True,     # a port runs again after port_down
    'security':   True,     # security alert (core/security)
    'station':    True,     # PoPT started / stopped
    'dx_mode':    False,    # DX mode switched on / off (core/dx_mode.py)
    # L18 (gap audit R42 part 2, STATISTIK>CONFIG-18): no database, MySQL driver missing, history cut, database
    # lost while running (core/statistics/db_provider, DEV-Core L2); on by default: data is lost
    'database':   True,
    # O2 (DEV-Security): own call heard from a foreign way; off by default (the Security Center always lists it)
    'own_call_suspect': False,  # suspect: our exact call comes in over a foreign way
    'own_call_check':   False,  # check: our base call with a foreign SSID
    # PRIO 109 (b, DEV-FileTransfer): an upload waits in the quarantine of the file area (FS PUT); only comes while
    # ft_cfg share_upload_enabled is on. On by default: without it the upload stays unnoticed
    'ft_upload':  True,
    # R72 PRIO 110 (DEV-FileTransfer): a user with the right pacsat_tx put a file into the PACSAT broadcast (FS
    # PACSAT); on by default: it goes on the air without a check before
    'pacsat_user': True,
    # PRIO 163 (DEV-BBS, KOORDINATION>BBS-212): a bulletin rubric no theme takes (once per rubric); on by default:
    # the sysop is to give it a theme
    'bbs_theme':  True,
    # B7 (LUECKEN_AUDIT_GESAMT, N123 F3): new held mails wait for the sysop (BOX LH, GUI Hold); at most once in
    # 'held_every_min' minutes (default 60, bbs_main._held_notify); off by default
    'bbs_held':   False,
}

WINDOW_RANGE = (5, 3600)
HELD_EVERY_RANGE = (5, 1440)    # B7 (KOORDINATION): minutes between two 'bbs_held' notices, default 60
HELD_EVERY_DEFAULT = 60

# Telegram target (core/notify/telegram.py): limits of the settings tab and the schema (cfg/schema/notify.py)
TELEGRAM_MAX_CHATS = 20                         # chat ids of one bot
CHAT_ID_RANGE = (-(10 ** 15), 10 ** 15)         # Telegram ids fit into 52 bits; groups are negative
TOKEN_MAX_LEN = 80

# PR mail target (core/notify/bbs_mail.py): receiver calls with SSID, local only
CALL_MAX_LEN = 9
CALLS_MAX = 5                   # receivers of one PR mail ('call': 'MD1ABC, MD2XYZ')
CALLS_FIELD_MAX = CALLS_MAX * (CALL_MAX_LEN + 2)

# Monthly status report (core/notify/status_report.py): bulletin category (To field) and sysop note
REPORT_TOPIC_DEFAULT = 'POPTST'
REPORT_TOPIC_MAX = 6            # FBB limit of a bulletin category
REPORT_NOTE_MAX = 400           # characters; the report shows at most 5 lines
REPORT_INTERVALS = ('monthly', 'weekly')   # PRIO 129 e: monthly by default
REPORT_DIST_MAX = 6             # distributor of the bulletin (@ field); '' = this BBS only


def _default_targets() -> dict:
    return {
        'log': {'enabled': True, 'details': True},     # own log: details on (IPs masked in the line)
    }


def getNew_notify_cfg() -> dict:
    return {
        'version':    NOTIFY_CFG_VERSION,
        'enabled':    False,
        'window_s':   60,
        'held_every_min': HELD_EVERY_DEFAULT,
        'details':    False,
        'categories': dict(CATEGORIES),
        'targets':    _default_targets(),
        'status_report': normalize_report_cfg(None),
    }


def _bool(value, default):
    return value if isinstance(value, bool) else default


def _int(value, default, lo, hi):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return value if lo <= value <= hi else default


# old category -> new one (the switch of the old one is taken over once, then the old name is gone)
RENAMED_CATEGORIES = {'dx_alarm': 'station_alarm'}     # R41 D7 (DEV-Core, CORE>CONFIG-16)


def _categories(value, defaults) -> dict:
    ret = dict(defaults)
    if isinstance(value, dict):
        for old, new in RENAMED_CATEGORIES.items():
            if new not in value and isinstance(value.get(old), bool):
                ret[new] = value[old]
        for name, on in value.items():
            if name in CATEGORIES and isinstance(on, bool):
                ret[name] = on
    return ret


def clean_topic(topic) -> str:
    """ Bulletin category: A-Z/0-9, at most REPORT_TOPIC_MAX; '' when not valid """
    topic = str(topic or '').strip().upper()
    if not topic or len(topic) > REPORT_TOPIC_MAX or not topic.isalnum() or not topic.isascii():
        return ''
    return topic


def clean_dist(dist) -> str:
    """ Distributor: A-Z/0-9/'#', at most REPORT_DIST_MAX; '' for empty or not valid (= local only) """
    dist = str(dist or '').strip().upper()
    if (not dist or len(dist) > REPORT_DIST_MAX or not dist.isascii()
            or not all(ch.isalnum() or ch == '#' for ch in dist)):
        return ''
    return dist


def normalize_report_cfg(value) -> dict:
    """ 'status_report': off by default; invalid values fall back to the default """
    value = value if isinstance(value, dict) else {}
    note = value.get('note', '')
    return {
        'enabled': value.get('enabled') is True,
        'topic':   clean_topic(value.get('topic', REPORT_TOPIC_DEFAULT)) or REPORT_TOPIC_DEFAULT,
        'note':    note[:REPORT_NOTE_MAX] if isinstance(note, str) else '',
        'dist':    clean_dist(value.get('dist')) if isinstance(value.get('dist'), str) else '',
        'interval': value.get('interval') if value.get('interval') in REPORT_INTERVALS else REPORT_INTERVALS[0],
    }


def normalize_notify_cfg(cfg) -> dict:
    """ Returns a valid copy; unknown keys are kept """
    base = getNew_notify_cfg()
    if not isinstance(cfg, dict):
        return base
    ret = copy.deepcopy(cfg)
    ret['version']    = NOTIFY_CFG_VERSION
    ret['enabled']    = _bool(cfg.get('enabled'), base['enabled'])
    ret['window_s']   = _int(cfg.get('window_s'), base['window_s'], *WINDOW_RANGE)
    ret['held_every_min'] = _int(cfg.get('held_every_min'), base['held_every_min'], *HELD_EVERY_RANGE)
    ret['details']    = _bool(cfg.get('details'), base['details'])
    ret['categories'] = _categories(cfg.get('categories'), base['categories'])
    targets = cfg.get('targets')
    targets = copy.deepcopy(targets) if isinstance(targets, dict) else {}
    for name, default in _default_targets().items():
        targets.setdefault(name, copy.deepcopy(default))
    for name, tcfg in list(targets.items()):
        if not isinstance(name, str) or not isinstance(tcfg, dict):
            del targets[name]
            continue
        tcfg['enabled'] = _bool(tcfg.get('enabled'), False)
        if 'details' in tcfg and not isinstance(tcfg['details'], bool):
            del tcfg['details']
        if 'categories' in tcfg:
            if isinstance(tcfg['categories'], dict):
                tcfg['categories'] = _categories(tcfg['categories'], ret['categories'])
            else:
                del tcfg['categories']
    ret['targets'] = targets
    ret['status_report'] = normalize_report_cfg(cfg.get('status_report'))
    return ret


def target_wants(cfg: dict, target: str, category: str) -> bool:
    """ Is category sent to target? (normalized cfg) """
    tcfg = cfg.get('targets', {}).get(target, {})
    cats = tcfg.get('categories') or cfg.get('categories', {})
    return bool(tcfg.get('enabled')) and bool(cats.get(category, False))


def target_details(cfg: dict, target: str) -> bool:
    tcfg = cfg.get('targets', {}).get(target, {})
    return bool(tcfg.get('details', cfg.get('details', False)))


# ---------------------------------------------------------------- checks of the settings page and the targets
TOKEN_RE = re.compile(r'^\d{3,15}:[A-Za-z0-9_-]{30,64}\Z')     # Telegram bot token (core/notify/telegram.py)


def valid_token(token) -> bool:
    return isinstance(token, str) and bool(TOKEN_RE.match(token))


def split_calls(text) -> list:
    """ 'md1abc, MD2XYZ md1abc' -> ['MD1ABC', 'MD2XYZ'] (upper case, order kept, no doubles) """
    out = []
    for part in re.split(r'[,;\s]+', str(text or '').upper()):
        if part and part not in out:
            out.append(part)
    return out


def valid_call(call: str) -> bool:
    from fnc.ax25_fnc import validate_ax25Call
    try:
        return bool(validate_ax25Call(str(call or '').upper()))
    except (ValueError, TypeError):
        return False


def sysop_of(bbs_cfg) -> str:
    """ the sysop call of the BBS settings (receiver of the PR mail target without own call), '' without one """
    return str((bbs_cfg or {}).get('sysop', '') or '').strip().upper() if isinstance(bbs_cfg, dict) else ''

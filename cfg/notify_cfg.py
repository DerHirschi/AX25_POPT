"""
Config section 'notify' in POPT_CFG: the notification interface (Headless S2,
planung/HEADLESS/PLAN_HEADLESS.md §3.5, user decision H11: one interface, Telegram first,
MQTT optional and off by default). Tk-free, standard library only.

    {
      'version':    1,
      'enabled':    False,        # master switch, off by default
      'window_s':   60,           # same event within the window -> one summary with the count
      'details':    False,        # privacy: by default no foreign calls, no QSO/mail text
      'categories': {name: bool}, # which events are sent (CATEGORIES)
      'targets':    {name: {'enabled': bool, ...}},   # 'log'; 'telegram', 'pr_mail', 'popup' when set up
    }

Per target 'details' and 'categories' may be set, too; missing = the global value.
Unknown keys are kept; invalid values fall back to the default.
Secrets of targets (e.g. a bot token) use key names that cfg/cfg_transfer.py treats as
secret ('token'): never exported without --with-secrets.
"""
import copy

NOTIFY_CFG_VERSION = 1

# name: default on/off. Texts: core/notify/texts.py
CATEGORIES = {
    'sysop_bell': True,     # //BELL of a connected station
    'pms_mail':   True,     # new personal mail in the PMS/BBS
    'pms_fwd':    False,    # PMS forward activity
    'aprs_mail':  True,     # APRS message to the station
    'dx_alarm':   False,    # DX alarm (MH)
    'tracer':     False,    # APRS tracer alarm
    'port_down':  True,     # a port stopped / did not start
    'port_up':    True,     # a port runs again after port_down
    'security':   True,     # security alert (core/security)
    'station':    True,     # PoPT started / stopped
}

WINDOW_RANGE = (5, 3600)

# Telegram target (core/notify/telegram.py): limits of the settings tab and the schema (cfg/schema/notify.py)
TELEGRAM_MAX_CHATS = 20                         # chat ids of one bot
CHAT_ID_RANGE = (-(10 ** 15), 10 ** 15)         # Telegram ids fit into 52 bits; groups are negative
TOKEN_MAX_LEN = 80

# PR mail target (core/notify/bbs_mail.py): receiver call with SSID
CALL_MAX_LEN = 9


def _default_targets() -> dict:
    return {
        'log': {'enabled': True, 'details': True},     # own log: details on (IPs masked in the line)
    }


def getNew_notify_cfg() -> dict:
    return {
        'version':    NOTIFY_CFG_VERSION,
        'enabled':    False,
        'window_s':   60,
        'details':    False,
        'categories': dict(CATEGORIES),
        'targets':    _default_targets(),
    }


def _bool(value, default):
    return value if isinstance(value, bool) else default


def _int(value, default, lo, hi):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return value if lo <= value <= hi else default


def _categories(value, defaults) -> dict:
    ret = dict(defaults)
    if isinstance(value, dict):
        for name, on in value.items():
            if name in CATEGORIES and isinstance(on, bool):
                ret[name] = on
    return ret


def normalize_notify_cfg(cfg) -> dict:
    """ Returns a valid copy; unknown keys are kept """
    base = getNew_notify_cfg()
    if not isinstance(cfg, dict):
        return base
    ret = copy.deepcopy(cfg)
    ret['version']    = NOTIFY_CFG_VERSION
    ret['enabled']    = _bool(cfg.get('enabled'), base['enabled'])
    ret['window_s']   = _int(cfg.get('window_s'), base['window_s'], *WINDOW_RANGE)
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
    return ret


def target_wants(cfg: dict, target: str, category: str) -> bool:
    """ Is category sent to target? (normalized cfg) """
    tcfg = cfg.get('targets', {}).get(target, {})
    cats = tcfg.get('categories') or cfg.get('categories', {})
    return bool(tcfg.get('enabled')) and bool(cats.get(category, False))


def target_details(cfg: dict, target: str) -> bool:
    tcfg = cfg.get('targets', {}).get(target, {})
    return bool(tcfg.get('details', cfg.get('details', False)))

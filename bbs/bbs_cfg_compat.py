"""
K1 (bbs_forward.md 3.23, MUSS, user 28.12. KOORDINATION>BBS-198/199): kept settings stay valid.

A new key that a kept config lacks counts as its OLD value ("as before"), even when the factory value of a new
installation differs. New installations and newly added partners get the factory value WRITTEN, so a missing key
always means "older config". The new keys are therefore never in getNew_BBS_FWD_cfg / getNew_BBS_cfg (the loader
fills those into every kept record): they are listed here once, and only these helpers read or write them.

    new_key(cfg, key)            -> the value of key in cfg, or its old value when it is missing or not allowed
    factory_new_partner(entry)   -> entry with the factory value of every new partner key written (a new partner)
    factory_new_install(pms_cfg) -> pms_cfg with the factory value of every new box key written (a new install)
"""

# key -> scope ('partner': fwd_bbs_cfg.<call>, 'box': bbs_main), old value, factory value, allowed values, stage
NEW_KEYS = {
    'wp_out':          dict(scope='partner', old='off', factory='off', values=('off', 'on', 'auto'), stage='T1'),
    'wp_out_interval': dict(scope='partner', old='daily', factory='daily', values=('daily', 'weekly'), stage='T1'),
}


def new_key(cfg, key: str, old=None):
    """ the value of a K1 key; missing (older config) or not allowed -> the old value """
    spec = NEW_KEYS[key]
    fallback = spec['old'] if old is None else old
    if not isinstance(cfg, dict) or key not in cfg:
        return fallback
    value = cfg.get(key)
    return value if value in spec['values'] else fallback


def _factory(target: dict, scope: str) -> dict:
    for key, spec in NEW_KEYS.items():
        if spec['scope'] == scope:
            target[key] = spec['factory']
    return target


def factory_new_partner(entry: dict) -> dict:
    """ a partner added now (GUI, console): every new partner key written with its factory value """
    return _factory(entry, 'partner')


def factory_new_install(pms_cfg: dict) -> dict:
    """ a new installation: every new box key written with its factory value (partners: factory_new_partner) """
    return _factory(pms_cfg, 'box')


def missing_keys(cfg: dict, scope: str = 'partner') -> list:
    """ the new keys this record lacks (an older config) - for the sysop note of a later stage """
    return sorted(k for k, spec in NEW_KEYS.items() if spec['scope'] == scope and k not in (cfg or {}))

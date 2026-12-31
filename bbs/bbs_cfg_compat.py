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

# key -> scope ('partner': fwd_bbs_cfg.<call>, 'box': bbs_main), old value, factory value, allowed values (a tuple,
# or 'window' = a call window of block A, bbs_fwd_window.norm), stage; write_new=False: not written for a new partner
# either - the key is set by one action only (PRIO 158: 'take over' of a reachability suggestion, SECURITY>BBS-98)
NEW_KEYS = {
    'wp_out':          dict(scope='partner', old='off', factory='off', values=('off', 'on', 'auto'), stage='T1'),
    'wp_out_interval': dict(scope='partner', old='daily', factory='daily', values=('daily', 'weekly'), stage='T1'),
    # PRIO 154 T2 (bbs_forward.md 3.26, N-154-3): PN back route - a kept partner keeps its route choice exactly
    'pn_back_route':   dict(scope='partner', old=False, factory=True, values=(False, True), stage='T2'),
    'reach_probe':     dict(scope='partner', old=False, factory=False, values=(False, True), stage='P158',
                            write_new=False),
    'reach_window':    dict(scope='partner', old=None, factory=None, values='window', stage='P158', write_new=False),
    # PRIO 154 T3 (bbs_forward.md 3.8.1, N-154-5): one automatic reroute after a refusal - new on, kept off
    'fwd_auto_reroute': dict(scope='box', old=False, factory=True, values=(False, True), stage='T3'),
    # PRIO 153 T4 (bbs_netx.md 3.11.2/3.11.3): WP server new on, kept off; asking automatically off for every partner
    'wp_server':       dict(scope='box', old=False, factory=True, values=(False, True), stage='T4'),
    'wp_ask_auto':     dict(scope='partner', old=False, factory=False, values=(False, True), stage='T4'),
    # R83 P120 F5 (KOORDINATION>BBS-591): WP queries at all (button and automatic) - kept and new off, fail closed
    'wp_ask':          dict(scope='box', old=False, factory=False, values=(False, True), stage='R83'),
    'wp_ask_gap_h':    dict(scope='partner', old=6, factory=6, values='hours', stage='T4'),
    # PRIO 163 (KOORDINATION>BBS-212 F4): a new installation gets the factory themes, a kept box none (its button)
    'bl_themes':       dict(scope='box', old=None, factory='themes', values='themes', stage='P163'),
    # A7 3.8.3 b (bbs_forward.md): the no-route reaction - reroute off (kept and new), a block 30 days
    'noroute_reroute': dict(scope='box', old=False, factory=False, values=(False, True), stage='A7'),
    'noroute_block_days': dict(scope='box', old=30, factory=30, values=tuple(range(1, 366)), stage='A7'),
    # NETX (bbs_netx.md 3.2, 6.4, R82 KOORDINATION>BBS-255): per partner, every switch off (kept and new)
    'netx':            dict(scope='partner', old=False, factory=False, values=(False, True), stage='R82'),
    'netx_routes':     dict(scope='partner', old=False, factory=False, values=(False, True), stage='R82'),
    'netx_links':      dict(scope='partner', old=False, factory=False, values=(False, True), stage='R82'),
    'netx_udb':        dict(scope='partner', old=False, factory=False, values=(False, True), stage='R82'),
    # R83 (user 31.12., KOORDINATION>BBS-302): 'daily' beside weekly / monthly, factory stays weekly. An older core
    # reads 'daily' as not allowed -> its old value weekly (new_key), so a new config never stops an old box
    'netx_interval':   dict(scope='partner', old='weekly', factory='weekly', values=('daily', 'weekly', 'monthly'),
                            stage='R82'),
    # 3.2.1: the change update new and kept on (user decision); quiet time 10-240 min; IP links never by default
    'netx_change_update': dict(scope='box', old=True, factory=True, values=(False, True), stage='R82'),
    'netx_change_quiet_min': dict(scope='box', old=30, factory=30, values=tuple(range(10, 241)), stage='R82'),
    'netx_tell_ip_links': dict(scope='box', old=False, factory=False, values=(False, True), stage='R82'),
    # 3.6 (R83 A6): the NETX automatic mode - 0 off, 1 suggest (B11/B12, weekly PN); kept and new off
    'route_auto':      dict(scope='box', old=0, factory=0, values=(0, 1, 2), stage='R83'),
    # PRIO 185 G (bbs_forward.md 3.16.1): AutoPath from PN ways only, at most 90 days old (G-F1) - kept and new on
    'pn_auto_path_pn_only': dict(scope='box', old=True, factory=True, values=(False, True), stage='P185'),
    'pn_auto_path_days': dict(scope='box', old=90, factory=90, values=tuple(range(1, 3651)), stage='P185'),
}
NETX_KINDS = ('routes', 'links', 'udb')


def netx_on(pcfg, kind: str) -> bool:
    """ bbs_netx.md 3.2: NETX of this kind with this partner (the partner switch and the kind both on) """
    return kind in NETX_KINDS and new_key(pcfg, 'netx') is True and new_key(pcfg, f'netx_{kind}') is True
WINDOW = 'window'
HOURS = 'hours'             # values: an int 1..168 (not a bool), else the old value
THEMES = 'themes'           # values: bbs_themes.norm; factory: bbs_themes.factory()


def new_key(cfg, key: str, old=None):
    """ the value of a K1 key; missing (older config) or not allowed -> the old value """
    spec = NEW_KEYS[key]
    fallback = spec['old'] if old is None else old
    if not isinstance(cfg, dict) or key not in cfg:
        return fallback
    value = cfg.get(key)
    if spec['values'] == THEMES:
        from bbs import bbs_themes
        themes, err = bbs_themes.norm(value)
        return fallback if err else themes
    if spec['values'] == HOURS:
        ok = isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 168
        return value if ok else fallback
    if spec['values'] == WINDOW:
        if not isinstance(value, dict):
            return fallback
        from bbs import bbs_fwd_window
        win, err = bbs_fwd_window.norm(value)
        return fallback if err else win
    if isinstance(value, bool) != isinstance(spec['old'], bool):
        return fallback                         # 1 is not True, 'on' is not a bool
    return value if value in spec['values'] else fallback


def _factory(target: dict, scope: str) -> dict:
    for key, spec in NEW_KEYS.items():
        if spec['scope'] == scope and spec.get('write_new', True):
            if spec['factory'] == THEMES:
                from bbs import bbs_themes
                target[key] = bbs_themes.factory()
            else:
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

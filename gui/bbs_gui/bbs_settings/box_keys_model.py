"""
The dialog 'Exchange / reroute ...' (KOORDINATION>BBS-262 b): the box keys of bbs/bbs_cfg_compat.NEW_KEYS that had no
place in the GUI. Pure (no Tk, no core state); the dialog saves over bbs.cfg_apply on the stored config (like the
themes dialog), where net_admin asks a step-up when a sharing switch goes on.

    WP server       wp_server               answer WP requests (bbs_netx.md 3.11.3)
                    wp_ask                  send WP queries at all (3.11.2, R83 F5: off, fail closed)
    Reroute         fwd_auto_reroute        one automatic reroute after a refusal (bbs_forward.md 3.8.1)
                    noroute_reroute         on a no-route answer reroute instead of Hold (3.8.3 b)
                    noroute_block_days      how long such a partner stays blocked for that recipient (1-365)
    AutoPath        pn_auto_path_pn_only    learn PN ways only (bbs_forward.md 3.16.1, PRIO 185 G)
                    pn_auto_path_days       at most this many days old (1-3650)
    NETX            netx_change_update      the change update to the partners (bbs_netx.md 3.2.1)
                    netx_change_quiet_min   its quiet time (10-240 min)
                    netx_tell_ip_links      name links over IP (the medium only, never an address)
                    route_auto              the NETX automatic mode (bbs_netx.md 3.6): a choice, not a number
"""
from gui.bbs_gui.bbs_settings import k1_form

GROUPS = (('bbs_bk_grp_wp', ('wp_server', 'wp_ask')),
          ('bbs_bk_grp_reroute', ('fwd_auto_reroute', 'noroute_reroute', 'noroute_block_days')),
          ('bbs_bk_grp_autopath', ('pn_auto_path_pn_only', 'pn_auto_path_days')),
          ('bbs_bk_grp_netx', ('netx_change_update', 'netx_change_quiet_min', 'netx_tell_ip_links', 'route_auto')))
KEYS = tuple(key for _group, keys in GROUPS for key in keys)
# value i -> text key [i] (R83 A6); 2 = stage 2 'apply with limits' (bbs_netx.md 3.6.2): asks first (ASK_FIRST)
CHOICES = {'route_auto': ('bbs_bk_route_auto_0', 'bbs_bk_route_auto_1', 'bbs_bk_route_auto_2')}
ASK_FIRST = {('route_auto', 2): 'bbs_bk_route_auto_warn'}
NUMBERS = tuple(key for key in KEYS if k1_form.is_number(key) and key not in CHOICES)


def label_key(key: str) -> str:
    return f'bbs_bk_{key}'


def tip_key(key: str) -> str:
    return f'bbs_bk_tip_{key}'


def form_from_cfg(pms_cfg) -> dict:
    return k1_form.form_of(pms_cfg, KEYS)


def form_from_widgets(values: dict) -> dict:
    """ the texts of the number fields as ints (a text that is none stays None: an error at the field); a choice
        comes as its index """
    return {key: k1_form.parse(key, value) for key, value in (values or {}).items() if key in KEYS}


def choice_index(key: str, value) -> int:
    """ the entry of a choice field for a stored value (an unknown one: the first, off) """
    n = len(CHOICES[key])
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < n else 0


def check_form(form) -> list:
    return k1_form.errors(form, KEYS)


def apply_form(pms_cfg: dict, form) -> list:
    """ the changed, allowed values into pms_cfg (the stored config copy the dialog saves) -> the keys written """
    return k1_form.apply(pms_cfg, form, KEYS)

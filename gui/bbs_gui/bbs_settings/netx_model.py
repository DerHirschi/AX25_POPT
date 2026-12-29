"""
NETX T1 GUI model (bbs_netx.md 3.9.4, KOORDINATION>BBS-201): the settings of the window 'NETX exchange' for one
forward partner. Pure (no Tk, no core state). WP out, WP asking (bbs_netx.md 3.11.2: wp_ask_auto, wp_ask_gap_h,
'for all partners') and the NETX switches of 3.2 (netx, netx_routes, netx_links, netx_interval; KOORDINATION>BBS-262
a). netx_udb stays hidden while the kind udb is not built (bbs.netx_set refuses it too).

K1 (bbs_forward.md 3.23): a partner that lacks a key shows its old value; OK writes a key only when the sysop
changed its value (an untouched older partner keeps "missing" = "as before").
"""
from bbs.bbs_cfg_compat import NEW_KEYS
from gui.bbs_gui.bbs_settings import k1_form

WP_KEYS = ('wp_out', 'wp_out_interval', 'wp_ask_auto', 'wp_ask_gap_h')
NETX_KEYS = ('netx', 'netx_routes', 'netx_links', 'netx_interval')
KEYS = WP_KEYS + NETX_KEYS
NETX_SUB = ('netx_routes', 'netx_links', 'netx_interval')      # active only while netx is on
WP_MODES = NEW_KEYS['wp_out']['values']                 # off / on / auto
WP_INTERVALS = NEW_KEYS['wp_out_interval']['values']    # daily / weekly
NETX_INTERVALS = NEW_KEYS['netx_interval']['values']    # weekly / monthly
GAP_LOW, GAP_HIGH = k1_form.bounds('wp_ask_gap_h')


def form_from_entry(entry) -> dict:
    return k1_form.form_of(entry, KEYS)


def check_form(form) -> list:
    """ [(key, error text key, value)] - OK writes nothing while there is one """
    return k1_form.errors(form, KEYS)


def apply_form(entry: dict, form: dict) -> list:
    """ writes the changed, allowed values into entry; -> the keys written """
    return k1_form.apply(entry, form, KEYS)


def netx_sub_active(form: dict) -> bool:
    return (form or {}).get('netx') is True


def ask_all(pms_cfg: dict, on: bool) -> list:
    """ 'for all partners' (3.11.2): wp_ask_auto of every configured partner to on (True) / off (False), in the
        config of the settings window -> the partners written (the ones that had it already: not written) """
    if not isinstance(on, bool):
        raise TypeError('on: a bool')
    partners = (pms_cfg or {}).get('fwd_bbs_cfg') or {}
    return sorted(call for call, entry in partners.items()
                  if isinstance(entry, dict) and k1_form.apply(entry, {'wp_ask_auto': on}, ('wp_ask_auto',)))


def interval_active(form: dict) -> bool:
    """ the interval only counts for 'on' (auto: at most daily while the partner sends WP) """
    return (form or {}).get('wp_out') == 'on'

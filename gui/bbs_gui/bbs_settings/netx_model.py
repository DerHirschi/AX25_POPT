"""
NETX T1 GUI model (bbs_netx.md 3.9.4, KOORDINATION>BBS-201): the settings of the window 'NETX exchange' for one
forward partner. Pure (no Tk, no core state). So far only WP out; the NETX kinds follow with S2/S6.

K1 (bbs_forward.md 3.23): a partner that lacks a key shows its old value; OK writes a key only when the sysop
changed its value (an untouched older partner keeps "missing" = "as before").
"""
from bbs.bbs_cfg_compat import NEW_KEYS, new_key

KEYS = ('wp_out', 'wp_out_interval')
WP_MODES = NEW_KEYS['wp_out']['values']                 # off / on / auto
WP_INTERVALS = NEW_KEYS['wp_out_interval']['values']    # daily / weekly


def form_from_entry(entry) -> dict:
    return {key: new_key(entry if isinstance(entry, dict) else {}, key) for key in KEYS}


def apply_form(entry: dict, form: dict) -> list:
    """ writes the changed, allowed values into entry; -> the keys written """
    now = form_from_entry(entry)
    written = []
    for key in KEYS:
        value = (form or {}).get(key)
        if value in NEW_KEYS[key]['values'] and value != now[key]:
            entry[key] = value
            written.append(key)
    return written


def interval_active(form: dict) -> bool:
    """ the interval only counts for 'on' (auto: at most daily while the partner sends WP) """
    return (form or {}).get('wp_out') == 'on'

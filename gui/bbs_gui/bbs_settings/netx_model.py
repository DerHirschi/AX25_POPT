"""
NETX T1 GUI model (bbs_netx.md 3.9.4, KOORDINATION>BBS-201): the settings of the window 'NETX exchange' for one
forward partner. Pure (no Tk, no core state). WP out, WP asking (bbs_netx.md 3.11.2: wp_ask_auto, wp_ask_gap_h,
'for all partners') and the NETX switches of 3.2 (netx, netx_routes, netx_links, netx_interval; KOORDINATION>BBS-262
a), netx_udb since R83 A6 (3.7: the user data by NETX, then no WP lines to a partner that reads udb).

K1 (bbs_forward.md 3.23): a partner that lacks a key shows its old value; OK writes a key only when the sysop
changed its value (an untouched older partner keeps "missing" = "as before").
"""
from bbs.bbs_cfg_compat import NEW_KEYS
from gui.bbs_gui.bbs_settings import k1_form

WP_KEYS = ('wp_out', 'wp_out_interval', 'wp_ask_auto', 'wp_ask_gap_h')
NETX_KEYS = ('netx', 'netx_routes', 'netx_links', 'netx_udb', 'netx_interval')
KEYS = WP_KEYS + NETX_KEYS
NETX_SUB = ('netx_routes', 'netx_links', 'netx_udb', 'netx_interval')      # active only while netx is on
WP_MODES = NEW_KEYS['wp_out']['values']                 # off / on / auto
WP_INTERVALS = NEW_KEYS['wp_out_interval']['values']    # daily / weekly
NETX_INTERVALS = NEW_KEYS['netx_interval']['values']    # daily / weekly / monthly (daily: R83 BBS-302)
NETX_INTERVAL_FACTORY = NEW_KEYS['netx_interval']['factory']     # weekly - not the first of the list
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


CAPABLE, NOT_CAPABLE, NO_SID = 'capable', 'not_capable', 'no_sid'
CAP_HINT = {NOT_CAPABLE: 'bbs_netx_not_capable', NO_SID: 'bbs_netx_no_sid'}


def capability(state, call: str):
    """ KOORDINATION>BBS-265 4: from the answer of bbs.netx_state - CAPABLE, NOT_CAPABLE (a SID of software or a
        version that does not speak NETX: the group is shut), NO_SID (no contact yet, or a partner not saved yet:
        it may be set up, it works once the partner speaks NETX) or None (no answer: nothing shown) """
    if not isinstance(state, dict) or not isinstance(state.get('partners'), list):
        return None
    call = str(call or '').strip().upper()
    for entry in state['partners']:
        if isinstance(entry, dict) and str(entry.get('call', '')).upper() == call:
            if entry.get('capable') is True:
                return CAPABLE
            return NOT_CAPABLE if entry.get('sid_known') is True else NO_SID
    return NO_SID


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


# ---------------------------------------------------------------- send state and 'send now' (KOORDINATION>GUI-308 1)
SEND_KINDS = ('routes', 'links', 'udb')     # the kinds the sender builds (bbs_netx.md 3.2, 3.7)


def partner_state(state, call: str):
    """ the entry of call in the answer of bbs.netx_state, None without one """
    if not isinstance(state, dict) or not isinstance(state.get('partners'), list):
        return None
    call = str(call or '').strip().upper()
    for entry in state['partners']:
        if isinstance(entry, dict) and str(entry.get('call', '')).upper() == call:
            return entry
    return None


def _when(ts, fmt) -> str:
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or ts <= 0:
        return ''
    try:
        return fmt(float(ts))
    except (ValueError, OverflowError, OSError):
        return ''


def send_lines(entry, tr, fmt) -> list:
    """ the state lines of the dialog: [last sent per kind, waiting change update] - tr(key), fmt(epoch) -> text.
        A kind without a whole run shows 'not yet'; [] without an entry (no answer: nothing shown) """
    if not isinstance(entry, dict):
        return []
    kinds = entry.get('kinds') if isinstance(entry.get('kinds'), dict) else {}
    keys = entry.get('keys') if isinstance(entry.get('keys'), dict) else {}
    parts = []
    for kind in SEND_KINDS:
        if kind == 'udb' and keys.get('netx_udb') is not True and not isinstance(kinds.get('udb'), dict):
            continue                    # R83 A6: the user data only when switched on or once sent
        one = kinds.get(kind) if isinstance(kinds.get(kind), dict) else {}
        seq = one.get('seq')
        when = _when(one.get('ts'), fmt) if isinstance(seq, int) and not isinstance(seq, bool) else ''
        parts.append(f"{tr('bbs_netx_kind_' + kind)} {when if when else tr('bbs_netx_not_yet')}")
    lines = [tr('bbs_netx_last_sent').format(', '.join(parts))]
    throttle = entry.get('throttle') if isinstance(entry.get('throttle'), dict) else {}
    last = throttle.get('last_change')
    if isinstance(last, (int, float)) and not isinstance(last, bool) and last > 0:
        lines.append(tr('bbs_netx_change_waits').format(_when(last, fmt)))
    return lines


def send_blocked(entry, form_same: bool, saved: bool):
    """ why 'send now' is shut, or None: no answer yet, the partner not sendable (NETX off, no kind on, not PoPT
        or no key), the dialog's NETX switches changed but not taken over, or the settings window unsaved
        (send now uses the core's saved config) -> the text key """
    if not isinstance(entry, dict):
        return 'bbs_netx_send_wait'
    if not form_same or not saved:
        return 'bbs_netx_send_save_first'
    if entry.get('sendable') is not True:
        return 'bbs_netx_send_not_sendable'
    return None


def same_netx(entry_keys, form: dict) -> bool:
    """ the dialog's NETX switches as the core has them (bbs.netx_state keys) """
    keys = entry_keys if isinstance(entry_keys, dict) else {}
    return all(keys.get(k) == (form or {}).get(k) for k in NETX_KEYS)


def sent_text(answer, tr) -> tuple:
    """ the line after bbs.netx_send_now: ('up' | 'down', text) - answer ('ok', n) | ('err', text) """
    if isinstance(answer, (list, tuple)) and len(answer) == 2 and answer[0] == 'ok':
        n = answer[1]
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            return 'up', tr('bbs_netx_sent_n').format(n)
        return 'down', tr('bbs_netx_sent_none')
    why = str(answer[1])[:80] if isinstance(answer, (list, tuple)) and len(answer) == 2 else '?'
    return 'down', tr('bbs_netx_send_failed').format(why)

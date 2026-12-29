"""
The sharing switches of the box (KOORDINATION>BBS-263/266, SECURITY>BBS-136): one list, one audit. A switch on
sends data of the station or its users to a third party (NETX topology and user data, WP answers). User decision
29.12.: no step-up for them - a warning in the masks and one audit line per change instead, on every way that
writes bbs_main (BBS.apply_cfg: GUI, bbs.cfg_apply, bbs.netx_set, wizard; cfg.set / cfg.patch / cfg.set_many;
cfg.import). Local and from the net alike: nothing stays silent.

    SHARING_BOX / SHARING_PARTNER / SHARING   the keys (bbs_netx.md 6.4)
    changes(old, new) -> [(partner, key, before, after)]   the values as the box reads them (K1: new_key)
    audit(old, new, way) -> lines written                  one security audit line per change, never raises

A line: service bbs, action sharing_set, by (core/ui_port/actor: 'CALL (role)', 'local', 'console' or 'system'),
key, partner ('' for a box key), old, new, way. Never a value but these booleans.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

SHARING_BOX = ('netx_tell_ip_links', 'wp_server')
SHARING_PARTNER = ('netx', 'netx_routes', 'netx_links', 'netx_udb')
SHARING = frozenset(SHARING_BOX + SHARING_PARTNER)
GONE = '-'                  # a partner that is not (or no longer) in the config
PARTNERS_MAX = 500          # the audit names at most so many partners of one change (a config has fewer)


def _value(cfg, key):
    from bbs.bbs_cfg_compat import new_key
    return bool(new_key(cfg, key))


def _partners(cfg) -> dict:
    table = cfg.get('fwd_bbs_cfg') if isinstance(cfg, dict) else None
    return {str(c).upper(): p for c, p in table.items() if isinstance(p, dict)} if isinstance(table, dict) else {}


def changes(old, new) -> list:
    """ [(partner, key, before, after)] of the sharing switches whose value changed; before/after True, False or
        GONE (the partner is new or removed: a new partner with netx off is no change) """
    old = old if isinstance(old, dict) else {}
    new = new if isinstance(new, dict) else {}
    out = []
    for key in SHARING_BOX:
        a, b = _value(old, key), _value(new, key)
        if a != b:
            out.append(('', key, a, b))
    po, pn = _partners(old), _partners(new)
    for call in sorted(set(po) | set(pn))[:PARTNERS_MAX]:
        for key in SHARING_PARTNER:
            a = _value(po[call], key) if call in po else GONE
            b = _value(pn[call], key) if call in pn else GONE
            if a != b and True in (a, b):
                out.append((call, key, a, b))
    return out


def _text(value) -> str:
    return GONE if value == GONE else ('on' if value else 'off')


def audit(old, new, way: str) -> int:
    """ one audit line per changed sharing switch; never raises (the config is written already) """
    try:
        found = changes(old, new)
        if not found:
            return 0
        from core.security import get_security
        try:
            from core.ui_port.actor import current
            by = current() or 'system'
        except Exception:       # noqa: BLE001 - without the UI port: written by the box itself
            by = 'system'
        sec = get_security()
        for partner, key, before, after in found:
            sec.audit('bbs', 'sharing_set', by=by, key=key, partner=partner, old=_text(before), new=_text(after),
                      way=str(way or '?')[:24])
        return len(found)
    except Exception as ex:     # noqa: BLE001 - the config stands; the lost line is logged
        log_throttled(BBS_LOG, logging.WARNING, ('bbs_share_audit',), f'BBS sharing audit: {ex!r}')
        return 0

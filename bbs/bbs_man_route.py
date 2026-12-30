"""
B39 (audit, P86 stage C, plan K S1): the fixed route of the message center - "mails to this call / this box always
over partner X" (doc/protokolle/bbs_forward.md 3.27).

No table of its own: a fixed route IS the call rule (pn_fwd_call_out) or the BBS rule (pn_fwd_bbs_out) of one
partner - the rules the PN lookup takes in pass 1, before the H rules, the back route and AutoPath (3.16). So the
settings window, the CLI and the message center show and change the same thing, and the route explanation
(route_why) already names it ('call rule' / 'BBS rule').

    routes(bbs_cfg) -> [{kind, value, partner, alt_path}]       sorted by kind, value
    set_route(bbs_cfg, kind, value, partner) -> (new_cfg, moved_from)   the value at exactly this partner
    del_route(bbs_cfg, kind, value) -> (new_cfg, removed_from)
A value stands at one partner only after set_route (taken out of the same list of the others: one fixed way).
The caller saves new_cfg over BBS.apply_cfg (all checks of bbs_cfg_check, e.g. the value in the partner's block
list of the same kind is an error there). Pure, no Tk, no I/O.
"""
import copy

KINDS = {'call': 'pn_fwd_call_out', 'bbs': 'pn_fwd_bbs_out'}
PARTNERS_KEY = 'fwd_bbs_cfg'


class RouteError(ValueError):
    """ the arguments: kind, value or partner unknown / no call """


def _norm(value) -> str:
    from bbs.bbs_cfg_check import check_call_list
    calls, bad = check_call_list(str(value or '').strip().upper())
    if bad or len(calls) != 1:
        raise RouteError('value')
    return calls[0]


def _key(kind) -> str:
    key = KINDS.get(str(kind or ''))
    if key is None:
        raise RouteError('kind')
    return key


def _partners(cfg: dict) -> dict:
    parts = cfg.get(PARTNERS_KEY) if isinstance(cfg, dict) else None
    return {c: p for c, p in (parts or {}).items() if isinstance(p, dict)}


def routes(cfg: dict) -> list:
    out = []
    for partner, pcfg in _partners(cfg).items():
        for kind, key in KINDS.items():
            for value in pcfg.get(key) or ():
                out.append(dict(kind=kind, value=str(value), partner=str(partner),
                                alt_path=bool(pcfg.get('pn_fwd_alter_path', False))))
    return sorted(out, key=lambda r: (r['kind'], r['value'], r['partner']))


def set_route(cfg: dict, kind, value, partner) -> tuple:
    key, value = _key(kind), _norm(value)
    partner = str(partner or '').strip().upper()
    new = copy.deepcopy(cfg)
    parts = new.get(PARTNERS_KEY)
    if not isinstance(parts, dict) or not isinstance(parts.get(partner), dict):
        raise RouteError('partner')
    moved = []
    for call, pcfg in parts.items():
        if not isinstance(pcfg, dict):
            continue
        lst = list(pcfg.get(key) or [])
        if call == partner:
            if value not in lst:
                pcfg[key] = lst + [value]
        elif value in lst:
            pcfg[key] = [v for v in lst if v != value]
            moved.append(call)
    return new, sorted(moved)


def del_route(cfg: dict, kind, value) -> tuple:
    key, value = _key(kind), _norm(value)
    new = copy.deepcopy(cfg)
    removed = []
    for call, pcfg in (new.get(PARTNERS_KEY) or {}).items():
        if isinstance(pcfg, dict) and value in (pcfg.get(key) or ()):
            pcfg[key] = [v for v in pcfg.get(key) if v != value]
            removed.append(call)
    return new, sorted(removed)

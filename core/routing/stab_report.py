"""
CLI STAB (N107 b, SKIZZE_NETZ_STABILISIERUNG §5): the stability report for sysops of neighbour nodes, read only.

    STAB            header, top 10 unstable destinations (flaps, 24 h), top 5 suspect neighbours (this hour)
    STAB D | N      destinations only | neighbours only (up to ROWS_MAX rows)
    STAB <call>     one destination or neighbour
    STAB ?          syntax

Input is plain data the CLI takes from the engine under the routing lock: flap rows [(node, flaps, via)] of
engine.flap_report(24, n), the stability snapshot (core/routing/stability.Stability.snapshot) and an alias
lookup. Privacy (§5): only calls and aliases of nodes and neighbours - no ports (the neighbours of several ports
are summed per call), no addresses, no user calls, no text. At most LINES_MAX lines. Tk-free, no I/O.
"""
from core.routing.stability import COUNT_KEYS, SUSPECT_KEYS

HOURS = 24
LINES_MAX = 20
DEST_TOP = 10
NBR_TOP = 5
ROWS_MAX = LINES_MAX - 3        # header, column line, one line for the rest
SYNTAX = 'Syntax: STAB [D | N | <call> | ?]\r'
RATE_S = 10                     # one call per connection in this time (§5 "Funklast")
RATE_TEXT = ' # STAB: at most once in 10 s, try again\r'
NOT_ACTIVE = ' # STAB: NET/ROM routing is not active\r'


def _call_key(call) -> str:
    return str(call or '').strip().upper()


def neighbours(snapshot) -> list:
    """ [(call, suspect, counts, state)] of the snapshot, ports summed per call, most suspect first; state:
    'quarantine' (B15), 'demoted' or '' """
    per = {}
    for key, row in ((snapshot or {}).get('nbr') or {}).items():
        call = _call_key(str(key).rpartition('|')[0] or key)
        if not call:
            continue
        acc = per.setdefault(call, {'counts': dict.fromkeys(COUNT_KEYS, 0), 'demoted': False, 'quar': False})
        for name in COUNT_KEYS:
            try:
                acc['counts'][name] += int((row or {}).get(name, 0) or 0)
            except (TypeError, ValueError):
                pass            # a broken count is left out, the others stay
        acc['demoted'] = acc['demoted'] or bool((row or {}).get('demoted'))
        acc['quar'] = acc['quar'] or bool((row or {}).get('quarantined'))
    out = []
    for call, acc in per.items():
        suspect = sum(acc['counts'][k] for k in SUSPECT_KEYS)
        state = 'quarantine' if acc['quar'] else 'demoted' if acc['demoted'] else ''
        if suspect or state or any(acc['counts'].values()):
            out.append((call, suspect, acc['counts'], state))
    out.sort(key=lambda r: (-r[1], -int(bool(r[3])), r[0]))
    return out


def _name(call, alias_of) -> str:
    alias = ''
    try:
        alias = str(alias_of(call) or '')[:6] if alias_of else ''
    except Exception:       # noqa: BLE001  the call alone
        alias = ''
    return f'{alias}:{call}' if alias else call


def _rules(counts) -> str:
    return ' '.join(f'{k} {counts[k]}' for k in COUNT_KEYS if counts.get(k)) or '-'


def _dest_lines(flaps, alias_of, top) -> list:
    lines = ['Destination        Flaps  Via']
    for node, count, via in list(flaps or ())[:top]:
        lines.append(f'{_name(_call_key(node), alias_of):<17} {int(count):>6}  {_call_key(via) or "-"}')
    if len(lines) == 1:
        lines.append(f'No unstable destinations in the last {HOURS} h.')
    return lines


def _nbr_lines(rows, top) -> list:
    lines = ['Neighbour  Susp  State       Counts']
    for call, suspect, counts, state in rows[:top]:
        lines.append(f'{call:<10} {suspect:>4}  {state or "-":<10}  {_rules(counts)}'[:79])
    if len(lines) == 1:
        lines.append('No suspect neighbours this hour.')
    return lines


def header(node_id: str, snapshot) -> str:
    mode = (snapshot or {}).get('mode') or 'off'
    return f'{node_id}> Stability (mode {mode}): flaps last {HOURS} h, neighbours this hour'


def report(node_id: str, words, flaps, snapshot, alias_of=None) -> str:
    """ the answer to STAB <words> (without the leading CR), at most LINES_MAX lines """
    what = _call_key(words[0]) if words else ''
    if what in ('?', 'HELP'):
        return SYNTAX
    rows = neighbours(snapshot)
    lines = [header(node_id, snapshot)]
    if not what:
        lines += _dest_lines(flaps, alias_of, DEST_TOP) + _nbr_lines(rows, NBR_TOP)
    elif what == 'D':
        lines += _dest_lines(flaps, alias_of, ROWS_MAX)
    elif what == 'N':
        lines += _nbr_lines(rows, ROWS_MAX)
    else:
        lines += _one(what, flaps, rows, alias_of)
    return '\r'.join(lines[:LINES_MAX]) + '\r'


def _one(call, flaps, rows, alias_of) -> list:
    base = call.split('-')[0]
    out = []
    for node, count, via in flaps or ():
        if _call_key(node) == call or _call_key(node).split('-')[0] == base:
            out.append(f'Destination {_name(_call_key(node), alias_of)}: {int(count)} flaps in {HOURS} h, '
                       f'via {_call_key(via) or "-"}')
    for nbr, suspect, counts, state in rows:
        if nbr == call or nbr.split('-')[0] == base:
            text = 'in quarantine' if state == 'quarantine' else state or 'not demoted'
            out.append(f'Neighbour {nbr}: suspect {suspect}, {text}')
            out.append(f'  {_rules(counts)}'[:79])
    return out or [f'{call}: no flaps in {HOURS} h and no counts this hour.']

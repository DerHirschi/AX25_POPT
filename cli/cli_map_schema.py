"""
P159 task B (KOORDINATION>WEB-49 F4/F5): MAP SCHEMA - the system schema as compact ASCII, sysop only.

The states come from the same model as the schema window: core/schema_model.build_view() on the inputs of the
query schema.state (core/schema_sources.SchemaSources.collect() plus the security lines). Here only the text:
three columns radio | host stages | IP side, one line per box with its state word and its first detail line,
at most 79 columns, 7-bit (symbols written out, then cut). The texts of the boxes in English (lang index 1).
No addresses: collect() follows the leak rule of schema.state.
"""
from cli.cli_map_data import safe_text
from cli.cli_status_fmt import LINE_WIDTH, clip, header_line

STATE_WORD = {'ok': 'ok', 'active': 'up', 'warn': 'warn', 'fault': 'FAULT', 'off': 'off', 'nodata': 'n/a'}
LEGEND = ' States: ok up off warn FAULT n/a (no data)                    HELP MAP'
EN = 1

# symbols of the window's box lines and what stands for them in 7 bit
_SYMBOLS = ((' ', ' '), ('→', '>'), ('←', '<'), ('·', ','), ('↳', '>'), ('●', '*'),
            ('○', 'o'), ('…', '..'), ('–', '-'), ('—', '-'), ('⚠', '!'), ('✖', 'X'),
            ('✓', 'v'), ('×', 'x'))
_RATE_MARKS = ('▲', '▼')     # rate lines (up / down) are not shown

_LEFT_W, _MID_W, _RIGHT_W = 22, 30, 24  # ' P0 KISSSER    ok --+' | ' ROUTER     warn Links 3/4 ' | '+-- P3 AXIP     ok'


def tr_en(key: str) -> str:
    from fnc.str_fnc import get_strTab
    return get_strTab(key, EN, warning=False)


def ascii_text(text, width: int = 0) -> str:
    text = str(text or '')
    for symbol, plain in _SYMBOLS:
        text = text.replace(symbol, plain)
    return safe_text(' '.join(text.split()), width)


def _detail(node) -> str:
    for line in getattr(node, 'lines', ()) or ():
        line = str(line or '')
        if line and not line.startswith(_RATE_MARKS):
            return ascii_text(line)
    return ''


def columns(view) -> tuple:
    """ (radio, host, ip) lists of nodes in their order in the window (slot) """
    nodes = sorted(view.nodes.values(), key=lambda n: (n.slot[1], n.slot[0]))
    radio = [n for n in nodes if n.kind == 'port' and n.side == 'radio']
    ip = [n for n in nodes if n.side == 'ip' or (n.kind == 'service' and n.side != 'radio')]
    host = [n for n in nodes if n not in radio and n not in ip]
    host.sort(key=lambda n: (0 if n.kind == 'host' else 1, n.slot[0], n.slot[1]))
    return radio, host, ip


def _cell(node, name_w: int, width: int, detail: bool = True) -> str:
    title = 'HOST' if node.kind == 'host' else node.title      # its call is in the head line
    name = ascii_text(title, name_w).ljust(name_w)
    state = STATE_WORD.get(node.state, ascii_text(node.state, 5)).ljust(5)
    text = '{} {}'.format(name, state)
    if detail:
        text = '{} {}'.format(text, _detail(node))
    return text[:width].ljust(width)


def render(view, call: str, clock: str) -> list:
    radio, host, ip = columns(view)
    rows = max(len(radio), len(host), len(ip), 1)
    out = [header_line(' MAP SCHEMA {}'.format(safe_text(call, 10)), safe_text(clock, 16)),
           clip(' {:<{l}}  {:<{m}} {}'.format('RADIO', 'HOST', 'IP', l=_LEFT_W - 1, m=_MID_W - 1))]
    for i in range(rows):
        left = ' ' + _cell(radio[i], 13, _LEFT_W - 5, detail=False) + ' --+' if i < len(radio) else ' ' * _LEFT_W
        mid = _cell(host[i], 10, _MID_W - 1) if i < len(host) else ' ' * (_MID_W - 1)
        right = '+-- ' + _cell(ip[i], 14, _RIGHT_W - 4, detail=False) if i < len(ip) else ''
        out.append(clip((left + ' ' + mid + ' ' + right).rstrip()))
    warn = (view.header or {}).get('warnings') or 0
    conns = (view.header or {}).get('conns')
    out.append(clip(' Connections: {}   Warnings: {}'.format('n/a' if conns is None else conns, warn)))
    out.append(clip(LEGEND))
    return [line[:LINE_WIDTH] for line in out]


def inputs_of(core) -> dict:
    """ the inputs of schema.state for this core (its SchemaSources, kept on the core as the query does),
    with the security lines of the query security.lines; the window's sentences are not needed here """
    from core.ui_port import schema_port
    state = schema_port._sources(core).collect()
    lines, system = schema_port._security_lines(core)
    if isinstance(lines, list) and state.get('security') is None:
        state['security'] = [{key: row.get(key) for key in ('service', 'port_id', 'proto', 'level', 'alarm')}
                             for row in lines if isinstance(row, dict)]
    if isinstance(system, dict) and state.get('security_state') is None:
        on = bool(system.get('running')) and bool(system.get('enabled'))
        state['security_state'] = ('', 'ok' if on else 'off')
    return state


def schema_lines(core, call: str, clock: str) -> list:
    from core.schema_model import build_view
    return render(build_view(inputs_of(core), None, tr_en), call, clock)

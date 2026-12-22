#!/usr/bin/env python3
"""
    PoPT - station evaluation (PRIO 65 D5, sketch DEV-Logs/berichte/SKIZZE_PRIO65_STATIONSDUMP.md).

    Offline summary of the two diagnosis files for live tests, per station link and per port:
        data/logs/popt_dump.jsonl     periodic dump (D2c, core/diag/station_dump.py)
        data/logs/station_debug.log   station debug (D3, core/diag/station_debug.py)

        python3 tools/station_eval.py                       # default files under data/logs (+ rotated copies)
        python3 tools/station_eval.py --call MD1XYZ --json
        python3 tools/station_eval.py --dump a.jsonl --debug b.log --since "2026-12-22 10:00"

    No PoPT start, no network, no PoPT import: it only reads the files. Both files hold numbers and states,
    never payload; this tool keeps it that way and drops every debug value that is not a number or a short
    plain name (same rule as the writer). Lines it can not read are counted ('skipped'), never fatal.
    Severities use the names of the statistics event list (PRIO 71 A1): alarm / warn / info.
    Python >= 3.8.
"""
import argparse
import json
import os
import re
import sys
import time

DUMP_FILE = 'popt_dump.jsonl'
DEBUG_FILE = 'station_debug.log'
ROTATED = 2                 # copies .1 .. .2 next to each file (DUMP_FILES / DEBUG_FILES - 1)
LINE_MAX = 200000           # longer lines are skipped (a dump line is a few KB)

# station debug event -> severity (statistics event list: alarm / warn / info)
SEVERITY = {
    'n2_fail': 'alarm',
    't1_exp': 'warn', 'resend': 'warn', 'rej_tx': 'warn', 'rej_rx': 'warn', 'srej_tx': 'warn',
    'srej_rx': 'warn', 'seq_err': 'warn', 'win_full': 'warn',
}
SEVERITIES = ('alarm', 'warn', 'info')

_DEBUG_LINE = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.(\d{3}) P(\w{1,4}) ([A-Z0-9-]{0,12})>([A-Z0-9-]{0,12}) '
                         r'([A-Za-z0-9_\-?]{1,24})((?: [A-Za-z0-9_\-]{1,24}=\S{1,24})*)\s*$')
_NAME = re.compile(r'^[A-Za-z0-9_\-]{1,24}$')
_NUM = re.compile(r'^-?\d+(\.\d+)?$')
_CALL = re.compile(r'[^A-Z0-9-]')


# ------------------------------------------------------------------ helpers
def clean_call(call) -> str:
    return _CALL.sub('', str(call or '').upper())[:12]


def call_matches(conn_call: str, call: str) -> bool:
    """ call without SSID: every SSID; with SSID: only that one (as the station debug) """
    if not call:
        return True
    conn_call = clean_call(conn_call)
    return conn_call == call or ('-' not in call and conn_call.split('-', 1)[0] == call)


def parse_time(text: str) -> float:
    """ 'YYYY-MM-DD HH:MM[:SS]' local time -> epoch """
    text = str(text).strip()
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
        try:
            return time.mktime(time.strptime(text, fmt))
        except ValueError:
            continue
    raise ValueError(f'time not understood: {text!r} (YYYY-MM-DD HH:MM[:SS])')


def fmt_time(ts) -> str:
    if not ts:
        return '-'
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts))


def file_set(path: str) -> list:
    """ rotated copies oldest first, then the file itself; only those that exist """
    out = [f'{path}.{n}' for n in range(ROTATED, 0, -1)] + [path]
    return [p for p in out if os.path.isfile(p)]


def _value(text: str):
    if _NUM.match(text):
        return float(text) if '.' in text else int(text)
    if text in ('True', 'False'):
        return text == 'True'
    if text == 'None':
        return None
    return text if _NAME.match(text) else None


def _num(val):
    """ numbers only ('?' from a failed dump field and bools count as missing) """
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    return val


def _max(old, val):
    val = _num(val)
    if val is None:
        return old
    return val if old is None else max(old, val)


def _min(old, val):
    val = _num(val)
    if val is None:
        return old
    return val if old is None else min(old, val)


def _lines(paths):
    """ (path, line) of all files; unreadable files are reported, not fatal """
    for path in paths:
        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                for line in f:
                    yield path, line
        except OSError as ex:
            yield path, OSError(ex.strerror or str(ex))


# ------------------------------------------------------------------ station debug
def _new_link(port, my, to) -> dict:
    return {'port': port, 'my': my, 'to': to, 'first': None, 'last': None, 'events': {},
            'severity': {s: 0 for s in SEVERITIES}, 'states': [], 'i_tx_bytes': 0, 'i_rx_bytes': 0,
            'n2_max': None, 'unack_max': None, 't1_max_s': None, 'srtt_min': None, 'srtt_max': None}


def read_debug(paths, call: str = '', since: float = 0.0, until: float = 0.0) -> dict:
    """ {'links': {key: link}, 'lines': n, 'skipped': n, 'errors': [..]} """
    res = {'links': {}, 'lines': 0, 'skipped': 0, 'errors': []}
    for path, line in _lines(paths):
        if isinstance(line, OSError):
            res['errors'].append(f'{os.path.basename(path)}: {line}')
            continue
        if not line.strip():
            continue
        m = _DEBUG_LINE.match(line[:LINE_MAX].rstrip('\n'))
        if m is None:
            res['skipped'] += 1
            continue
        stamp, ms, port, my, to, name, rest = m.groups()
        try:
            ts = time.mktime(time.strptime(stamp, '%Y-%m-%d %H:%M:%S')) + int(ms) / 1000.0
        except ValueError:
            res['skipped'] += 1
            continue
        if (since and ts < since) or (until and ts > until):
            continue
        if call and not (call_matches(to, call) or call_matches(my, call)):
            continue
        res['lines'] += 1
        values = {}
        for pair in rest.split():
            key, _, text = pair.partition('=')
            val = _value(text)
            if val is not None or text == 'None':
                values[key] = val
        key = f'P{port} {my}>{to}'
        link = res['links'].get(key)
        if link is None:
            link = res['links'][key] = _new_link(port, my, to)
        link['first'] = ts if link['first'] is None else min(link['first'], ts)
        link['last'] = ts if link['last'] is None else max(link['last'], ts)
        link['events'][name] = link['events'].get(name, 0) + 1
        link['severity'][SEVERITY.get(name, 'info')] += 1
        if name == 'state':         # D3b: old/new (index), state_name (class name)
            new = values.get('state_name', values.get('new'))
            if new is not None and len(link['states']) < 50 and (not link['states'] or link['states'][-1] != new):
                link['states'].append(new)
        if name in ('i_tx', 'i_rx') and _num(values.get('len')) is not None:      # D3b: len = I payload bytes
            link[name + '_bytes'] += int(values['len'])
        link['n2_max'] = _max(link['n2_max'], values.get('n2'))
        link['unack_max'] = _max(link['unack_max'], values.get('unack'))
        link['t1_max_s'] = _max(link['t1_max_s'], values.get('t1_s'))
        link['srtt_min'] = _min(link['srtt_min'], values.get('srtt'))
        link['srtt_max'] = _max(link['srtt_max'], values.get('srtt'))
    for link in res['links'].values():
        i_tx = link['events'].get('i_tx', 0)
        link['resend_ratio'] = round(link['events'].get('resend', 0) / i_tx, 3) if i_tx else None
    return res


# ------------------------------------------------------------------ periodic dump
def read_dump(paths, call: str = '', since: float = 0.0, until: float = 0.0) -> dict:
    """ {'samples': n, 'first', 'last', 'links': {key: link}, 'ports': {id: port}, 'queues': {name: max},
    'skipped': n, 'errors': [..]} """
    res = {'samples': 0, 'first': None, 'last': None, 'links': {}, 'ports': {}, 'queues': {},
           'skipped': 0, 'errors': []}
    for path, line in _lines(paths):
        if isinstance(line, OSError):
            res['errors'].append(f'{os.path.basename(path)}: {line}')
            continue
        if not line.strip():
            continue
        if len(line) > LINE_MAX:
            res['skipped'] += 1
            continue
        try:
            snap = json.loads(line)
            ts = float(snap['ts'])
        except (ValueError, KeyError, TypeError):
            res['skipped'] += 1
            continue
        if not isinstance(snap, dict) or (since and ts < since) or (until and ts > until):
            continue
        res['samples'] += 1
        res['first'] = ts if res['first'] is None else min(res['first'], ts)
        res['last'] = ts if res['last'] is None else max(res['last'], ts)
        for c in snap.get('conns') or []:
            if isinstance(c, dict):
                _dump_conn(res['links'], c, ts, call)
        for p in snap.get('ports') or []:
            if isinstance(p, dict):
                _dump_port(res['ports'], p)
        for name, val in (snap.get('queues') or {}).items():
            if isinstance(name, str) and _NAME.match(name):
                res['queues'][name] = _max(res['queues'].get(name), val)
    for link in res['links'].values():
        for what in ('tx_bytes', 'rx_bytes'):
            first, last = link.pop(f'_{what}_first'), link.pop(f'_{what}_last')
            link[f'{what}_delta'] = (last - first) if first is not None and last is not None and last >= first else None
    return res


def _dump_conn(links, c, ts, call):
    my, to = clean_call(c.get('my')), clean_call(c.get('to'))
    if call and not (call_matches(to, call) or call_matches(my, call)):
        return
    key = f"P{c.get('port', '?')} {my}>{to}"
    link = links.get(key)
    if link is None:
        link = links[key] = {'port': c.get('port'), 'my': my, 'to': to, 'samples': 0, 'first': ts, 'last': ts,
                             'states': {}, 'last_state': None, 'unack_max': None, 'tx_2send_max': None,
                             'tx_raw_bytes_max': None, 'n2_max': None, 'irtt_min': None, 'irtt_max': None,
                             'up_s_max': None, 'end_reason': '', '_tx_bytes_first': None, '_tx_bytes_last': None,
                             '_rx_bytes_first': None, '_rx_bytes_last': None}
    link['samples'] += 1
    link['first'], link['last'] = min(link['first'], ts), max(link['last'], ts)
    state = c.get('state_name')
    if isinstance(state, str) and _NAME.match(state):
        link['states'][state] = link['states'].get(state, 0) + 1
        link['last_state'] = state
    for field, out in (('unack', 'unack_max'), ('tx_2send', 'tx_2send_max'), ('tx_raw_bytes', 'tx_raw_bytes_max'),
                       ('n2', 'n2_max'), ('irtt', 'irtt_max'), ('up_s', 'up_s_max')):
        link[out] = _max(link[out], c.get(field))
    link['irtt_min'] = _min(link['irtt_min'], c.get('irtt'))
    reason = c.get('end_reason')
    if isinstance(reason, str) and _NAME.match(reason):
        link['end_reason'] = reason
    for what in ('tx_bytes', 'rx_bytes'):
        val = _num(c.get(what))
        if val is not None:
            if link[f'_{what}_first'] is None:
                link[f'_{what}_first'] = val
            link[f'_{what}_last'] = val


def _dump_port(ports, p):
    pid = p.get('port')
    if _num(pid) is None:
        return
    port = ports.get(pid)
    if port is None:
        name = p.get('name')
        port = ports[pid] = {'port': pid, 'name': name[:40] if isinstance(name, str) else '', 'typ': '',
                             'samples': 0, 'not_running': 0, 'retries_max': None, 'conns_max': None,
                             'unproto_q_max': None, 'digi_q_max': None, 'buffers_max': {}}
    port['samples'] += 1
    typ = p.get('typ')
    if isinstance(typ, str) and _NAME.match(typ):
        port['typ'] = typ
    if p.get('running') is False:
        port['not_running'] += 1
    for field, out in (('retries', 'retries_max'), ('conns', 'conns_max'), ('unproto_q', 'unproto_q_max'),
                       ('digi_q', 'digi_q_max')):
        port[out] = _max(port[out], p.get(field))
    buffers = p.get('buffers')
    if isinstance(buffers, dict):
        for name, val in list(buffers.items())[:30]:
            if isinstance(name, str) and _NAME.match(name):
                port['buffers_max'][name] = _max(port['buffers_max'].get(name), val)


# ------------------------------------------------------------------ report
def evaluate(dump_paths, debug_paths, call: str = '', since: float = 0.0, until: float = 0.0) -> dict:
    call = clean_call(call)
    return {'call': call, 'since': since or None, 'until': until or None,
            'dump': read_dump(dump_paths, call, since, until),
            'debug': read_debug(debug_paths, call, since, until)}


def _s(val) -> str:
    return '-' if val is None else str(val)


def format_text(res: dict) -> str:
    out = []
    dump, debug = res['dump'], res['debug']
    title = 'PoPT station evaluation' + (f" - {res['call']}" if res.get('call') else '')
    out.append(title)
    out.append('=' * len(title))
    out.append('')
    out.append(f"Dump: {dump['samples']} samples, {fmt_time(dump['first'])} .. {fmt_time(dump['last'])}"
               + (f", {dump['skipped']} lines skipped" if dump['skipped'] else ''))
    if dump['ports']:
        out.append('  Port Name         Typ        Samples NotRun Retr Conn UnProto Digi')
        for pid in sorted(dump['ports'], key=lambda x: (str(type(x)), x)):
            p = dump['ports'][pid]
            out.append(f"  {_s(p['port']):>4} {p['name']:<12.12} {p['typ']:<10.10} {p['samples']:>7} "
                       f"{p['not_running']:>6} {_s(p['retries_max']):>4} {_s(p['conns_max']):>4} "
                       f"{_s(p['unproto_q_max']):>7} {_s(p['digi_q_max']):>4}")
            if p['buffers_max']:
                out.append('       buffers max: ' + ', '.join(f'{k}={v}' for k, v in sorted(p['buffers_max'].items())))
    if dump['links']:
        out.append('  Link                     Samples LastState    UnAck 2Send TxRaw  N2 IRTT min/max   TxB+    RxB+')
        for key in sorted(dump['links']):
            c = dump['links'][key]
            out.append(f"  {key:<24.24} {c['samples']:>7} {_s(c['last_state']):<12.12} {_s(c['unack_max']):>5} "
                       f"{_s(c['tx_2send_max']):>5} {_s(c['tx_raw_bytes_max']):>5} {_s(c['n2_max']):>3} "
                       f"{_s(c['irtt_min']):>6}/{_s(c['irtt_max']):<6} {_s(c['tx_bytes_delta']):>6} "
                       f"{_s(c['rx_bytes_delta']):>7}")
    if dump['queues']:
        out.append('  Queues max: ' + ', '.join(f'{k}={v}' for k, v in sorted(dump['queues'].items())))
    out.append('')
    out.append(f"Station debug: {debug['lines']} events" + (f", {debug['skipped']} lines skipped" if debug['skipped'] else ''))
    for key in sorted(debug['links']):
        lk = debug['links'][key]
        sev = lk['severity']
        out.append(f"  {key}  {fmt_time(lk['first'])} .. {fmt_time(lk['last'])}  "
                   f"alarm={sev['alarm']} warn={sev['warn']} info={sev['info']}")
        out.append('    ' + ', '.join(f'{k}={v}' for k, v in sorted(lk['events'].items())))
        extra = [f"n2 max {lk['n2_max']}" if lk['n2_max'] is not None else '',
                 f"unack max {lk['unack_max']}" if lk['unack_max'] is not None else '',
                 f"srtt {lk['srtt_min']}..{lk['srtt_max']}" if lk['srtt_min'] is not None else '',
                 f"I tx {lk['i_tx_bytes']} bytes" if lk['i_tx_bytes'] else '',
                 f"I rx {lk['i_rx_bytes']} bytes" if lk['i_rx_bytes'] else '',
                 f"resend/I {lk['resend_ratio']}" if lk['resend_ratio'] is not None else '']
        extra = [e for e in extra if e]
        if extra:
            out.append('    ' + ', '.join(extra))
        if lk['states']:
            out.append('    states: ' + ' > '.join(str(s) for s in lk['states']))
    for err in dump['errors'] + debug['errors']:
        out.append(f'Not read: {err}')
    if not dump['samples'] and not debug['lines']:
        out.append('')
        out.append('Nothing found (dump off? station debug off? wrong --call or time range?)')
    return '\n'.join(out)


def to_json(res: dict) -> str:
    return json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='PoPT station evaluation: summary of popt_dump.jsonl and '
                                             'station_debug.log (offline, read only)')
    ap.add_argument('--logs', default=os.path.join('data', 'logs'),
                    help='folder of the files (default data/logs); rotated copies .1/.2 are read too')
    ap.add_argument('--dump', action='append', help='dump file(s) instead of <logs>/popt_dump.jsonl')
    ap.add_argument('--debug', action='append', help='debug file(s) instead of <logs>/station_debug.log')
    ap.add_argument('--call', default='', help='only this call (without SSID: every SSID)')
    ap.add_argument('--since', default='', help='from local time YYYY-MM-DD HH:MM[:SS]')
    ap.add_argument('--until', default='', help='up to local time YYYY-MM-DD HH:MM[:SS]')
    ap.add_argument('--json', action='store_true', help='JSON instead of text')
    args = ap.parse_args(argv)
    try:
        since = parse_time(args.since) if args.since else 0.0
        until = parse_time(args.until) if args.until else 0.0
    except ValueError as ex:
        print(ex, file=sys.stderr)
        return 2
    dump_paths = args.dump or file_set(os.path.join(args.logs, DUMP_FILE))
    debug_paths = args.debug or file_set(os.path.join(args.logs, DEBUG_FILE))
    res = evaluate(dump_paths, debug_paths, args.call, since, until)
    print(to_json(res) if args.json else format_text(res))
    return 0


if __name__ == '__main__':
    sys.exit(main())

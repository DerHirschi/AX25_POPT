#!/usr/bin/env python3
"""
    PoPT - station evaluation (PRIO 65 D5, sketch DEV-Logs/berichte/SKIZZE_PRIO65_STATIONSDUMP.md).

    Offline summary of the two diagnosis files for live tests, per station link and per port:
        data/logs/popt_dump.jsonl     periodic dump (D2c, core/diag/station_dump.py)
        data/logs/station_debug.log   station debug (D3, core/diag/station_debug.py)

        python3 tools/station_eval.py                       # default files under data/logs (+ rotated copies)
        python3 tools/station_eval.py --call MD1XYZ --json
        python3 tools/station_eval.py --dump a.jsonl --debug b.log --since "2026-12-22 10:00"
        python3 tools/station_eval.py --main                  # plus the main log popt*.log (U3 live run)

    No PoPT start, no network, no PoPT import: it only reads the files. Both files hold numbers and states,
    never payload; this tool keeps it that way and drops every debug value that is not a number or a short
    plain name (same rule as the writer). Lines it can not read are counted ('skipped'), never fatal.
    The main log (--main) is only counted: messages become patterns (IPs, calls, numbers replaced, secrets cut);
    no log line is quoted. Process trend (RSS, threads, files) comes from the 'proc' part of the dump.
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
PROC_FIELDS = ('rss_kb', 'hwm_kb', 'threads', 'py_threads', 'fds')
PROC_MAX = 20000            # dump samples kept for the process trend
PROC_ROWS = 24              # rows of the trend table in the text report
MAIN_GLOB = re.compile(r'^popt\d{6}(-\d{4})?\.log(\.\d+)?\Z')     # popt261222-0351.log (+ rotated)
TOP = 15                    # patterns per level in the text report
PATTERNS_MAX = 5000         # distinct patterns kept per level (a flood of unique lines must not blow memory)

_DEBUG_LINE = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.(\d{3}) P(\w{1,4}) ([A-Z0-9-]{0,12})>([A-Z0-9-]{0,12}) '
                         r'([A-Za-z0-9_\-?]{1,24})((?: [A-Za-z0-9_\-]{1,24}=\S{1,24})*)\s*\Z')
_NAME = re.compile(r'^[A-Za-z0-9_\-]{1,24}\Z')
_NUM = re.compile(r'^-?\d+(\.\d+)?\Z')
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


# ------------------------------------------------------------------ main log (popt*.log)
_MAIN_LINE = re.compile(r'^(\d{4}-\d\d-\d\d) (\d\d):\d\d:\d\d[.,]\d{3} +(DEBUG|INFO|WARNING|ERROR|CRITICAL) +'
                        r'\[[^\]]*\] PoPT (\w+)(?:\.[\w<>]+)?:\d+: (.*)\Z')
# R42 (LOGS>CORE-9, 8a654e0d): 'slowest=<name> <s> s'; older logs: 'last task=<name>' (the task that ran last)
_OVERLOAD = re.compile(r'^Core-Tasker: overload, loop took ([0-9.]+) s, '
                       r'(?:last task=(\S+?),|slowest=(\S+) ([0-9.]+) s,)')
_IPV4 = re.compile(r'\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b')
_HEX = re.compile(r'\b0x[0-9a-fA-F]+\b')
_CALLS = re.compile(r'\b[A-Z0-9]{1,2}[0-9][A-Z][A-Z0-9]{0,3}(?:-\d{1,2})?\b')
_DIGITS = re.compile(r'\d+')
_SECRET = re.compile(r'(?i)\b(pass(?:word|wd)?|pw|token|secret|api_?key)\s*[=:]\s*\S+')


def pattern(msg: str) -> str:
    """ message -> pattern: IPs, calls, hex and numbers replaced, secrets cut (counting, never quoting) """
    msg = _SECRET.sub(lambda m: m.group(1) + '=<...>', msg)
    msg = _IPV4.sub('<IP>', msg)
    msg = _HEX.sub('<HEX>', msg)
    msg = _CALLS.sub('<CALL>', msg)
    return _DIGITS.sub('N', msg)[:160]


def main_log_set(folder: str) -> list:
    """ popt*.log of the folder, oldest first (by modification time) """
    try:
        names = [n for n in os.listdir(folder) if MAIN_GLOB.match(n)]
    except OSError:
        return []
    paths = [os.path.join(folder, n) for n in names]
    return sorted(paths, key=lambda p: (os.path.getmtime(p), p))


def read_main(paths, since: float = 0.0, until: float = 0.0) -> dict:
    """ levels per hour, the most frequent patterns per level, tracebacks, starts and core tasker stalls """
    res = {'files': len(paths), 'lines': 0, 'levels': {}, 'hours': {}, 'patterns': {}, 'tracebacks': 0,
           'starts': 0, 'overload': {'count': 0, 'max_s': None, 'first': 0, 'by_task': {}}, 'errors': []}
    keep = True
    for path, line in _lines(paths):
        if isinstance(line, OSError):
            res['errors'].append(f'{os.path.basename(path)}: {line}')
            continue
        line = line[:LINE_MAX].rstrip('\n')
        m = _MAIN_LINE.match(line)
        if m is None:
            if keep and line.startswith('Traceback (most recent call last)'):
                res['tracebacks'] += 1
            elif line.startswith('$$$$$$$\\ '):
                res['starts'] += 1          # first line of the start banner
            continue
        day, hour, level, stem, msg = m.groups()
        if since or until:
            try:
                ts = time.mktime(time.strptime(f'{day} {hour}', '%Y-%m-%d %H'))
            except ValueError:
                continue
            keep = not ((since and ts + 3599 < since) or (until and ts > until))
            if not keep:
                continue
        res['lines'] += 1
        res['levels'][level] = res['levels'].get(level, 0) + 1
        if level in ('WARNING', 'ERROR', 'CRITICAL'):
            hours = res['hours'].setdefault(f'{day} {hour}', {})
            hours[level] = hours.get(level, 0) + 1
        pats = res['patterns'].setdefault(level, {})
        pat = f'{stem}: {pattern(msg)}'
        if pat in pats or len(pats) < PATTERNS_MAX:
            pats[pat] = pats.get(pat, 0) + 1
        ov = _OVERLOAD.match(msg) if stem == 'core_tasker' else None
        if ov:
            took = float(ov.group(1))
            # slowest=: the task's own time; last task=: only the loop time is known
            task = (ov.group(3) or ov.group(2) or '-')[:40]
            task_s = float(ov.group(4)) if ov.group(4) else took
            od = res['overload']
            od['count'] += 1
            od['max_s'] = _max(od['max_s'], took)
            if msg.endswith('(first round after start)'):
                od['first'] += 1
            t = od['by_task'].setdefault(task, {'count': 0, 'max_s': None, 'sum_s': 0.0})
            t['count'] += 1
            t['max_s'] = _max(t['max_s'], task_s)
            t['sum_s'] = round(t['sum_s'] + task_s, 2)
    return res


# ------------------------------------------------------------------ periodic dump
def read_dump(paths, call: str = '', since: float = 0.0, until: float = 0.0) -> dict:
    """ {'samples': n, 'first', 'last', 'links': {key: link}, 'ports': {id: port}, 'queues': {name: max},
    'skipped': n, 'errors': [..]} """
    res = {'samples': 0, 'first': None, 'last': None, 'links': {}, 'ports': {}, 'queues': {}, 'proc': [],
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
        proc = snap.get('proc')
        if isinstance(proc, dict) and len(res['proc']) < PROC_MAX:
            row = {k: _num(proc.get(k)) for k in PROC_FIELDS}
            if any(v is not None for v in row.values()):
                row['ts'] = ts
                res['proc'].append(row)
        for p in snap.get('ports') or []:
            if isinstance(p, dict):
                _dump_port(res['ports'], p)
        for name, val in (snap.get('queues') or {}).items():
            if isinstance(name, str) and _NAME.match(name):
                res['queues'][name] = _max(res['queues'].get(name), val)
    res['proc'].sort(key=lambda r: r['ts'])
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
def evaluate(dump_paths, debug_paths, call: str = '', since: float = 0.0, until: float = 0.0,
             main_paths=None) -> dict:
    call = clean_call(call)
    res = {'call': call, 'since': since or None, 'until': until or None,
           'dump': read_dump(dump_paths, call, since, until),
           'debug': read_debug(debug_paths, call, since, until)}
    if main_paths is not None:
        res['main'] = read_main(main_paths, since, until)
    return res


def _trend_rows(rows: list, n: int) -> list:
    """ at most n rows spread evenly, the first and the last always in """
    if len(rows) <= n:
        return rows
    step = (len(rows) - 1) / (n - 1)
    return [rows[round(i * step)] for i in range(n)]


def _format_proc(rows: list) -> list:
    out = []
    if not rows:
        return out
    first, last = rows[0], rows[-1]
    hours = (last['ts'] - first['ts']) / 3600.0
    out.append('  Process     ' + '  '.join(f'{k:>10}' for k in PROC_FIELDS))
    for r in _trend_rows(rows, PROC_ROWS):
        out.append(f"  {fmt_time(r['ts'])[5:16]} " + '  '.join(f'{_s(r.get(k)):>10}' for k in PROC_FIELDS))
    if hours > 0 and first.get('rss_kb') is not None and last.get('rss_kb') is not None:
        out.append(f"  RSS {first['rss_kb']} -> {last['rss_kb']} kB in {hours:.1f} h "
                   f"({(last['rss_kb'] - first['rss_kb']) / hours:+.0f} kB/h)")
    return out


def _format_main(main: dict) -> list:
    out = ['', f"Main log: {main['files']} file(s), {main['lines']} lines, starts {main['starts']}, "
               f"tracebacks {main['tracebacks']}",
           '  Levels: ' + ', '.join(f'{k}={v}' for k, v in sorted(main['levels'].items()))]
    if main['hours']:
        out.append('  WARNING/ERROR per hour:')
        for hour in sorted(main['hours']):
            h = main['hours'][hour]
            out.append(f"    {hour}h  W {h.get('WARNING', 0):>4}  E {h.get('ERROR', 0):>3}  C {h.get('CRITICAL', 0):>2}")
    od = main['overload']
    if od['count']:
        first = f", {od['first']} in the first round after start" if od.get('first') else ''
        out.append(f"  Core tasker overload: {od['count']} lines, max {od['max_s']} s{first}; "
                   f"by slowest task (older logs: last task):")
        for task, t in sorted(od['by_task'].items(), key=lambda kv: -kv[1]['count']):
            out.append(f"    {task:<28} {t['count']:>4} x  max {t['max_s']} s  sum {t['sum_s']} s")
    for level in ('CRITICAL', 'ERROR', 'WARNING', 'INFO'):
        pats = main['patterns'].get(level)
        if not pats:
            continue
        top = sorted(pats.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP if level != 'INFO' else 10]
        out.append(f'  Top {level} ({len(pats)} patterns):')
        for pat, n in top:
            out.append(f'    {n:>6}  {pat}')
    for err in main['errors']:
        out.append(f'Not read: {err}')
    return out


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
    out += _format_proc(dump['proc'])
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
    if res.get('main') is not None:
        out += _format_main(res['main'])
    if not dump['samples'] and not debug['lines'] and not (res.get('main') or {}).get('lines'):
        out.append('')
        out.append('Nothing found (dump off? station debug off? wrong --call or time range?)')
    return '\n'.join(out)


def to_json(res: dict) -> str:
    return json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='PoPT station evaluation: summary of popt_dump.jsonl, '
                                             'station_debug.log and (--main) the main log (offline, read only)')
    ap.add_argument('--logs', default=os.path.join('data', 'logs'),
                    help='folder of the files (default data/logs); rotated copies .1/.2 are read too')
    ap.add_argument('--dump', action='append', help='dump file(s) instead of <logs>/popt_dump.jsonl')
    ap.add_argument('--debug', action='append', help='debug file(s) instead of <logs>/station_debug.log')
    ap.add_argument('--call', default='', help='only this call (without SSID: every SSID)')
    ap.add_argument('--since', default='', help='from local time YYYY-MM-DD HH:MM[:SS]')
    ap.add_argument('--until', default='', help='up to local time YYYY-MM-DD HH:MM[:SS]')
    ap.add_argument('--main', action='store_true',
                    help='also the main log <logs>/popt*.log: levels per hour, top patterns, tasker stalls')
    ap.add_argument('--mainlog', action='append', help='main log file(s) (implies --main)')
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
    main_paths = None
    if args.mainlog or args.main:
        main_paths = args.mainlog or main_log_set(args.logs)
    res = evaluate(dump_paths, debug_paths, args.call, since, until, main_paths)
    print(to_json(res) if args.json else format_text(res))
    return 0


if __name__ == '__main__':
    sys.exit(main())

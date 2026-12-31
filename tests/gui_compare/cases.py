"""
PRIO 176 window comparison, the shared part of the test modules (KOORDINATION>TESTWACHE-125/129/132):

    classify(key, local, remote)   the findings of one window: diff, masked, leak, error, log, slow, empty
    ALLOWED                        known open findings (key, what) -> reason; only shrinks
    CompareCase                    a test class with one pair of processes (run.Pair) and one test method per
                                   window key (add_methods); the table with the seconds per window at the end

Agents: a quick look at the windows of a change with POPT_FUNK_GC_ONLY=<part of the key> ('.' between several,
':' and '-' as '_', e.g. POPT_FUNK_GC_ONLY=menu_security.converse_settings).
"""
import json
import os
import re
import shutil
import sys
import unittest

from gui_compare import masks, snap
from gui_compare.run import Pair
from gui_compare.windows import VOLATILE
from tests.display_ok import display_ok

SHOWN = int(os.environ.get('POPT_FUNK_GC_SHOW', '6'))     # differences shown per window

# (window key, 'diff' | 'error' | 'empty') -> reason; only shrinks. 'log' and 'slow' are in the table and the GC176
# lines only (they follow the host's load: a loaded slot has 'GUI-Tasker: overload' locally too)
# known findings that come and go with the timing (seen both ways): allowed, but not under the shrink rule
FLAKY = {
}
RATCHET = ('diff', 'error', 'empty', 'leak')     # 'masked' (gui_compare/masks.py) never fails, never in ALLOWED
# B32 (lücken-audit, user 29.12.): the remote GUI as operator / viewer gets redacted and refused answers - its windows
# differ from the local ones on purpose; red there is only what breaks or leaks: no take, an exception in the
# remote GUI (error) and a plain value at a mask place (leak). ALLOWED is the admin list and does not apply
ROLE_RATCHET = ('error', 'leak', 'crash', 'admin_leak', 'admin_stale')
# B32: a GUI reader that breaks on a redacted value mostly logs and goes on - a remote log line with a Python error
# (not a refusal by role or by 'local only', which a role run expects) is red as 'crash'
CRASH = re.compile(r'Traceback|\b(TypeError|KeyError|AttributeError|ValueError|IndexError|UnboundLocalError|'
                   r'ZeroDivisionError|RecursionError|TclError)\b')
ALLOWED = {
    # PRIO 172 done (A13, R83): prefix, port rows and DX port come from the station; an unset password came as
    # '***' (leaks.redact_result) and read "password is set" - now ''. Left: the remote GUI's own hint line
    ('settings:mqtt_settings', 'diff'): 'remote GUI hint line only (what is off cannot be switched on, step-up)',
    # local-only parts: the remote window shows a hint instead - Security to read (MASKED or a finding)
    ('window:remote_gpio', 'diff'): 'remote GPIO only at the core computer, Security reading pending',
    ('window:dualPort_monitor', 'empty'): 'dual port monitor without a dual port in the seed',
    # pages that exist only with their hardware: the local page is empty too
    ('settings:1-Wire', 'empty'): '1-Wire page without 1-Wire hardware (test computers)',
    ('settings:GPIO', 'empty'): 'GPIO page without GPIO hardware (test computers)',
    # GCV-23 (31.12., a finding, not wanted - only shrinks): the remote RX-Echo page always says its core values
    # (rx_echo_cfg) were not loaded - it reads settings.rx_echo, never the mirror area
    ('settings:RX-Echo', 'diff'): 'GCV-23: remote RX-Echo page with the "shows defaults" line for good',
    ('settings:MCast', 'diff'): 'GCV-23: remote MCast page "shows defaults" (mcast_cfg) in the full run',
}


# B32 SOLL (SECURITY>KOORDINATION-848): the fields a role must not see in plain - per role, window and widget path the
# form the remote GUI shows instead: empty, notice (a hint text) or redacted ('***'). Taken from a dump run
# (POPT_FUNK_GC_DUMP=1: the fields admin sees remote as local, the role not); red when the remote GUI of the role
# shows the local plain value (admin_leak) or a listed field is gone from the local window (admin_stale: renew the
# table). Built by tests/gui_compare/admin_fields_b32.py from the dump.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'admin_fields_b32.json'), encoding='utf-8') as _fh:
    ADMIN_FIELDS = json.load(_fh)


def _filled(v) -> bool:
    if v is None:
        return False
    kind, val = v
    if kind == 'tree':
        return bool(val.get('rows'))
    return str(val).strip() not in ('', '–', '-', '0', 'None', '[]')


def admin_fields(role: str, key: str, local: dict, remote: dict) -> dict:
    """ {'admin_leak': [...], 'admin_stale': [...]} for the listed fields of role in window key """
    out = {}
    lrows = {r[0]: [r[1], r[2]] for r in local.get('rows', [])}
    rrows = {r[0]: [r[1], r[2]] for r in remote.get('rows', [])}
    for path, form in ADMIN_FIELDS.get(role, {}).get(key, {}).items():
        lv, rv = lrows.get(path), rrows.get(path)
        if lv is None:
            out.setdefault('admin_stale', []).append(f'{path}: no longer in the local window ({form})')
            continue
        if not _filled(lv):
            continue                    # nothing to hide this time
        if rv == lv:
            bad = 'the plain value'
        elif form == 'empty' and _filled(rv):
            bad = f'{str(rv)[:80]} instead of nothing'
        elif form == 'redacted' and '***' not in str(rv):
            bad = f'{str(rv)[:80]} instead of ***'
        elif lv[0] in ('entry', 'text') and rv is not None and len(str(lv[1])) > 3 and str(lv[1]) in str(rv[1]):
            # a value inside a longer text (a label's own heading inside a hint is no data: entries and texts only)
            bad = 'the plain value inside its text'
        else:
            continue
        out.setdefault('admin_leak', []).append(f'{path}: {role} sees {bad} (local {str(lv)[:80]}; expected {form})')
    return out


def classify(key: str, local: dict, remote: dict, clear_net: bool = True) -> dict:
    """ {'diff': [...], 'error': [...], 'log': [...], 'slow': [...], 'empty': [...]} - empty lists are left out.
        clear_net: the station ran as clear_net (masks.window_verdict) """
    found = {}
    if local.get('missing') or remote.get('missing'):
        found['error'] = [f"no take of the {'local' if local.get('missing') else 'remote'} side"]
    volatile = VOLATILE.get(key, ())
    d = snap.diff(snap.drop_volatile(local.get('rows', []), volatile), snap.drop_volatile(remote.get('rows', []),
                                                                                          volatile))
    plain_diffs = []
    for item in d:
        verdict = masks.window_verdict(key, item[0], item[1], item[2], clear_net)
        if verdict:
            found.setdefault(verdict, []).append(snap.explain(item))
        else:
            plain_diffs.append(item)
    # positive check (SECURITY>TESTWACHE-1): a listed mask place equal on both sides with a plain value is a leak
    lrows = {r[0]: [r[1], r[2]] for r in local.get('rows', [])}
    rrows = {r[0]: [r[1], r[2]] for r in remote.get('rows', [])}
    for path, lv in lrows.items():
        if path in rrows and rrows[path] == lv and masks.window_verdict(key, path, lv, rrows[path], clear_net) == 'leak':
            found.setdefault('leak', []).append(f'{path}: remote shows the plain value {str(lv)[:80]}')
    if plain_diffs:
        found['diff'] = [snap.explain(item) for item in plain_diffs]
    errors = [f'{side}: {e}' for side, take in (('local', local), ('remote', remote)) for e in take.get('errors', [])]
    if errors:
        found['error'] = found.get('error', []) + errors
    logs = [f'{side}: {e}' for side, take in (('local', local), ('remote', remote)) for e in take.get('logs', [])]
    if logs:
        found['log'] = logs
    slow = [f'{side}: {s} s' for side, take in (('local', local), ('remote', remote)) for s in take.get('slow', [])]
    if slow:
        found['slow'] = slow
    if not snap.filled(local.get('rows', [])):
        found['empty'] = ['the local window shows nothing - no comparison']
    return found


def table(results: dict) -> str:
    lines = ['| Fenster | s | gleich | Unterschied | MASKED | LEAK | Fehler | Log | langsam |',
             '|---|---|---|---|---|---|---|---|---|']
    for key, (found, sec) in results.items():
        lines.append(f"| {key} | {sec} | {'ja' if not found.get('diff') and not found.get('empty') else '-'} | "
                     f"{len(found.get('diff', []))} | {len(found.get('masked', []))} | {len(found.get('leak', []))} | "
                     f"{len(found.get('error', []))} | {len(found.get('log', []))} | "
                     f"{max([float(s.split(': ')[1][:-2]) for s in found.get('slow', [])] or [0])} |")
    return '\n'.join(lines)




def _flat(text: str) -> str:
    return re.sub(r'[^a-z0-9]+', '_', text.lower())


def only(keys) -> list:
    """ POPT_FUNK_GC_ONLY: parts of keys, separated by '.', ':' and '-' written as '_' (pi_suite passes only
    [A-Za-z0-9_.-]): POPT_FUNK_GC_ONLY=menu_security.converse_settings """
    pick = [_flat(p) for p in os.environ.get('POPT_FUNK_GC_ONLY', '').split('.') if p]
    return [k for k in keys if not pick or any(p in _flat(k) for p in pick)]


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class CompareCase(unittest.TestCase):
    KEYS = ()
    LINE_S = 0.0
    ROLE = ''           # '' / 'admin': the full comparison; 'operator' / 'viewer': B32, see ROLE_RATCHET
    OPEN_QUERY = ''     # B32 SOLL counter check only: queries the test station opens for every role
    ENV = {}            # value comparison (test_gui_compare_values_p176): GC_SEED=values for the station

    @classmethod
    def setUpClass(cls):
        cls.results = {}
        cls.pair = None
        if not only(tuple(cls.KEYS) + tuple(f'noapply_{t}' for t in getattr(cls, 'NOAPPLY', ()))
                    + tuple(f'noapply_{t}' for t in getattr(cls, 'NOAPPLY_LOCAL', ()))
                    + tuple(getattr(cls, 'STATES', ())) + tuple(getattr(cls, 'CHANGES', ()))):
            raise unittest.SkipTest('no window of POPT_FUNK_GC_ONLY here')
        cls.pair = Pair(cls.LINE_S, role=cls.ROLE, open_query=cls.OPEN_QUERY, env=cls.ENV)
        cls.pair.start()

    @classmethod
    def tearDownClass(cls):
        if cls.pair is None:
            return
        rc = cls.pair.stop()
        print(f'\nPRIO 176 local <-> remote ({cls.__name__}, line {cls.LINE_S} s, rc {rc})\n'
              + table(cls.results), file=sys.stderr)
        shutil.rmtree(cls.pair.base, ignore_errors=True)

    def check(self, key):
        if key not in only([key]):
            self.skipTest('not in POPT_FUNK_GC_ONLY')
        local, remote, sec = self.pair.ask(key)
        found = classify(key, local, remote, getattr(self.pair, 'clear_net', True))
        type(self).results[key] = (found, sec)
        if os.environ.get('POPT_FUNK_GC_DUMP') == '1':      # B32 SOLL: every field, for the admin-field table
            print('GC176J ' + json.dumps({'key': key, 'role': self.ROLE or 'admin',
                                          'rows': [local.get('rows', []), remote.get('rows', [])]},
                                         default=str), file=sys.stderr)
        for what, items in found.items():
            for item in items[:SHOWN]:
                print(f'GC176 {key} {what}: {str(item)[:600]}', file=sys.stderr)
        role = self.ROLE not in ('', 'admin')
        if role:
            for what, items in admin_fields(self.ROLE, key, local, remote).items():
                found[what] = items
                for item in items[:SHOWN]:
                    print(f'GC176 {key} {what}: {str(item)[:600]}', file=sys.stderr)
            crash = [e for e in found.get('log', []) if e.startswith('remote:') and CRASH.search(e)]
            if crash:
                found['crash'] = crash
                for item in crash[:SHOWN]:
                    print(f'GC176 {key} crash: {str(item)[:600]}', file=sys.stderr)
            new = {what: items[:SHOWN] for what, items in found.items() if what in ROLE_RATCHET}
        else:
            new = {what: items[:SHOWN] for what, items in found.items() if what in RATCHET
                   and (key, what) not in ALLOWED and (key, what) not in FLAKY}
        logs = ''
        for side, take in (('station', local), ('remote', remote)):
            if take.get('missing'):
                logs += f'\n--- {side}.log (tail) ---\n' + self.pair.log(side)[-2500:]
        self.assertEqual({}, new, f'{key}: local and remote window differ (PRIO 176{", " + self.ROLE if role else ""})'
                                  f'{logs}')
        if role:
            return
        gone = sorted(what for (k, what) in ALLOWED if k == key and what not in found)
        self.assertEqual([], gone, f'{key}: fixed - take ({key!r}, what) out of ALLOWED (the list only shrinks)')


def add_methods(cls):
    """ one test method per key of cls.KEYS: test_<key> """
    for key in cls.KEYS:
        name = 'test_' + re.sub(r'\W+', '_', key).strip('_')
        setattr(cls, name, lambda self, k=key: self.check(k))
    return cls

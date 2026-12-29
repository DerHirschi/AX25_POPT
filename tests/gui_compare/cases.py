"""
PRIO 176 window comparison, the shared part of the test modules (KOORDINATION>TESTWACHE-125/129/132):

    classify(key, local, remote)   the findings of one window: diff, masked, leak, error, log, slow, empty
    ALLOWED                        known open findings (key, what) -> reason; only shrinks
    CompareCase                    a test class with one pair of processes (run.Pair) and one test method per
                                   window key (add_methods); the table with the seconds per window at the end

Agents: a quick look at the windows of a change with POPT_FUNK_GC_ONLY=<part of the key> ('.' between several,
':' and '-' as '_', e.g. POPT_FUNK_GC_ONLY=menu_security.converse_settings).
"""
import os
import re
import shutil
import sys
import unittest

from gui_compare import masks, snap
from gui_compare.run import Pair
from gui_compare.windows import VOLATILE

SHOWN = int(os.environ.get('POPT_FUNK_GC_SHOW', '6'))     # differences shown per window

# (window key, 'diff' | 'error' | 'empty') -> reason; only shrinks. 'log' and 'slow' are in the table and the GC176
# lines only (they follow the host's load: a loaded slot has 'GUI-Tasker: overload' locally too)
# known findings that come and go with the timing (seen both ways): allowed, but not under the shrink rule
FLAKY = {
    ('window:system_schema', 'diff'): 'PRIO 176 finding 29.12.: schema texts differ now and then (start timing)',
}
RATCHET = ('diff', 'error', 'empty', 'leak')     # 'masked' (gui_compare/masks.py) never fails, never in ALLOWED
ALLOWED = {
    # PRIO 172 (until the rebuild): the remote GUI shows the config of its own computer, not the station's
    ('settings:port', 'diff'): 'PRIO 172: port settings page empty (own config of the remote computer)',
    ('settings:stat_settings', 'diff'): 'PRIO 172: station page empty',
    ('settings:converse_settings', 'diff'): 'PRIO 172: converse partners empty, port "-"',
    ('settings:mqtt_settings', 'diff'): 'PRIO 172 family: MQTT prefix without the station call (own config)',
    ('sett:aprs_sett', 'diff'): 'PRIO 172 family: APRS settings without the port rows (own config)',
    ('sett:pms_all_sett', 'diff'): 'PRIO 172 family: BBS settings - forward ports, mail beacon per port, counters; '
                                   'mail server state local only',
    ('routing', 'diff'): 'PRIO 172 family: routing config tab - no NODE station, node call empty (own config)',
    ('mh', 'diff'): 'PRIO 172 family: MH DX alarm port row missing (CfgMirror.get_port_CFGs of the remote side)',
    ('menu:new_conn', 'diff'): 'PRIO 172 family: own call choice empty (station list of the own config)',
    ('window:new_conn', 'diff'): 'PRIO 172 family: own call choice empty',
    ('window:dx_mode', 'diff'): 'PRIO 172 family: port name missing ("0 (no radio)")',
    ('window:aprs_mon', 'diff'): 'PRIO 172 family: own call of the APRS chat empty',
    ('window:aprs_msg', 'diff'): 'PRIO 172 family: own call empty',
    ('window:port_group', 'diff'): 'PRIO 172 family: "not listed: port 0" missing (own port list)',
    ('menu:block_list', 'diff'): 'PRIO 176 finding 29.12.: block list - "data not readable", port allow list '
                                 'empty, incoming mode shown wrong (allow off)',
    # local-only parts: the remote window shows a hint instead - Security to read (MASKED or a finding)
    ('menu:security', 'diff'): 'security overview local only ("Data not readable"), Security reading pending',
    ('menu:user_db', 'diff'): 'PRP FTP code local only (make/remove), Security reading pending',
    ('window:remote_gpio', 'diff'): 'remote GPIO only at the core computer, Security reading pending',
    ('window:dualPort_monitor', 'empty'): 'dual port monitor without a dual port in the seed',
    # pages that exist only with their hardware: the local page is empty too
    ('settings:1-Wire', 'empty'): '1-Wire page without 1-Wire hardware (test computers)',
    ('settings:GPIO', 'empty'): 'GPIO page without GPIO hardware (test computers)',
}


def classify(key: str, local: dict, remote: dict) -> dict:
    """ {'diff': [...], 'error': [...], 'log': [...], 'slow': [...], 'empty': [...]} - empty lists are left out """
    found = {}
    if local.get('missing') or remote.get('missing'):
        found['error'] = [f"no take of the {'local' if local.get('missing') else 'remote'} side"]
    volatile = VOLATILE.get(key, ())
    d = snap.diff(snap.drop_volatile(local.get('rows', []), volatile), snap.drop_volatile(remote.get('rows', []),
                                                                                          volatile))
    plain_diffs = []
    for item in d:
        verdict = masks.window_verdict(key, item[0], item[1], item[2])
        if verdict:
            found.setdefault(verdict, []).append(snap.explain(item))
        else:
            plain_diffs.append(item)
    # positive check (SECURITY>TESTWACHE-1): a listed mask place equal on both sides with a plain value is a leak
    lrows = {r[0]: [r[1], r[2]] for r in local.get('rows', [])}
    rrows = {r[0]: [r[1], r[2]] for r in remote.get('rows', [])}
    for path, lv in lrows.items():
        if path in rrows and rrows[path] == lv and masks.window_verdict(key, path, lv, rrows[path]) == 'leak':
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


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class CompareCase(unittest.TestCase):
    KEYS = ()
    LINE_S = 0.0

    @classmethod
    def setUpClass(cls):
        cls.results = {}
        cls.pair = None
        if not only(cls.KEYS):
            raise unittest.SkipTest('no window of POPT_FUNK_GC_ONLY here')
        cls.pair = Pair(cls.LINE_S)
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
        found = classify(key, local, remote)
        type(self).results[key] = (found, sec)
        for what, items in found.items():
            for item in items[:SHOWN]:
                print(f'GC176 {key} {what}: {str(item)[:600]}', file=sys.stderr)
        new = {what: items[:SHOWN] for what, items in found.items() if what in RATCHET and (key, what) not in ALLOWED
               and (key, what) not in FLAKY}
        logs = ''
        for side, take in (('station', local), ('remote', remote)):
            if take.get('missing'):
                logs += f'\n--- {side}.log (tail) ---\n' + self.pair.log(side)[-2500:]
        self.assertEqual({}, new, f'{key}: local and remote window differ (PRIO 176){logs}')
        gone = sorted(what for (k, what) in ALLOWED if k == key and what not in found)
        self.assertEqual([], gone, f'{key}: fixed - take ({key!r}, what) out of ALLOWED (the list only shrinks)')


def add_methods(cls):
    """ one test method per key of cls.KEYS: test_<key> """
    for key in cls.KEYS:
        name = 'test_' + re.sub(r'\W+', '_', key).strip('_')
        setattr(cls, name, lambda self, k=key: self.check(k))
    return cls

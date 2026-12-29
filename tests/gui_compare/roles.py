"""
PRIO 176 class LOCAL_ONLY per role (KOORDINATION>TESTWACHE-134/135): the remote GUI logs in as admin, operator or
viewer (accounts.ROLE_CALLS) and asks every query of the catalog once (way 'then', which also carries the slow
ones); the local GUI of the same core is the reference. Per name:

    ok        the role may (rank >= the query's role) and the remote side got the answer
    refused   the role may, but the remote side was refused   -> a FINDING (user rule: the remote GUI can do all
              the local one can), unless KNOWN (the list only shrinks; Security marks wanted ones)
    denied    the role may not and the remote side was refused -> as it must
    LEAK      the role may not and the remote side got the answer -> always red
    error     both sides failed alike (test arguments, no hardware) -> not counted

The full list (name, role of the query, local_only, remote text) is printed as GC176R lines and as a table.
"""
import json
import os
import shutil
import sys
import unittest

from gui_compare import iface
from gui_compare.run import run_pair
from tests.display_ok import display_ok

ROLES = ('viewer', 'operator', 'admin')


def rank(role: str) -> int:
    return ROLES.index(role) if role in ROLES else len(ROLES)


def classify(cat: dict, local: dict, remote: dict, role: str) -> dict:
    """ {name: (verdict, query role, local_only, remote text)} for the way 'then' """
    out = {}
    for key, a in local.items():
        if key == 'skipped' or not key.endswith(' then'):
            continue
        name = key.rsplit(' ', 1)[0]
        b = remote.get(key, {'ok': False, 'error': 'no record'})
        entry = cat.get(name, {})
        may = rank(role) >= rank(entry.get('role', 'admin'))
        if b.get('ok'):
            verdict = 'ok' if may else 'LEAK'
        elif not a.get('ok'):
            verdict = 'error'
        else:
            verdict = 'refused' if may else 'denied'
        out[name] = (verdict, entry.get('role', '?'), bool(entry.get('local_only')), str(b.get('error', ''))[:160])
    return out


def _load(out, side):
    path = os.path.join(out, side, 'iface.json')
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class RoleCase:
    ROLE = 'admin'
    KNOWN = {}          # name -> reason: refused although the role may (findings open; only shrinks)

    @classmethod
    def setUpClass(cls):
        cls.base, cls.out, cls.rc_station, cls.rc_remote = run_pair([], mode='iface', role=cls.ROLE, ways='then')
        with open(os.path.join(cls.out, 'catalog.json'), encoding='utf-8') as fh:
            cls.cat = json.load(fh)
        cls.found = classify(cls.cat, _load(cls.out, 'local'), _load(cls.out, 'remote'), cls.ROLE)
        counts = {}
        for verdict, *_rest in cls.found.values():
            counts[verdict] = counts.get(verdict, 0) + 1
        lines = [f'PRIO 176 LOCAL_ONLY role {cls.ROLE}: {len(cls.found)} queries, {counts}',
                 '| Name | Rolle | local_only | Ergebnis | Text fern |', '|---|---|---|---|---|']
        for name, (verdict, qrole, lo, text) in sorted(cls.found.items()):
            if verdict != 'ok':
                lines.append(f"| {name} | {qrole} | {'ja' if lo else ''} | {verdict} | {text.replace('|', '/')} |")
                print(f'GC176R {cls.ROLE} {verdict} {name} (role {qrole}, local_only {lo}): {text}', file=sys.stderr)
        print('\n' + '\n'.join(lines), file=sys.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def test_both_sides_ran(self):
        self.assertEqual((0, 0), (self.rc_station, self.rc_remote),
                         open(os.path.join(self.out, 'remote.log')).read()[-3000:])
        self.assertGreater(len(self.found), 200)

    def test_no_leak(self):
        self.assertEqual([], sorted(n for n, f in self.found.items() if f[0] == 'LEAK'),
                         f'{self.ROLE} got answers its role may not have (rights table core/ui_port/roles)')

    def test_no_new_refusal(self):
        self.assertEqual([], sorted(n for n, f in self.found.items() if f[0] == 'refused' and n not in self.KNOWN),
                         f'{self.ROLE} refused although the role may - the remote GUI must do what the local one does')

    def test_known_only_shrinks(self):
        self.assertEqual([], sorted(n for n in self.KNOWN if self.found.get(n, ('',))[0] != 'refused'),
                         'no longer refused - take it out of KNOWN (the list only shrinks)')

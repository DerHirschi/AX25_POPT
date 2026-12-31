import cli  # noqa: F401
"""
209 A2-I (KOORDINATION>CORE-299): replay of the onward connects captured at the interop island on TEST02 (LinBPQ,
Xnet, XRouter, TNN; test calls only, tests/fixtures/fwd_a2i_island.json). Each frame goes through
ax25Connection.onward_rx at its capture time, each line of ours through note_tx. TRACE: the calls the link takes
(in order), EXPECT_END: the open expectation at the end. KNOWN: the gaps the captures show, with the behaviour
proposed to the coordinator (none left):
- A2I-1 = GCV-107 (fixed): XRouter and Xnet answer 'C <alias>' with the call only ('MD5XRT:XRT5} Connected to
  MD5TNN', '*** connected to MD5LBQ'). The assignment is unknown on the island: the answer is a candidate, the
  prompt or C text naming the call confirms it.
- A2I-2 = GCV-108 (fixed): 'Downlink connect needs port number' (LinBPQ) and 'Port number required' (XRouter)
  end the expectation (fail).
- A2I-3 = GCV-109 (fixed): Xnet's '*** reconnected to MD5XNT' after an aborted connect (no hop on the stack) ends
  the expectation (M-12 without a hop).
"""
import json
import re
import os
import time
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from fwd_connect_matrix import Link, own_calls

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'fwd_a2i_island.json')

# case: (trace of calls, open expectation at the end)
EXPECT = {
    'A_LBQ5': ([], None),                  # GCV-108
    'A_MD5XNT': ([], None),
    'A_XRT5': ([], None),                  # GCV-108
    'B2_LBQ5': ([], None),
    'B3_LBQ5': ([], None),                  # GCV-108
    'B_LBQ5': (['MD5TNN'], 'XNT5'),
    'C_R1': ([], 'XNT5'),
    'C_R2': ([], None),
    'C_R3': (['MD5TNN'], None),          # GCV-107
    'C_R4': (['MD5LBQ', 'MD5XNT'], None),          # GCV-107
    'C_R5': (['MD5TNN', 'MD5XNT'], None),          # GCV-107
    'C_R6': (['MD5TNN'], None),
    'C_R7': (['MD5TNN', 'MD5LBQ'], 'MD4USR'),          # GCV-107
    'C_R8': ([], None),                     # GCV-109
    # DEV-TestBBS 31.12.: the far end of the onward connect is a stand-in on the same UDP place (MD5BSY answers DM,
    # MD5DSC ends after 12 s, MD5CTX sends only a C text, MD5SIL falls silent: T1/N2 at the node)
    'TB_X1': ([], None),                        # Xnet '*** busy from' + '*** reconnected to MD5XNT' in one frame
    'TB_X2': (['MD5DSC', 'MD5XNT'], None),      # far end ends: Xnet says only '*** reconnected to MD5XNT'
    'TB_X3': (['MD5CTX'], None),
    'TB_X4': (['MD5SIL', 'MD5XNT'], None),      # '*** link failure with' on the running hop, then the way back
    'TB_R1': ([], None),                        # XRouter: DM -> 'Failure with', no busy form
    'TB_R2': (['MD5DSC'], None),                # far end ends: XRouter ends our link, no text
    'TB_R3': (['MD5CTX'], None),
    'TB_R4': (['MD5SIL'], None),                # silent far end: XRouter ends our link after ~34 s, no text
    'TB_L1': ([], None),                        # LinBPQ 'Busy from'
    'TB_L2': (['MD5DSC'], None),                # far end ends: LinBPQ ends our link, no 'Returned to Node'
    'TB_L3': (['MD5CTX'], None),
    'TB_L4': (['MD5SIL'], None),                # silent far end: LinBPQ ends our link after ~50 s, no text
}
KNOWN = {}       # all decided and fixed: GCV-107, GCV-108, GCV-109 (KOORDINATION>CORE-303/304)


def cases() -> dict:
    with open(FIXTURE, encoding='utf-8') as f:
        return json.load(f)['faelle']


def replay(case: dict):
    """ (trace, open expectation, route results) of one capture """
    link = Link()
    link.conn.to_call_str = case['start']
    t0 = time.time() - 1000.0
    trace, routes = [], []
    with mock.patch.object(ax25Connection, 'LOG_BOOK'), own_calls():
        for kind, t, data in case['steps']:
            now = t0 + t
            if kind == 'tx':
                link.fwd.note_tx(data.encode('latin-1') + b'\r', now)
            elif kind == 'rx':
                with mock.patch.object(ax25Connection.time, 'time', lambda: now):
                    if ax25Connection.onward_rx(link.conn, data.encode('latin-1')):
                        trace.append(link.call())
            routes.append(link.fwd.route_result)
        exp = link.fwd.expecting(t0 + case['steps'][-1][1])
    return trace, (exp or {}).get('target'), routes


class Replay(unittest.TestCase):
    def test_every_case_has_an_expectation(self):
        self.assertEqual(sorted(cases()), sorted(EXPECT))
        self.assertTrue(set(KNOWN) <= set(EXPECT))

    def test_fixture_test_calls_only(self):
        with open(FIXTURE, encoding='utf-8') as f:
            text = f.read()
        self.assertNotRegex(text, r'192\.168\.')
        # every call-like word is a test call MD<n>xxx (no real call of the live net)
        for word in set(re.findall(r'\b[A-Z]{1,2}\d[A-Z]{1,3}\b', text)):
            self.assertRegex(word, r'^MD\d[A-Z]{1,3}$')

    def test_routes_confirmed_by_the_prompt(self):
        """ 7d: BPQ -> TNN and TNN -> BPQ (interlink) confirmed by the next prompt / C text """
        for name in ('B_LBQ5', 'C_R6', 'C_R7'):
            self.assertIn('confirmed', replay(cases()[name])[2], name)

    def test_routes_confirmed_by_the_c_text(self):
        """ 7d: a C text that names the expected call confirms the route (Xnet, XRouter, LinBPQ -> MD5CTX) """
        for name in ('TB_X3', 'TB_R3', 'TB_L3'):
            routes = replay(cases()[name])[2]
            self.assertIn('confirmed', routes, name)
            self.assertNotIn('uncertain', routes, name)

    def test_back_to_xnet_without_call_in_the_prompt(self):
        """ 7d: Xnet's prompt '=>' names no call: the way back after the link failure stays 'nicht eindeutig'
        once ROUTE_CHECK_S is over (TB_X4), it is never confirmed by '=>' alone """
        routes = replay(cases()['TB_X4'])[2]
        self.assertEqual(routes[-1], 'uncertain')

    def test_stand_in_frames_only_for_the_reader(self):
        """ the stand-ins' own frames ('gegenstelle') are not replayed; every TB_ case has its far-end log """
        for name, case in cases().items():
            if name.startswith('TB_'):
                self.assertTrue(case.get('gegenstelle'), name)
                self.assertTrue(all(k in ('rx', 'tx', 'ev') for k, _t, _d in case['steps']), name)


def _make(name):
    def test(self):
        trace, exp, _routes = replay(cases()[name])
        want = KNOWN[name][1:] if name in KNOWN else EXPECT[name]
        self.assertEqual((trace, exp), tuple(want))
    test.__doc__ = ' %s (%s) ' % (name, KNOWN[name][0] if name in KNOWN else 'as specified')
    return unittest.expectedFailure(test) if name in KNOWN else test


def _make_now(name):
    def test(self):
        """ the behaviour today (pinned until the coordinator decides) """
        trace, exp, _routes = replay(cases()[name])
        self.assertEqual((trace, exp), EXPECT[name])
    return test


for _name in EXPECT:
    setattr(Replay, 'test_case_' + _name, _make(_name))
    if _name in KNOWN:
        setattr(Replay, 'test_today_' + _name, _make_now(_name))


if __name__ == '__main__':
    unittest.main()

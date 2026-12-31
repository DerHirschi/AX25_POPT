import cli  # noqa: F401
"""
209 A2-I (KOORDINATION>CORE-299): replay of the onward connects captured at the interop island on TEST02 (LinBPQ,
Xnet, XRouter, TNN; test calls only, tests/fixtures/fwd_a2i_island.json). Each frame goes through
ax25Connection.onward_rx at its capture time, each line of ours through note_tx. TRACE: the calls the link takes
(in order), EXPECT_END: the open expectation at the end. KNOWN: the gaps the captures show, with the behaviour
proposed to the coordinator (expectedFailure until decided):
- A2I-1: XRouter and Xnet answer 'C <alias with digit>' with the call only ('MD5XRT:XRT5} Connected to MD5TNN',
  '*** connected to MD5LBQ'); target_matches takes a typed word with a digit as a call (GCV-73), so the hop never
  moves there. LinBPQ ('Connected to TNN5:MD5TNN') works.
- A2I-2: 'Downlink connect needs port number' (LinBPQ) and 'Port number required' (XRouter) leave the expectation
  open for FWD_CONNECT_WINDOW_S.
- A2I-3: Xnet's '*** reconnected to MD5XNT' after an aborted connect (no hop on the stack) leaves the expectation
  open (M-12 ends it only when a hop is taken off).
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
    'A_LBQ5': ([], 'MD4USR'),
    'A_MD5XNT': ([], None),
    'A_XRT5': ([], 'MD4USR'),
    'B2_LBQ5': ([], None),
    'B3_LBQ5': ([], 'MD4USR'),
    'B_LBQ5': (['MD5TNN'], 'XNT5'),
    'C_R1': ([], 'XNT5'),
    'C_R2': ([], None),
    'C_R3': ([], None),
    'C_R4': ([], None),
    'C_R5': ([], None),
    'C_R6': (['MD5TNN'], None),
    'C_R7': (['MD5LBQ'], 'MD4USR'),
    'C_R8': ([], 'XRT5'),
}
# proposals (KOORDINATION): case -> (gap, trace, expectation at the end)
KNOWN = {
    'A_LBQ5': ('A2I-2', [], None),
    'A_XRT5': ('A2I-2', [], None),
    'B3_LBQ5': ('A2I-2', [], None),
    'C_R3': ('A2I-1', ['MD5TNN'], None),
    'C_R4': ('A2I-1', ['MD5LBQ', 'MD5XNT'], None),
    'C_R5': ('A2I-1', ['MD5TNN', 'MD5XNT'], None),
    'C_R7': ('A2I-1', ['MD5TNN', 'MD5LBQ'], 'MD4USR'),
    'C_R8': ('A2I-3', [], None),
}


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

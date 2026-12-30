"""
CORE-262 (KOORDINATION, Testwache E11.20, FG 4.1): the remote GUI login must not tell by its answer time whether an
account exists. The real way: GuiListener over HTTP on 127.0.0.1, GuiApi with the real check_gui_login and
account_state on a stand-in user DB. Every refused case is timed against "known account, wrong password":
unknown call, entry without role, role without password, unreadable hash, blocked, not a call, empty password,
a lone surrogate as password, the login brake waiting. Rounds interleaved in a shuffled order (load hits all
cases alike); the low times (2nd lowest of 9) may differ by at most 20 % or 5 ms;
a case counts only if off the same way in each of 3 measurements. Before the fix the stand-in check cost the telnet
iterations (100000) against GUI_PW_ITERATIONS (200000): about half.
Calls MD<n>xxx, 127.0.0.1, port 0.
"""
import http.client
import random
import statistics
import sys
import time
import types
import unittest
import unittest.mock

import cli  # noqa: F401
from UserDB import rights_manager as rm
from ax25.ax25_ports.telnet.telnet_auth import hash_password
from test_gui_listener_loopback_r66 import JSON, LOCAL, Env

PW = 'Zq9-timing-pw-262'
ROUNDS = 9
TRIES = 3
REL, ABS_S = 0.20, 0.005


def _entry(role='', pw_hash=None, blocked=False):
    return types.SimpleNamespace(gui_role=role, gui_pw_hash=pw_hash, gui_pw_set='', blocked=blocked)


class _DB:
    def __init__(self, entries):
        self.entries = entries

    def get_entry(self, call, add_new=False):
        return self.entries.get(str(call or '').upper())


class TestLoginTiming(Env):
    def setUp(self):
        good = hash_password(PW, rm.GUI_PW_ITERATIONS)
        self.db = _DB({
            'MD1GUI': _entry('operator', good),
            'MD3ROL': _entry('', None),
            'MD4BLK': _entry('operator', good, blocked=True),
            'MD5NOH': _entry('viewer', None),
            'MD6BAD': _entry('admin', 'pbkdf2_sha256$x$y$z'),
        })
        for target, value in (('_default_db', lambda: self.db),
                              ('_cfg', lambda: types.SimpleNamespace(global_rights={'block_list': []}))):
            p = unittest.mock.patch.object(rm, target, value)
            p.start()
            self.addCleanup(p.stop)
        super().setUp()
        api = self.listener.api
        api._login_fn = None                        # the real check_gui_login
        api._account_fn = __import__('core.ui_port.net.api', fromlist=['account_state']).account_state

    def attempt(self, call, password, raw=None):
        c = http.client.HTTPConnection(LOCAL, self.port, timeout=10)
        try:
            body = raw if raw is not None else (
                '{"call": "%s", "password": "%s", "proto": ["gui/1"], "client": "test"}' % (call, password))
            h = {'Host': f'{LOCAL}:{self.port}', 'Content-Type': JSON}
            c.connect()
            t0 = time.perf_counter()
            c.request('POST', '/gui/v1/login', body=body.encode('ascii'), headers=h)
            r = c.getresponse()
            r.read()
            took = time.perf_counter() - t0
        finally:
            c.close()
        return r.status, took

    def cases(self):
        surrogate = '{"call": "MD1GUI", "password": "\\ud800x-%s", "proto": ["gui/1"], "client": "test"}' % PW
        return {
            'known_wrong_pw': lambda: self.attempt('MD1GUI', PW + 'x'),
            'unknown_call': lambda: self.attempt('MD7NEU', PW + 'x'),
            'entry_no_role': lambda: self.attempt('MD3ROL', PW + 'x'),
            'blocked': lambda: self.attempt('MD4BLK', PW),
            'role_no_pw': lambda: self.attempt('MD5NOH', PW + 'x'),
            'bad_hash': lambda: self.attempt('MD6BAD', PW + 'x'),
            'not_a_call': lambda: self.attempt('?', PW + 'x'),
            'empty_pw': lambda: self.attempt('MD1GUI', ''),
            'surrogate_pw': lambda: self.attempt('', '', raw=surrogate),
            'brake_waiting': self._waiting,
        }

    def _waiting(self):
        self.sec.wait = 5.0
        try:
            return self.attempt('MD1GUI', PW)
        finally:
            self.sec.wait = 0.0

    def measure(self):
        """ {case: low time}: the second lowest of ROUNDS interleaved tries - load on the test machine only adds
        time, the work of the check stays """
        cases = self.cases()
        times = {k: [] for k in cases}
        rng = random.Random(262 + len(self.runs))
        for name in cases:                          # warm-up: imports, first connection
            cases[name]()
        for _ in range(ROUNDS):
            order = list(cases)
            rng.shuffle(order)
            for name in order:
                status, took = cases[name]()
                self.assertEqual(status, 401, f'{name}: every case is refused alike')
                times[name].append(took)
        return {k: sorted(v)[1] for k, v in times.items()}

    def off(self, low):
        ref = low['known_wrong_pw']
        return {k: (m - ref) for k, m in low.items() if abs(m - ref) > max(REL * ref, ABS_S)}

    def test_same_answer_time_for_every_refusal(self):
        """ a case counts as off only if it is off, in the same direction, in every one of up to TRIES
        measurements (noise of a busy machine goes both ways, a leak does not) """
        self.runs = []
        suspects = None
        for _ in range(TRIES):
            low = self.measure()
            self.runs.append(low)
            print(f'\nCORE-262 low ms: { {k: round(m * 1000, 1) for k, m in low.items()} }', file=sys.stderr)
            self.assertGreater(low['known_wrong_pw'], 0.010, 'the check against the stored hash does real work')
            off = {k: (d > 0) for k, d in self.off(low).items()}
            suspects = off if suspects is None else {k: up for k, up in suspects.items() if off.get(k) is up}
            if not suspects:
                return
        ms = [{k: round(r[k] * 1000, 1) for k in suspects} for r in self.runs]
        refs = [round(r['known_wrong_pw'] * 1000, 1) for r in self.runs]
        self.fail(f'off "known account, wrong password" (ms {refs}) in every try: {ms}')

    def test_right_password_still_logs_in(self):
        status, _took = self.attempt('MD1GUI', PW)
        self.assertEqual(status, 200)

    def test_dummy_costs_the_gui_iterations(self):
        """ the stand-in work has the GUI parameters (not the telnet ones) """
        with unittest.mock.patch('hashlib.pbkdf2_hmac', return_value=b'\0' * 32) as kdf:
            self.assertFalse(rm.dummy_gui_verify('x'))
        self.assertEqual(kdf.call_args[0][0], 'sha256')
        self.assertEqual(kdf.call_args[0][3], rm.GUI_PW_ITERATIONS)


if __name__ == '__main__':
    unittest.main()

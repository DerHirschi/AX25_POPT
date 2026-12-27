"""
R72 load bug hunt L1 (KOORDINATION): answers of SET/PULSE kept on disk (prp/prp_ui/answer_keep.py, hub keep=).
A SET or PULSE whose answer was lost must not run again after a restart of the answering station; an unreadable
file or a write error means BUSY, never a second switch. Calls and keys are made up for the test.
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from prp.prp_gpio import proto as P
from prp.prp_gpio import wiring
from prp.prp_ui import answer_keep as ak
from prp.prp_ui import frame as dgram
from prp.prp_ui import hub as hub_mod
from prp.prp_ui.hub import PRPDatagramHub
from prp.prp_ui.ui_sig import UISigStore

KEY = bytes(range(16))
A, B = 'MD1ABC', 'MD2XYZ'
SET = P.req_set([(17, 1, 0)])
PULSE = P.req_pulse(17, 500)
READ = P.req_read(0)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class KeepTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, ak.FILE_NAME)
        self.mono = Clock(1000.0)
        self.wall = Clock(1.8e9)
        self.sec = mock.MagicMock()
        self.air, self.calls, self.done = [], [], []
        self.lose_b = 0
        self.a = self._hub('a', A, B, keep=False)
        self.b = self._hub('b', B, A)

    def _hub(self, name, own, peer, keep=True):
        store = UISigStore(os.path.join(self.dir, name + '.json'), clock=self.wall, security=lambda: self.sec)
        if not store.has_key(own, peer):
            store.set_key(own, peer, KEY)
        hub = PRPDatagramHub(store, lambda *f, _n=name: self.air.append((_n,) + f), lambda port: 100.0,
                             enabled=lambda: True, cfg=lambda: {'mode': 'aggressive'}, clock=self.mono,
                             rng=lambda: 0.0, req_id_start=lambda: 0,
                             answer_keep=ak.AnswerKeep(self.path, hub_mod.DUP_TTL_S, clock=self.wall) if keep
                             else None)
        if keep:
            hub.register_service(1, 'GPIO', self._service, keep=wiring.switches, refusal=wiring.busy_answer)
        return hub

    def _service(self, peer, data):
        self.calls.append(data)
        return b'\x83\x00ok'

    def _restart_b(self):
        self.b = self._hub('b', B, A)

    def _run(self, rounds=8, step=5.0):
        for _ in range(rounds):
            for hub in (self.a, self.b):
                hub.process()
            while self.air:
                src, _port, own, peer, vias, info = self.air.pop(0)
                if src == 'b' and self.lose_b:
                    self.lose_b -= 1
                    continue
                dst = self.b if src == 'a' else self.a
                dst.rx(0, {'pid_hex': '0xf0', 'payload': info, 'from_call_str': own, 'to_call_str': peer,
                           'via_calls_str_c_bit': [], 'axip_add': ('', 0)})
            self.mono.now += step
            self.wall.now += step

    def _request(self, data):
        return self.a.request(A, B, 0, 1, data, lambda ok, ans: self.done.append((ok, ans)))

    def test_lost_answer_and_restart_runs_once(self):
        """ the answer of a PULSE is lost, the Pi restarts: the repeat gets the stored answer, no second pulse """
        for data in (PULSE, SET):
            with self.subTest(data=data):
                self.calls, self.done = [], []
                self.lose_b = 1
                self.assertTrue(self._request(data))
                self._run(rounds=2)                             # sent, run at the Pi, its answer lost
                self.assertEqual(self.calls, [data])
                self._restart_b()
                with self.assertLogs(level='INFO') as logs:
                    self._run(rounds=10)
                self.assertEqual(self.calls, [data])                # ran once
                self.assertEqual(self.done, [(True, b'\x83\x00ok')])
                self.assertTrue(any('before the restart' in m for m in logs.output))

    def test_counter_check_without_keep_runs_twice(self):
        """ counter-check: the same story without answer_keep (the code before) pulses twice """
        self.b = self._hub('b', B, A, keep=False)
        self.b.register_service(1, 'GPIO', self._service)
        self.lose_b = 1
        self._request(PULSE)
        self._run(rounds=2)
        self.b = self._hub('b', B, A, keep=False)
        self.b.register_service(1, 'GPIO', self._service)
        self._run(rounds=10)
        self.assertEqual(self.calls, [PULSE, PULSE])

    def test_running_at_the_stop_answers_busy(self):
        keep = ak.AnswerKeep(self.path, hub_mod.DUP_TTL_S, clock=self.wall)
        keep.load()
        keep.put(A, 1, 0, PULSE, None)                              # written before the service ran, then the stop
        self._restart_b()
        self._request(PULSE)
        self._run(rounds=4)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.done, [(True, P.ans_error(P.T_PULSE, P.ST_BUSY))])

    def test_unreadable_file_refuses_switching_for_the_ttl(self):
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write('{kaputt')
        with self.assertLogs(level='WARNING'):
            self._restart_b()
        self._request(SET)
        self._run(rounds=4)                                         # BUSY (WARNING, throttled per peer)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.done[-1], (True, P.ans_error(P.T_SET, P.ST_BUSY)))
        self._request(READ)                                         # not a switching kind: runs
        self._run(rounds=4)
        self.assertEqual(self.calls, [READ])
        self.mono.now += hub_mod.DUP_TTL_S
        self.wall.now += hub_mod.DUP_TTL_S
        self._request(P.req_set([(18, 1, 0)]))                      # after the TTL: runs, file written anew
        self._run(rounds=4)
        self.assertEqual(self.calls[-1], P.req_set([(18, 1, 0)]))
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['version'], ak.FILE_VERSION)

    def test_write_error_means_busy_not_run(self):
        with mock.patch.object(ak.AnswerKeep, '_save', side_effect=OSError('disk full')):
            self._request(SET)
            self._run(rounds=4)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.done, [(True, P.ans_error(P.T_SET, P.ST_BUSY))])

    def test_read_is_not_kept(self):
        self._request(READ)
        self._run(rounds=4)
        self.assertEqual(self.calls, [READ])
        self.assertFalse(os.path.exists(self.path))

    def test_load_drops_old_entries_and_keeps_at_most_entries_max(self):
        keep = ak.AnswerKeep(self.path, hub_mod.DUP_TTL_S, clock=self.wall)
        keep.load()
        keep.put(A, 1, 0, SET, b'old')
        self.wall.now += hub_mod.DUP_TTL_S + 1
        keep.put(A, 1, 1, SET, b'new')
        loaded = ak.AnswerKeep(self.path, hub_mod.DUP_TTL_S, clock=self.wall).load()
        self.assertEqual([(e[2], e[4]) for e in loaded], [(1, b'new')])
        for n in range(ak.ENTRIES_MAX + 5):
            keep.put('MD%dAAA' % (n % 9), 1, n & 0xFF, bytes([3, n & 0xFF]), b'x')
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(len(json.load(f)['entries']), ak.ENTRIES_MAX)

    def test_entry_from_the_future_kept_only_up_to_the_ttl(self):
        """ SECURITY>PRP-86 KANN 1: the clock set back - an entry up to the TTL ahead is kept, further ahead
        it goes on load and on save """
        keep = ak.AnswerKeep(self.path, hub_mod.DUP_TTL_S, clock=self.wall)
        keep.load()
        keep.put(A, 1, 0, SET, b'near')
        keep.put(A, 1, 1, SET, b'far')
        self.wall.now -= hub_mod.DUP_TTL_S / 2                      # clock set back: both still in the window
        self.assertEqual(len(ak.AnswerKeep(self.path, hub_mod.DUP_TTL_S, clock=self.wall).load()), 2)
        self.wall.now -= hub_mod.DUP_TTL_S                          # now 1.5 TTL behind the entries
        self.assertEqual(ak.AnswerKeep(self.path, hub_mod.DUP_TTL_S, clock=self.wall).load(), [])
        keep.put(A, 1, 2, SET, b'now')
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual([e['req_id'] for e in json.load(f)['entries']], [2])

    @unittest.skipIf(os.name == 'nt', 'symlinks')
    def test_links_never_followed(self):
        target = os.path.join(self.dir, 'elsewhere.json')
        with open(target, 'w', encoding='utf-8') as f:
            f.write('{"version": 1, "entries": []}')
        os.symlink(target, self.path)
        keep = ak.AnswerKeep(self.path, hub_mod.DUP_TTL_S, clock=self.wall)
        with self.assertLogs(level='WARNING'):
            self.assertEqual(keep.load(), [])
        self.assertTrue(keep.refusing())                            # a link counts as unreadable
        with self.assertRaises(OSError):
            keep.put(A, 1, 0, SET, None)
        os.remove(self.path)
        os.symlink(target, self.path + '.new')                      # a link as the temp file: removed, not used
        keep.put(A, 1, 0, SET, b'ok')
        self.assertFalse(os.path.islink(self.path))
        with open(target, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['entries'], [])

    def test_broken_entries_count_as_unreadable(self):
        for bad in ({'version': 2, 'entries': []}, {'version': 1, 'entries': [{'peer': A}]},
                    {'version': 1, 'entries': [{'peer': A, 'service': 1, 'req_id': 300, 'data': '03',
                                                'answer': None, 'wall': 1.0}]}):
            with open(self.path, 'w', encoding='utf-8') as f:
                json.dump(bad, f)
            keep = ak.AnswerKeep(self.path, hub_mod.DUP_TTL_S, clock=self.wall)
            with self.assertLogs(level='WARNING'):
                keep.load()
            self.assertTrue(keep.refusing())

    def test_gpio_kinds(self):
        self.assertTrue(wiring.switches(SET))
        self.assertTrue(wiring.switches(PULSE))
        for data in (READ, P.req_list(0), P.req_sens(0), b''):
            self.assertFalse(wiring.switches(data))
        self.assertEqual(dgram.DATA_MAX, ak.ANSWER_MAX)
        with self.assertRaises(ValueError):
            self.b.register_service(2, 'X', self._service, keep=wiring.switches)       # keep needs refusal


if __name__ == '__main__':
    unittest.main()

"""
Accept question for incoming files (DEV-FileTransfer S6, ax25/ax25_ft/ft_ask.py, rx_policy 'ask'):
the protocol waits without answering the sender until the operator decides or the deadline passes
(then rx_policy_headless). All three protocols over the FT loopback. Call signs MD<n>xxx, temp dirs only.
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ax25.ax25_ft import ft_ask
from ax25.ax25_ft.ft_rx_guard import decide_rx
from ft_loopback import ft_env, tree_files
from test_ft_didadit import PrepLoopback

DATA = bytes(range(256)) * 8
PROTOS = (('AutoBin', 'SRC.BIN'), ('Yapp', 'src.bin'), ('DIDADIT', 'src.bin'))


class _Base(unittest.TestCase):
    def setUp(self):
        ft_ask.clear()
        ft_ask.set_available(True)
        self.addCleanup(ft_ask.set_available, False)
        self.addCleanup(ft_ask.clear)
        self.base = tempfile.mkdtemp(prefix='ft_ask_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def files(self):
        return [n for n in tree_files(self.dl) if not n.startswith('.popt_ft')]

    def start(self, proto, steps=30, **cfg):
        raw = dict(rx_policy='ask', rx_policy_headless='never')
        raw.update(cfg)
        env = ft_env(self.dl, **raw)
        env.__enter__()
        self.addCleanup(env.__exit__, None, None, None)
        lb = PrepLoopback(pac_len=128)
        lb.start_tx(self.src, proto)
        self.steps(lb, steps)
        return lb

    @staticmethod
    def steps(lb, n):
        for _ in range(n):
            lb.step()

    def finish(self, lb):
        self.assertTrue(lb.run(20000), 'loopback did not settle')


class TestAsk(_Base):
    def test_waits_then_accept(self):
        for proto, name in PROTOS:
            lb = self.start(proto)
            asks = ft_ask.pending()
            self.assertEqual(len(asks), 1, proto)
            a = asks[0]
            self.assertEqual((a['call'], a['name'], a['size'], a['direct']), ('MD1TX', name, len(DATA), True))
            self.assertEqual(self.files(), [], proto)           # no file before the answer
            rx = lb.rx.ft_obj
            self.assertFalse(rx.done)
            self.assertFalse(rx.class_protocol.e, proto)        # waiting is no error
            self.steps(lb, 30)                                  # still waiting, nothing sent to the peer
            self.assertEqual(len(ft_ask.pending()), 1, proto)
            self.assertTrue(ft_ask.answer(a['ask_id'], True))
            self.assertFalse(ft_ask.answer(a['ask_id'], False))  # answered once
            self.finish(lb)
            with open(os.path.join(self.dl, name), 'rb') as fh:
                self.assertEqual(fh.read(), DATA, proto)
            os.remove(os.path.join(self.dl, name))
            self.assertEqual(ft_ask.pending(), [])

    def test_refused(self):
        for proto, _name in PROTOS:
            lb = self.start(proto)
            ft_ask.answer(ft_ask.pending()[0]['ask_id'], False)
            self.finish(lb)
            self.assertEqual(self.files(), [], proto)
            self.assertEqual(ft_ask.pending(), [])
            self.assertTrue(lb.tx.ft_obj is None and lb.rx.ft_obj is None)

    def test_timeout_uses_headless_policy(self):
        for headless, ok in (('never', False), ('always', True)):
            for proto, name in PROTOS:
                lb = self.start(proto, rx_policy_headless=headless, rx_ask_timeout_s=10)
                self.assertEqual(len(ft_ask.pending()), 1)
                base = ft_ask._now()
                with mock.patch.object(ft_ask, '_now', lambda: base + 11):
                    self.assertEqual(ft_ask.pending(), [])
                    self.finish(lb)
                self.assertEqual(os.path.exists(os.path.join(self.dl, name)), ok, (headless, proto))
                if ok:
                    os.remove(os.path.join(self.dl, name))
                ft_ask.clear()

    def test_peer_gives_up_question_goes(self):
        lb = self.start('Yapp')
        self.assertEqual(len(ft_ask.pending()), 1)
        lb.rx.ft_obj.ft_abort()
        self.finish(lb)
        self.assertEqual(ft_ask.pending(), [])
        self.assertEqual(ft_ask._pending, {})

    def test_remember(self):
        calls = []
        with mock.patch.object(ft_ask, 'remember_call', lambda c, allow: calls.append((c, allow))):
            lb = self.start('AutoBin')
            ft_ask.answer(ft_ask.pending()[0]['ask_id'], True, remember='allow')
            self.finish(lb)
            lb = self.start('AutoBin')
            ft_ask.answer(ft_ask.pending()[0]['ask_id'], False, remember='deny')
            self.finish(lb)
        self.assertEqual(calls, [('MD1TX', True), ('MD1TX', False)])

    def test_unchecked_call_not_remembered(self):
        calls = []
        with mock.patch.object(ft_ask, 'remember_call', lambda c, allow: calls.append((c, allow))):
            raw = dict(rx_policy='ask', rx_policy_headless='never')
            with ft_env(self.dl, **raw):
                lb = PrepLoopback(pac_len=128)
                lb.rx.is_incoming_conn = False          # we connected out, the text names another station
                lb.rx.to_call_str = 'MD5NOD'
                lb.start_tx(self.src, 'AutoBin')
                self.steps(lb, 30)
                a = ft_ask.pending()[0]
                self.assertFalse(a['direct'])
                ft_ask.answer(a['ask_id'], True, remember='allow')
                self.finish(lb)
        self.assertEqual(calls, [])
        self.assertIn('SRC.BIN', self.files())

    def test_deny_list_and_size_before_asking(self):
        with ft_env(self.dl, rx_policy='ask', rx_deny_calls=['MD1TX'], rx_max_size_kb=1) as cfg:
            from cfg.ft_cfg import normalize_ft_cfg
            n = normalize_ft_cfg(cfg)
            self.assertEqual(decide_rx(n, 'MD1TX', 10)[0], False)
            self.assertEqual(decide_rx(n, 'MD3ABC', 5000)[0], False)
            self.assertIsNone(decide_rx(n, 'MD3ABC', 500)[0])
        for proto, _name in PROTOS:
            lb = self.start(proto, rx_deny_calls=['MD1TX'])
            self.assertEqual(ft_ask.pending(), [], proto)
            self.finish(lb)
            self.assertEqual(self.files(), [], proto)

    def test_known_call_never_asked(self):
        # R22c MUSS-1: a call of rx_allow_calls is accepted at once, also while a front end could ask
        with ft_env(self.dl, rx_policy='ask', rx_allow_calls=['MD1TX']) as cfg:
            from cfg.ft_cfg import normalize_ft_cfg
            n = normalize_ft_cfg(cfg)
            self.assertEqual(decide_rx(n, 'MD1TX-7', 10), (True, ''))
            self.assertIsNone(decide_rx(n, 'MD3ABC', 10)[0])            # others are asked
            self.assertEqual(decide_rx(n, '', 10)[0], None)             # unknown (via a node): asked
        for proto, name in PROTOS:
            lb = self.start(proto, rx_allow_calls=['MD1TX'])
            self.assertEqual(ft_ask.pending(), [], proto)
            self.finish(lb)
            self.assertEqual(self.files(), [name], proto)
            os.remove(os.path.join(self.dl, name))

    def test_known_call_headless_never(self):
        # R23c SOLL-1: without a front end rx_policy_headless alone decides; 'never' rejects known calls too
        ft_ask.set_available(False)
        self.addCleanup(ft_ask.set_available, True)
        from cfg.ft_cfg import normalize_ft_cfg
        for headless, accept in (('never', False), ('known', True), ('always', True)):
            n = normalize_ft_cfg(dict(rx_policy='ask', rx_policy_headless=headless, rx_allow_calls=['MD1TX']))
            self.assertEqual(decide_rx(n, 'MD1TX-7', 10)[0], accept, headless)
        n = normalize_ft_cfg(dict(rx_policy='ask', rx_policy_headless='never', rx_allow_calls=['MD1TX']))
        ft_ask.set_available(True)                          # a front end again: known call at once
        self.assertEqual(decide_rx(n, 'MD1TX-7', 10), (True, ''))
        ft_ask.set_available(False)
        for proto, name in PROTOS:
            lb = self.start(proto, rx_allow_calls=['MD1TX'])     # start(): rx_policy_headless 'never'
            self.assertEqual(ft_ask.pending(), [], proto)
            self.finish(lb)
            self.assertNotIn(name, self.files(), proto)

    def test_without_front_end_headless(self):
        ft_ask.set_available(False)
        self.addCleanup(ft_ask.set_available, True)         # setUp's cleanup takes it back down
        lb = self.start('AutoBin', rx_policy_headless='always')
        self.finish(lb)
        self.assertEqual(ft_ask.pending(), [])
        self.assertIn('SRC.BIN', self.files())

    def test_front_ends_are_counted(self):
        ft_ask.set_available(True)                          # second bar (FT manager)
        ft_ask.set_available(False)                         # it closes: the first still answers
        self.assertTrue(ft_ask.available())
        ft_ask.set_available(False)
        self.assertFalse(ft_ask.available())
        ft_ask.set_available(False)                         # never below zero
        ft_ask.set_available(True)
        self.assertTrue(ft_ask.available())

    def test_remember_call_is_saved(self):
        # R22c SOLL-1: the answer goes to disk soon (request_save), both lists stay consistent
        from cfg.popt_config import POPT_CFG
        stored = {'rx_allow_calls': ['MD2ABC'], 'rx_deny_calls': ['MD1ABC']}
        saves = []
        with mock.patch.object(POPT_CFG, 'get_ft_cfg', lambda: dict(stored)), \
                mock.patch.object(POPT_CFG, 'set_ft_cfg', lambda c: stored.update(c)), \
                mock.patch.object(POPT_CFG, 'request_save', lambda: saves.append(1) or True):
            self.assertTrue(ft_ask.remember_call('md1abc-3', True))
            self.assertEqual((stored['rx_allow_calls'], stored['rx_deny_calls'], saves),
                             (['MD2ABC', 'MD1ABC'], [], [1]))
            self.assertFalse(ft_ask.remember_call('no call!', False))
            self.assertEqual(saves, [1])

    def test_limit_of_open_questions(self):
        with mock.patch.object(ft_ask, 'MAX_PENDING', 1):
            r1 = ft_ask.request('MD1A', True, 'a', 1, 'Yapp')
            self.assertIsNotNone(r1)
            self.assertIsNone(ft_ask.request('MD1B', True, 'b', 1, 'Yapp'))


class TestStatsHook(_Base):
    def test_every_end_counted_once(self):
        # R22c ticket DEV-Statistik: FT_STATS.count_end next to trace_end (result as in the protocol log)
        from ax25.ax25_ft import ax25FileTransfer as ftm
        ends, objs = [], []
        stats = mock.Mock(count_end=lambda ft, result: (ends.append((ft.dir, result)), objs.append(ft)))
        with mock.patch.object(ftm, 'FT_STATS', stats):
            ft_ask.set_available(False)
            self.addCleanup(ft_ask.set_available, True)
            lb = self.start('AutoBin', rx_policy_headless='always')
            self.finish(lb)
            for ft in list(objs):
                ft.ft_end()                                     # a second end counts nothing
        self.assertEqual(sorted(ends), [('RX', 'DONE'), ('TX', 'DONE')])


if __name__ == '__main__':
    unittest.main()

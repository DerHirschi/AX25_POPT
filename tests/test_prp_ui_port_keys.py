"""
R61 (KOORDINATION>PRP-62/-63): the pair keys of PRP over UI through the S2 facade (prp/prp_ui_port_keys.py).

- prp.ui_keys: pairs and usable only, never a key, a hash or a part of one; the answer is bounded (PAIRS_MAX)
- prp.ui_key_set: the key in no log line, audit entry, error text, exception repr or result (a test key is
  searched for in all of them); audit with own/peer only; strict types and lengths, own != peer, checked in the core
- prp.ui_key_remove: audit with own/peer; an unknown pair gives a reason, no error
- role admin and local only (counter-checks: operator refused, a network client refused)
"""
import json
import logging
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import prp.prp_ui_port_keys as K
from core.ui_port import COMMANDS, QUERIES, LocalClient
from core.ui_port.client import NetSession
from core.ui_port.commands import CommandRefused, check
from core.ui_port.jobs import JobFailed
from prp.prp_ui.ui_const import format_key
from prp.prp_ui.ui_sig import UISigStore
from test_ui_port_s2_facade import Rec, fake_core, tasker_round
from ui_port_area_check import AreaContract

KEY = bytes(range(0xA0, 0xB0))          # the test key, only for this file
KEY_TEXT = format_key(KEY)
OWN, PEER = 'MD1ABC', 'MD2XYZ-3'


def _needles():
    """ every form of the test key that must never show up """
    raw = KEY.hex()
    return (raw, raw.upper(), KEY_TEXT, KEY_TEXT.upper(), raw[:8], KEY_TEXT[:9], repr(KEY))


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        text = record.getMessage()
        if record.exc_info:
            text += logging.Formatter().formatException(record.exc_info)
        self.lines.append(text)


class _StoreCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='prp_r61_keys_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.store = UISigStore(os.path.join(self.dir, 'keys.json'))
        p = mock.patch.object(K, '_store', lambda: self.store)
        p.start()
        self.addCleanup(p.stop)
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.cap = _Capture()
        for name in ('', 'PoPT', 'PRP-Admin'):
            lg = logging.getLogger(name)
            lg.addHandler(self.cap)
            self.addCleanup(lg.removeHandler, self.cap)
        old = logging.getLogger('PoPT').level
        logging.getLogger('PoPT').setLevel(logging.DEBUG)
        self.addCleanup(logging.getLogger('PoPT').setLevel, old)

    def assertNoKey(self, *where):
        texts = [json.dumps(w, default=repr) if not isinstance(w, str) else w for w in where]
        texts += self.cap.lines + [repr(c) for c in self.sec.mock_calls]
        for text in texts:
            for needle in _needles():
                self.assertNotIn(needle, text)


class TestPrpUiPortKeysContract(AreaContract, unittest.TestCase):
    MODULE = 'prp.prp_ui_port_keys'
    AREA = 'prp'
    SAMPLE_ARGS = {'own': OWN, 'peer': PEER, 'secret': KEY_TEXT}

    def make_core(self):
        self._dir = tempfile.mkdtemp(prefix='prp_r61_keys_c_')
        self.addCleanup(shutil.rmtree, self._dir, True)
        store = UISigStore(os.path.join(self._dir, 'keys.json'))
        store.set_key(OWN, PEER, KEY)
        p = mock.patch.object(K, '_store', lambda: store)
        p.start()
        self.addCleanup(p.stop)
        return fake_core()


class TestRegistration(unittest.TestCase):
    def test_admin_and_local_only(self):
        for name in ('prp.ui_key_set', 'prp.ui_key_remove'):
            self.assertEqual(COMMANDS[name].role, 'admin', name)
            self.assertTrue(COMMANDS[name].local_only, name)
        self.assertEqual(QUERIES['prp.ui_keys'].role, 'admin')
        self.assertTrue(QUERIES['prp.ui_keys'].local_only)

    def test_operator_refused(self):
        for name, args in (('prp.ui_key_set', {'own': OWN, 'peer': PEER, 'secret': KEY_TEXT}),
                           ('prp.ui_key_remove', {'own': OWN, 'peer': PEER})):
            with self.assertRaises(CommandRefused):
                check('local', 'operator', name, args)
            check('local', 'admin', name, args)         # counter-check: the admin passes

    def test_network_refused(self):
        for name, args in (('prp.ui_key_set', {'own': OWN, 'peer': PEER, 'secret': KEY_TEXT}),
                           ('prp.ui_key_remove', {'own': OWN, 'peer': PEER})):
            with self.assertRaises(CommandRefused) as ctx:
                check('net', 'operator', name, args)
            for needle in _needles():
                self.assertNotIn(needle, str(ctx.exception))

    def test_network_query_refused(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        net = NetSession(core, 'operator')
        with mock.patch.object(K, '_store', side_effect=AssertionError('store read for the network')):
            with self.assertRaises(CommandRefused):
                net.query('prp.ui_keys')
        with self.assertRaises(CommandRefused):
            LocalClient(core, role='operator').query('prp.ui_keys')

    def test_secret_argument_is_redacted(self):
        from core.ui_port import leaks
        out = leaks.redact({'own': OWN, 'peer': PEER, 'secret': KEY_TEXT})
        self.assertNotIn(KEY_TEXT, json.dumps(out))
        self.assertEqual(out['own'], OWN)


class TestUiKeys(_StoreCase):
    def test_pairs_and_usable_no_key(self):
        self.store.set_key(OWN, PEER, KEY)
        out = K.ui_keys(None)
        self.assertEqual(out, {'usable': True, 'pairs': [[OWN, PEER]], 'more': False})
        self.assertNoKey(out)

    def test_bounded(self):
        with mock.patch.object(K, 'PAIRS_MAX', 2):
            for n in range(3):
                self.store.set_key(OWN, f'MD{n + 3}AAA', KEY)
            out = K.ui_keys(None)
        self.assertEqual(len(out['pairs']), 2)
        self.assertTrue(out['more'])

    def test_unreadable_file(self):
        with open(os.path.join(self.dir, 'keys.json'), 'w') as f:
            f.write('{broken')
        store = UISigStore(os.path.join(self.dir, 'keys.json'))
        with mock.patch.object(K, '_store', lambda: store):
            self.assertEqual(K.ui_keys(None), {'usable': False, 'pairs': [], 'more': False})

    def test_store_error_is_jobfailed(self):
        with mock.patch.object(K, '_store', side_effect=OSError(f'/secret/path {KEY_TEXT}')):
            with self.assertRaises(JobFailed) as ctx:
                K.ui_keys(None)
        self.assertNotIn('/secret/path', str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNoKey(str(ctx.exception))


class TestUiKeySet(_StoreCase):
    def test_sets_key_audit_own_peer_only(self):
        out = K.ui_key_set(None, own='md1abc', peer=' md2xyz-3 ', secret=KEY_TEXT)
        self.assertEqual(out, {'own': OWN, 'peer': PEER})
        self.assertEqual(self.store.pairs(), [(OWN, PEER)])
        self.assertEqual(self.store._pairs[f'{OWN}|{PEER}']['key'], KEY.hex())
        self.sec.audit.assert_called_once_with('prp', 'ui_key_set', own=OWN, peer=PEER)
        self.assertNoKey(out)

    def test_bad_values_value_error_without_key(self):
        cases = (dict(own=OWN, peer=OWN, secret=KEY_TEXT),                 # same call
                 dict(own=OWN, peer=OWN.lower(), secret=KEY_TEXT),         # same after norm
                 dict(own='NO CALL', peer=PEER, secret=KEY_TEXT),
                 dict(own=OWN, peer='MD2XYZ-15X', secret=KEY_TEXT),        # longer than CALL_MAX
                 dict(own=OWN, peer=PEER, secret=KEY_TEXT[:-1]),           # 31 hex digits
                 dict(own=OWN, peer=PEER, secret=KEY_TEXT[:-1] + 'g'),     # not hex
                 dict(own=OWN, peer=PEER, secret=KEY_TEXT + ' ' * 40),     # longer than SECRET_MAX
                 dict(own=OWN, peer=PEER, secret=KEY),                     # bytes, not text
                 dict(own=None, peer=PEER, secret=KEY_TEXT))
        for args in cases:
            with self.subTest(args=repr(args)[:40]):
                with self.assertRaises(ValueError) as ctx:
                    K.ui_key_set(None, **args)
                self.assertIsNone(ctx.exception.__cause__)
                self.assertTrue(ctx.exception.__suppress_context__ or ctx.exception.__context__ is None)
                self.assertNoKey(str(ctx.exception), repr(ctx.exception))
        self.assertEqual(self.store.pairs(), [])
        self.sec.audit.assert_not_called()

    def test_store_fails_jobfailed_without_key(self):
        with mock.patch.object(self.store, 'set_key', side_effect=OSError(f'disk full {KEY_TEXT}')):
            with self.assertRaises(JobFailed) as ctx:
                K.ui_key_set(None, own=OWN, peer=PEER, secret=KEY_TEXT)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNoKey(str(ctx.exception), repr(ctx.exception))
        self.sec.audit.assert_not_called()

    def test_unreadable_key_file(self):
        with open(os.path.join(self.dir, 'keys.json'), 'w') as f:
            f.write('{broken')
        store = UISigStore(os.path.join(self.dir, 'keys.json'))
        with mock.patch.object(K, '_store', lambda: store):
            with self.assertRaises(JobFailed) as ctx:
                K.ui_key_set(None, own=OWN, peer=PEER, secret=KEY_TEXT)
        self.assertIn('key file not readable', str(ctx.exception))

    def test_through_the_facade_no_key_anywhere(self):
        """ the whole way: LocalClient -> job (slow lane) -> job_done; log, audit and result searched """
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        client = LocalClient(core)
        rec = Rec()
        client.subscribe(rec, kinds={'job_done'})
        for args in ({'own': OWN, 'peer': PEER, 'secret': KEY_TEXT},
                     {'own': OWN, 'peer': PEER, 'secret': KEY_TEXT[:-2]}):      # refused: ValueError
            n = len(rec.got)
            self.assertTrue(client.call('prp.ui_key_set', **args))
            for _ in range(250):
                tasker_round(core)
                if len(rec.got) > n:
                    break
                time.sleep(0.02)
            self.assertEqual(len(rec.got), n + 1)
        ok, bad = rec.got[-2][1], rec.got[-1][1]
        self.assertTrue(ok['ok'])
        self.assertEqual(ok['result'], {'own': OWN, 'peer': PEER})
        self.assertFalse(bad['ok'])
        self.assertIn('32 hex digits', bad['error'])
        self.assertNoKey(rec.got)
        self.assertEqual(self.store.pairs(), [(OWN, PEER)])


class TestUiKeyRemove(_StoreCase):
    def test_removes_audit(self):
        self.store.set_key(OWN, PEER, KEY)
        self.assertEqual(K.ui_key_remove(None, own=OWN, peer=PEER), {'removed': True, 'reason': ''})
        self.assertEqual(self.store.pairs(), [])
        self.sec.audit.assert_called_once_with('prp', 'ui_key_remove', own=OWN, peer=PEER)
        self.assertNoKey()

    def test_unknown_pair_reason_no_error(self):
        out = K.ui_key_remove(None, own=OWN, peer=PEER)
        self.assertEqual(out, {'removed': False, 'reason': 'no key for this pair'})
        self.sec.audit.assert_not_called()

    def test_unreadable_key_file_not_unknown(self):
        with open(os.path.join(self.dir, 'keys.json'), 'w') as f:
            f.write('{broken')
        store = UISigStore(os.path.join(self.dir, 'keys.json'))
        with mock.patch.object(K, '_store', lambda: store):
            with self.assertRaises(JobFailed) as ctx:
                K.ui_key_remove(None, own=OWN, peer=PEER)
        self.assertIn('key file not readable', str(ctx.exception))

    def test_bad_calls(self):
        K.ui_key_remove(None, own=' ' * 8 + OWN + ' ' * 8, peer=PEER)        # spaces around: fine
        too_long = ' ' * (K.CALL_RAW_MAX - len(OWN) + 1) + OWN                  # KANN 1: raw bound CALL_RAW_MAX
        for own, peer in ((OWN, OWN), ('', PEER), (OWN, 'X' * 10), (OWN, 7), (too_long, PEER)):
            with self.subTest(own=own, peer=peer):
                with self.assertRaises(ValueError):
                    K.ui_key_remove(None, own=own, peer=peer)


if __name__ == '__main__':
    unittest.main()

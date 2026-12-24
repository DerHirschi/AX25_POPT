"""
PRIO 76, spec appendix C: PRP objects over UI (prp/prp_ui/obj_*.py, hub hooks): frame, planner, monitor,
wiring and store unit tests. The flow tests (hubs with their own key files and piece stores on one shared
simulated channel, virtual clock) are in test_prp_ui_obj_flow1..4.py, the shared parts in prp_ui_obj_util.py.
The radio channel simulator tests of C.12 are DEV-Testwache's; these are the builder's unit and flow tests.
"""
import os
import random
import shutil
import tempfile
import unittest
from unittest import mock

from fnc.lzhuf import LZHUF_Comp
from prp.prp_ui import obj_frame as of
from prp.prp_ui import obj_send
from prp.prp_ui.burst import BurstPlanner
from prp.prp_ui.obj_cfg import obj_cfg, fit_obj_max
from prp.prp_ui import obj_store
from prp.prp_ui.obj_store import ObjStore
from cfg.logger_config import logger
from prp.prp_ui.ui_sig import TAG_LEN
from tests.prp_ui_obj_util import A, B, Clock, _data


class TestDataTest(unittest.TestCase):
    def test_data_random_and_distinct_without_randbytes(self):
        """ the helper must not depend on random.Random.randbytes (Python 3.8 on vps) """
        with mock.patch.object(random.Random, 'randbytes', create=True, side_effect=AssertionError('3.9+ only')):
            a, b = _data(3000, seed=1), _data(3000, seed=2)
        self.assertEqual(len(a), 3000)
        self.assertNotEqual(a, b)
        self.assertGreater(len(set(a)), 200)                       # not one byte repeated
        self.assertGreater(len(LZHUF_Comp().encode(a)), len(a) * 0.9)   # incompressible, as the tests assume
        hashes = {of.sha256(_data(300, seed=100 + i)) for i in range(300)}
        self.assertEqual(len(hashes), 300)                         # no two seeds give the same object


class FrameTest(unittest.TestCase):
    def test_piece_round_trip_with_flag_bytes(self):
        p = of.Piece(b'\x8d\x81\x00\x01', 300, 2, of.FLAG_LAST, b'\x8d\x81' * 50)
        q = of.decode_piece(of.encode_piece(p))
        self.assertEqual((q.oid4, q.index, q.round, q.flags, q.data), (p.oid4, 300, 2, of.FLAG_LAST, p.data))

    def test_piece_unknown_flag_dropped(self):
        info = of._wrap(of.OPT_PIECE, b'abcd' + bytes((0, 1, 1, 2)) + b'x')
        with self.assertRaises(ValueError):
            of.decode_piece(info)

    def _ann(self, size=1000, psize=200):
        obj = _data(size)
        ann, body, blist = obj_send.prepare(obj, psize, 'karte.png', mtime=1700000000)
        return ann, body, blist

    def test_ann_round_trip_signed_and_broadcast(self):
        ann, _b, _bl = self._ann()
        fields = of.ann_fields(ann)
        for signed in (True, False):
            o = of.Octl(of.T_ANN, ann.hash[:8], 7 if signed else 0, fields, b'\x01' * TAG_LEN if signed else b'')
            d = of.decode_octl(of.encode_octl(o, signed), signed)
            self.assertEqual(d.value.hash, ann.hash)
            self.assertEqual(d.value.name, 'karte.png')
            self.assertEqual(d.value.blist, ann.blist)

    def test_t10_bad_ann(self):
        """ T10: PSIZE 0/201, L wrong, inline BLIST not matching, K > 40, broadcast with counter """
        ann, _b, _bl = self._ann()
        good = bytearray(of.ann_fields(ann))
        cases = []
        for psize in (0, 31, 201):
            f = bytearray(good)
            f[4] = psize
            cases.append(bytes(f))
        f = bytearray(good)
        f[74] = 3                                   # L for an object with inline BLIST
        cases.append(bytes(f))
        f = bytearray(good)
        f[75] ^= 0xFF                               # inline BLIST changed
        cases.append(bytes(f))
        for fields in cases:
            o = of.Octl(of.T_ANN, ann.hash[:8], 0, fields)
            with self.assertRaises(ValueError):
                of.decode_octl(of.encode_octl(o, False), False)
        gaps = bytes((1, 1, 41)) + b'\x00\x01\x00\x01' * 41
        with self.assertRaises(ValueError):
            of.decode_octl(of.encode_octl(of.Octl(of.T_GAPS, b'\0' * 8, 0, gaps), False), False)
        with self.assertRaises(ValueError):
            of.encode_octl(of.Octl(of.T_QRY, b'\0' * 8, 5, b'\x01'), False)

    def test_index_space_and_list_pieces(self):
        self.assertEqual(of.n_list_pieces(8, 200), 0)
        self.assertEqual(of.n_list_pieces(164, 200), 7)              # 1 MiB: 164 blocks, 7 list pieces
        self.assertEqual(fit_obj_max(8 * 1024 * 1024, 200), 8 * 1024 * 1024)
        fitted = fit_obj_max(8 * 1024 * 1024, 32)
        n = of.n_pieces(fitted, 32)
        self.assertLessEqual(of.n_list_pieces(of.n_blocks(n), 32) + n, of.INDEX_SPACE)

    def test_fit_obj_max_l_fits_one_byte(self):
        """ S1 (KOORDINATION>PRP-34): ANN field L is 1 byte; at PSIZE ~32-90 a large obj_max needed L > 255 """
        for psize in (32, 40, 64, 90, 91, 128, 200):
            fitted = fit_obj_max(8 * 1024 * 1024, psize)
            n = of.n_pieces(fitted, psize)
            l_pieces = of.n_list_pieces(of.n_blocks(n), psize)
            self.assertLessEqual(l_pieces, of.L_MAX, psize)
            self.assertLessEqual(l_pieces + n, of.INDEX_SPACE, psize)
            if fitted < 8 * 1024 * 1024:                    # not cut more than one step too far
                bigger = fitted + psize * 64
                nb = of.n_pieces(bigger, psize)
                lb = of.n_list_pieces(of.n_blocks(nb), psize)
                self.assertTrue(lb > of.L_MAX or lb + nb > of.INDEX_SPACE, psize)
            ann = of.Ann(fitted, psize, fitted, of.COMP_NONE, b'\1' * 32, b'\2' * 32, l_pieces,
                         None, 0, of.KIND_FILE, 'x')
            of.ann_fields(ann)                              # encodable (raised ValueError before)
        self.assertEqual(obj_cfg({'ui_obj_psize': 32})['ui_obj_max'], fit_obj_max(1024 * 1024, 32))
        self.assertLess(obj_cfg({'ui_obj_psize': 32})['ui_obj_max'], 1024 * 1024)

    def test_ranges(self):
        self.assertEqual(of.ranges_of({1, 2, 3, 7, 9, 10}), [(1, 3), (7, 1), (9, 2)])
        self.assertEqual(len(of.ranges_of(set(range(0, 200, 2)))), of.GAPS_MAX)

    def test_cfg_limits_and_garbage(self):
        cfg = obj_cfg({'ui_obj_max': 'x', 'ui_obj_psize': 500, 'ui_obj_enabled': 'yes', 'ui_obj_mode': 'turbo',
                       'ui_obj_bc_from': ['md1abc-3', '', 7]})
        self.assertEqual(cfg['ui_obj_max'], 1024 * 1024)
        self.assertEqual(cfg['ui_obj_psize'], 200)
        self.assertFalse(cfg['ui_obj_enabled'])
        self.assertEqual(cfg['ui_obj_mode'], 'passive')
        self.assertEqual(cfg['ui_obj_bc_from'], {'MD1ABC', '7'})


class PlannerLowTest(unittest.TestCase):
    def test_low_only_when_nothing_else_waits(self):
        sent = []
        clock = Clock()
        p = BurstPlanner(lambda: 100.0, sent.append, {'mode': 'aggressive'}, clock=clock,
                         low_cfg={'mode': 'aggressive'})
        for i in range(3):
            p.put(('low', i), low=True)
        p.put(('dg', 0))
        p.tick()
        self.assertEqual(sent, [('dg', 0)])
        clock.now += 10
        p.tick()
        self.assertEqual(sent[1:], [('low', 0), ('low', 1), ('low', 2)])

    def test_low_cannot_fill_the_queue(self):
        p = BurstPlanner(lambda: 100.0, lambda x: None)
        n = 0
        while p.put(n, low=True):
            n += 1
        self.assertLess(n, 256)
        self.assertTrue(p.put('datagram'))


class MonitorAndWiringTest(unittest.TestCase):
    def test_t16_monitor_lines(self):
        from prp.prp_mon_decoder import obj_monitor_text
        ann, _b, _bl = obj_send.prepare(b'PoPT ' * 2000, 200, 'karte.png')
        oid = ann.hash[:8]
        tag = b'\x01' * TAG_LEN
        line = obj_monitor_text(of.encode_octl(of.Octl(of.T_ANN, oid, 3, of.ann_fields(ann), tag), True), B)
        self.assertIn('ANN obj', line)
        self.assertIn('LZHUF', line)
        self.assertIn("'karte.png'", line)
        self.assertTrue(line.endswith('signed'))
        line = obj_monitor_text(of.encode_piece(of.Piece(oid[:4], 17, 1, 0, b'x')), B)
        self.assertEqual(line, f'[PRP-UI] PIECE {oid[:4].hex()} #17 r1')
        g = of.gaps_fields(of.Gaps(1, 1, [(3, 2), (9, 5)]))
        line = obj_monitor_text(of.encode_octl(of.Octl(of.T_GAPS, oid, 0, g, b'', True), False), of.BC_CALL)
        self.assertIn('2 ranges, 7 pieces missing', line)
        self.assertIn('PRPDAT, unsigned', line)
        line = obj_monitor_text(of.encode_octl(of.Octl(of.T_QRY, oid, 4, b'\x01', tag), True), B)
        self.assertIn('QRY', line)
        line = obj_monitor_text(of.encode_octl(of.Octl(of.T_DONE, oid, 5, b'\x00', tag), True), B)
        self.assertIn('DONE', line)
        self.assertIn(' ok', line)

    def test_monitor_feed_obj_and_bad(self):
        from prp.prp_mon_decoder import PRPMonDecoder, _item_line
        dec = PRPMonDecoder()
        conf = {'pid_hex': '0xf0', 'payload': of.encode_piece(of.Piece(b'abcd', 2, 1, 1, b'x')),
                'to_call_str': B, 'from_call_str': A, 'ctl_flag': 'UI'}
        res = dec._feed_ui(conf, conf)
        self.assertEqual(res['items'][0]['k'], 'obj')
        conf = {'pid_hex': '0xf0', 'payload': of._wrap(of.OPT_PIECE, b'ab'), 'to_call_str': B}
        res = dec._feed_ui(conf, conf)
        self.assertEqual(res['items'][0]['k'], 'obj_bad')
        self.assertIn("not a valid object frame", _item_line(res["items"][0]))

    def test_cfg_file_never_switches_objects_on(self):
        from cfg import cfg_transfer as T
        new = {'ui_obj_enabled': True, 'ui_obj_passive': True}
        for path in T.IMPORT_NEVER_SWITCHED_ON['prp_cfg']:
            T._never_switched_on({}, new, path)
        self.assertFalse(new['ui_obj_enabled'])
        self.assertFalse(new['ui_obj_passive'])

    def test_cfg_file_keeps_local_allow_list_and_mode(self):
        """ CONFIG>PRP-23: a config file neither widens ui_obj_bc_from nor changes ui_obj_mode """
        from cfg import cfg_transfer as T
        old = {'ui_obj_bc_from': ['MD1ABC'], 'ui_obj_mode': 'passive'}
        new = {'ui_obj_bc_from': ['MD1ABC', 'MD9EVL'], 'ui_obj_mode': 'aggressive'}
        T._keep_local_paths('prp_cfg', old, new, T.IMPORT_LOCAL_PATHS['prp_cfg'], [])
        self.assertEqual(new, old)

    def test_remote_admin_refuses_obj_keys(self):
        from prp.prp_admin.prp_admin_modules import prpAdminMod_config as M
        self.assertTrue(all(k.startswith(M._PROTECTED_PRP_PREFIX) for k in obj_cfg({})
                            if k.startswith('ui_obj')))

    def test_handover_missing_keeps_object(self):
        from prp.prp_ui import service
        with mock.patch.dict('sys.modules', {'ax25.ax25_ft.ft_handover': None}):
            self.assertIsNone(service._file_handover())


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def test_reload_keeps_checked_blocks(self):
        data = _data(3000)
        ann, body, _bl = obj_send.prepare(data, 200)
        st = ObjStore(self.dir)
        e = st.open(ann, A, 'signed')
        st.write_block(e, 0, body[:6400], checked=True)
        st2 = ObjStore(self.dir)
        e2 = st2.get(ann.hash)
        self.assertEqual(e2.checked, {0})
        self.assertTrue(e2.blist_trusted)

    def test_handed_list_persisted_and_capped(self):
        st = ObjStore(self.dir)
        hashes = []
        for i in range(obj_store.HANDED_MAX + 3):
            ann, _body, _bl = obj_send.prepare(_data(300, seed=100 + i), 200)
            hashes.append(ann.hash)
            st.handed(st.open(ann, A, 'signed'))
        st2 = ObjStore(self.dir)
        self.assertTrue(st2.was_handed(hashes[-1]))
        self.assertFalse(st2.was_handed(hashes[0]), 'oldest forgotten')
        self.assertIsNone(st2.get(hashes[-1]), 'blocks gone')

    def test_handed_list_broken_starts_empty(self):
        os.makedirs(self.dir, exist_ok=True)
        with open(os.path.join(self.dir, obj_store.HANDED_FILE), 'w') as f:
            f.write('{nope')
        with self.assertLogs(logger, level='WARNING'):
            self.assertFalse(ObjStore(self.dir).was_handed(b'\0' * 32))

    def test_untrusted_reload_is_kept_not_checked(self):
        data = _data(3000)
        ann, body, _bl = obj_send.prepare(data, 200)
        st = ObjStore(self.dir)
        e = st.open(ann, A, '')
        st.write_block(e, 0, body[:6400], checked=False)
        e2 = ObjStore(self.dir).get(ann.hash)
        self.assertEqual((e2.checked, e2.kept), (set(), {0}))

    def test_broken_meta_skipped(self):
        with open(os.path.join(self.dir, 'ab.json'), 'w') as f:
            f.write('{')
        with mock.patch('prp.prp_ui.obj_store.log_throttled') as log:
            self.assertEqual(ObjStore(self.dir).used(), 0)
        self.assertTrue(log.called)

    def test_evicts_oldest_incomplete(self):
        clock = Clock()
        st = ObjStore(self.dir, budget=lambda: 7000, clock=clock)
        anns = []
        for seed in (1, 2):
            ann, body, _bl = obj_send.prepare(_data(3000, seed=seed), 200)
            e = st.open(ann, A, 'signed')
            st.write_block(e, 0, body[:6400], checked=True)
            anns.append(ann)
            clock.now += 10
        ann3, body3, _bl = obj_send.prepare(_data(3000, seed=3), 200)
        self.assertIsNotNone(st.open(ann3, A, 'signed'))
        self.assertIsNone(st.get(anns[0].hash))
        self.assertIsNotNone(st.get(anns[1].hash))


if __name__ == '__main__':
    unittest.main()

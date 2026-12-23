"""
PRIO 76, spec appendix C: PRP objects over UI (prp/prp_ui/obj_*.py, hub hooks). Hubs with their own key files and
piece stores on one shared simulated channel (every station hears every frame), virtual clock.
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
from prp.prp_ui import obj_recv
from prp.prp_ui.burst import BurstPlanner
from prp.prp_ui.hub import PRPDatagramHub
from prp.prp_ui.obj_cfg import obj_cfg, fit_obj_max
from prp.prp_ui import obj_store
from prp.prp_ui.obj_store import ObjStore
from cfg.logger_config import logger
from prp.prp_ui.ui_sig import UISigStore, TAG_LEN

KEY = bytes(range(16))
KEY2 = bytes(range(16, 32))
A, B, C = 'MD1ABC', 'MD2XYZ', 'MD3QRS'


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _data(size, seed=1):
    """ random (incompressible) test data, different per seed, the same on every Python: randbytes is 3.9+;
    the 3.8 way made one Random per byte before (one byte repeated -> compressed, seeds collided: 15 tests
    red on vps) """
    rnd = random.Random(seed)
    return bytes(rnd.getrandbits(8) for _ in range(size))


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


class Net:
    """ hubs on one channel: every frame reaches every other hub (loss per frame by self.loss) """

    def __init__(self, test, names, cfg):
        self.t = test
        self.clock = Clock()
        self.air = []
        self.log = []                   # every frame sent: (src, to, info)
        self.own = []                   # source call of every frame sent: (src, own call, info)
        self.quiet = 100.0              # channel quiet for (s), the same for every hub
        self.loss = 0.0
        self.rng = random.Random(7)
        self.drop = None                # drop(src, dst, info) -> True: lost for dst
        self.inject = []                # frames to put on the air: (src_name, frm, to, info)
        self.cfg = dict(cfg)
        self.handed = []
        self.notices = []
        self.hubs = {}
        self.calls = {}
        for name, call in names.items():
            self.calls[name] = call
            self.hubs[name] = self._hub(name, call)

    def _hub(self, name, call):
        d = self.t.dir
        store = UISigStore(os.path.join(d, name + '.json'), clock=self.clock, security=lambda: mock.MagicMock())
        objs = ObjStore(os.path.join(d, name + '_obj'), budget=lambda: self.cfg.get('budget', 50 * 1024 * 1024),
                        clock=self.clock)

        def handover(sender, fname, data, verified, mtime, _n=name):
            self.handed.append((_n, sender, fname, data, verified, mtime))
            return True

        return PRPDatagramHub(store, lambda *f, _n=name: self.air.append((_n,) + f), lambda port: self.quiet,
                              enabled=lambda: True, cfg=lambda: {'mode': 'aggressive'}, clock=self.clock,
                              rng=self.rng.random, own_calls=lambda _c=call: {_c},
                              obj_cfg=lambda: self.cfg, obj_store=objs, handover=handover,
                              notice=lambda *a: self.notices.append(a), port_call=lambda port, _c=call: _c)

    def key(self, x, y, key=KEY):
        self.hubs[x]._store.set_key(self.calls[x], self.calls[y], key)
        self.hubs[y]._store.set_key(self.calls[y], self.calls[x], key)

    def _conf(self, frm, to, info, vias=()):
        return {'pid_hex': '0xf0', 'payload': info, 'from_call_str': frm, 'to_call_str': to,
                'via_calls_str_c_bit': [(c, True) for c in vias], 'axip_add': ('', 0)}

    def run(self, seconds, step=2.0):
        end = self.clock.now + seconds
        while self.clock.now < end:
            for hub in self.hubs.values():
                hub.process()
            frames = self.air
            self.air = []
            for src, frm, to, info in self.inject:
                frames.append((src, 0, frm, to, (), info))
            self.inject = []
            for src, _port, own, peer, vias, info in frames:
                self.log.append((src, peer, info))
                self.own.append((src, own, info))
                for dst, hub in self.hubs.items():
                    if dst == src:
                        continue
                    if self.drop is not None and self.drop(src, dst, info):
                        continue
                    if self.loss and self.rng.random() < self.loss:
                        continue
                    hub.rx(0, self._conf(own, peer, info, vias))
            self.clock.now += step

    def sent(self, src, opt=None, typ=None):
        out = []
        for s, to, info in self.log:
            if s != src:
                continue
            o = of.frame_opt(info)
            if opt is not None and o != opt:
                continue
            if typ is not None:
                if o != of.OPT_OCTL or of.decode_octl(info, to != of.BC_CALL).typ != typ:
                    continue
            out.append(info)
        return out


class ObjFlowTest(unittest.TestCase):
    CFG = {'ui_obj_enabled': True, 'ui_obj_mode': 'aggressive'}

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.done = []

    def net(self, names=None, **cfg):
        c = dict(self.CFG)
        c.update(cfg)
        return Net(self, names or {'a': A, 'b': B}, c)

    def _send(self, net, data, src='a', dst='b', name='karte.png'):
        to = of.BC_CALL if dst == of.BC_CALL else net.calls[dst]
        return net.hubs[src].send_object(net.calls[src], to, 0, data, name, mtime=1700000000,
                                         on_done=lambda ok, r: self.done.append((ok, r)))

    def _pieces(self, net, src='a'):
        return [of.decode_piece(i) for i in net.sent(src, of.OPT_PIECE)]

    def test_s1_unencodable_ann_refused_sender_stays_free(self):
        """ S1: an object whose ANN cannot be encoded is refused at once; it does not stay in the sender
        (busy for good) and tick() goes on; the next object to that peer goes through """
        net = self.net()
        net.key('a', 'b')
        real = obj_send.prepare

        def too_many_list_pieces(*a, **kw):
            ann, body, blist = real(*a, **kw)
            ann.l = 256                                     # what a too large object at PSIZE 32 needed
            return ann, body, blist
        with mock.patch.object(obj_send, 'prepare', too_many_list_pieces), self.assertLogs(level='WARNING') as logs:
            self.assertFalse(self._send(net, _data(3000, seed=31)))
        self.assertTrue(any('ANN not possible' in r for r in logs.output), logs.output)
        self.assertFalse(net.hubs['a']._obj_tx.busy(0, net.calls['b']))
        net.run(30)                                         # tick() must not raise
        data = _data(3000, seed=32)
        self.assertTrue(self._send(net, data))
        net.run(600)
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    def test_t1_directed_no_loss(self):
        net = self.net()
        net.key('a', 'b')
        data = _data(10 * 1024)
        self.assertTrue(self._send(net, data))
        net.run(600)
        self.assertEqual([h[:5] for h in net.handed], [('b', 'MD1ABC', 'karte.png', data, True)])
        self.assertEqual(self.done, [(True, of.DONE_OK)])
        pieces = self._pieces(net)
        self.assertEqual(len(pieces), len({p.index for p in pieces}))     # no piece twice
        self.assertEqual({p.round for p in pieces}, {1})
        self.assertEqual(net.handed[0][5], 1700000000)

    def test_list_pieces_object(self):
        """ NB > 8: BLIST in list pieces (psize 32, 10 KiB -> 320 pieces, 10 blocks, L 3) """
        net = self.net(ui_obj_psize=32)
        net.key('a', 'b')
        data = _data(10 * 1024, seed=3)
        self._send(net, data)
        net.run(3000)
        self.assertEqual([h[3] for h in net.handed], [data])
        self.assertIn(0, {p.index for p in self._pieces(net)})

    def test_t2_loss_completes(self):
        net = self.net()
        net.key('a', 'b')
        net.loss = 0.1
        data = _data(10 * 1024, seed=4)
        self._send(net, data)
        net.run(3000)
        self.assertEqual([h[3] for h in net.handed], [data])
        self.assertLessEqual(max(p.round for p in self._pieces(net)), 3)
        self.assertLessEqual(len(self._pieces(net)), 1.3 * 52 + 7)

    def test_compressed_object(self):
        net = self.net()
        net.key('a', 'b')
        data = b'PoPT packet radio ' * 600
        self._send(net, data)
        net.run(600)
        self.assertEqual([h[3] for h in net.handed], [data])
        ann = of.decode_octl(net.sent('a', of.OPT_OCTL, of.T_ANN)[0], True).value
        self.assertEqual(ann.comp, of.COMP_LZHUF)
        self.assertEqual(ann.orig, len(data))

    def test_t7_receiver_already_complete(self):
        """ the object is complete in B's store (hand-over held back): GAPS HAVE=2 on ANN, DONE, no piece """
        net = self.net()
        net.key('a', 'b')
        net.hubs['b']._handover = lambda *a: False
        data = _data(3000, seed=5)
        self._send(net, data)
        net.run(600)
        self.assertTrue(net.hubs['b']._obj_store.get(of.sha256(data)).done)
        net.log.clear()
        self.done.clear()
        self._send(net, data)
        net.run(600)
        self.assertEqual(self.done, [(True, of.DONE_OK)])
        self.assertEqual(self._pieces(net), [])

    def test_t8a_forged_piece_first(self):
        """ the forged piece arrives first, the real one after: 2 candidates, block checks, no extra round """
        net = self.net(names={'a': A, 'b': B, 'x': 'MD9EVL'})
        net.key('a', 'b')
        data = _data(3000, seed=6)
        forged = []

        def drop(src, dst, info):
            if src == 'a' and of.frame_opt(info) == of.OPT_PIECE:
                p = of.decode_piece(info)
                if p.index == 3 and not forged:
                    forged.append(1)
                    bad = of.Piece(p.oid4, p.index, p.round, p.flags, bytes(len(p.data)))
                    net.hubs['b'].rx(0, net._conf(A, B, of.encode_piece(bad)))
            return False
        net.drop = drop
        self._send(net, data)
        net.run(600)
        self.assertEqual([h[3] for h in net.handed], [data])
        self.assertEqual({p.round for p in self._pieces(net)}, {1})

    def test_t8_forged_piece_only_that_block_again(self):
        net = self.net()
        net.key('a', 'b')
        data = _data(10 * 1024, seed=8)
        state = {'done': False}

        def drop(src, dst, info):
            if src == 'a' and of.frame_opt(info) == of.OPT_PIECE and not state['done']:
                p = of.decode_piece(info)
                if p.index == 40:
                    state['done'] = True
                    bad = of.Piece(p.oid4, p.index, p.round, p.flags, bytes(len(p.data)))
                    net.hubs['b'].rx(0, net._conf(A, B, of.encode_piece(bad)))
                    return True                         # the real one is lost
            return False
        net.drop = drop
        self._send(net, data)
        net.run(1200)
        self.assertEqual([h[3] for h in net.handed], [data])
        round2 = {p.index for p in self._pieces(net) if p.round == 2}
        self.assertEqual(round2, set(range(32, 52)))          # block 1 only (pieces 32..51)

    def test_t8c_forged_blist_piece(self):
        net = self.net(ui_obj_psize=32)
        net.key('a', 'b')
        data = _data(10 * 1024, seed=9)
        state = {'done': False}

        def drop(src, dst, info):
            if src == 'a' and of.frame_opt(info) == of.OPT_PIECE and not state['done']:
                p = of.decode_piece(info)
                if p.index == 1:
                    state['done'] = True
                    bad = of.Piece(p.oid4, p.index, p.round, p.flags, bytes(len(p.data)))
                    net.hubs['b'].rx(0, net._conf(A, B, of.encode_piece(bad)))
                    return True
            return False
        net.drop = drop
        self._send(net, data)
        net.run(4000)
        self.assertEqual([h[3] for h in net.handed], [data])

    def test_t6_passive_listener_gets_only_the_rest(self):
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_passive=True)
        net.key('a', 'b')
        net.key('a', 'c', KEY2)
        data = _data(10 * 1024, seed=10)
        net.drop = lambda src, dst, info: dst == 'c' and of.frame_opt(info) == of.OPT_PIECE and \
            of.decode_piece(info).index % 2 == 0 and of.decode_piece(info).index < 32
        self._send(net, data)
        net.run(600)
        self.assertEqual([h[0] for h in net.handed], ['b'])           # the listener hands nothing over
        c_store = net.hubs['c']._obj_store.get(of.sha256(data))
        self.assertEqual(c_store.kept, {1})                           # block 1 heard whole, not trusted
        self.assertEqual(c_store.checked, set())
        net.drop = None
        net.log.clear()
        self._send(net, data, dst='c')
        net.run(600)
        self.assertEqual([h[0] for h in net.handed], ['b', 'c'])
        self.assertEqual(net.handed[1][3], data)
        self.assertEqual({p.index for p in self._pieces(net)}, set(range(32)))

    def test_t8b_poisoned_passive_store(self):
        """ listener keeps forged blocks (forged unsigned ANN of the same HASH); signed transfer repairs """
        net = self.net(names={'a': A, 'c': C}, ui_obj_passive=True)
        net.key('a', 'c', KEY2)
        data = _data(3000, seed=11)
        ann, body, _bl = obj_send.prepare(data, 200)
        fake = bytes(len(body))
        fblist = of.make_blist(fake, 200)
        fann = of.Ann(ann.size, 200, ann.orig, 0, ann.hash, of.sha256(fblist), 0, fblist, 0, 1, 'x')
        tag = b'\0' * TAG_LEN
        net.inject.append(('x', A, 'MD8OTH', of.encode_octl(of.Octl(of.T_ANN, ann.hash[:8], 1,
                                                                    of.ann_fields(fann), tag), True)))
        for i in range(fann.n):
            net.inject.append(('x', A, 'MD8OTH', of.encode_piece(of.Piece(ann.hash[:4], i, 1, 0,
                                                                          fake[i * 200:(i + 1) * 200]))))
        net.run(10)
        self.assertTrue(net.hubs['c']._obj_store.get(ann.hash).kept)
        self._send(net, data, dst='c')
        net.run(900)
        self.assertEqual([(h[0], h[3]) for h in net.handed], [('c', data)])

    def _forged_heard_ann(self, net, ann, **change):
        vals = dict(size=ann.size, psize=ann.psize, orig=ann.orig, comp=ann.comp, hash_=ann.hash,
                    blhash=ann.blhash, l=ann.l, blist=ann.blist, mtime=0, kind=1, name='x')
        vals.update(change)
        fann = of.Ann(**vals)
        net.inject.append(('x', A, 'MD8OTH', of.encode_octl(of.Octl(of.T_ANN, ann.hash[:8], 1, of.ann_fields(fann),
                                                                    b'\0' * TAG_LEN), True)))
        net.run(4)

    def test_forged_heard_ann_other_blhash_does_not_lock(self):
        """ PLAN-PROTOKOLL>PRP-10 MUSS 1 (a): heard ANN with another BLHASH (L > 0), then the signed transfer """
        net = self.net(names={'a': A, 'c': C}, ui_obj_passive=True)
        net.key('a', 'c', KEY2)
        data = _data(60 * 1024, seed=21)
        ann, _body, _bl = obj_send.prepare(data, 200)
        self.assertGreater(ann.l, 0)
        fblist = bytes(len(_bl))
        self._forged_heard_ann(net, ann, blhash=of.sha256(fblist))
        self.assertEqual(len(net.hubs['c']._obj_rx.open_objects()), 1)
        self._send(net, data, dst='c')
        net.run(6000)
        self.assertEqual([(h[0], h[3]) for h in net.handed], [('c', data)])

    def test_forged_heard_ann_other_size_does_not_lock(self):
        """ PLAN-PROTOKOLL>PRP-10 MUSS 1 (b): heard ANN with SIZE + 400, then the signed transfer """
        net = self.net(names={'a': A, 'c': C}, ui_obj_passive=True)
        net.key('a', 'c', KEY2)
        data = _data(3000, seed=22)
        ann, _body, _bl = obj_send.prepare(data, 200)
        big = of.make_blist(bytes(ann.size + 400), 200)
        self._forged_heard_ann(net, ann, size=ann.size + 400, orig=ann.size + 400, blist=big,
                               blhash=of.sha256(big))
        self._send(net, data, dst='c')
        net.run(900)
        self.assertEqual([(h[0], h[3]) for h in net.handed], [('c', data)])

    def test_heard_object_then_broadcast_of_allow_list(self):
        """ C.9: a broadcast ANN of an allowed sender turns a heard (listener) object into a broadcast object """
        net = self.net(names={'a': A, 'c': C}, ui_obj_passive=True, ui_obj_bc_from=['MD1ABC'],
                       ui_obj_bc_auto=True)
        data = _data(3000, seed=23)
        ann, _body, _bl = obj_send.prepare(data, 200)
        self._forged_heard_ann(net, ann)
        self.assertEqual(net.hubs['c']._obj_rx.open_objects()[0].kind, 'listener')
        self._send(net, data, dst=of.BC_CALL)
        net.run(900)
        self.assertEqual([(h[0], h[3], h[4]) for h in net.handed], [('c', data, False)])

    def test_unsigned_qry_does_not_move_directed_round(self):
        """ PLAN-PROTOKOLL>PRP-10 SOLL 1: unsigned QRY (round 5) on a directed object in round 1; the signed
        QRY of round 2 is still answered """
        net = self.net(ui_obj_bc_from=['MD1ABC'])
        net.key('a', 'b')
        data = _data(3000, seed=24)
        ann, _body, _bl = obj_send.prepare(data, 200)
        rx = net.hubs['b']._obj_rx
        o = obj_recv.RxObj(A, B, 0, (), ann, net.hubs['b']._obj_store.open(ann, A, 'signed'), 'directed',
                           net.clock())
        o.round = 1
        rx._open[(A, ann.hash)] = o
        for rnd in (2, 3, 4, 5):
            rx.on_qry(A, ann.hash[:8], rnd, directed=False)
        self.assertEqual(o.round, 1)
        sent = []
        rx._send_gaps = lambda obj, rnd, force=False: sent.append(rnd)
        rx.on_qry(A, ann.hash[:8], 2, directed=True)
        self.assertEqual(sent, [2])

    def test_t9_directed_ann_wrong_tag_no_gaps(self):
        net = self.net()
        net.key('a', 'b')
        ann, _b, _bl = obj_send.prepare(_data(500), 200)
        info = of.encode_octl(of.Octl(of.T_ANN, ann.hash[:8], 5, of.ann_fields(ann), b'\x01' * 6), True)
        net.inject.append(('x', A, B, info))
        net.run(60)
        self.assertEqual(net.sent('b'), [])
        self.assertEqual(net.hubs['b']._obj_rx.open_objects(), [])

    def test_t11_bomb(self):
        """ LZHUF data whose output is larger than ORIG: dropped as bomb, notice, nothing handed over """
        net = self.net()
        net.key('a', 'b')
        big = b'A' * 50000
        body = bytes(LZHUF_Comp().encode(big))
        blist = of.make_blist(body, 200)
        ann = of.Ann(len(body), 200, 1000, of.COMP_LZHUF, of.sha256(body), of.sha256(blist), 0, blist, 0, 1, 'b')
        tx = net.hubs['a']._obj_tx
        with mock.patch.object(obj_send, 'prepare', return_value=(ann, body, blist)):
            self.assertTrue(self._send(net, big[:1000]))
        net.run(600)
        self.assertEqual(net.handed, [])
        self.assertIn('prp_ui_obj_bomb', [n[0] for n in net.notices])
        self.assertIsNotNone(tx)

    def test_t5_broadcast_union_of_gaps(self):
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        data = _data(10 * 1024, seed=12)
        net.drop = lambda src, dst, info: src == 'a' and of.frame_opt(info) == of.OPT_PIECE and \
            ((dst == 'b' and of.decode_piece(info).index in (3, 4)) or
             (dst == 'c' and of.decode_piece(info).index == 40)) and of.decode_piece(info).round == 1
        self._send(net, data, dst=of.BC_CALL)
        net.run(1200)
        self.assertEqual(sorted((h[0], h[4]) for h in net.handed), [('b', False), ('c', False)])
        self.assertTrue(all(h[3] == data for h in net.handed))
        round2 = {p.index for p in self._pieces(net) if p.round == 2}
        self.assertEqual(round2, {3, 4, 40})

    def test_broadcast_not_from_allow_list_ignored(self):
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_auto=True)
        self._send(net, _data(2000), dst=of.BC_CALL)
        net.run(300)
        self.assertEqual(net.handed, [])
        self.assertEqual(net.sent('b'), [])

    def test_t21_forged_done_keeps_blocks(self):
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        data = _data(10 * 1024, seed=13)
        net.drop = lambda src, dst, info: of.frame_opt(info) == of.OPT_PIECE and of.decode_piece(info).index >= 40
        self._send(net, data, dst=of.BC_CALL)
        net.run(200)
        store = net.hubs['b']._obj_store.get(of.sha256(data))
        before = set(store.checked)
        self.assertTrue(before)
        done = of.encode_octl(of.Octl(of.T_DONE, store.hash[:8], 0, bytes((of.DONE_GIVEN_UP,))), False)
        net.hubs['b'].rx(0, net._conf(A, of.BC_CALL, done))
        net.hubs['b'].process()
        self.assertEqual(net.hubs['b']._obj_rx.open_objects(), [])
        self.assertEqual(store.checked, before)

    def test_t12_store_full_refuses(self):
        net = self.net(budget=2000)
        net.key('a', 'b')
        self._send(net, _data(5000, seed=14))
        net.run(300)
        self.assertEqual(net.handed, [])
        self.assertEqual(net.sent('b'), [])
        self.assertEqual(self.done, [(False, of.DONE_GIVEN_UP)])

    def test_t13_gap_beacon(self):
        net = self.net(ui_obj_gap_beacon_s=120)
        net.key('a', 'b')
        data = _data(10 * 1024, seed=15)
        self._send(net, data)
        net.run(16)                                       # ANN, GAPS and some pieces
        net.hubs['a']._obj_tx._tx.clear()                 # the sender falls silent
        net.hubs['a']._planners[0]._low.clear()
        net.log.clear()
        net.run(2000)
        beacons = net.sent('b', of.OPT_OCTL, of.T_GAPS)
        self.assertEqual(len(beacons), obj_recv.BEACONS_MAX)

    def test_t18_oid_collision_two_objects(self):
        net = self.net()
        e1 = mock.Mock()
        h1 = b'\x11' * 8 + b'\x01' * 24
        h2 = b'\x11' * 8 + b'\x02' * 24
        rx = net.hubs['b']._obj_rx
        for h in (h1, h2):
            o = obj_recv.RxObj(A, B, 0, (), mock.Mock(hash=h), e1, 'directed', net.clock())
            rx._open[(A, h)] = o
        self.assertEqual(len(rx._objs(A, h1[:8])), 2)

    def test_t20_forged_far_qry_moves_only_first_step(self):
        """ C.9 (spec bc918fbb, PRP-C4 b): a receiver without a GAPS of ROUND > 0 yet takes the ROUND of the next
        QRY it hears, also a far one (late receiver). A forged far QRY moves only this first step: repeats and
        further jumps are not taken, the receiver answers at most once for it """
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        data = _data(10 * 1024, seed=16)
        net.drop = lambda src, dst, info: of.frame_opt(info) == of.OPT_PIECE and of.decode_piece(info).index >= 40
        self._send(net, data, dst=of.BC_CALL)
        net.run(120)
        net.hubs['a']._obj_tx._tx.clear()
        net.log.clear()
        o = net.hubs['b']._obj_rx.open_objects()[0]
        for rnd in (7, 7, 7, 0):
            q = of.encode_octl(of.Octl(of.T_QRY, o.ann.hash[:8], 0, bytes((rnd,))), False)
            net.inject.append(('x', A, of.BC_CALL, q))
        net.run(120)
        gaps = [of.decode_octl(i, False).value.round for i in net.sent('b', of.OPT_OCTL, of.T_GAPS)]
        self.assertLessEqual(gaps.count(7), 1, gaps)
        self.assertLessEqual(len(gaps), 2, gaps)
        for rnd in (30, 60):                                    # after the first step: only current or next
            q = of.encode_octl(of.Octl(of.T_QRY, o.ann.hash[:8], 0, bytes((rnd,))), False)
            net.inject.append(('x', A, of.BC_CALL, q))
        net.run(120)
        gaps = [of.decode_octl(i, False).value.round for i in net.sent('b', of.OPT_OCTL, of.T_GAPS)]
        self.assertNotIn(30, gaps)
        self.assertNotIn(60, gaps)

    def test_t19_forged_broadcast_gaps_capped(self):
        net = self.net(names={'a': A}, ui_obj_bc_resend=1.0)
        data = _data(2000, seed=17)
        self._send(net, data, dst=of.BC_CALL)
        for _ in range(40):
            net.run(10)
            t = net.hubs['a']._obj_tx._tx
            if not t:
                break
            g = of.gaps_fields(of.Gaps(t[0].round if t[0].state != 'ann' else 0, 0, [(0, 11)]))
            net.hubs['a'].rx(0, net._conf('MD9EVL', of.BC_CALL, of.encode_octl(
                of.Octl(of.T_GAPS, t[0].oid, 0, g, b'', True), False)))
        self.assertEqual(self.done, [(False, of.DONE_GIVEN_UP)])
        self.assertLessEqual(len(self._pieces(net)), 11 + 11)

    def test_obj_off_frames_not_taken(self):
        net = self.net(ui_obj_enabled=False)
        info = of.encode_piece(of.Piece(b'abcd', 0, 1, 0, b'x'))
        self.assertFalse(net.hubs['b'].rx(0, net._conf(A, B, info)))
        self.assertFalse(self._send(net, b'x' * 100))

    def test_directed_without_key_never_broadcast(self):
        """ a directed frame to us without key/tag is never read as broadcast (C.3) """
        net = self.net(ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        ann, _b, _bl = obj_send.prepare(_data(500), 200)
        info = of.encode_octl(of.Octl(of.T_ANN, ann.hash[:8], 0, of.ann_fields(ann)), False)
        net.inject.append(('x', A, B, info))
        net.run(30)
        self.assertEqual(net.hubs['b']._obj_rx.open_objects(), [])

    def test_counter_shared_with_datagrams(self):
        """ T17: OCTL and OPT 40 of one direction share the counter, none dropped as old """
        net = self.net()
        net.key('a', 'b')
        got = []
        net.hubs['b'].register_service(1, 'GPIO', lambda p, d: b'ok')
        self._send(net, _data(2000, seed=18))
        net.hubs['a'].request(A, B, 0, 1, b'q', lambda ok, ans: got.append(ok))
        net.run(600)
        self.assertEqual(got, [True])
        self.assertEqual(len(net.handed), 1)

    def test_handover_error_keeps_object(self):
        net = self.net()
        net.key('a', 'b')
        data = _data(2000, seed=19)
        net.hubs['b']._handover = mock.Mock(side_effect=OSError('disk'))
        self._send(net, data)
        net.run(300)
        e = net.hubs['b']._obj_store.get(of.sha256(data))
        self.assertIsNotNone(e)
        self.assertTrue(e.done)

    # -------------------------------------------------------------- TESTWACHE>PRP-4..6 (PRP-C1..C3)
    def test_c1_ann_wait_counts_from_release(self):
        """ PRP-C1: a busy channel holds the ANN in the planner; the answer time starts when it is sent """
        net = self.net()
        net.key('a', 'b')
        net.quiet = 0.0
        data = _data(3000, seed=31)
        self._send(net, data)
        net.run(400)
        self.assertEqual(net.sent('a'), [], 'busy channel: nothing on air')
        self.assertEqual(self.done, [], 'not given up while the ANN waits in the planner')
        net.quiet = 100.0
        net.run(600)
        self.assertEqual(self.done, [(True, of.DONE_OK)])
        self.assertEqual([h[3] for h in net.handed], [data])

    def test_c1_directed_have_all_ends_ok_in_any_state(self):
        """ PRP-C1: a signed HAVE=2 of the peer ends the transfer ok, whatever round it names """
        net = self.net()
        net.key('a', 'b')
        data = _data(10 * 1024, seed=32)
        self._send(net, data)
        net.run(4)
        t = net.hubs['a']._obj_tx._tx[0]
        net.hubs['a']._obj_tx.on_gaps(B, t.oid, of.Gaps(9, of.HAVE_ALL, []), directed=True)
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    def test_c1_unsigned_have_all_does_not_end_directed(self):
        net = self.net()
        net.key('a', 'b')
        self._send(net, _data(10 * 1024, seed=33))
        net.run(4)
        t = net.hubs['a']._obj_tx._tx[0]
        net.hubs['a']._obj_tx.on_gaps(B, t.oid, of.Gaps(9, of.HAVE_ALL, []), directed=False)
        net.hubs['a']._obj_tx.on_gaps('MD9EVL', t.oid, of.Gaps(9, of.HAVE_ALL, []), directed=True)
        self.assertEqual(self.done, [])

    def test_c2_handed_object_answered_complete(self):
        """ PRP-C2 (T7): an object received and handed over before is answered HAVE=2, no piece again """
        net = self.net()
        net.key('a', 'b')
        data = _data(3000, seed=34)
        self._send(net, data)
        net.run(600)
        self.assertEqual(len(net.handed), 1)
        self.assertTrue(net.hubs['b']._obj_store.was_handed(of.sha256(data)))
        net.log.clear()
        self.done.clear()
        self._send(net, data)
        net.run(600)
        self.assertEqual(self.done, [(True, of.DONE_OK)])
        self.assertEqual(self._pieces(net), [])
        self.assertEqual(len(net.handed), 1, 'not handed over twice')

    def test_c3_broadcast_gaps_with_own_call(self):
        """ PRP-C3 b: broadcast GAPS carry the receiver's own call, never PRPDAT """
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        net.drop = lambda src, dst, info: src == 'a' and of.frame_opt(info) == of.OPT_PIECE and \
            of.decode_piece(info).index == 2 and of.decode_piece(info).round == 1
        data = _data(3000, seed=35)
        self._send(net, data, dst=of.BC_CALL)
        net.run(1200)
        self.assertEqual([h[3] for h in net.handed], [data])
        own = {o for s, o, _i in net.own if s == 'b'}
        self.assertEqual(own, {B})

    def test_c3_broadcast_gaps_without_own_call_not_sent(self):
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        net.hubs['b']._port_call = lambda port: ''
        net.hubs['b']._own_calls = lambda: set()
        with self.assertLogs(logger, level='WARNING'):
            self._send(net, _data(3000, seed=36), dst=of.BC_CALL)
            net.run(300)
        self.assertEqual(net.sent('b'), [])

    def test_c3_port_call_falls_back_to_own_calls(self):
        net = self.net(names={'a': A, 'b': B})
        net.hubs['b']._port_call = None
        self.assertEqual(net.hubs['b']._port_call_of(0), B)

    def test_c3_broadcast_qry_lost_gaps_follow(self):
        """ PRP-C3 a: B hears no QRY and not the flagged last piece; its GAPS follow the round's pieces, with the
        round of the pieces """
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)

        def drop(src, dst, info):
            if src != 'a' or dst != 'b':
                return False
            if of.frame_opt(info) == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.round == 1 and (p.index == 4 or p.last)
            return of.decode_octl(info, False).typ == of.T_QRY
        net.drop = drop
        data = _data(3000, seed=37)
        self._send(net, data, dst=of.BC_CALL)
        net.run(1500)
        self.assertEqual([h[3] for h in net.handed], [data])
        rounds = [of.decode_octl(i, False).value.round for i in net.sent('b', of.OPT_OCTL, of.T_GAPS)]
        self.assertIn(1, rounds)
        last = max(p.index for p in self._pieces(net) if p.round == 1)
        self.assertEqual({p.index for p in self._pieces(net) if p.round == 2}, {4, last})

    def test_c3_pieces_before_lost_ann_kept(self):
        """ B misses the first ANN: its round-1 pieces count once the ANN comes again (round 2) """
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        seen = []

        def drop(src, dst, info):
            if src != 'a':
                return False
            if of.frame_opt(info) == of.OPT_PIECE:
                p = of.decode_piece(info)
                return dst == 'c' and p.round == 1 and p.index == 3
            if dst == 'b' and of.decode_octl(info, False).typ == of.T_ANN and not seen:
                seen.append(1)
                return True
            return False
        net.drop = drop
        data = _data(5000, seed=38)
        self._send(net, data, dst=of.BC_CALL)
        net.run(1500)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        self.assertTrue(all(h[3] == data for h in net.handed))
        self.assertEqual({p.index for p in self._pieces(net) if p.round >= 2}, {3}, 'B needed no resend')

    def test_forged_pieces_cannot_push_the_round(self):
        """ PLAN-PROTOKOLL>PRP-12 KANN: unsigned pieces move a broadcast round at most to the last QRY + 1 """
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        self._send(net, _data(10 * 1024, seed=41), dst=of.BC_CALL)
        for _ in range(100):
            net.run(2)
            objs = net.hubs['b']._obj_rx.open_objects()
            if objs and objs[0].round == 1:
                break
        o = net.hubs['b']._obj_rx.open_objects()[0]
        self.assertEqual(o.round, 1)
        for rnd in range(2, 12):
            bad = of.Piece(o.ann.hash[:4], 0, rnd, 0, bytes(o.ann.psize))
            net.hubs['b'].rx(0, net._conf(A, of.BC_CALL, of.encode_piece(bad)))
            net.hubs['b'].process()
        self.assertLessEqual(o.round, 2)
        self.assertLessEqual(o.round_cap, 2)

    def test_c3_early_pieces_only_from_allow_list(self):
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_auto=True)
        net.drop = lambda src, dst, info: of.frame_opt(info) == of.OPT_OCTL
        self._send(net, _data(3000, seed=39), dst=of.BC_CALL)
        net.run(300)
        self.assertEqual(net.hubs['b']._obj_rx._early, {})

    def test_c3_silent_receiver_keeps_its_wants(self):
        """ C's GAPS of round 2 is lost: its pieces of round 2's GAPS go out again in round 3 """
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)

        def drop(src, dst, info):
            opt = of.frame_opt(info)
            if src == 'a' and dst == 'c' and opt == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.index == 5 and p.round in (1, 2)
            if src == 'c' and dst == 'a' and opt == of.OPT_OCTL:
                o = of.decode_octl(info, False)
                return o.typ == of.T_GAPS and o.value.round == 2
            return False
        net.drop = drop
        data = _data(5000, seed=40)
        self._send(net, data, dst=of.BC_CALL)
        net.run(2400)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        self.assertEqual({p.index for p in self._pieces(net) if p.round == 3}, {5})
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    # ---- PRP-C4 step 1 (spec C.5 point 5, e9d67c5e; PLAN-PROTOKOLL>PRP-21): old gaps of a silent broadcast
    # receiver go out again at most twice after its GAPS, then one QRY without pieces before DONE ok
    def _c4_net(self, drop, **cfg):
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True, **cfg)
        net.drop = drop
        return net

    @staticmethod
    def _c4_qry_rounds(net):
        return [of.decode_octl(i, False).value for i in net.sent('a', of.OPT_OCTL, of.T_QRY)]

    def test_silent_complete_receiver_done_ok(self):
        """ C asks for piece 5 in round 1, gets it in round 2 and stays silent from then on (its GAPS are
        suppressed or lost): piece 5 goes out again at most twice after its GAPS, then one check QRY, DONE ok """
        def drop(src, dst, info):
            opt = of.frame_opt(info)
            if src == 'a' and dst == 'c' and opt == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.index == 5 and p.round == 1
            if src == 'c' and opt == of.OPT_OCTL:
                o = of.decode_octl(info, False)
                return o.typ == of.T_GAPS and o.value.round >= 2
            return False
        net = self._c4_net(drop)
        data = _data(5000, seed=41)
        self._send(net, data, dst=of.BC_CALL)
        net.run(3600)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        resent = sorted(p.round for p in self._pieces(net) if p.index == 5 and p.round > 1)
        self.assertLessEqual(len(resent), 2, resent)
        last_piece_round = max(p.round for p in self._pieces(net))
        self.assertGreater(max(self._c4_qry_rounds(net)), last_piece_round)   # the check QRY: a round without pieces
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    def test_receiver_answers_check_qry(self):
        """ C keeps missing piece 5 and its GAPS of rounds 2 and 3 are lost: after two resends the check QRY
        comes; C answers it with its gap, a further round brings piece 5, DONE ok """
        def drop(src, dst, info):
            opt = of.frame_opt(info)
            if src == 'a' and dst == 'c' and opt == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.index == 5 and p.round <= 3
            if src == 'c' and opt == of.OPT_OCTL:
                o = of.decode_octl(info, False)
                return o.typ == of.T_GAPS and o.value.round in (2, 3)
            return False
        net = self._c4_net(drop)
        data = _data(5000, seed=42)
        self._send(net, data, dst=of.BC_CALL)
        net.run(3600)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        rounds_5 = sorted(p.round for p in self._pieces(net) if p.index == 5)
        self.assertGreater(rounds_5[-1], 3, rounds_5)                 # sent again after C's answer
        gaps_c = [of.decode_octl(i, False).value for i in net.sent('c', of.OPT_OCTL, of.T_GAPS)]
        self.assertTrue(any(g.round > 3 and 5 in set(g.indexes()) for g in gaps_c), gaps_c)
        self.assertEqual(self.done, [(True, of.DONE_OK)])


    # ---- PRP-C4 b (spec bc918fbb): late receiver and forged GAPS of round 0
    def test_c4b_late_receiver_gets_its_pieces(self):
        """ C hears nothing before the ANN of round 3 (B needs rounds 2 and 3): its GAPS r0 then is taken as
        'heard only in round 0', it takes the ROUND of the next QRY (C.9) and gets every piece; DONE ok """
        seen = {'ann_c': 0}

        def drop(src, dst, info):
            opt = of.frame_opt(info)
            if src == 'a' and dst == 'c':
                if opt == of.OPT_OCTL and of.decode_octl(info, False).typ == of.T_ANN:
                    seen['ann_c'] += 1
                    return seen['ann_c'] <= 2                   # first ANN and the one of round 2 lost
                if opt == of.OPT_PIECE:
                    return of.decode_piece(info).round < 3
                return seen['ann_c'] <= 2                      # QRY before it joined: lost too
            if src == 'a' and dst == 'b' and opt == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.index == 7 and p.round < 3            # B needs rounds 2 and 3
            return False
        net = self._c4_net(drop, ui_obj_bc_resend=3.0)      # C needs every piece: not the budget under test
        data = _data(5000, seed=43)
        self._send(net, data, dst=of.BC_CALL)
        net.run(3600)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    def test_c4b_forged_round0_gaps_given_up_no_hang(self):
        """ known limit (spec bc918fbb): a forged GAPS r0 under a foreign call in round 3 keeps the broadcast open
        for that 'late receiver': at most 3 QRY without answer, then DONE given up - it never hangs """
        def drop(src, dst, info):
            return src == 'a' and dst == 'b' and of.frame_opt(info) == of.OPT_PIECE and \
                of.decode_piece(info).index == 7 and of.decode_piece(info).round < 3
        net = self._c4_net(drop)
        data = _data(5000, seed=44)
        self._send(net, data, dst=of.BC_CALL)
        injected = None
        for _ in range(400):
            net.run(5)
            t = net.hubs['a']._obj_tx._tx
            if not t:
                break
            if injected is None and t[0].round >= 3 and t[0].state == 'qry':
                g = of.gaps_fields(of.Gaps(0, 0, [(3, 1)]))
                net.hubs['a'].rx(0, net._conf('MD9EVL', of.BC_CALL, of.encode_octl(
                    of.Octl(of.T_GAPS, t[0].oid, 0, g, b'', True), False)))
                injected = t[0].round
        self.assertIsNotNone(injected)
        self.assertEqual(self.done, [(False, of.DONE_GIVEN_UP)])
        qry_after = [r for r in self._c4_qry_rounds(net) if r > injected]
        self.assertLessEqual(len([r for r in qry_after if r > max(p.round for p in self._pieces(net))]), 3, qry_after)

    def test_snapshot_plain(self):
        net = self.net()
        net.key('a', 'b')
        self._send(net, _data(2000, seed=20))
        snap = net.hubs['a'].obj_snapshot()
        self.assertEqual(snap['sending'][0]['to'], B)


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

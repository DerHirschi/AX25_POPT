"""
Shared parts of the PRP-object-over-UI tests (spec appendix C; test_prp_ui_obj*.py): keys, calls,
virtual clock, test data, the simulated channel Net (every station hears every frame) and the flow test
base. Split out 24.12. so no test module runs longer than a suite block allows.
"""
import os
import random
import shutil
import tempfile
import unittest
from unittest import mock

from prp.prp_ui import obj_frame as of
from prp.prp_ui.hub import PRPDatagramHub
from prp.prp_ui.obj_store import ObjStore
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


class ObjFlowBase(unittest.TestCase):
    """ hubs on a Net, the send helper and what was sent; the flow tests are split over test_prp_ui_obj_flow<n>.py (each module stays short in the suite blocks) """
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

    def _forged_heard_ann(self, net, ann, **change):
        vals = dict(size=ann.size, psize=ann.psize, orig=ann.orig, comp=ann.comp, hash_=ann.hash,
                    blhash=ann.blhash, l=ann.l, blist=ann.blist, mtime=0, kind=1, name='x')
        vals.update(change)
        fann = of.Ann(**vals)
        net.inject.append(('x', A, 'MD8OTH', of.encode_octl(of.Octl(of.T_ANN, ann.hash[:8], 1, of.ann_fields(fann),
                                                                    b'\0' * TAG_LEN), True)))
        net.run(4)

    # ---- PRP-C4 step 1 (spec C.5 point 5, e9d67c5e; PLAN-PROTOKOLL>PRP-21): old gaps of a silent broadcast
    # receiver go out again at most twice after its GAPS, then one QRY without pieces before DONE ok
    def _c4_net(self, drop, **cfg):
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True, **cfg)
        net.drop = drop
        return net

    @staticmethod
    def _c4_qry_rounds(net):
        return [of.decode_octl(i, False).value for i in net.sent('a', of.OPT_OCTL, of.T_QRY)]

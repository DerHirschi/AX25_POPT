"""
Testwache P99 (KOORDINATION): blind spec tests for the DW_EMPFANGSGUETE changes of f78e4c122 - MH cells with a
version (ext.rx_cells: newest first, at most 500, since == version -> cells None), the own FEC transmit of a port
(ext.rx_own_fec: gen or conf, FX25TX / IL2PTX per channel with a number only, -X / -I / -i in the extra arguments
win, None when not known), IL2P (rx_il2p count, no rx_fec share sample, il2p_hint at 3 while IL2PTX off).
Synthetic samples only (calls MD<n>xxx).
"""
import cli  # noqa: F401
import os
import tempfile
import unittest
from unittest import mock

from core.ext_process import rx_quality as rq
from core.ext_process import rx_quality_view as view
from core.ext_process import ext_ui_port as eup
from core.ext_process import direwolf as dw


class Clock:
    def __init__(self):
        self.now = 1798000000.0

    def __call__(self):
        return self.now


def sample(call, level=50, fec=rq.FEC_PLAIN, t=0.0):
    return rq.Sample(call, 0, level, fec, '_||||____' if fec is not None else '', t)


class Cells(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.agg = rq.RxAggregate(clock=self.clock)

    def add(self, call, port=1, **kw):
        self.clock.now += 1
        self.agg.add(port, sample(call, **kw))

    def test_version_counts_samples(self):
        v0, _ = self.agg.cells()
        self.add('MD2AAA')
        v1, _ = self.agg.cells()
        self.add('MD2AAA')
        v2, _ = self.agg.cells()
        self.assertTrue(v0 < v1 < v2)
        self.assertEqual(self.agg.cells()[0], v2, 'asking changes nothing')

    def test_newest_first_by_last_heard(self):
        """ the MH list: the station heard last on top - also when it was first seen long ago """
        self.add('MD2AAA')
        self.add('MD2BBB')
        self.add('MD2CCC')
        self.add('MD2AAA', level=77)
        _v, cells = self.agg.cells()
        self.assertEqual([c['call'] for c in cells], ['MD2AAA', 'MD2CCC', 'MD2BBB'])
        self.assertEqual(cells[0]['last_level'], 77)

    def test_port_filter_and_limit(self):
        for i in range(30):
            self.add(f'MD2X{i:02d}', port=1 + i % 2)
        self.assertTrue(all(c['port'] == 2 for c in self.agg.cells(2, 500)[1]))
        self.assertEqual(len(self.agg.cells(None, 7)[1]), 7)
        self.assertEqual(set(self.agg.cells(None, 500)[1][0]), {'call', 'port', 'last_level', 'last_fec', 'dec'},
                         'only these fields')       # 'dec': decoder share for the MH stage (PRIO 162 S1)

    def test_query_since(self):
        svc = mock.Mock(aggregate=self.agg)
        self.add('MD2AAA')
        with mock.patch.object(eup, '_rx_service', return_value=svc):
            first = eup._rx_cells(None, -1, -1)
            self.assertEqual(len(first['cells']), 1)
            again = eup._rx_cells(None, -1, first['version'])
            self.assertEqual(again, {'version': first['version'], 'cells': None})
            self.add('MD2BBB')
            self.assertEqual(len(eup._rx_cells(None, -1, first['version'])['cells']), 2)
            self.assertEqual(eup._rx_cells(None, 7, -1)['cells'], [], 'another port')
        with mock.patch.object(eup, '_rx_service', return_value=None):
            self.assertEqual(eup._rx_cells(None, -1, -1), {'version': 0, 'cells': []})

    def test_query_limit_500(self):
        for i in range(520):
            self.agg.add(1, sample(f'MD{i % 9 + 1}{chr(65 + i // 260)}{i % 260:03d}'[:6]))
        with mock.patch.object(eup, '_rx_service', return_value=mock.Mock(aggregate=self.agg)):
            self.assertLessEqual(len(eup._rx_cells(None, -1, -1)['cells']), 500)

    def test_registered_admin_local_only(self):
        from core.ui_port.queries import QUERIES
        for name in ('ext.rx_cells', 'ext.rx_own_fec', 'ext.rx_quality', 'ext.rx_hints'):
            q = QUERIES.get(name)
            self.assertIsNotNone(q, name)
            self.assertEqual((q.role, q.local_only), ('admin', True), name)


class Il2p(unittest.TestCase):
    def test_count_and_share(self):
        clock = Clock()
        agg = rq.RxAggregate(clock=clock)
        for fec in (rq.FEC_IL2P, rq.FEC_IL2P, rq.FEC_PLAIN, rq.FEC_FX25, rq.FEC_IL2P, None):
            clock.now += 61                     # one ring entry per minute and kind (spec 5)
            agg.add(1, sample('MD2AAA', fec=fec))
        s = agg.summary('MD2AAA', 1)
        self.assertEqual(s['rx_il2p']['n'], 3)
        self.assertEqual(s['rx_fec']['n'], 2, 'IL2P and unknown give no FX.25 share sample')
        self.assertAlmostEqual(s['rx_fec']['fx25_share'], 0.5)

    def test_hint_threshold(self):
        for n, on, want in ((2, False, False), (3, False, True), (9, True, False), (True, False, False),
                            ('5', False, False)):
            with self.subTest(n=n, on=on):
                self.assertIs(view.il2p_hint({'rx_il2p': {'n': n}}, on), want)
        self.assertFalse(view.il2p_hint({}, False))
        self.assertFalse(view.il2p_hint(None, False))


class OwnFec(unittest.TestCase):
    def test_args_win(self):
        for argv, want in ((['-X', '1'], {'fx25tx': 1}), (['-X16'], {'fx25tx': 16}), (['-I', '1'], {'il2ptx': 1}),
                           (['-i', '0'], {'il2ptx': 0}), (['-t', '0', '-X', '-I', '1'], {'il2ptx': 1}),
                           (['-X', 'x'], {}), ([], {}), (None, {}), ('-X 1', {}), (['-q', 'd'], {})):
            with self.subTest(argv=argv):
                self.assertEqual(eup.fec_args(argv), want)

    def test_conf_per_channel_number_only(self):
        info = dw.parse_conf('CHANNEL 0\nFX25TX 1\nIL2PTX 0\nCHANNEL 1\nFX25TX\nIL2PTX x\nCHANNEL 2\nFX25TX 64\n')
        self.assertEqual(info.fx25tx, {0: 1, 2: 64})
        self.assertEqual(info.il2ptx, {0: 0})

    def own(self, inst, port_cfg):
        cfg = mock.Mock()
        cfg.get_port_CFGs.return_value = {1: port_cfg}
        cfg.get_ext_process_cfg.return_value = [inst]
        with mock.patch.object(eup, '_cfg', return_value=cfg):
            return eup._rx_own_fec(None, 1)

    def test_gen_conf_args_unknown(self):
        gen = dict(name='dw1', conf_mode='popt', gen={'fx25tx': 0, 'il2ptx': 1})
        self.assertEqual(self.own(gen, {'parm_ext_instance': 'dw1'}), {'fx25tx': 0, 'il2ptx': 1, 'source': 'gen'})
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, 'direwolf.conf')
            with open(conf, 'w') as f:
                f.write('CHANNEL 0\nFX25TX 1\nCHANNEL 1\nIL2PTX 1\n')
            own = dict(name='dw1', conf=conf, extra_args=['-X', '0'])
            self.assertEqual(self.own(own, {'parm_ext_instance': 'dw1', 'parm_kiss_channel': 0}),
                             {'fx25tx': 0, 'il2ptx': -1, 'source': 'conf'}, '-X 0 in the args wins over FX25TX 1')
            self.assertEqual(self.own(dict(own, extra_args=[]), {'parm_ext_instance': 'dw1', 'parm_kiss_channel': 1}),
                             {'fx25tx': 0, 'il2ptx': 1, 'source': 'conf'}, 'channel 1 of the conf')
        none = {'fx25tx': None, 'il2ptx': None, 'source': None}
        self.assertEqual(self.own(dict(name='dw1', conf='/nonexistent/x.conf'), {'parm_ext_instance': 'dw1'}), none)
        self.assertEqual(self.own(dict(name='dw1'), {}), none, 'port without instance')
        self.assertEqual(self.own(dict(name='other'), {'parm_ext_instance': 'dw1'}), none)

    def test_never_the_conf_text(self):
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, 'direwolf.conf')
            with open(conf, 'w') as f:
                f.write('MYCALL MD2SEC\nIGLOGIN MD2SEC 12345\nFX25TX 1\n')
            got = self.own(dict(name='dw1', conf=conf), {'parm_ext_instance': 'dw1'})
        self.assertEqual(set(got), {'fx25tx', 'il2ptx', 'source'})
        self.assertNotIn('12345', repr(got))


if __name__ == '__main__':
    unittest.main()

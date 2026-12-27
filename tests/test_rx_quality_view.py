""" Display model and facade queries of the receive quality (DW_EMPFANGSGUETE section 7). Calls MD<n>xxx. """
import unittest
from unittest import mock

from core.ext_process import core_setup, ext_ui_port, rx_quality as rq, rx_quality_view as view
from test_ext_ui_port import Base


def summary(**kw):
    s = {'last_level': 52, 'last_fec': 1, 'rx_level': {'med': 48.5, 'lo': 40, 'hi': 60, 'n': 12},
         'rx_fec': {'fx25_share': 0.25, 'n': 12}}
    s.update(kw)
    return s


class Model(unittest.TestCase):
    def test_cell(self):
        self.assertEqual(view.text_cell(summary()), '52 FX')
        self.assertEqual(view.text_cell(summary(last_fec=0)), '52')
        self.assertEqual(view.text_cell(summary(last_fec=None)), '52')
        self.assertEqual(view.text_cell(summary(last_fec=2)), '52 IL2P')
        for bad in (None, {}, [], {'last_level': 'x'}, {'last_level': True}, 'text'):
            self.assertEqual(view.text_cell(bad), '', bad)

    def test_rows(self):
        self.assertEqual(view.detail_rows(summary()),
                         [('dw_rxq_level', '48 (40–60), n=12'), ('dw_rxq_fx25', '25 %, n=12')])
        self.assertEqual(view.detail_rows({'rx_level': {'med': 50}}), [('dw_rxq_level', '50')])
        self.assertEqual(view.detail_rows(summary(rx_fec={'fx25_share': 2.0, 'n': 1}))[1:], [])
        for bad in (None, {}, {'rx_level': 'x', 'rx_fec': None}):
            self.assertEqual(view.detail_rows(bad), [], bad)

    def test_fx25_hint(self):
        self.assertTrue(view.fx25_hint(summary(), own_fx25tx_on=False))            # 0.25 * 12 = 3 frames
        self.assertFalse(view.fx25_hint(summary(), own_fx25tx_on=True))
        self.assertFalse(view.fx25_hint(summary(rx_fec={'fx25_share': 0.1, 'n': 12}), False))
        self.assertFalse(view.fx25_hint(None, False))
        self.assertFalse(view.fx25_hint(summary(rx_fec={'fx25_share': 1.0, 'n': True}), False))

    def test_strings(self):
        from cfg.string_tab_direwolf import _DE_EN
        for key in ('dw_rxq_level', 'dw_rxq_fx25', 'dw_rxq_hint_fx25', 'dw_rxq_btn_setting'):
            self.assertIn(key, _DE_EN)


class Queries(Base):
    def setUp(self):
        super().setUp()
        self.svc = rq.RxQualityService(None, dict, flush_s=0)
        self.svc.aggregate.add(1, rq.Sample('MD1ABC', 0, 50, rq.FEC_FX25, '00000____', 0.0))
        self.svc._on_hint('dw1', 'level_high', -1)
        patcher = mock.patch.object(core_setup, '_rx_quality', self.svc)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_rx_quality(self):
        got = self.admin.query('ext.rx_quality', call='md1abc', port=1)
        self.assertEqual(got['last_level'], 50)
        self.assertEqual(view.text_cell(got), '50 FX')
        self.assertIsNone(self.admin.query('ext.rx_quality', call='MD1ABC', port=2))
        self.assertIsNone(self.admin.query('ext.rx_quality', call='', port=1))
        self.assertIsNone(self.admin.query('ext.rx_quality', call='MD1ABCDEFGH', port=1))

    def test_rx_hints(self):
        self.assertEqual(self.admin.query('ext.rx_hints', name='dw1')['level_high'][0], 1)
        self.assertEqual(self.admin.query('ext.rx_hints', name='dw2'), {})

    def test_without_service(self):
        with mock.patch.object(core_setup, '_rx_quality', None):
            self.assertIsNone(self.admin.query('ext.rx_quality', call='MD1ABC', port=1))
            self.assertEqual(self.admin.query('ext.rx_hints', name='dw1'), {})

    def test_il2p_gives_no_fx25_share(self):
        self.svc.aggregate.add(1, rq.Sample('MD1IJK', 0, 61, rq.FEC_IL2P, '2_', 0.0))
        got = self.admin.query('ext.rx_quality', call='MD1IJK', port=1)
        self.assertEqual((got['last_fec'], got['rx_fec']['n']), (rq.FEC_IL2P, 0))

    def test_sysop_only_also_remote(self):
        """ decision 25.12.: levels for the sysop, also from the net; never for operator or viewer """
        from core.ui_port import QUERIES, NetSession, QueryRefused
        for name in ('ext.rx_quality', 'ext.rx_hints'):
            self.assertEqual(QUERIES[name].role, 'admin', name)
            self.assertTrue(QUERIES[name].local_only, name)        # as every admin query (SECURITY>DIREWOLF-6)
        self.assertEqual(NetSession(self.core, 'admin').query('ext.rx_quality', call='MD1ABC', port=1)['last_level'],
                         50)
        for role in ('operator', 'viewer'):
            with self.assertRaises(QueryRefused):
                NetSession(self.core, role).query('ext.rx_hints', name='dw1')

    def test_rx_cells_with_version(self):
        self.svc.aggregate.add(2, rq.Sample('MD2ABC', 0, 41, rq.FEC_PLAIN, '|', 0.0))
        got = self.admin.query('ext.rx_cells')
        self.assertEqual([(c['call'], c['port']) for c in got['cells']], [('MD2ABC', 2), ('MD1ABC', 1)])
        self.assertEqual(view.text_cell(got['cells'][1]), '50 FX')
        again = self.admin.query('ext.rx_cells', since=got['version'])
        self.assertEqual((again['version'], again['cells']), (got['version'], None))     # nothing new
        self.assertEqual([c['call'] for c in self.admin.query('ext.rx_cells', port=1)['cells']], ['MD1ABC'])
        with mock.patch.object(ext_ui_port, 'RX_CELLS_MAX', 1):
            self.assertEqual(len(self.admin.query('ext.rx_cells')['cells']), 1)
        with mock.patch.object(core_setup, '_rx_quality', None):
            self.assertEqual(self.admin.query('ext.rx_cells'), {'version': 0, 'cells': []})

    def test_il2p_hint(self):
        for _ in range(3):
            self.svc.aggregate.add(1, rq.Sample('MD1IJL', 0, 61, rq.FEC_IL2P, '0', 0.0))
        got = self.admin.query('ext.rx_quality', call='MD1IJL', port=1)
        self.assertEqual(got['rx_il2p'], {'n': 3, 'frames': 3})
        self.assertTrue(view.il2p_hint(got, own_il2ptx_on=False))
        self.assertFalse(view.il2p_hint(got, own_il2ptx_on=True))
        self.assertFalse(view.il2p_hint(self.admin.query('ext.rx_quality', call='MD1ABC', port=1), False))
        self.assertFalse(view.il2p_hint(None, False))


class OwnFec(Base):
    def setUp(self):
        super().setUp()
        import os
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.conf = os.path.join(tmp.name, 'direwolf.conf')
        with open(self.conf, 'w', encoding='utf-8') as f:
            f.write('CHANNEL 0\nFX25TX 32\nCHANNEL 1\nIL2PTX 1\n')
        self.cfg.ext = [dict(name='dw1', conf=self.conf), dict(name='dw2', conf_mode='popt',
                                                               gen=dict(fx25tx=0, il2ptx=1)),
                        dict(name='dw3', conf=self.conf, extra_args=['-X', '64'])]
        self.cfg.ports = {1: {'parm_ext_instance': 'dw1'}, 2: {'parm_ext_instance': 'dw1', 'parm_kiss_channel': 1},
                          3: {'parm_ext_instance': 'dw2'}, 4: {}, 5: {'parm_ext_instance': 'dw3'}}

    def ask(self, port):
        return ext_ui_port._rx_own_fec(self.core, port)     # slow: as a job over the client; here directly

    def test_registered_slow_admin_local(self):
        from core.ui_port import QUERIES
        q = QUERIES['ext.rx_own_fec']
        self.assertEqual((q.role, q.slow, q.local_only), ('admin', True, True))

    def test_from_conf_gen_and_args(self):
        self.assertEqual(self.ask(1), {'fx25tx': 32, 'il2ptx': -1, 'source': 'conf'})
        self.assertEqual(self.ask(2), {'fx25tx': 0, 'il2ptx': 1, 'source': 'conf'})
        self.assertEqual(self.ask(3), {'fx25tx': 0, 'il2ptx': 1, 'source': 'gen'})
        self.assertEqual(self.ask(4), {'fx25tx': None, 'il2ptx': None, 'source': None})
        self.assertEqual(self.ask(5)['fx25tx'], 64)                 # -X wins over the conf

    def test_fec_args(self):
        self.assertEqual(ext_ui_port.fec_args(['-X', '1', '-I1']), {'fx25tx': 1, 'il2ptx': 1})
        self.assertEqual(ext_ui_port.fec_args(['-i', '0', '-X']), {'il2ptx': 0})
        self.assertEqual(ext_ui_port.fec_args('-X 16'), {})
        self.assertEqual(ext_ui_port.fec_args(None), {})


if __name__ == '__main__':
    unittest.main()

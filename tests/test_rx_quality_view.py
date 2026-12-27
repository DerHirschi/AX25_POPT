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

if __name__ == '__main__':
    unittest.main()

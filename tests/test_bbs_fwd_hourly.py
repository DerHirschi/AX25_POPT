"""KOORDINATION>BBS-52 (DEV-Plan-Protokoll): the statistics provider 'bbs' reads the forward history per clock hour
from BBS.fwd_hourly, but the BBS never fed it. set_bbs_statistic now adds '<key>:<partner>' too. Calls invented."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main
from core.statistics.hourly import HourlyCounters


class FwdHourly(unittest.TestCase):

    def box(self):
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._fwd_BBS_q = {'MD2BBS': {'bbs_fwd_statistic': {'mail_bl_tx': 0, 'bytes_tx': 0}}}
        box.fwd_hourly = HourlyCounters()
        return box

    def test_counted_per_hour_and_partner(self):
        box = self.box()
        box.set_bbs_statistic('MD2BBS', 'mail_bl_tx', 1)
        box.set_bbs_statistic('MD2BBS', 'mail_bl_tx', 2)
        box.set_bbs_statistic('MD2BBS', 'bytes_tx', 700)
        self.assertEqual(box.fwd_hourly.total('mail_bl_tx:MD2BBS'), 3)
        self.assertEqual(box.fwd_hourly.total('bytes_tx:MD2BBS'), 700)
        self.assertEqual(box._fwd_BBS_q['MD2BBS']['bbs_fwd_statistic']['mail_bl_tx'], 3)    # totals as before

    def test_unknown_key_or_partner_not_counted(self):
        box = self.box()
        with mock.patch.object(bbs_main, 'BBS_LOG'), mock.patch.object(bbs_main, 'logger'):
            box.set_bbs_statistic('MD2BBS', 'nix', 1)
            box.set_bbs_statistic('MD9BBS', 'mail_bl_tx', 1)
        self.assertEqual(box.fwd_hourly.hours(), [])

    def test_provider_shows_the_history(self):
        from core.statistics.bbs_provider import BbsStatProvider
        box = self.box()
        box.set_bbs_statistic('MD2BBS', 'mail_bl_tx', 4)
        prov = BbsStatProvider(lambda: box)
        self.assertIs(prov._ring(), box.fwd_hourly)

    def test_new_box_has_the_ring(self):
        import inspect
        self.assertIn('self.fwd_hourly', inspect.getsource(bbs_main.BBS.__init__))


if __name__ == '__main__':
    unittest.main()

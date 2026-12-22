"""TNC2 emulator and BBS statistics without their hourly counters (CLEANUP>STATISTIK-11): no producer feeds
port.emu_hourly / bbs.fwd_hourly yet, so the history charts would stay empty - they are left out until a
ring is there. Invented calls and ports only."""
import time
import unittest

from core.statistics.bbs_provider import BbsStatProvider
from core.statistics.hourly import HourlyCounters
from core.statistics.tnc_provider import TncEmuStatProvider
from test_statistics_bbs import FakeBBS
from test_statistics_tnc import emu_port


def _types(views):
    return {(v.id, p.type) for v in views for p in v.panels}


class TestDeadHistory(unittest.TestCase):

    def test_tnc_without_ring_no_timeseries(self):
        prov = TncEmuStatProvider(get_ports=lambda: {7: emu_port('TF-Host')}, clock=time.time)
        kinds = {t for _, t in _types(prov.views())}
        self.assertNotIn('timeseries', kinds)
        self.assertIn('table', kinds)

    def test_tnc_with_ring_has_timeseries(self):
        ports = {7: emu_port('TF-Host'), 8: emu_port('B', ring=HourlyCounters())}
        prov = TncEmuStatProvider(get_ports=lambda: ports, clock=time.time)
        self.assertIn('timeseries', {t for _, t in _types(prov.views())})

    def test_bbs_without_ring_no_timeseries(self):
        prov = BbsStatProvider(get_bbs=lambda: FakeBBS(), clock=time.time)
        views = prov.views()
        self.assertEqual([v.id for v in views], ['mails', 'links'])
        self.assertNotIn('timeseries', {t for _, t in _types(views)})

    def test_bbs_with_ring_has_timeseries(self):
        prov = BbsStatProvider(get_bbs=lambda: FakeBBS(ring=HourlyCounters()), clock=time.time)
        self.assertIn(('links', 'timeseries'), _types(prov.views()))
        # the full list stays the same for every call (no panels lost from a shared definition)
        BbsStatProvider(get_bbs=lambda: FakeBBS(), clock=time.time).views()
        self.assertIn(('links', 'timeseries'), _types(prov.views()))


if __name__ == '__main__':
    unittest.main()

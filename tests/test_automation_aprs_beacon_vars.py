import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Automation S0, T1: an APRS beacon replaces its $Var placeholders on EVERY send.

Before, _send_APRS_beacon wrote the replaced text back into the scheduler's beacon config,
so $time (and later sensor values) stayed at the value of the first send.
Only fakes are used - nothing is sent on a real port. Callsigns are made up (MD<n>xxx).
"""
import datetime
import unittest
from unittest.mock import MagicMock, patch

from schedule.tasks import APRSbeaconTask as task_mod
from schedule.tasks.APRSbeaconTask import APRSbeaconTask


class FakeAIS:
    def __init__(self):
        self.sent = []

    def send_it(self, pack):
        self.sent.append(dict(pack))


class FakePortHandler:
    def __init__(self):
        self.ais = FakeAIS()

    def get_aprs_ais(self):
        return self.ais

    def get_userDB(self):
        return None


def beacon_cfg():
    return dict(
        task_typ='APRS-BEACON',
        be_text='Up $time',
        be_symbol=('/', '-'),
        be_from='MD1ABC',
        be_via='',
        be_wide=1,
        be_ports=[0],
        be_enabled=True,
    )


class APRSBeaconVarsTest(unittest.TestCase):
    def setUp(self):
        cfg = MagicMock()
        cfg.get_CFG_aprs_ais.return_value = {'ais_lat': 52.0, 'ais_lon': 10.0}
        cfg.get_stat_CFG_fm_call.return_value = {}
        p = patch.object(task_mod, 'POPT_CFG', cfg)
        p.start()
        self.addCleanup(p.stop)
        self.clock = MagicMock()
        p = patch('cli.StringVARS.datetime', self.clock)
        p.start()
        self.addCleanup(p.stop)

    def _send_at(self, beacon, hh_mm_ss):
        self.clock.datetime.now.return_value = datetime.datetime(2026, 12, 20, *hh_mm_ss)
        beacon.send_it()

    def test_time_is_replaced_on_every_send(self):
        ph = FakePortHandler()
        conf = beacon_cfg()
        beacon = APRSbeaconTask(ph, conf)
        self._send_at(beacon, (10, 0, 0))
        self._send_at(beacon, (10, 30, 0))
        texts = [pack['raw_message_text'] for pack in ph.ais.sent]
        self.assertEqual(len(texts), 2)
        self.assertTrue(texts[0].endswith('Up 10:00:00'), texts[0])
        self.assertTrue(texts[1].endswith('Up 10:30:00'), texts[1])

    def test_conf_keeps_placeholder(self):
        ph = FakePortHandler()
        conf = beacon_cfg()
        beacon = APRSbeaconTask(ph, conf)
        self._send_at(beacon, (11, 0, 0))
        self.assertEqual(conf['be_text'], 'Up $time')

    def test_send_unchanged_otherwise(self):
        """ port, sender and path as before """
        ph = FakePortHandler()
        beacon = APRSbeaconTask(ph, beacon_cfg())
        self._send_at(beacon, (12, 0, 0))
        pack = ph.ais.sent[0]
        self.assertEqual(pack['port_id'], 0)
        self.assertEqual(pack['from'], 'MD1ABC')
        self.assertEqual(pack['path'], ['WIDE1-1'])
        self.assertTrue(pack['raw_message_text'].startswith('!'))


if __name__ == '__main__':
    unittest.main()

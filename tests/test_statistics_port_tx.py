"""Own TX per port and minute (S2c, month report H2): PortStatistic puts tx_bytes/tx_frames into the minute row
(TX-only minutes through stat_tx_add of DEV-DB, no empty RX row); PortStatProvider table 'port_tx' with tx_pct
for radio ports only, None without full TX data. Invented ports and values only."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_util.ax25PortStatistic import PortStatistic
from core.statistics.port_provider import PortStatProvider

T = datetime(2026, 12, 1).timestamp()
DAY = 86400.0


def _frame(raw_len=20):
    return {'ax25_raw': b'x' * raw_len, 'ctl_flag': 'UI', 'payload_len': 5}


class RecDB:
    def __init__(self, with_tx=True):
        self.rows, self.tx = [], []
        if not with_tx:
            self.stat_tx_add = None

    def PortStat_insert_data(self, row):
        self.rows.append(dict(row))

    def stat_tx_add(self, time, port_id, tx_bytes=0, tx_frames=0):
        self.tx.append((time, port_id, tx_bytes, tx_frames))
        return True


class TestTxCapture(unittest.TestCase):

    def setUp(self):
        self.db = RecDB()
        self.stat = PortStatistic()
        self.stat.set_DB(self.db)

    def next_minute(self):
        self.stat._stat_minute -= timedelta(minutes=1)
        self.stat.add_frame(9, _frame())            # first frame of the new minute flushes the old one
        self.stat.flush_pending()

    def test_rx_and_tx_in_one_row(self):
        self.stat.add_frame(0, _frame(30))
        self.stat.count_port_bytes(0, 100, tx=True)
        self.stat.count_port_bytes(0, 50, tx=True)
        self.stat.count_port_bytes(0, 70, tx=False)         # RX bytes: only the counters, not the minute TX
        self.next_minute()
        row = next(r for r in self.db.rows if r['port_id'] == 0)
        self.assertEqual((row['N_pack'], row['tx_bytes'], row['tx_frames']), (1, 150, 2))
        self.assertEqual(self.db.tx, [])
        self.assertEqual(self.stat.get_port_byte_counters()[0], (70, 150, 1, 2))

    def test_tx_only_minute_goes_to_tx_table(self):
        self.stat.add_frame(1, _frame())
        self.stat.count_port_bytes(2, 40, tx=True)
        self.next_minute()
        self.assertEqual([r['port_id'] for r in self.db.rows], [1])          # no empty RX row for port 2
        self.assertEqual(len(self.db.tx), 1)
        self.assertEqual(self.db.tx[0][1:], (2, 40, 1))

    def test_tx_only_without_db_support_is_dropped(self):
        self.stat.set_DB(RecDB(with_tx=False))
        self.stat.count_port_bytes(2, 40, tx=True)
        self.next_minute()
        self.assertEqual(self.stat._db.rows, [])

    def test_save_writes_running_tx(self):
        self.stat.count_port_bytes(3, 10, tx=True)
        self.stat.save()
        self.assertEqual(self.db.tx[0][1:], (3, 10, 1))


class FakeDB:
    def __init__(self, inside, before):
        self.inside, self.before = inside, before
        self.calls = []

    def stat_tx_sums(self, since, until):
        self.calls.append((since, until))
        return self.before if since.year == 2000 else self.inside


class FakeMH:
    def __init__(self, db):
        self.port_statistic = MagicMock()
        self.port_statistic._db = db

    @staticmethod
    def PortStat_get_data_by_port_range(port_id, since, to=None):
        return []


class TestPortTxTable(unittest.TestCase):

    def prov(self, db):
        cfgs = {0: {'parm_baud': 1200, 'parm_PortTyp': 'KISSSER'}, 1: {'parm_baud': 9600, 'parm_PortTyp': 'AXIP'},
                2: {'parm_baud': 9600, 'parm_PortTyp': 'KISSTCP'}}
        mh = FakeMH(db)
        return PortStatProvider(lambda: mh, lambda: {0: MagicMock(portname='DW'), 1: MagicMock(portname='IP'),
                                                     2: MagicMock(portname='HUB')},
                                get_port_cfgs=lambda: cfgs, clock=lambda: T + 40 * DAY)

    def test_radio_ports_only_with_percent(self):
        db = FakeDB(inside={0: {'tx_bytes': 1500, 'tx_frames': 12}, 1: {'tx_bytes': 9, 'tx_frames': 1}},
                    before={0: {'tx_bytes': 1, 'tx_frames': 1}, 2: {'tx_bytes': 1, 'tx_frames': 1}})
        tab = self.prov(db).table('port_tx', T, T + DAY)
        rows = {r[0]: r[1:] for r in tab.rows}
        self.assertNotIn('1 IP', rows)                                      # IP port: no row
        # 1500 bytes of 1200 baud over a day: 1500 / (150 * 86400) * 100
        self.assertEqual(rows['0 DW'], [12, 1500, round(1500 / (150 * DAY) * 100, 3)])
        self.assertEqual(rows['2 HUB'], [0, 0, 0.0])                        # recorded before, no TX inside
        self.assertEqual(db.calls[0], (datetime.fromtimestamp(T), datetime.fromtimestamp(T + DAY)))

    def test_recording_started_later_is_none(self):
        db = FakeDB(inside={0: {'tx_bytes': 1500, 'tx_frames': 12}}, before={})
        rows = {r[0]: r[1:] for r in self.prov(db).table('port_tx', T, T + DAY).rows}
        self.assertEqual(rows['0 DW'], [12, 1500, None])

    def test_database_without_tx_support(self):
        rows = {r[0]: r[1:] for r in self.prov(object()).table('port_tx', T, T + DAY).rows}
        self.assertEqual(rows, {'0 DW': [None, None, None], '2 HUB': [None, None, None]})

    def test_ports_table_unchanged(self):
        db = FakeDB(inside={}, before={})
        prov = self.prov(db)
        cols = {t.id: [c.id for c in t.columns] for t in prov.tables()}
        self.assertEqual(cols['ports'][-1], 'busy_pct')                     # CLI / month report read by position
        self.assertEqual(cols['port_tx'], ['port', 'tx_frames', 'tx_bytes', 'tx_pct'])
        self.assertTrue({t.id: t for t in prov.tables()}['port_tx'].public)


if __name__ == '__main__':
    unittest.main()

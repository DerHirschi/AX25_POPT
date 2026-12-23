"""USERDB-47 (R43): the Tk-free part of the user DB overview - rows, marker icon choice, map frame of a connection
line (gui/UserDB/overview_model.py). Calls and values invented (MD<n>xxx)."""
import unittest
from datetime import datetime
from types import SimpleNamespace

from gui.UserDB import overview_model as ovm


def ent(call='MD2ABC', dist=12.6, last=None, **kw):
    base = dict(call_str=call, Sysop_Call='MD2SYS', TYP='NODE', LOC='JO40AB', Distance=dist, QTH='Musterort',
                Land='DL', last_conn=last, Name='Max')
    base.update(kw)
    return SimpleNamespace(**base)


def conv(value):
    return value.strftime('%d.%m.%y %H:%M:%S')


class RowsTest(unittest.TestCase):
    def test_row_text(self):
        self.assertEqual(('MD2ABC', 'MD2SYS', 'NODE', 'JO40AB', '13', 'Musterort', 'DL', ''),
                         ovm.tree_row(ent(), conv))
        self.assertEqual('n/a', ovm.tree_row(ent(dist=-1), conv)[4])
        self.assertEqual('0', ovm.tree_row(ent(dist=0.4), conv)[4])

    def test_last_conn(self):
        calls = []

        def spy(value):
            calls.append(value)
            return conv(value)
        self.assertEqual('01.12.26 10:00:00', ovm.tree_row(ent(last='01.12.26 10:00:00'), spy)[7])
        self.assertEqual([], calls)                                  # text never goes through conv_time
        when = datetime(2026, 12, 1, 9, 8, 7)
        self.assertEqual('01.12.26 09:08:07', ovm.tree_row(ent(last=when), spy)[7])
        self.assertEqual([when], calls)

    def test_rows_keep_order_and_filter(self):
        data = {'MD3B': ent('MD3B'), 'MD1A': ent('MD1A', QTH='Irgendwo'), 'MD3A': ent('MD3A')}
        self.assertEqual(['MD3B', 'MD1A', 'MD3A'], [r[0] for r in ovm.tree_rows(data, '', conv)])
        self.assertEqual(['MD3B', 'MD3A'], [r[0] for r in ovm.tree_rows(data, ' md3 ', conv)])
        self.assertEqual(['MD1A'], [r[0] for r in ovm.tree_rows(data, 'irgend', conv)])


class MapTest(unittest.TestCase):
    def test_marker_icon(self):
        table = {ovm.DEFAULT_ICON_KEY: 'X', '/B': 'B', '/r': 'r', '/y': 'y', '/S': 'S'}
        self.assertEqual('S', ovm.marker_icon(table, '/S', 'BBS'))
        self.assertEqual('B', ovm.marker_icon(table, '', 'BBS'))     # USERDB-49: type icon without a symbol
        self.assertEqual('y', ovm.marker_icon(table, '/unknown', 'SYSOP'))
        self.assertEqual('X', ovm.marker_icon(table, '', 'DIGI'))
        self.assertEqual('X', ovm.marker_icon(table, '', ''))
        no_default = {k: v for k, v in table.items() if k != ovm.DEFAULT_ICON_KEY}
        self.assertEqual('B', ovm.marker_icon(no_default, '', 'BBS'))
        self.assertEqual('r', ovm.marker_icon(no_default, '', 'NODE'))
        self.assertIsNone(ovm.marker_icon(no_default, '', 'DIGI'))
        self.assertIsNone(ovm.marker_icon({}, '', ''))

    def test_path_frame(self):
        (north, west), (south, east) = ovm.path_frame((50.0, 8.0), (52.0, 7.0))
        self.assertAlmostEqual(52.2, north)
        self.assertAlmostEqual(6.8, west)
        self.assertAlmostEqual(49.8, south)
        self.assertAlmostEqual(8.2, east)
        (north, west), (south, east) = ovm.path_frame((50.0, 8.0), (50.0, 8.0))   # same place: 0.001 padding
        self.assertAlmostEqual(50.001, north)
        self.assertAlmostEqual(49.999, south)


if __name__ == '__main__':
    unittest.main()

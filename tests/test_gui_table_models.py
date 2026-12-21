import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G3: cheap change key for the APRS tracer table in the side bar."""
import unittest
from collections import deque

from datetime import timedelta

from ax25.ax25_util.ax25MHList import MyHeard
from gui.gui_classes.table_models import traces_change_key, side_mh_key


class TestTracesChangeKey(unittest.TestCase):
    def test_same_data_same_key(self):
        t = {'MD1TES': deque([{'a': 1}], maxlen=3)}
        self.assertEqual(traces_change_key(t), traces_change_key(dict(t)))

    def test_append_changes_key_also_when_deque_is_full(self):
        d = deque([{'n': i} for i in range(3)], maxlen=3)
        t = {'MD1TES': d}
        k1 = traces_change_key(t)
        d.append({'n': 3})
        self.assertEqual(len(d), 3)
        self.assertNotEqual(traces_change_key(t), k1)

    def test_new_and_removed_call_change_key(self):
        t = {'MD1TES': deque([{}])}
        k1 = traces_change_key(t)
        t['TEST01'] = deque([{}])
        k2 = traces_change_key(t)
        self.assertNotEqual(k1, k2)
        del t['MD1TES']
        self.assertNotEqual(traces_change_key(t), k2)

    def test_empty_and_odd_values(self):
        self.assertEqual(traces_change_key({}), ())
        traces_change_key({'X': deque()})
        traces_change_key({'X': None})



class TestSideMhKey(unittest.TestCase):
    """PRIO 28: the side bar MH did not refresh when the newest station was heard again (entry changed in place)."""

    def test_in_place_update_changes_key(self):
        ent = MyHeard()
        ent.own_call, ent.port, ent.pac_n = 'MD2XYZ', '1-P1', 3
        other = MyHeard()
        other.own_call = 'TEST01'
        entries = [ent, other]
        k1 = side_mh_key(entries)
        self.assertEqual(side_mh_key(list(entries)), k1)
        ent.pac_n += 1
        ent.last_seen = ent.last_seen + timedelta(seconds=5)
        self.assertEqual(entries, [ent, other])                 # the old check saw no change
        self.assertNotEqual(side_mh_key(entries), k1)

    def test_route_and_order(self):
        a, b = MyHeard(), MyHeard()
        a.own_call, b.own_call = 'MD2XYZ', 'TEST01'
        k = side_mh_key([a, b])
        self.assertNotEqual(side_mh_key([b, a]), k)
        a.route = ['TEST02']
        self.assertNotEqual(side_mh_key([a, b]), k)
        self.assertEqual(side_mh_key([]), ())


if __name__ == '__main__':
    unittest.main()

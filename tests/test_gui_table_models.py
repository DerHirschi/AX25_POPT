import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G3: cheap change key for the APRS tracer table in the side bar."""
import unittest
from collections import deque

from gui.gui_classes.table_models import traces_change_key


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


if __name__ == '__main__':
    unittest.main()

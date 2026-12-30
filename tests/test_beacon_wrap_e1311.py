"""
E13.11 (blackbox B13): the beacon text was wrapped at 79 characters before the $ variables were put in - a name
on the edge was cut ('$<CR>ver' stayed text) and a long value made a line over 79. Now the variables first, then
the wrap (Text and File beacons; the MH beacon has its own lines). Invented calls (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_BEACON_cfg
from schedule.tasks import BeaconTask as bt


class _PH:
    def __init__(self):
        self.sent = []
        self.port_manager = SimpleNamespace(get_port_by_id=lambda _pid: None)
        self.api = SimpleNamespace(send_UI=self.sent.append)


def _vars(text, **_kw):
    return text.replace('$ver', 'PoPT 2.999.9').replace('$long', 'x' * 30)


class WrapTest(unittest.TestCase):
    def send(self, text):
        ph = _PH()
        conf = dict(getNew_BEACON_cfg(), own_call='MD1XXX', text=text)
        with mock.patch.object(bt, 'replace_StringVARS', side_effect=_vars):
            bt.BeaconTask(ph, conf).send_it()
        return ph.sent[0]['text'].decode()

    def test_variable_on_the_edge_is_replaced(self):
        text = 'a' * 77 + '$ver'                    # 81 characters, no blank: the old wrap cut it to '$v' + 'er'
        out = self.send(text)
        self.assertIn('2.999.9', out)
        self.assertNotIn('$v', out)
        self.assertTrue(all(len(line) <= 79 for line in out.split('\r')), out)

    def test_long_values_are_wrapped(self):
        out = self.send('Wert $long $long $long end')
        self.assertTrue(all(len(line) <= 79 for line in out.split('\r')), out)
        self.assertIn('end', out)
        self.assertEqual(out.count('x' * 30), 3)

    def test_lines_stay(self):
        self.assertEqual(self.send('one\ntwo\r\nthree'), 'one\rtwo\rthree')


if __name__ == '__main__':
    unittest.main()

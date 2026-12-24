"""GUI-2-45 b (KOORDINATION, R49, user: TX and RX looked the same colour): a monitor category colour (G6b) colours
received frames only. An own TX frame always keeps the TX colour of its port, also when it belongs to a switched-on
category (on a node+BBS station almost all own traffic is NET/ROM, PMS or APRS). Main monitor and station monitor
share format_batch. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from gui.guiMain import mon_format
from gui.guiMain.mon_color_model import CATEGORIES, MonitorColors, default_config, tag_name


def frame(tx, **kw):
    base = {'from_call_str': 'MD1ABC', 'to_call_str': 'APZ123', 'ctl_flag': 'UI', 'pid_hex': '0xf0', 'tx': tx,
            'port_conf': {'parm_PortNr': 0}}
    base.update(kw)
    return base


def all_on():
    cfg = default_config()
    for cat in CATEGORIES:
        cfg[cat]['on'] = True
    return cfg


class TestTxKeepsPortColour(unittest.TestCase):
    def tags(self, batch, colors):
        with mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=[f'line {i}\n' for i in range(len(batch))]):
            _text, spans = mon_format.format_batch(batch, mon_format.mon_conf_from(), colors)
        out = {}
        for tag, start, _end in spans:
            out.setdefault(start, []).append(tag)
        return [out[k] for k in sorted(out)]

    def test_every_category_tx_and_rx(self):
        colors = MonitorColors(all_on(), pms_calls=('MD2BOX-8',), own_calls=('MD1ABC',))
        cases = {
            'aprs': {},
            'netrom': {'to_call_str': 'MD3NOD', 'ctl_flag': 'I', 'pid_hex': '0xcf'},
            'pms': {'to_call_str': 'MD2BOX-8', 'ctl_flag': 'I'},
            'prp': {'to_call_str': 'MD3XYZ', 'ctl_flag': 'I', 'prp_mon': {'opt_id': 1}},
        }
        for cat, kw in cases.items():
            with self.subTest(cat=cat):
                self.assertEqual(colors.category(frame(False, **kw)), cat)
                self.assertEqual(self.tags([frame(True, **kw), frame(False, **kw)], colors),
                                 [['tx0'], ['rx0', tag_name(cat)]])

    def test_off_unchanged(self):
        self.assertEqual(self.tags([frame(True), frame(False)], None), [['tx0'], ['rx0']])
        self.assertEqual(self.tags([frame(True), frame(False)], MonitorColors()), [['tx0'], ['rx0']])


if __name__ == '__main__':
    unittest.main()

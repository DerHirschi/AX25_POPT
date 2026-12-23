"""Gap audit r42 part 2, L10 (KOORDINATION>TNC-19): a multi channel TNC slave the master refuses.

Before: channel taken, the master's own channel or a slave not running ended in a bare return of the master,
init_multi_channel_tnc() still said True, the slave counted as started and never got a frame. Now: False (the
PortManager says port_not_init), the slave holds no device, and one monitor line (throttled) names the reason.
The KISS window does not offer channels of the master or its other slaves (used_channels).
Counter checks: a free channel starts as before and gives no line.
"""
import logging
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import port_notice
from ax25.ax25_ports.ax25Port_MultiCH_TNC import MultiChannelTNC, used_channels
from cfg.string_tab import STR_TABLE


def port(port_id, channel, master=-1, handler=None):
    cfg = dict(parm_kiss_multi_ch=True, parm_kiss_multi_master=master)
    p = SimpleNamespace(port_id=port_id, tnc_channel=channel, port_typ='KISSTCP', device_is_running=True,
                        ende=False, device=object(), port_get_port_cfg=lambda: dict(cfg),
                        set_kiss_parm=lambda: None, _popt_handler=handler)
    return p


class TestRefusedSlave(unittest.TestCase):
    def setUp(self):
        port_notice.reset()
        self.addCleanup(port_notice.reset)
        self.sent = []
        self.handler = SimpleNamespace(get_port_by_index=lambda i: self.master,
                                       api=SimpleNamespace(sysmsg_to_gui=self.sent.append))
        self.master = port(1, 0, handler=self.handler)
        self.master.multi_ch_tnc = MultiChannelTNC(self.master, self.handler)

    def _slave(self, port_id, channel):
        s = port(port_id, channel, master=1, handler=self.handler)
        s.multi_ch_tnc = MultiChannelTNC(s, self.handler)
        return s

    def table(self):
        return dict(self.master.multi_ch_tnc._multi_ch_slave_ports.items())

    def test_free_channel_starts_without_line(self):
        s = self._slave(4, 2)
        self.assertTrue(s.multi_ch_tnc.init_multi_channel_tnc())
        self.assertIs(self.table()[2], s)
        self.assertEqual(self.sent, [])

    def test_channel_taken(self):
        self.assertTrue(self._slave(4, 2).multi_ch_tnc.init_multi_channel_tnc())
        second = self._slave(5, 2)
        with self.assertLogs(level='ERROR'):
            self.assertFalse(second.multi_ch_tnc.init_multi_channel_tnc())
        self.assertFalse(second.device_is_running)
        self.assertIsNone(second.device)
        self.assertIsNone(second.multi_ch_tnc.multi_ch_master_port)
        self.assertEqual(len(self.sent), 1)
        with self.assertLogs(level='DEBUG') as logs:
            second.multi_ch_tnc.multi_ch_close_master()      # its close(): quiet, the first slave stays
            logging.getLogger('PoPT').debug('marker')
        self.assertFalse([line for line in logs.output if 'ERROR' in line], logs.output)
        self.assertIsNotNone(self.table().get(2))
        for part in ('5', '2', '1', '4'):
            self.assertIn(part, self.sent[0])

    def test_master_channel(self):
        s = self._slave(4, 0)
        with self.assertLogs(level='ERROR'):
            self.assertFalse(s.multi_ch_tnc.init_multi_channel_tnc())
        self.assertEqual(self.table(), {})
        self.assertEqual(len(self.sent), 1)

    def test_line_throttled(self):
        s = self._slave(4, 0)
        with self.assertLogs(level='ERROR'):
            for _n in range(3):
                s.multi_ch_tnc.init_multi_channel_tnc()
        self.assertEqual(len(self.sent), 1)

    def test_same_slave_again_accepted(self):
        s = self._slave(4, 2)
        self.assertTrue(s.multi_ch_tnc.init_multi_channel_tnc())
        self.assertTrue(s.multi_ch_tnc.init_multi_channel_tnc())
        self.assertEqual(self.sent, [])


class TestUsedChannels(unittest.TestCase):
    CFGS = {
        1: dict(parm_kiss_multi_ch=True, parm_kiss_multi_master=-1, parm_kiss_channel=0),
        4: dict(parm_kiss_multi_ch=True, parm_kiss_multi_master=1, parm_kiss_channel=2),
        5: dict(parm_kiss_multi_ch=True, parm_kiss_multi_master=1, parm_kiss_channel=3),
        6: dict(parm_kiss_multi_ch=True, parm_kiss_multi_master=9, parm_kiss_channel=5),   # other master
        7: dict(parm_kiss_multi_ch=False, parm_kiss_multi_master=1, parm_kiss_channel=6),  # multi ch off
    }

    def test_master_and_its_slaves(self):
        self.assertEqual(used_channels(self.CFGS, 1), {0: 1, 2: 4, 3: 5})

    def test_own_port_left_out(self):
        self.assertEqual(used_channels(self.CFGS, 1, exclude_port=4), {0: 1, 3: 5})

    def test_nothing(self):
        self.assertEqual(used_channels({}, 1), {})
        self.assertEqual(used_channels(None, 1), {})


class TestTexts(unittest.TestCase):
    def test_every_language_and_placeholders(self):
        for key, args in (('t2e_sysmsg_multich_busy', 4), ('t2e_sysmsg_multich_same', 3),
                          ('t2e_multich_ch_taken', 2)):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                self.assertEqual(text.count('{}'), args, (key, text))


if __name__ == '__main__':
    unittest.main()

import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config question 22 (user decision): RX-Echo rules are saved (rx_echo_cfg), applied when a port starts
(PortManager.init_port), part of the export section 'general'. The radio path (rx_echo_input) is unchanged.

Ports are made up (fake device, no network); callsigns MD<n>xxx.
"""
import unittest
from unittest.mock import patch

from cfg import cfg_transfer as T
from cfg import rx_echo_cfg as R
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin


class RxEchoCfgTest(unittest.TestCase):
    def test_normalize(self):
        links = R.normalize_links([
            [1, 0, ['md1abc', 'MD2XYZ-0', 'bad call!', 'MD1ABC']],
            (0, 1, ()),
            (2, 2, ()),             # same port
            (0, 99, ()),            # no such port
            ('x', 1, ()),           # broken
            'junk',
            (0, 1, 'md3qqq'),       # same pair again: the last one wins
            (True, 1, ()),
        ])
        self.assertEqual(links, [(0, 1, ('MD3QQQ',)), (1, 0, ('MD1ABC', 'MD2XYZ'))])
        self.assertEqual(R.normalize_rx_echo_cfg('junk'), R.getNew_rx_echo_cfg())
        self.assertEqual(R.cfg_from_links(links), {'links': [[0, 1, ['MD3QQQ']], [1, 0, ['MD1ABC', 'MD2XYZ']]]})
        self.assertEqual(R.links_from_cfg(R.cfg_from_links(links)), links)

    def test_merge_keeps_rules_of_stopped_ports(self):
        stored = [(0, 1, ()), (1, 0, ()), (0, 2, ('MD1ABC',))]
        shown = [(1, 0, ('MD2XYZ',))]           # edited with ports 0 and 1 running, 0 -> 1 removed
        self.assertEqual(R.merge_links(stored, shown, [0, 1]), [(0, 2, ('MD1ABC',)), (1, 0, ('MD2XYZ',))])


class MainCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_saved_and_loaded(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_rx_echo_links(), [])
        cfg.set_rx_echo_links([(1, 0, ('md1abc',)), (0, 1, ())])
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_rx_echo_links(), [(0, 1, ()), (1, 0, ('MD1ABC',))])

    def test_export_section_general(self):
        cfg = Main_CFG()
        cfg.set_rx_echo_links([(0, 1, ('MD1ABC',))])
        doc = T.build_export(cfg, sections=['general'])
        self.assertEqual(doc['sections']['general']['rx_echo_cfg'], {'links': [[0, 1, ['MD1ABC']]]})
        other = Main_CFG()
        other.set_rx_echo_links([(0, 1, ()), (2, 3, ())])
        T.apply_import(other, doc, sections=['general'], backup=False)
        # merge: the imported rule replaces the local one for the same pair, other pairs stay
        self.assertEqual(other.get_rx_echo_links(), [(0, 1, ('MD1ABC',)), (2, 3, ())])
        T.apply_import(other, doc, modes={'general': T.MODE_REPLACE}, sections=['general'], backup=False)
        self.assertEqual(other.get_rx_echo_links(), [(0, 1, ('MD1ABC',))])


class FakeDevice:
    """ Stands in for a port device: a TNC multiport slave starts no tasker thread. """
    def __init__(self, port_id, handler):
        self.port_id = port_id
        self.device_is_running = True
        self.connections = {}
        self.ende = False

    @staticmethod
    def is_multi_ch_slave():
        return True

    def close(self):
        self.ende = True


class FakeHandler:
    class pipe_manager:
        @staticmethod
        def pipeTool_init_by_port(port_id):
            pass

        @staticmethod
        def close_pipes_by_port(port_id):
            pass

        @staticmethod
        def init_port(port_id):         # PRIO 60 S1: the PortManager calls the new names
            pass

        @staticmethod
        def close_port(port_id):
            pass

    thread_manager = None


class PortStartTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from core import port_manager
        self.cfg = Main_CFG()
        for port_id in (0, 1, 2):
            conf = getNew_port_cfg()
            conf.update(parm_PortNr=port_id, parm_PortName='P{}'.format(port_id), parm_PortTyp='FAKE')
            self.cfg._config.setdefault('port_cfgs', {})[port_id] = conf
        self.cfg.set_rx_echo_links([(0, 1, ('MD1ABC',)), (1, 0, ()), (0, 2, ())])
        self._patches = [patch.object(port_manager, 'POPT_CFG', self.cfg),
                         patch.object(port_manager, 'AX25DeviceTAB', {'FAKE': FakeDevice})]
        for p in self._patches:
            p.start()
        self.pm = port_manager.PortManager(FakeHandler)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        super().tearDown()

    def test_rules_applied_on_port_start(self):
        self.assertTrue(self.pm.init_port(0))
        self.assertEqual(self.pm.rx_echo[0].rx_ports, {})           # port 1 not running yet
        self.assertTrue(self.pm.init_port(1))
        self.assertEqual(self.pm.rx_echo[1].rx_ports, {0: ['MD1ABC']})
        self.assertEqual(self.pm.rx_echo[0].rx_ports, {1: []})
        self.assertEqual(self.pm.rx_echo[0].tx_ports, {1: ['MD1ABC']})  # port 2 is not running
        # a re-init of a port (close + init) sets the rules up again
        self.pm.close_port(1)
        self.assertNotIn(1, self.pm.rx_echo)
        self.assertTrue(self.pm.init_port(1))
        self.assertEqual(self.pm.rx_echo[1].rx_ports, {0: ['MD1ABC']})

    def test_radio_path_uses_the_rules(self):
        self.pm.init_port(0)
        self.pm.init_port(1)
        self.pm.rx_echo_on = True

        class Call:
            call_str = 'MD1ABC'

        class Frame:
            from_call = Call()
        frame = Frame()
        self.pm.rx_echo_input(frame, 0)
        self.assertEqual(self.pm.rx_echo[1].tx_buff, [frame])
        Call.call_str = 'MD9ZZZ'
        self.pm.rx_echo_input(frame, 0)
        self.assertEqual(len(self.pm.rx_echo[1].tx_buff), 1)     # not in the call list of 0 -> 1


if __name__ == '__main__':
    unittest.main()

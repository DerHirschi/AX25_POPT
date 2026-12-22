"""
R41-4/R41-5 (DEV-Direwolf): one set of KISS factory values for every place that needs one, and a warning when a
port's KISS channel is no radio channel of its managed Dire Wolf.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.port_limits import KISS_DEFAULTS
from cfg.default_config import getNew_port_cfg
from core.ext_process.direwolf_conf import conf_channels, build_conf, GEN_DEFAULTS
from core.ext_process.port_link import channel_mismatch


class TestKissDefaults(unittest.TestCase):
    def test_same_as_default_config(self):
        cfg = getNew_port_cfg()
        for key, value in KISS_DEFAULTS.items():
            self.assertEqual(cfg[key], value, key)

    def test_driver_uses_them_for_a_missing_key(self):
        from ax25.ax25_l2.ax25Kiss import Kiss
        params = Kiss(dict(parm_PortNr=1)).set_all_parameter()
        values = [params[i + 2] for i in range(0, len(params), 4)]
        self.assertEqual(values, [KISS_DEFAULTS[k] for k in ('parm_kiss_TXD', 'parm_kiss_Pers', 'parm_kiss_Slot',
                                                             'parm_kiss_Tail', 'parm_kiss_F_Duplex')])


class TestConfChannels(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(conf_channels(''), {0})
        self.assertEqual(conf_channels('ADEVICE plughw:1,0\nACHANNELS 1\n'), {0})
        self.assertEqual(conf_channels('ADEVICE stdin null\nACHANNELS 2\n'), {0, 1})
        self.assertEqual(conf_channels('ADEVICE a\nACHANNELS 2\nADEVICE1 b\nACHANNELS 1\n'), {0, 1, 2})
        self.assertEqual(conf_channels('ADEVICE a\n# ACHANNELS 2\n'), {0})
        self.assertEqual(conf_channels('adevice a\nachannels 2  # stereo\n'), {0, 1})

    def test_generated_conf_has_channel_0(self):
        self.assertEqual(conf_channels(build_conf(dict(GEN_DEFAULTS, mycall='MD1ABC'), 10093)), {0})


class TestChannelMismatch(unittest.TestCase):
    def inst(self, text):
        fd, path = tempfile.mkstemp(suffix='.conf')
        with os.fdopen(fd, 'w') as f:
            f.write(text)
        self.addCleanup(os.remove, path)
        return SimpleNamespace(name='dw1', spec=SimpleNamespace(argv=['/usr/bin/direwolf', '-c', path, '-t', '0']))

    def test_channel_ok(self):
        inst = self.inst('ADEVICE stdin null\nACHANNELS 2\n')
        self.assertIsNone(channel_mismatch(dict(parm_kiss_channel=1), inst))
        self.assertIsNone(channel_mismatch({}, inst))

    def test_unknown_channel(self):
        warn = channel_mismatch(dict(parm_kiss_channel=2), self.inst('ADEVICE stdin null\nACHANNELS 1\n'))
        self.assertIn('KISS channel 2', warn)
        self.assertIn('has 0', warn)

    def test_no_conf_no_warning(self):
        inst = SimpleNamespace(name='dw1', spec=SimpleNamespace(argv=['/usr/bin/direwolf', '-c', '/nonexistent.conf']))
        self.assertIsNone(channel_mismatch(dict(parm_kiss_channel=3), inst))
        inst = SimpleNamespace(name='dw1', spec=SimpleNamespace(argv=['/usr/bin/direwolf']))
        self.assertIsNone(channel_mismatch(dict(parm_kiss_channel=3), inst))
        self.assertIsNone(channel_mismatch(dict(parm_kiss_channel='x'), self.inst('')))



ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestImportFirst(unittest.TestCase):
    """ every module that uses KISS_DEFAULTS imports cleanly as the FIRST import of a fresh interpreter
        (ax25.ax25_ports/__init__ loads ax25Port -> ax25Connection: a module level import of port_limits in
        ax25Connection was a cycle, found by funk_sim / test_proto_funk_*) """
    MODULES = ('ax25.ax25_l3.ax25Connection', 'ax25.ax25_l2.ax25Kiss', 'ax25.ax25_ports.ax25Port',
               'ax25.ax25_ports.dama_slave', 'ax25.ax25_ports.port_limits')

    def test_each_module_first(self):
        for mod in self.MODULES:
            with self.subTest(mod=mod):
                res = subprocess.run([sys.executable, '-c', f'import {mod}'], cwd=ROOT, capture_output=True,
                                     text=True, timeout=120)
                self.assertEqual(res.returncode, 0, res.stderr[-1500:])

if __name__ == '__main__':
    unittest.main()

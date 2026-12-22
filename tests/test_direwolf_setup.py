"""
core/ext_process/direwolf_setup.py: a managed Dire Wolf instance for a port without the GUI (port wizard,
PLAN-WIZARD>DIREWOLF-1). No program is started, nothing is installed.
"""
import os
import tempfile
import unittest

from core.ext_process import direwolf as dw
from core.ext_process import direwolf_conf as dwc
from core.ext_process import direwolf_setup as ds


def port_cfg(nr=2, tcp=10096, calls=('md2abc',), **kw):
    cfg = dict(parm_PortNr=nr, parm_PortTyp='KISSTCP', parm_PortParm=('127.0.0.1', tcp),
               parm_StationCalls=list(calls), parm_kiss_TXD=40, parm_kiss_Pers=128, parm_kiss_Slot=5,
               parm_kiss_Tail=3, parm_kiss_F_Duplex=0)
    cfg.update(kw)
    return cfg


class _Cfg:
    def __init__(self, ext=None):
        self.ext = list(ext or [])
        self.sets = 0

    def get_ext_process_cfg(self):
        return [dict(i) for i in self.ext]

    def set_ext_process_cfg(self, lst):
        self.sets += 1
        self.ext = [dict(i) for i in lst]


class TestFindExe(unittest.TestCase):
    def test_only_absolute_path_from_path(self):
        self.assertEqual(ds.find_direwolf_exe(lambda n: '/usr/bin/direwolf'), '/usr/bin/direwolf')
        self.assertEqual(ds.find_direwolf_exe(lambda n: None), '')
        self.assertEqual(ds.find_direwolf_exe(lambda n: 'bin/direwolf'), '')     # relative PATH entry


class TestNewPortInstance(unittest.TestCase):
    def setUp(self):
        fd, self.exe = tempfile.mkstemp(prefix='popt_dw_exe_')
        os.close(fd)
        os.chmod(self.exe, 0o700)
        self.addCleanup(os.unlink, self.exe)

    def test_values_from_the_port(self):
        inst, errors = ds.new_port_instance(port_cfg(), self.exe, adevice='plughw:2,0')
        self.assertEqual(errors, [])
        self.assertEqual((inst['name'], inst['conf_mode'], inst['kiss_port']), ('dw-port2', dwc.CONF_MODE_POPT, 10096))
        g = inst['gen']
        self.assertEqual((g['mycall'], g['adevice'], g['ptt_type']), ('MD2ABC', 'plughw:2,0', 'none'))
        self.assertEqual((g['txdelay'], g['persist'], g['slottime'], g['txtail'], g['fulldup']), (40, 128, 5, 3, False))
        self.assertIs(inst['tx_confirm'], dw.DW_TX_CONFIRM_NEW)      # R42: as every new instance
        self.assertIs(inst['autostart'], False)                       # B-0141: nothing starts on its own
        self.assertIn('-q', dw.build_argv(inst))

    def test_autostart_only_when_asked(self):
        self.assertIs(ds.new_port_instance(port_cfg(), self.exe, autostart=True)[0]['autostart'], True)
        self.assertIs(ds.new_port_instance(port_cfg(), self.exe, autostart='yes')[0]['autostart'], False)

    def test_ptt_checked(self):
        _inst, errors = ds.new_port_instance(port_cfg(), self.exe, ptt_type='serial', ptt_device='x')
        self.assertTrue(any(e.startswith('gen.ptt_device') for e in errors), errors)
        _inst, errors = ds.new_port_instance(port_cfg(), self.exe, ptt_type='serial', ptt_device='/dev/ttyUSB0',
                                             ptt_line='DTR')
        self.assertEqual(errors, [])

    def test_errors(self):
        self.assertTrue(ds.new_port_instance(port_cfg(), '')[1])                  # no program
        self.assertTrue(ds.new_port_instance(port_cfg(), 'direwolf')[1])          # not absolute
        self.assertTrue(ds.new_port_instance(port_cfg(calls=()), self.exe)[1])    # no MYCALL
        self.assertEqual(ds.new_port_instance(port_cfg(), '/nowhere/direwolf', check_files=False)[1], [])
        with self.assertRaises(TypeError):
            ds.new_port_instance(port_cfg(), self.exe, modem=9600)                # not a wizard field


class TestStore(unittest.TestCase):
    def test_add_and_replace(self):
        cfg = _Cfg([dict(name='other'), dict(name='dw-port2', tx_confirm=False, exe='/old')])
        inst, _err = ds.new_port_instance(port_cfg(), '/usr/bin/direwolf', check_files=False)
        self.assertTrue(ds.store_port_instance(cfg, inst))
        self.assertEqual([i['name'] for i in cfg.ext], ['other', 'dw-port2'])
        self.assertEqual((cfg.ext[1]['exe'], cfg.ext[1]['tx_confirm']), ('/usr/bin/direwolf', True))
        self.assertFalse(ds.store_port_instance(cfg, inst))                      # unchanged: not written again
        self.assertEqual(cfg.sets, 1)


if __name__ == '__main__':
    unittest.main()

"""
core/ext_process/direwolf_setup.py: a managed Dire Wolf instance for a port without the GUI (port wizard,
PLAN-WIZARD>DIREWOLF-1). No program is started, nothing is installed.
"""
import os
import tempfile
import time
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


def _alive(pid: int) -> bool:
    """ does the process still run? Never os.kill(pid, 0) on Windows: that ENDS the process (TerminateProcess),
        it does not check it - there the process object is asked (still signalled = ended) """
    if os.name != 'nt':
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    handle = k32.OpenProcess(0x00100000, False, pid)        # SYNCHRONIZE
    if not handle:
        return False                                        # no such process any more
    try:
        return k32.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0x00000102     # WAIT_TIMEOUT: runs
    finally:
        k32.CloseHandle(ctypes.c_void_p(handle))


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
            ds.new_port_instance(port_cfg(), self.exe, arate=48000)              # not a wizard field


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


class _PortsCfg(_Cfg):
    def __init__(self, ext=None, ports=None):
        super().__init__(ext)
        self.ports = dict(ports or {})

    def get_port_CFGs(self):
        return self.ports


class _Mgr:
    def __init__(self, names):
        self.names = set(names)
        self.removed = []

    def get_instance(self, name):
        return object() if name in self.names else None

    def remove_instance(self, name, timeout=None):
        self.removed.append(name)
        self.names.discard(name)
        return True


class TestNewPortInstanceL3(unittest.TestCase):
    """ Lückenprüfung L3: modem, PTT inverted, DCD GPIO and restart after a crash without the GUI """
    def test_values_taken(self):
        inst, errors = ds.new_port_instance(port_cfg(), '/usr/bin/direwolf', check_files=False, restart=False,
                                            modem=9600, ptt_type='serial', ptt_device='/dev/ttyUSB0',
                                            ptt_invert=True, dcd_gpio=-1)
        self.assertEqual(errors, [])
        self.assertEqual(inst['gen']['modem'], 9600)
        self.assertIs(inst['gen']['ptt_invert'], True)
        self.assertIs(inst['restart'], False)
        conf = dwc.build_conf(inst['gen'], inst['kiss_port'])
        self.assertIn('MODEM 9600\n', conf)
        self.assertIn('PTT /dev/ttyUSB0 -RTS\n', conf)

    def test_factory_values(self):
        inst, errors = ds.new_port_instance(port_cfg(), '/usr/bin/direwolf', check_files=False)
        self.assertEqual(errors, [])
        self.assertIs(inst['restart'], True)
        self.assertEqual(inst['gen']['modem'], 1200)

    def test_bad_modem_is_an_error(self):
        _inst, errors = ds.new_port_instance(port_cfg(), '/usr/bin/direwolf', check_files=False, modem=1234)
        self.assertTrue(any('modem' in e for e in errors), errors)


class TestFindExeMacOS(unittest.TestCase):
    """ Lücken-Audit P16: a program started from the Finder has no Homebrew PATH """
    def test_homebrew_after_path(self):
        seen = []

        def which_in(name, path=None):
            seen.append(path)
            return '/opt/homebrew/bin/direwolf' if path == '/opt/homebrew/bin' else None
        self.assertEqual(ds.find_direwolf_exe(lambda n: None, platform='darwin', which_in=which_in),
                         '/opt/homebrew/bin/direwolf')
        self.assertEqual(seen[0], '/opt/homebrew/bin')
        self.assertEqual(ds.find_direwolf_exe(lambda n: '/usr/bin/direwolf', platform='darwin', which_in=which_in),
                         '/usr/bin/direwolf')      # PATH first
        self.assertEqual(ds.find_direwolf_exe(lambda n: None, platform='linux', which_in=which_in), '')
        self.assertEqual(ds.find_direwolf_exe(lambda n: None, platform='win32', which_in=which_in), '')


class TestReleasePortInstance(unittest.TestCase):
    """ Lücken-Audit U8: an instance could not be removed; switching or deleting the port left it behind
        (with a running program holding the sound card) """
    def test_port_gone_instance_goes(self):
        cfg = _PortsCfg(ext=[dict(name='dw-port2'), dict(name='dw-port3')],
                        ports={3: port_cfg(3, parm_ext_instance='dw-port3')})
        mgr = _Mgr(['dw-port2', 'dw-port3'])
        self.assertTrue(ds.release_port_instance(cfg, 'dw-port2', mgr))
        self.assertEqual([i['name'] for i in cfg.ext], ['dw-port3'])
        self.assertEqual(mgr.removed, ['dw-port2'])

    def test_still_named_by_a_port_stays(self):
        cfg = _PortsCfg(ext=[dict(name='dw-port2')], ports={5: port_cfg(5, parm_ext_instance='dw-port2')})
        mgr = _Mgr(['dw-port2'])
        self.assertFalse(ds.release_port_instance(cfg, 'dw-port2', mgr))
        self.assertEqual(len(cfg.ext), 1)
        self.assertEqual(mgr.removed, [])

    def test_nothing_to_do(self):
        cfg = _PortsCfg(ext=[dict(name='dw-port3')])
        self.assertFalse(ds.release_port_instance(cfg, '', _Mgr([])))
        self.assertFalse(ds.release_port_instance(cfg, 'dw-port9', _Mgr([])))
        self.assertEqual(cfg.sets, 0)
        self.assertTrue(ds.release_port_instance(cfg, 'dw-port3', None))
        self.assertEqual(cfg.ext, [])                   # without a manager only the config

    def test_gui_calls_it(self):
        """ the port settings call it when a port leaves Direwolf (save); the core's port.delete when a port is
        deleted (R56: the settings window sends port.delete) """
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel, before in (('gui/settings/port_settings/tab.py', "old_cfg.get('parm_ext_instance')"),
                            ('core/ui_port/port_cfg_port.py', 'cfg.del_port_CFG_fm_id(port_id)')):
            with open(os.path.join(root, rel), encoding='utf-8') as f:
                text = f.read()
            self.assertIn(before, text, rel)
            # the config object: POPT_CFG, or the settings window's transaction (Fern-GUI S2, cfg_tx)
            self.assertRegex(text.split(before, 1)[1][:600], r'release_port_instance\((POPT_CFG|tx|cfg),', rel)

    def test_background_stop_with_real_manager(self):
        """ the stop runs in a thread; the config is changed at once """
        import sys
        from core.ext_process.manager import ExtProcessManager, ExtProcessSpec
        fake = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ext_process_fake.py')
        mgr = ExtProcessManager()
        try:
            inst = mgr.add_instance(ExtProcessSpec(name='dw-port4', argv=[sys.executable, fake], stop_timeout=3))
            inst.start()
            pid = inst.get_pid()
            self.assertTrue(_alive(pid), 'the check sees a running program')
            cfg = _PortsCfg(ext=[dict(name='dw-port4')])
            self.assertTrue(ds.release_port_instance(cfg, 'dw-port4', mgr, background=True))
            self.assertEqual(cfg.ext, [])
            t0 = time.monotonic()
            while mgr.get_instance('dw-port4') is not None and time.monotonic() - t0 < 10:
                time.sleep(0.05)
            self.assertIsNone(mgr.get_instance('dw-port4'))
            self.assertFalse(_alive(pid), 'the program still runs after the stop')
        finally:
            mgr.shutdown(timeout=3)

    def test_port_back_to_direwolf_while_stopping(self):
        """ the port is set back to Direwolf while the background stop still runs: the instance the port uses
            stays in the manager and no program runs outside it (it would never be stopped, P-15) """
        import sys
        import threading
        from core.ext_process.manager import ExtProcessManager, ExtProcessSpec, STATE_RUNNING
        fake = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ext_process_fake.py')

        def spec():
            return ExtProcessSpec(name='dw-port6', argv=[sys.executable, fake, '--ignore-term'], stop_timeout=1)
        for same in (True, False):
            mgr = ExtProcessManager()
            try:
                held = mgr.add_instance(spec())                     # a port init holds this object
                held.start()
                th = threading.Thread(target=mgr.remove_instance, args=('dw-port6',))
                th.start()
                time.sleep(0.2)                                     # stop is running
                new = spec() if same else ExtProcessSpec(name='dw-port6', argv=[sys.executable, fake], stop_timeout=1)
                self.assertTrue(mgr.replace_instance(new))          # port saved as Direwolf again
                held.start()                                        # the old port init goes on
                th.join(10)
                inst = mgr.get_instance('dw-port6')
                self.assertIsNotNone(inst, same)
                self.assertIsNot(inst, held)
                self.assertNotEqual(held.state, STATE_RUNNING)
                self.assertEqual(inst.start(), STATE_RUNNING)
            finally:
                mgr.shutdown(timeout=3)


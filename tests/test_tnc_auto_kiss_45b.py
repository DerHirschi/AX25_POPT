"""
PRIO 45b: switch a TNC the probe found in command/terminal mode to KISS (parm_tnc_auto_kiss, off by default).
TF: ESC @K (not stored). TAPR-like: KISS ON + RESTART is stored by the TNC: only with the consent of the user
for this port (parm_tnc_store_ok, off by default, kept, revocable in the port window; the window asks first).
Fakes: tests/test_tnc_probe_45a.py (no real hardware). Radio rule as in 45a: no frame is ever sent.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import tkinter as tk
import unittest
from unittest import mock

from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port_KISS, tnc_probe
from ax25.ax25_ports.ax25Port_KISS import KISSSerial
from ax25.ax25_ports.tnc_probe import TncProbe, TAPR_STORE_KISS
from tests.test_tnc_probe_45a import Clock, FakeSerial, FakeTapr, FakeTf, Line, Silent


def auto(device, store_ok=False):
    line = Line(device)
    probe = TncProbe(line.write, line.listen)
    result = probe.run(line.listen(1.0))
    return probe, result, probe.auto_kiss(result, store_ok)


class TestAutoKiss(unittest.TestCase):
    def test_tf_terminal(self):
        tnc = FakeTf()
        _probe, _result, outcome = auto(tnc)
        self.assertEqual(outcome, 'kiss')
        self.assertEqual(tnc.mode, 'kiss')
        self.assertEqual(tnc.tx, [])

    def test_tapr_without_consent_sends_no_stored_command(self):
        tnc = FakeTapr('converse')
        probe, _result, outcome = auto(tnc)
        self.assertEqual(outcome, 'consent')
        self.assertNotIn(b'KISS ON', bytes(probe.sent))
        self.assertEqual((tnc.stored_writes, tnc.mode, tnc.tx), (0, 'command', []))

    def test_tapr_with_consent(self):
        tnc = FakeTapr('converse')
        probe, _result, outcome = auto(tnc, store_ok=True)
        self.assertEqual(outcome, 'kiss')
        self.assertIn(TAPR_STORE_KISS, bytes(probe.sent))
        self.assertEqual((tnc.stored_writes, tnc.mode, tnc.tx), (1, 'kiss', []))

    def test_nothing_to_do(self):
        for device in (Silent(), FakeTf(echo=False), FakeTf(kiss=True)):
            probe, _result, outcome = auto(device, store_ok=True)
            sent = bytes(probe.sent)
            self.assertEqual(outcome, '')
            self.assertEqual(sent, b'\x03\x03\x03\x18\x1b\x18')      # the probe only, nothing after it
            self.assertEqual(device.tx, [])

    def test_failed_is_reported(self):
        tnc = FakeTf()
        tnc.session.kiss_handler = None                    # this TF refuses @K
        _probe, _result, outcome = auto(tnc)
        self.assertEqual(outcome, 'failed')
        self.assertEqual(tnc.tx, [])


class TestPort(unittest.TestCase):
    def setUp(self):
        FakeSerial.clock = Clock()
        for target, name, kw in ((ax25Port_KISS.time, 'sleep', {}),
                                 (ax25Port_KISS, 'is_macos', {'return_value': False}),
                                 (tnc_probe.time, 'monotonic', {'side_effect': FakeSerial.clock})):
            p = mock.patch.object(target, name, **kw)
            p.start()
            self.addCleanup(p.stop)

    def init(self, cfg, tnc):
        port = object.__new__(KISSSerial)
        port.port_id = 0
        port._logTag = 'Port 0: '
        port._port_param = ('/dev/fake', 9600)
        port._port_cfg = dict(cfg)
        port.tnc_protocol = Kiss({'parm_kiss_init_cmd': [], 'parm_set_kiss_param': False})
        port.device = None
        port.device_is_running = False
        port._loop_is_running = True
        port._init_kiss_rx()
        FakeSerial.tnc = tnc
        with mock.patch.object(ax25Port_KISS.serial, 'Serial', side_effect=FakeSerial):
            KISSSerial.init(port)
        return port

    def test_needs_the_probe(self):
        tnc = FakeTf()
        port = self.init({'parm_tnc_auto_kiss': True}, tnc)
        self.assertIsNone(port.tnc_info)
        self.assertEqual(tnc.mode, 'terminal')

    def test_tf_switched(self):
        tnc = FakeTf()
        with self.assertLogs(level='INFO') as logs:
            port = self.init({'parm_tnc_probe': True, 'parm_tnc_auto_kiss': True}, tnc)
        self.assertEqual(port.tnc_info.auto_kiss, 'kiss')
        self.assertEqual(tnc.mode, 'kiss')
        self.assertFalse(any('no KISS start' in line for line in logs.output))
        self.assertTrue(any('auto KISS: kiss' in line for line in logs.output))

    def test_tapr_consent_missing_warns(self):
        tnc = FakeTapr('converse')
        with self.assertLogs(level='WARNING') as logs:
            self.init({'parm_tnc_probe': True, 'parm_tnc_auto_kiss': True}, tnc)
        self.assertTrue(any('needs the consent' in line for line in logs.output))
        self.assertEqual((tnc.stored_writes, tnc.tx), (0, []))

    def test_tapr_with_consent(self):
        tnc = FakeTapr('converse')
        self.init({'parm_tnc_probe': True, 'parm_tnc_auto_kiss': True, 'parm_tnc_store_ok': True}, tnc)
        self.assertEqual((tnc.stored_writes, tnc.mode, tnc.tx), (1, 'kiss', []))


class TestPortWindow(unittest.TestCase):
    def test_model_kept_and_revocable(self):
        from gui.settings.port_settings import device_model as dm
        form = dm.form_of({})
        self.assertEqual((form['tnc_auto_kiss'], form['tnc_store_ok']), (False, False))
        new, errors = {}, []
        form.update(tnc_auto_kiss=True, tnc_store_ok=True)
        dm.apply_to_cfg(new, {}, form, errors, 'KISSSER')
        self.assertEqual(new, {'parm_tnc_auto_kiss': True, 'parm_tnc_store_ok': True})
        stored = {'parm_tnc_store_ok': True}
        new = dict(stored)
        form = dm.form_of(stored)
        self.assertTrue(form['tnc_store_ok'])
        form['tnc_store_ok'] = False
        dm.apply_to_cfg(new, stored, form, errors, 'KISSSER')
        self.assertFalse(new['parm_tnc_store_ok'])           # taken back
        self.assertEqual(errors, [])

    def test_switching_consent_on_asks(self):
        from gui.settings.port_settings import tab as tab_mod
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(root.destroy)
        win = object.__new__(tab_mod.PortSetTab)
        var = tk.BooleanVar(root, value=True)
        win._vars = {'tnc_store_ok': var}
        win._get = lambda key: key
        win._main_cl = root
        reinit = []
        win.set_need_reinit = lambda *a: reinit.append(1)
        with mock.patch.object(tab_mod.messagebox, 'askokcancel', return_value=False) as ask:
            win._on_tnc_store_ok()
        ask.assert_called_once()
        self.assertFalse(var.get())
        self.assertEqual(reinit, [])
        var.set(True)
        with mock.patch.object(tab_mod.messagebox, 'askokcancel', return_value=True):
            win._on_tnc_store_ok()
        self.assertTrue(var.get())
        var.set(False)
        with mock.patch.object(tab_mod.messagebox, 'askokcancel') as ask:
            win._on_tnc_store_ok()                           # taking it back does not ask
        ask.assert_not_called()

    def test_switching_probe_on_asks_cancel_default(self):
        """ 45a condition of the coordination: one question, Cancel is the default """
        from gui.settings.port_settings import tab as tab_mod
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(root.destroy)
        win = object.__new__(tab_mod.PortSetTab)
        var = tk.BooleanVar(root, value=True)
        win._vars = {'tnc_probe': var}
        win._get = lambda key: key
        win._main_cl = root
        reinit = []
        win.set_need_reinit = lambda *a: reinit.append(1)
        with mock.patch.object(tab_mod.messagebox, 'askokcancel', return_value=False) as ask:
            win._on_tnc_probe()
        self.assertEqual(ask.call_args[1].get('default'), tab_mod.messagebox.CANCEL)
        self.assertEqual(ask.call_args[0][1], 't2e_tnc_probe_ask')
        self.assertFalse(var.get())
        self.assertEqual(reinit, [])
        var.set(True)
        with mock.patch.object(tab_mod.messagebox, 'askokcancel', return_value=True):
            win._on_tnc_probe()
        self.assertTrue(var.get())
        var.set(False)
        with mock.patch.object(tab_mod.messagebox, 'askokcancel') as ask:
            win._on_tnc_probe()
        ask.assert_not_called()

    def test_schema_and_texts(self):
        from cfg import cfg_schema
        from fnc.str_fnc import get_strTab
        for key in ('parm_tnc_auto_kiss', 'parm_tnc_store_ok'):
            self.assertIsNotNone(cfg_schema.find('port_cfgs.1.' + key), key)
        for key in ('t2e_tnc_auto_kiss', 't2e_tnc_auto_kiss_tip', 't2e_tnc_store_ok', 't2e_tnc_store_ok_tip',
                    't2e_tnc_store_ok_ask', 't2e_tnc_probe_ask'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(texts), key)
            self.assertGreater(len(set(texts)), 8, key)


if __name__ == '__main__':
    unittest.main()

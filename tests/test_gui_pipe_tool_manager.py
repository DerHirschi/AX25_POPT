"""SECURITY>GUI-15 (hardening review R40):
MUSS-3: the pipe tool window works through the PipeManager only (save/remove/attach), never with the old AX25Pipe
        (port.add_pipe / port.pipes) that had no S9 limits; problems are shown and the window stays open.
MUSS-1: a new TNC emulator port starts with 127.0.0.1 in the GUI, not 0.0.0.0."""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.default_config import getNew_pipe_cfg
from cfg.popt_config import POPT_CFG
from core.pipe_manager import PipeManager
from gui.settings import guiPipeToolSettings as gpt
from gui.settings.port_settings import model

TEST_PORT = 10093


def _cfg(call='MD1ABC', proto=False, **kw):
    cfg = getNew_pipe_cfg()
    cfg.update(pipe_parm_own_call=call, pipe_parm_address_str='MD2XYZ', pipe_parm_port=1, pipe_parm_Proto=proto,
               pipe_parm_permanent=not proto, pipe_parm_backend='tcp-client',
               pipe_be_address=('192.0.2.10', TEST_PORT))
    cfg.update(kw)
    return cfg


class _Manager:
    """ the PipeManager API the window uses; validate/warnings are the real ones """
    validate = staticmethod(PipeManager.validate)
    warnings = staticmethod(PipeManager.warnings)

    def __init__(self, cfgs=None):
        self.cfgs = dict(cfgs or {})
        self.saved, self.removed, self.detached = [], [], []

    def list_cfgs(self):
        return {k: dict(v) for k, v in self.cfgs.items()}

    def save(self, cfg, old_key=''):
        errs = self.validate(cfg)
        if errs:
            return '', errs
        key = f"{cfg['pipe_parm_port']}-{cfg['pipe_parm_own_call']}"
        self.saved.append((dict(cfg), old_key))
        return key, []

    def remove(self, key):
        self.removed.append(key)
        return True

    def detach_from_conn(self, conn):
        self.detached.append(conn)
        return True


class _Port:
    def __init__(self):
        self.pipes = {}
        self.add_pipe = mock.Mock(side_effect=AssertionError('old AX25Pipe path used'))


class _PH:
    def __init__(self, manager):
        self.pipe_manager = manager
        self.port = _Port()
        self.api = mock.Mock()
        self.api.get_stat_calls_fm_port.return_value = ['MD1ABC']

        self.connections = {}

    def get_all_ports(self):
        return {1: self.port}

    def get_all_connections(self):
        return self.connections


class _TM:
    settings_win = None


class _Gui:
    def __init__(self, root, ph):
        self.main_win = root
        self.style = ttk.Style(root)
        self.style_name = 'default'
        self.toplevel_manager = _TM()
        self._ph = ph
        self.channel_index = 3
        self.status_updates = 0
        from pipe_facade_fake import PipeFacade
        self.ui = PipeFacade(ph)             # Fern-S2 I: the window sees the core through pipe.* only

    def get_ui_client(self):
        return self.ui

    def get_PH_mainGUI(self):
        raise AssertionError('the pipe window reads the core directly')

    def ch_status_update(self):
        self.status_updates += 1

    def sysMsg_to_monitor(self, _text):
        pass


class TestPipeToolThroughManager(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        p = mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=0)
        p.start()
        self.addCleanup(p.stop)
        self.box = mock.patch.object(gpt, 'messagebox')
        self.msg = self.box.start()
        self.addCleanup(self.box.stop)

    def _win(self, cfgs=None):
        self.manager = _Manager(cfgs)
        self.ph = _PH(self.manager)
        self.gui = _Gui(self.root, self.ph)
        win = gpt.PipeToolSettings(self.gui)
        self.root.update_idletasks()
        return win

    def test_tabs_come_from_the_stored_configs(self):
        win = self._win({'1-MD1ABC': _cfg(), '1-MD1DEF': _cfg('MD1DEF', proto=True)})
        self.assertEqual([t.old_key for t in win.tab_list], ['1-MD1ABC', '1-MD1DEF'])
        self.assertEqual([t.stored_proto for t in win.tab_list], [False, True])
        win.destroy_win()

    def test_ok_saves_through_the_manager_with_the_old_key(self):
        win = self._win({'1-MD1ABC': _cfg()})
        win.tab_list[0].call_var.set('md1xyz')
        win._ok_btn_cmd()
        self.assertEqual(len(self.manager.saved), 1)
        cfg, old_key = self.manager.saved[0]
        self.assertEqual((cfg['pipe_parm_own_call'], old_key), ('MD1XYZ', '1-MD1ABC'))
        self.assertTrue(cfg['pipe_parm_permanent'])
        self.assertFalse(cfg['pipe_parm_Proto'])
        self.ph.port.add_pipe.assert_not_called()
        self.assertEqual(self.gui.status_updates, 1)          # closed like before
        self.msg.showerror.assert_not_called()

    def test_a_stored_proto_pipe_stays_proto(self):
        win = self._win({'1-MD1DEF': _cfg('MD1DEF', proto=True)})
        win._ok_btn_cmd()
        cfg, _old = self.manager.saved[0]
        self.assertTrue(cfg['pipe_parm_Proto'])
        self.assertFalse(cfg['pipe_parm_permanent'])

    def test_problems_are_shown_and_the_window_stays(self):
        win = self._win({'1-MD1ABC': _cfg()})
        win.tab_list[0].call_var.set('')
        win._ok_btn_cmd()
        self.assertEqual(self.manager.saved, [])
        self.msg.showerror.assert_called_once()
        text = self.msg.showerror.call_args[0][1]
        self.assertIn('Rufzeichen', text)
        self.assertTrue(win.winfo_exists())                     # nothing typed is lost
        self.assertEqual(self.gui.status_updates, 0)
        win.destroy_win()

    def test_the_message_names_the_tabs_already_applied(self):
        win = self._win({'1-MD1ABC': _cfg(), '1-MD1DEF': _cfg('MD1DEF')})
        win.tab_list[1].call_var.set('')
        win._ok_btn_cmd()
        self.assertEqual(len(self.manager.saved), 1)
        text = self.msg.showerror.call_args[0][1]
        self.assertIn('schon übernommen: 0', text)
        win.destroy_win()

    def test_a_number_field_with_text_is_a_problem_not_a_crash(self):
        win = self._win({'1-MD1ABC': _cfg()})
        win.tab_list[0].pac_len_var.set('abc')
        win._ok_btn_cmd()
        self.msg.showerror.assert_called_once()
        self.assertTrue(win.winfo_exists())
        win.destroy_win()

    def test_delete_removes_the_stored_key(self):
        win = self._win({'1-MD1ABC': _cfg()})
        win._del_btn_cmd()
        self.assertEqual(self.manager.removed, ['1-MD1ABC'])
        self.assertEqual(win.tab_list, [])
        self.assertEqual(self.ph.port.pipes, {})
        win.destroy_win()

    def test_delete_of_a_new_unsaved_tab_touches_nothing(self):
        win = self._win()
        win._new_pipe_btn_cmd()
        win._del_btn_cmd()
        self.assertEqual((self.manager.removed, self.manager.detached), ([], []))
        win.destroy_win()

    def _conn(self):
        conn = mock.Mock(my_call_str='MD1ABC-5', port_id=1, pipe=None)
        conn.set_pipe.return_value = True
        self.ph.connections[3] = conn
        return conn

    def _fill(self, tab):
        tab.call_var.set('MD1ABC')
        tab.to_add_var.set('MD2XYZ')
        tab.backend_var.set('tcp-client')
        tab.addr_var.set(f'192.0.2.10:{TEST_PORT}')

    def test_pipe_on_a_connection_goes_through_pipe_attach(self):
        win = self._win()
        conn = self._conn()
        win._new_pipe_on_conn()
        tab = win.tab_list[0]
        self.assertEqual((tab.ch_id, tab.call_var.get(), tab.port_var.get()), (3, 'MD1ABC-5', '1'))   # pipe.of
        self._fill(tab)
        win._ok_btn_cmd()
        conn.set_pipe.assert_called_once()
        self.assertEqual(self.gui.ui.calls_named('pipe.attach')[0]['ch_id'], 3)
        self.assertEqual(self.manager.saved, [])                # bound to the link, not stored
        self.assertEqual(self.gui.status_updates, 1)

    def test_delete_of_a_connection_tab_detaches(self):
        win = self._win()
        conn = self._conn()
        win._new_pipe_on_conn()
        win._del_btn_cmd()
        self.assertEqual(self.manager.detached, [conn])
        win.destroy_win()

    def test_no_connection_on_the_channel_no_tab(self):
        win = self._win()
        win._new_pipe_on_conn()
        self.assertEqual(win.tab_list, [])
        win.destroy_win()

    def test_a_failed_start_on_the_link_is_shown(self):
        win = self._win()
        conn = self._conn()
        conn.set_pipe.return_value = False
        win._new_pipe_on_conn()
        self._fill(win.tab_list[0])
        win._ok_btn_cmd()
        self.msg.showerror.assert_called_once()
        self.assertTrue(win.winfo_exists())
        win.destroy_win()

    def test_without_admin_nothing_is_saved(self):
        win = self._win({'1-MD1ABC': _cfg()})
        self.gui.ui.refuse.add('pipe.save')
        win._ok_btn_cmd()
        self.msg.showerror.assert_called_once()
        self.assertEqual(self.manager.saved, [])
        self.assertTrue(win.winfo_exists())
        win.destroy_win()

    def test_the_window_reads_the_core_through_the_facade_only(self):
        import inspect
        src = inspect.getsource(gpt)
        for old in ('get_PH_mainGUI', 'get_port_handler', '_port_handler', '_pipe_manager(', 'get_conn(', '.set_pipe('):
            self.assertNotIn(old, src)

    def test_the_old_ax25pipe_is_not_used_any_more(self):
        import inspect
        src = inspect.getsource(gpt)
        for old in ('add_pipe(', 'AX25Pipe(', '.pipes[', 'set_pipe_CFG(', 'del_pipe_CFG'):
            self.assertNotIn(old, src)


class TestProblemText(unittest.TestCase):
    def test_text_per_problem(self):
        tr = {'ptab_pipe_err_call': 'call bad: {}', 'ptab_pipe_err_file': 'no file'}.get
        text = gpt.pipe_problem_text([('a', 'pipe_err_call', ('X',)), ('b', 'pipe_err_file', ())], tr)
        self.assertEqual(text, '• call bad: X\n• no file')

    def test_every_manager_key_has_a_text_in_all_languages(self):
        import inspect
        import re
        from cfg.string_tab_mon import STR_TABLE_MON
        from core import pipe_manager, pipe_model
        src = inspect.getsource(pipe_manager) + inspect.getsource(pipe_model)    # the checks: pipe_model (R61)
        keys = set(re.findall(r"'(pipe_(?:err|warn)_[a-z_]+)'", src))
        self.assertIn('pipe_err_call', keys)
        for key in keys:
            row = STR_TABLE_MON.get(f'ptab_{key}')
            self.assertIsNotNone(row, key)
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)


class TestTncEmuDefault(unittest.TestCase):
    def test_tnc_emu_starts_local(self):
        cfg = {'parm_PortParm': ('', TEST_PORT)}
        self.assertEqual(model.connection_values('tnc_emu', cfg), ('127.0.0.1', str(TEST_PORT)))

    def test_a_named_address_stays(self):
        cfg = {'parm_PortParm': ('192.0.2.10', TEST_PORT)}
        self.assertEqual(model.connection_values('tnc_emu', cfg), ('192.0.2.10', str(TEST_PORT)))

    def test_axip_keeps_listening_on_all(self):
        self.assertEqual(model.connection_values('axip', {'parm_PortParm': ('', TEST_PORT)}),
                         ('0.0.0.0', str(TEST_PORT)))


if __name__ == '__main__':
    unittest.main()

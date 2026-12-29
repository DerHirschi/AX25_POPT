import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config K7 round 2: settings tabs "F-Text" and "RX-Echo" (Tk-free models + tabs).

Tab tests need a display: run headless with xvfb-run -a (skipped without DISPLAY).
Ports and callsigns are made up (MD<n>xxx).
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.port_manager import RxEchoVars
from gui.settings import ftext_model as ft
from gui.settings import rx_echo_model as echo
from tests.display_ok import display_ok


class FTextModelTest(unittest.TestCase):
    def setUp(self):
        self.store = {1: ('Hallo {}'.format('ä').encode('CP437'), 'CP437'), 3: (b'73', 'ASCII')}

    def get(self, f_id):
        return self.store.get(f_id, (b'', 'UTF-8'))

    def test_form_and_round_trip(self):
        form = ft.form_from_cfg(self.get)
        self.assertEqual(list(form), list(range(1, 13)))
        self.assertEqual(form[1], {'text': 'Hallo ä', 'enc': 'CP437'})
        result, errors = ft.collect(form)
        self.assertEqual(errors, [])
        self.assertEqual(result[1], self.store[1])
        self.assertEqual(ft.changed_ids(result, self.get), [])

    def test_changes(self):
        form = ft.form_from_cfg(self.get)
        form[3]['text'] = '73 de MD1ABC'
        form[12]['text'] = 'neu'
        result, errors = ft.collect(form)
        self.assertEqual(errors, [])
        self.assertEqual(ft.changed_ids(result, self.get), [3, 12])
        self.assertEqual(result[3], (b'73 de MD1ABC', 'ASCII'))

    def test_characters_the_encoding_does_not_have(self):
        form = ft.form_from_cfg(self.get)
        form[3]['text'] = 'Grüße €'
        result, errors = ft.collect(form)
        self.assertNotIn(3, result)
        self.assertEqual(errors, [('ftext_3', 'cfg_ft_err_chars', (3, 'ASCII', 'ü ß €'))])
        self.assertEqual(ft.bad_chars('Grüße €', 'LATIN_1'), ['€'])
        form[3]['enc'] = 'UTF-8'
        self.assertEqual(ft.collect(form)[1], [])

    def test_byte_count_and_unknown_encoding(self):
        self.assertEqual(ft.byte_count('ä', 'UTF-8'), 2)
        self.assertEqual(ft.byte_count('ä', 'CP437'), 1)
        form = ft.form_from_cfg(self.get)
        form[2]['enc'] = 'X'
        self.assertEqual(ft.collect(form)[1], [('ftext_2', 'cfg_ft_err_encoding', (2, 'X'))])

    def test_old_values(self):
        store = {1: ('str statt bytes', 'UTF-8'), 2: (b'x', 'unknown')}
        form = ft.form_from_cfg(lambda i: store.get(i, (b'', 'UTF-8')))
        self.assertEqual(form[1]['text'], 'str statt bytes')
        self.assertEqual(form[2], {'text': 'x', 'enc': 'UTF-8'})


def runtime(*port_ids):
    return {port_id: RxEchoVars(port_id) for port_id in port_ids}


class RxEchoModelTest(unittest.TestCase):
    def test_parse_calls(self):
        self.assertEqual(echo.parse_calls(''), ((), []))
        self.assertEqual(echo.parse_calls('md1abc, MD2XYZ-7 md1abc  md3aa-0'), (('MD1ABC', 'MD2XYZ-7', 'MD3AA'), []))
        calls, errors = echo.parse_calls('MD1ABC X MD1-2-3 MD1ABC-16')
        self.assertEqual(calls, ('MD1ABC',))
        self.assertEqual(errors, [('calls', 'cfg_echo_err_call', ('X MD1-2-3 MD1ABC-16',))])

    def test_set_and_remove(self):
        links, errors = echo.set_link([], 0, 1, '', [0, 1, 2])
        self.assertEqual((links, errors), ([(0, 1, ())], []))
        links, _ = echo.set_link(links, 2, 0, 'md1abc', [0, 1, 2])
        links, _ = echo.set_link(links, 0, 1, 'MD2XYZ', [0, 1, 2])     # replaces calls of 0 -> 1
        self.assertEqual(links, [(0, 1, ('MD2XYZ',)), (2, 0, ('MD1ABC',))])
        self.assertEqual(echo.set_link(links, 1, 1, '', [0, 1, 2])[1], [('ports', 'cfg_echo_err_same', ())])
        self.assertEqual(echo.set_link(links, 5, 1, '', [0, 1, 2])[1], [('ports', 'cfg_echo_err_port', ())])
        self.assertEqual(echo.remove_link(links, 0, 1), [(2, 0, ('MD1ABC',))])

    def test_apply_and_read_back(self):
        rx_echo = runtime(0, 1, 2)
        old_rx = rx_echo[1].rx_ports
        echo.apply_links(rx_echo, [(0, 1, ()), (2, 1, ('MD1ABC',)), (1, 0, ())])
        self.assertEqual(rx_echo[1].rx_ports, {0: [], 2: ['MD1ABC']})
        self.assertEqual(rx_echo[0].tx_ports, {1: []})
        self.assertEqual(rx_echo[2].tx_ports, {1: ['MD1ABC']})
        self.assertEqual(rx_echo[0].rx_ports, {1: []})
        self.assertIsNot(rx_echo[1].rx_ports, old_rx)      # rebound, never changed in place
        self.assertEqual(old_rx, {})
        self.assertEqual(echo.links_from_runtime(rx_echo), [(0, 1, ()), (1, 0, ()), (2, 1, ('MD1ABC',))])

    def test_radio_path_uses_the_links(self):
        """ PortManager.rx_echo_input forwards by rx_ports: frames from 0 reach port 1 only. """
        from core.port_manager import PortManager
        manager = PortManager.__new__(PortManager)
        manager.rx_echo = runtime(0, 1, 2)
        echo.apply_links(manager.rx_echo, [(0, 1, ('MD1ABC',))])

        class Frame:
            class from_call:
                call_str = 'MD1ABC'
        manager.rx_echo_input(Frame, 0)
        Frame.from_call.call_str = 'MD9ZZZ'
        manager.rx_echo_input(Frame, 0)
        self.assertEqual(len(manager.rx_echo[1].tx_buff), 1)
        self.assertEqual(manager.rx_echo[2].tx_buff, [])


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TabsTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import tkinter as tk
        from tkinter import ttk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.cfg = Main_CFG()
        self.cfg.set_f_text_f_id(2, (b'CQ CQ', 'ASCII'))
        self._patches = [patch(name + '.POPT_CFG', self.cfg) for name in (
            'gui.settings.guiFTextSettings', 'gui.settings.guiRxEchoSettings', 'gui.settings.settings_base')]
        for p in self._patches:
            p.start()
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def _add(self, tab):
        self.notebook.add(tab, text='x')
        self.root.update()
        return tab

    def test_ftext(self):
        from gui.settings.guiFTextSettings import FTextSettings
        tab = self._add(FTextSettings(self.notebook, None))
        self.assertEqual(len(tab._tablist), 12)
        self.assertFalse(tab.has_changes())
        self.assertFalse(tab.save_config())
        tab._tablist[2].set_entry('Grüße', 'ASCII')
        self.assertIn('ü', tab._tablist[2]._status.cget('text'))
        self.assertFalse(tab.save_config())
        self.assertEqual(tab.errors[0][0], 'ftext_2')
        self.assertEqual(self.cfg.get_f_text_fm_id(2), (b'CQ CQ', 'ASCII'))
        tab._tablist[2].set_entry('Grüße', 'LATIN_1')
        self.assertTrue(tab.save_config())
        self.assertEqual(self.cfg.get_f_text_fm_id(2), ('Grüße'.encode('latin-1'), 'LATIN_1'))
        self.assertFalse(tab.has_changes())

    def _echo_tab(self, port_ids, client=True, links=(), virtual=()):
        """ R56: the tab reads settings.rx_echo / the 'ports' snapshot and sends settings.rx_echo_apply over the
        facade; the core's own handlers run on this port manager (gui_fake_client.CoreRowsClient) """
        import cfg.settings_ui_port  # noqa: F401  (registers settings.*)
        from gui.settings.guiRxEchoSettings import RxEchoSettings
        from gui_fake_client import CoreRowsClient
        rx_echo = runtime(*port_ids)
        echo.apply_links(rx_echo, list(links))
        manager = SimpleNamespace(rx_echo=rx_echo, ax25_ports={
            pid: SimpleNamespace(port_id=pid, is_virtual_port=pid in virtual) for pid in port_ids})
        self.client = CoreRowsClient(dict, run_commands=True, port_manager=manager)
        win = SimpleNamespace(ui_client=self.client) if client else SimpleNamespace()
        with patch('cfg.settings_ui_port._cfg', return_value=self.cfg):
            return self._add(RxEchoSettings(self.notebook, win)), rx_echo

    def test_rx_echo_applies_only_on_save(self):
        tab, rx_echo = self._echo_tab([0, 1])
        tab._src_var.set(tab._port_texts[0])
        tab._dst_var.set(tab._port_texts[1])
        tab._calls_var.set('md1abc')
        tab.set_from_editor()
        self.assertEqual(tab.errors, [])
        self.assertEqual(tab._tree.get_children(), ('0>1',))
        self.assertEqual(rx_echo[1].rx_ports, {})           # nothing changed before "Save"
        self.assertTrue(tab.has_changes())
        with patch('cfg.settings_ui_port._cfg', return_value=self.cfg):
            self.assertTrue(tab.save_config())
        self.assertIn(('settings.rx_echo_apply', {}), self.client.calls)
        self.assertEqual(rx_echo[1].rx_ports, {0: ['MD1ABC']})
        self.assertEqual(self.cfg.get_rx_echo_links(), [(0, 1, ('MD1ABC',))])   # saved (question 22)
        self.assertFalse(tab.has_changes())
        tab._tree.selection_set('0>1')
        tab.remove_selected()
        with patch('cfg.settings_ui_port._cfg', return_value=self.cfg):
            self.assertTrue(tab.save_config())
        self.assertEqual(rx_echo[1].rx_ports, {})

    def test_rx_echo_reads_what_runs(self):
        """ the list shows the rules of the running ports (settings.rx_echo), a virtual port is no choice """
        tab, _rx_echo = self._echo_tab([0, 1, 2], links=[(0, 1, ('MD1ABC',)), (2, 0, ())], virtual=(2,))
        self.assertEqual(tab._port_ids, [0, 1])
        self.assertEqual(tab._links, [(0, 1, ('MD1ABC',))])
        self.assertEqual(tab._tree.get_children(), ('0>1',))
        self.assertIn(('settings.rx_echo', {}), self.client.queries)
        self.assertFalse(tab.has_changes())

    def test_rx_echo_without_core(self):
        """ counter-check: no client - no ports to edit, nothing sent, the window opens """
        tab, rx_echo = self._echo_tab([0, 1], client=False)
        self.assertIsNone(tab._tree)
        self.assertEqual(self.client.queries, [])
        self.assertFalse(tab.save_config())

    def test_rx_echo_errors_and_too_few_ports(self):
        tab, _rx_echo = self._echo_tab([0, 1])
        tab._dst_var.set(tab._src_var.get())
        tab.set_from_editor()
        self.assertEqual(tab.errors, [('ports', 'cfg_echo_err_same', ())])
        self.assertTrue(tab._error_label.cget('text'))
        tab, _rx_echo = self._echo_tab([0])
        self.assertIsNone(tab._tree)
        self.assertFalse(tab.save_config())


if __name__ == '__main__':
    unittest.main()

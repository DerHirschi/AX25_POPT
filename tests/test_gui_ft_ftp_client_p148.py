"""PRIO 148 F10: the FTP client window (gui/ft/ftp_client_win.py) - opened from the "Active" tab, its own window,
no scrolling at 1280x720; F9 password field only on the home network; F11 uploads in the remote GUI only from the
send folder; core-only buttons off in the remote GUI. Through the real facade (tests/ft_facade_fake.Facade)."""
import base64
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ft.ftp import ftp_client_session, ftp_peers
from gui.ft import ftp_client_win as fw
from gui.ft import guiFT_Manager as mgr
from gui.guiMain import ui_access

import ax25.ax25_ft.ftp.ftp_client_ui_port  # noqa: F401,E402  (registers the names)

try:
    from tests.ft_facade_fake import Facade
except ImportError:
    from ft_facade_fake import Facade

SECRET_B32 = base64.b32encode(b'12345678901234567890').decode()


class WinTest(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.addCleanup(self.tk.destroy)
        self.tk.withdraw()
        self.tmp = tempfile.mkdtemp(prefix='ft_ftpc_gui_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.send = os.path.join(self.tmp, 'send')
        self.remote = False
        self.ways = {'192.168.1.5': 'lan'}
        for p in (mock.patch.object(ftp_peers, 'PEERS_FILE', os.path.join(self.tmp, 'peers.json')),
                  mock.patch.object(ftp_peers, 'way', lambda host: self.ways.get(host, 'radio')),
                  mock.patch.object(ftp_client_session, 'SEND_DIR', self.send),
                  mock.patch.object(ftp_client_session, 'SESSION',
                                    ftp_client_session.Session(limits=lambda: (self.tmp, 0, 0))),
                  mock.patch.object(ui_access, 'remote', lambda owner: self.remote),
                  mock.patch('ax25.ax25_ft.ftp.ftp_client_ui_port._audit', lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)
        ftp_peers.set_peer('radio-peer', '192.0.2.7', 10093, 'MD1ABC')
        ftp_peers.set_key('radio-peer', SECRET_B32)
        ftp_peers.set_peer('home-nas', '192.168.1.5', 2121, '')
        self.facade = Facade().__enter__()
        self.addCleanup(self.facade.__exit__)
        tm = SimpleNamespace(open_window=lambda *a: None, settings_win=None, FileSend_win=None)
        tm.open_settings_window = lambda key: None
        self.main = SimpleNamespace(main_win=self.tk, toplevel_manager=tm, style=None, get_conn=lambda: None,
                                    channel_index=1)

    def win(self):
        win = fw.FtpClientWin(self.main)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        return win

    @staticmethod
    def on(widget) -> bool:
        return not widget.instate(['disabled'])

    def test_opened_from_the_active_tab_once(self):
        m = mgr.FileTransferManager(self.main)
        self.addCleanup(lambda: m.winfo_exists() and m.destroy_win())
        m._open_ftp()
        first = m._ftp_win
        m._open_ftp()
        self.assertIs(m._ftp_win, first, 'one window, lifted again')
        m.destroy_win()
        self.assertFalse(first.winfo_exists(), 'closes with the manager')

    def test_fits_1280x720(self):
        win = self.win()
        win.update_idletasks()
        self.assertLessEqual(win.winfo_reqwidth(), 1280)
        self.assertLessEqual(win.winfo_reqheight(), 720)

    def test_password_field_only_on_the_home_network(self):
        """ F9 """
        win = self.win()
        win._peer_var.set('radio-peer')
        win._show_peer()
        self.assertFalse(self.on(win._pw_entry))
        win._peer_var.set('home-nas')
        win._show_peer()
        self.assertTrue(self.on(win._pw_entry))

    def test_state_buttons_and_texts(self):
        win = self.win()
        win.show_state(dict(phase='ready', login='h1', cwd='/UPLOAD', op='', done=0, size=-1, note='',
                            entries=[dict(name='a.txt', display='a.txt', size=1200, mtime='20261228070100',
                                          dir=False), dict(name='sub', display='sub', size=0, mtime='', dir=True)],
                            result={'op': 'get', 'ok': False, 'key': 'ftp_disk_full', 'code': 452, 'text': ''}))
        self.assertEqual(win._tree.item('0', 'values')[1:], ('1.2 KB', '2026-12-28 07:01'))
        self.assertEqual(win._tree.item('1', 'values')[0], '▸ sub')
        get = win._getTabStr
        self.assertEqual(win._result_label.cget('text'),
                         get('ft_ftpc_failed').format(get('ft_ftpc_err_ftp_disk_full')))
        self.assertNotIn('ft_ftpc_', win._result_label.cget('text'), 'a text, not a key')
        self.assertFalse(self.on(win._btn_get), 'nothing selected')
        win._tree.selection_set('0')
        win._buttons()
        self.assertTrue(self.on(win._btn_get) and self.on(win._btn_del) and self.on(win._btn_put))
        win._tree.selection_set('1')
        win._buttons()
        self.assertFalse(self.on(win._btn_get), 'a folder is opened, not fetched')

    def test_error_text_of_the_core(self):
        win = self.win()
        self.assertEqual(win.text_of('JobFailed: ft_ftpc_err_plain_radio'),
                         win._getTabStr('ft_ftpc_err_plain_radio'))
        win._peer_var.set('radio-peer')
        win._pw_var.set('geheim-1234')
        win._pw_entry.configure(state='normal')         # forced: the core refuses it all the same
        win._connect()
        name, _args, ok, error = self.facade.calls[-1]
        self.assertEqual((name, ok), ('ft.ftp_connect', False))
        self.assertIn('ft_ftpc_err_plain_radio', error, 'F9: refused by the core, not only by the window')
        self.assertEqual(win._result_label.cget('text'), win._getTabStr('ft_ftpc_err_plain_radio'))
        self.assertEqual(win._pw_var.get(), '', 'the password is not kept')

    def test_remote_gui_core_only_off_and_send_folder(self):
        """ RECHTE>FILETRANSFER-3 and F11 """
        self.remote = True
        win = self.win()
        dlg = fw.PeersDialog(win)
        buttons = [w for w in dlg.winfo_children()[0].winfo_children()[-2].winfo_children()]
        self.assertTrue(buttons)
        self.assertFalse(any(self.on(b) for b in buttons[:4]), 'set, remove, secret: core only')
        self.assertEqual(dlg._msg.cget('text'), win._getTabStr('ft_ftpc_peers_core_only'))
        with mock.patch.object(fw, 'SendPick') as pick, mock.patch.object(fw.filedialog, 'askopenfilename') as ask:
            win._put()
            self.assertEqual(win._result_label.cget('text'), win._getTabStr('ft_ftpc_err_send_empty'))
            os.makedirs(self.send, exist_ok=True)
            with open(os.path.join(self.send, 'x.txt'), 'w') as fh:
                fh.write('x')
            win._put()
        ask.assert_not_called()
        self.assertEqual(pick.call_args[0][1], ['x.txt'])

    def test_peers_dialog_saves_through_the_facade(self):
        win = self.win()
        dlg = fw.PeersDialog(win)
        for key, value in (('name', 'neu'), ('host', '192.0.2.9'), ('port', '10093'), ('call', 'md2def')):
            dlg._vars[key].set(value)
        dlg._save()
        self.assertIn('neu', win._peers)
        self.assertEqual(win._peers['neu']['call'], 'MD2DEF')
        self.assertNotIn('secret', {k for k in win._peers['neu'] if k not in ('secret_set',)})


class TestHelpers(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(fw.fmt_size(512), '512 B')
        self.assertEqual(fw.fmt_size(-1), '')
        self.assertEqual(fw.fmt_mtime('20261228070100'), '2026-12-28 07:01')
        self.assertEqual(fw.parent_path('/PRIVAT/docs'), '/PRIVAT')
        self.assertEqual(fw.parent_path('/PRIVAT'), '/')


if __name__ == '__main__':
    unittest.main()

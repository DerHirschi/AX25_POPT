"""
PRIO 184 (a), user 29.12. (idea.txt): Connections > 'Message to all ...' sends one sysop text to every connected
channel over chan.send (no new core command): channels of the snapshot 'channels', no pipe, not channel 0; from the
net below admin only the own ones (chan.mine). Empty text sends nothing; the result goes to the monitor. The dialog
fits in every language (11) x theme (fit_themes) x +10 % x 1280x720 / 1536x810, the smallest rest is printed.
Calls MD<n>xxx only. Needs a display (xvfb).
"""
import cli  # noqa: F401  (import order)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import sysop_msg as sm

ROWS = {1: {'call': 'MD2ABC'}, '2': {'call': 'MD3ABC', 'pipe': True}, 3: {'call': 'MD4ABC'}, 0: {'call': 'X'},
        'x': {}, 4: None}
SIZES = ((1280, 720), (1536, 810))
REST = {}


class Model(unittest.TestCase):
    def test_targets(self):
        self.assertEqual(sm.targets(ROWS), [1, 3])
        self.assertEqual(sm.targets(ROWS, free=lambda ch: ch == 3), [3])
        self.assertEqual(sm.targets(None), [])

    def test_clean(self):
        self.assertEqual(sm.clean('Hallo\nWelt\n\n  '), 'Hallo\nWelt\n')
        self.assertEqual(sm.clean('   \n'), '')
        self.assertEqual(len(sm.clean('x' * 5000)), sm.TEXT_MAX + 1)

    def test_send_all(self):
        calls = []
        with mock.patch.object(sm.ui_access, 'snapshot', return_value=ROWS), \
                mock.patch('gui.guiMain.chan_mine.chan_free', return_value=True):
            sent = sm.send_all(object(), 'QRT in 5 min', send=lambda ch, t: calls.append((ch, t)) or (ch != 3))
        self.assertEqual(calls, [(1, 'QRT in 5 min\n'), (3, 'QRT in 5 min\n')])
        self.assertEqual(sent, (1, 1))
        self.assertEqual(sm.send_all(object(), '  ', send=lambda ch, t: self.fail('sent')), (0, 0))

    def test_net_operator_only_own_channels(self):
        with mock.patch.object(sm.ui_access, 'snapshot', return_value=ROWS), \
                mock.patch('gui.guiMain.chan_mine.chan_free', side_effect=lambda _o, ch: ch == 1):
            self.assertEqual(sm.current_targets(object()), [1])

    def test_default_way_is_chan_send(self):
        with mock.patch.object(sm.ui_access, 'snapshot', return_value={5: {'call': 'MD2ABC'}}), \
                mock.patch('gui.guiMain.chan_mine.chan_free', return_value=True), \
                mock.patch('gui.guiMain.chan_refusal.chan_call', return_value=7) as call:
            owner = object()
            self.assertEqual(sm.send_all(owner, 'Hi'), (1, 0))
        call.assert_called_once_with(owner, 'chan.send', ch_id=5, text='Hi\n', encoding='', use_prp=True)

    def test_wired(self):
        from gui.guiMain import menubar_model as mb
        from gui import gui_modules
        items = dict(mb.MENUBAR)['connections']
        ids = [it[1] for it in items if isinstance(it, tuple)]
        self.assertEqual(ids[ids.index('disconnect_all') + 1], 'sysop_msg_all')
        self.assertEqual(gui_modules.OWNER['menu']['sysop_msg_all'], 'term')
        import inspect
        from gui.guiMain import guiMain_Utilities
        self.assertIn("'sysop_msg_all':         self._root_cl.open_sysop_msg", inspect.getsource(guiMain_Utilities))

    def test_texts(self):
        from cfg.string_tab_gui_r82 import _FULL_P184A
        for key, rows in _FULL_P184A.items():
            self.assertEqual(len(rows), 11, key)
            self.assertEqual({r.count('{}') for r in rows}, {rows[1].count('{}')}, key)


class _Gui:
    def __init__(self, root):
        self.main_win = root
        self.lines = []
        self.closed = 0

    def sysMsg_to_monitor(self, line):
        self.lines.append(line)

    def sysop_msg_closed(self):
        self.closed += 1


class Dialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.gui = _Gui(self.root)
        p = mock.patch.object(sm, 'current_targets', side_effect=lambda _g: self.targets)
        p.start()
        self.addCleanup(p.stop)
        self.targets = [1, 3]

    def tr(self, key):
        from cfg.string_tab import STR_TABLE
        return STR_TABLE[key][0] if key in STR_TABLE else key

    def test_head_and_send(self):
        dlg = sm.SysopMsgDialog(self.gui, self.tr)
        self.assertIn('2', dlg._head.get())
        self.assertFalse(dlg._btn_send.instate(['disabled']))
        dlg.text.insert('1.0', 'QRT')
        with mock.patch.object(sm, 'send_all', return_value=(2, 0)) as send:
            self.assertTrue(dlg.send())
        send.assert_called_once_with(self.gui, 'QRT')
        self.assertEqual(len(self.gui.lines), 1)
        self.assertIn('2', self.gui.lines[0])
        self.assertEqual(self.gui.closed, 1)

    def test_empty_keeps_the_window(self):
        dlg = sm.SysopMsgDialog(self.gui, self.tr)
        with mock.patch.object(sm, 'send_all') as send:
            self.assertFalse(dlg.send())
        send.assert_not_called()
        self.assertTrue(dlg._note.get())
        self.assertTrue(dlg.winfo_exists())

    def test_no_channel_shuts_the_button(self):
        self.targets = []
        dlg = sm.SysopMsgDialog(self.gui, self.tr)
        self.assertTrue(dlg._btn_send.instate(['disabled']))
        dlg.text.insert('1.0', 'QRT')
        self.assertFalse(dlg.send())

    def test_refused_named(self):
        dlg = sm.SysopMsgDialog(self.gui, self.tr)
        dlg.text.insert('1.0', 'QRT')
        with mock.patch.object(sm, 'send_all', return_value=(1, 1)):
            dlg.send()
        self.assertIn(self.tr('sysop_msg_refused').format(1), self.gui.lines[0])


def _shown(win, wait_s=2.0) -> bool:
    """ Win maps a new window only after some event rounds: wait until it is viewable (at most wait_s) """
    import time
    end = time.monotonic() + wait_s
    while not win.winfo_viewable() and time.monotonic() < end:
        win.update()
        time.sleep(0.02)
    return bool(win.winfo_viewable())


class Fit(unittest.TestCase):
    """ KOORDINATION>GUI-290: 11 languages x every theme x +10 % x two sizes, nothing cut """
    def test_fit_all_langs_themes(self):
        import fit_themes
        from cfg.string_tab import STR_TABLE
        from gui.gui_classes.guiCL_fit import fit_report
        from settings_fit_base import all_langs
        from test_bbs_settings_bs3 import wider_fonts
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.withdraw()
        main = tk.Toplevel(root)          # Win: the dialog is transient of a shown window, as in the real GUI
        main.geometry('200x100+0+0')
        main.update()
        style = ttk.Style(root)
        themes = fit_themes.ready(style)
        rows = []
        with wider_fonts(root), mock.patch.object(sm, 'current_targets', return_value=list(range(1, 11))):
            for theme in themes:
                style.theme_use(theme)
                for lang in all_langs():
                    def tr(key, _l=lang):
                        row = STR_TABLE.get(key)
                        return row[_l] if row and len(row) > _l else (row[1] if row else key)
                    dlg = sm.SysopMsgDialog(SimpleNamespace(main_win=main), tr)
                    dlg.deiconify()
                    if not _shown(dlg):
                        dlg.destroy()
                        self.skipTest('this host shows no new window (Win test VM): nothing to measure')
                    dlg._note.set(max((tr('sysop_msg_empty'), tr('sysop_msg_none')), key=len))
                    dlg.update()
                    rows += [(theme, lang, r) for r in fit_report(dlg, SIZES)]
                    for size in SIZES:
                        key = (f'{size[0]}x{size[1]}', theme)
                        rest = (size[0] - dlg.winfo_reqwidth(), size[1] - dlg.winfo_reqheight())
                        old = REST.get(key, rest)
                        REST[key] = (min(old[0], rest[0]), min(old[1], rest[1]))
                    dlg.destroy()
        tight = min(REST.items(), key=lambda kv: min(kv[1]))
        print(f'\nFIT P184a sysop msg: {len(REST)} size x theme, tightest rest {tight[1]} px at {tight[0]}')
        self.assertEqual(rows, [])
        self.assertEqual(len(REST), len(themes) * len(SIZES))


if __name__ == '__main__':
    unittest.main()

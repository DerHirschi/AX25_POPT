import cli  # noqa: F401  (import order: avoids circular imports)
"""Message center, tab Hold (R41 held mails, sketch DEV-BBS SKIZZE_HELD_MAILS released by the user; DEV-GUI-2):
the tab reads and changes held mails only through the facade bbs/bbs_hold.py, in a helper thread (never the Tk
thread); release asks above BULK_ASK mails, discard always asks, nothing is released by itself; the tab title
'Hold (n)' and a counter come from BBS.held_summary(); the trash restores incoming mails through the facade.
No form scroll bar: the window fits at 1280x720 and 1536x810 in all eleven languages, also with 10 % wider fonts,
with a long address in the header."""
import os
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest.mock import MagicMock, patch

from cfg.constant import LANG_IND

SIZES = ((1280, 720), (1536, 810))
LANG = 'gui.bbs_gui.bbs_MSGcenter_gui.guiBBS_MSG_c_base.POPT_CFG.get_guiCFG_language'
LONG = 'MD3USR@MD3BBS.#TST.DEU.EU.' + 'X' * 60
MOD = 'gui.bbs_gui.bbs_MSGcenter_gui.guiBBS_MSG_c_BBS'


def _entries(n=3):
    now = time.time()
    reasons = (('rule', '3'), ('passive_pn', ''), ('no_crc', ''), ('old', ''))
    return [dict(nr=i + 1, msgid=100 + i, bid=f'{4711 + i}_MD3BBS', typ='PB'[i % 2], frm=LONG if i == 0 else
                 'MD5XYZ@MD5BBS', to='MD1ABC@MD1BOX', subject='Treffen am Samstag %d' % i, size=812 + i,
                 reason=reasons[i % 4][0], reason_arg=reasons[i % 4][1], rx_ts=now - 3600 * i) for i in range(n)]


class FakeHold:
    """ the facade: records calls and the thread they ran in """

    def __init__(self, entries=None, fail=False):
        self.entries = _entries() if entries is None else entries
        self.fail = fail
        self.calls = []
        self.threads = set()

    def _note(self, name, *args):
        self.threads.add(threading.current_thread().name)
        self.calls.append((name,) + args)
        if self.fail:
            raise AttributeError('bbs_hold_list')

    def list(self, limit=200):
        self._note('list')
        return [dict(e) for e in self.entries]

    def view(self, bid):
        self._note('view', bid)
        for e in self.entries:
            if e['bid'] == bid:
                return dict(e, header=b'', body=b'Hallo\rZeile 2\r', path='', flag='H')
        return None

    def apply(self, bids, action, by_call, via):
        self._note('apply', list(bids), action, by_call, via)
        return list(bids)[:-1] if action == 'restore' else list(bids)

    def log(self, limit=100):
        self._note('log')
        return [dict(ts=time.time(), bid='4711_MD3BBS', msgid=100, action='release', reason='rule',
                     reason_arg='3', by='GUI', via='GUI')]


def _bbs(hold, count=3):
    bbs = MagicMock()
    bbs.get_hold.return_value = hold
    bbs.held_summary.return_value = dict(count=count, pn=1, bl=2, oldest_ts=None)
    for name in ('get_pn_msg_tab', 'get_bl_msg_tab', 'get_out_msg_tab', 'get_sv_msg_tab', 'get_hold_tab_bbs',
                 'get_fwd_q_tab_for_GUI', 'get_pn_msg_tab_pms_user', 'get_bl_msg_tab_for_GUI'):
        getattr(bbs, name).return_value = []
    bbs.get_trash_tab_bbs.return_value = (
        [(7, '4711_MD3BBS', 'MD3USR', 'MD3BBS', 'MD1ABC', 'MD1BOX', 'P', 'Alt', 12)],
        [(8, '4712_MD1BOX', 'MD1ABC', 'MD1BOX', 'MD3USR', 'MD3BBS', 'P', 'Raus', 13)])
    return bbs


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class HoldTabBase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        cls.style = ttk.Style(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def build(self, hold=None, count=3, width=1250, height=700):
        """ the message center like MSG_Center: a type notebook (PMS/BBS) with the BBS frame in it """
        from gui.bbs_gui.bbs_MSGcenter_gui.guiBBS_MSG_c_BBS import MSG_Center_BBS
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        self.addCleanup(lambda: top.winfo_exists() and top.destroy())
        top.bbs_obj = _bbs(hold if hold is not None else FakeHold(), count)
        top.get_popt_handler = MagicMock
        top.newPMS_MSG_win = None
        top.text_size = 12
        top.style = self.style
        top.style_name = 'default'
        book = ttk.Notebook(top, padding=5)
        book.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        frame = MSG_Center_BBS(top)
        frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        book.add(ttk.Frame(top), text='PMS', padding=8)
        book.add(frame, text='BBS', padding=8)
        book.select(1)
        top.update()
        return top, frame

    def wait(self, frame, cond=None, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end:
            frame.update()
            if (cond is None and not frame._hold_runner.busy) or (cond is not None and cond()):
                frame.update()
                return
            time.sleep(0.01)
        self.fail('helper thread did not finish')

    def open_hold(self, frame):
        frame._tabControl.select(4)
        frame.tree_update_task()
        self.wait(frame)


class TestHelpers(unittest.TestCase):

    def get(self, key):
        return {'bbs_hold_r_rule': 'Regel {}', 'bbs_hold_r_passive_pn': 'mitgeh. PN', 'bbs_hold_r_old': 'alt',
                'bbs_hold_gui_done': '{action}: {count}', 'bbs_hold_gui_act_release': 'freigegeben',
                'bbs_hold_gui_unchanged': '{count} nicht geändert'}.get(key, key)

    def test_reason_text(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import reason_text
        self.assertEqual(reason_text(self.get, 'rule', '3'), 'Regel 3')
        self.assertEqual(reason_text(self.get, 'rule', ''), 'Regel')
        self.assertEqual(reason_text(self.get, 'passive_pn'), 'mitgeh. PN')
        self.assertEqual(reason_text(self.get, 'old'), 'alt')

    def test_result_text_counts_the_unchanged(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import result_text
        self.assertEqual(result_text(self.get, 'release', ['a', 'b'], ['a', 'b']), 'freigegeben: 2')
        self.assertEqual(result_text(self.get, 'release', ['a', 'b', 'c'], ['a']),
                         'freigegeben: 1 · 2 nicht geändert')

    def test_log_action_hold_keeps_its_name(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import action_text
        self.assertEqual(action_text(self.get, 'release'), 'freigegeben')
        self.assertEqual(action_text(self.get, 'hold'), 'hold')
        self.assertEqual(action_text(self.get, ''), '')

    def test_body_and_time(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import body_text, fmt_ts
        self.assertEqual(body_text(b'a\r\nb\rc'), 'a\nb\nc')
        self.assertEqual(body_text(b'\xe4', 'latin-1'), '\xe4')
        self.assertEqual(fmt_ts(None), '')
        self.assertRegex(fmt_ts(time.time()), r'^\d\d\.\d\d\. \d\d:\d\d$')

    def test_runner_delivers_results_and_errors_in_poll(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import HoldRunner
        runner = HoldRunner()
        self.addCleanup(runner.stop)
        got = []
        runner.submit(lambda: threading.current_thread().name, on_done=lambda r, e: got.append((r, e)))
        runner.submit(lambda: 1 / 0, on_done=lambda r, e: got.append((r, type(e))))
        end = time.time() + 3
        while len(got) < 2 and time.time() < end:
            runner.poll()
            time.sleep(0.01)
        self.assertEqual(got, [('BBSHoldGui', None), (None, ZeroDivisionError)])
        self.assertFalse(runner.busy)


class TestHoldTab(HoldTabBase):

    def test_list_through_the_facade_in_the_helper_thread(self):
        hold = FakeHold()
        _top, frame = self.build(hold)
        self.open_hold(frame)
        self.assertEqual(frame._hold_tree.get_children(), tuple(e['bid'] for e in hold.entries))
        self.assertEqual(hold.threads, {'BBSHoldGui'})
        frame._bbs_obj.get_hold_tab_bbs.assert_not_called()         # no second way to the held mails

    def test_select_shows_header_and_text(self):
        hold = FakeHold()
        _top, frame = self.build(hold)
        self.open_hold(frame)
        frame._hold_tree.selection_set('4711_MD3BBS')
        self.wait(frame, lambda: frame._hold_head[2].cget('text') and not frame._hold_runner.busy)
        self.assertIn('Treffen am Samstag 0', frame._hold_head[2].cget('text'))
        self.assertIn(LONG, frame._hold_head[1].cget('text'))
        self.assertEqual(frame._hold_text.get('1.0', 'end-1c'), 'Hallo\nZeile 2\n')

    def test_release_without_question_up_to_bulk_ask(self):
        hold = FakeHold()
        _top, frame = self.build(hold)
        self.open_hold(frame)
        frame._hold_tree.selection_set(['4711_MD3BBS', '4712_MD3BBS'])
        frame.update()
        with patch(MOD + '.messagebox.askyesno') as ask:
            frame._hold_release_btn()
            self.wait(frame)
        ask.assert_not_called()
        self.assertIn(('apply', ['4711_MD3BBS', '4712_MD3BBS'], 'release', 'GUI', 'GUI'), hold.calls)
        names = [c[0] for c in hold.calls]
        self.assertIn('list', names[names.index('apply'):])           # the list is read again

    def test_release_asks_above_bulk_ask(self):
        from bbs.bbs_hold import BULK_ASK
        hold = FakeHold(_entries(BULK_ASK + 1))
        _top, frame = self.build(hold)
        self.open_hold(frame)
        frame._hold_tree.selection_set(frame._hold_tree.get_children())
        frame.update()
        with patch(MOD + '.messagebox.askyesno', return_value=False) as ask:
            frame._hold_release_btn()
            self.wait(frame)
        ask.assert_called_once()
        self.assertFalse([c for c in hold.calls if c[0] == 'apply'])

    def test_discard_always_asks(self):
        hold = FakeHold()
        _top, frame = self.build(hold)
        self.open_hold(frame)
        frame._hold_tree.selection_set(['4711_MD3BBS'])
        frame.update()
        with patch(MOD + '.messagebox.askyesno', return_value=False) as ask:
            frame._hold_discard_btn()
            self.wait(frame)
        ask.assert_called_once()
        self.assertFalse([c for c in hold.calls if c[0] == 'apply'])
        with patch(MOD + '.messagebox.askyesno', return_value=True):
            frame._hold_discard_btn()
            self.wait(frame)
        self.assertIn(('apply', ['4711_MD3BBS'], 'discard', 'GUI', 'GUI'), hold.calls)

    def test_nothing_is_released_by_itself(self):
        hold = FakeHold()
        _top, frame = self.build(hold)
        self.open_hold(frame)
        frame._hold_tree.selection_set(frame._hold_tree.get_children())
        for _ in range(5):
            frame.tree_update_task()
            self.wait(frame)
        self.assertFalse([c for c in hold.calls if c[0] == 'apply'])

    def test_facade_error_shows_the_hint(self):
        hold = FakeHold(fail=True)
        _top, frame = self.build(hold)
        self.open_hold(frame)
        self.assertEqual(frame._hold_tree.get_children(), ())
        self.assertEqual(frame._hold_state.cget('text'), frame._hold_error_text())

    def test_log_and_view_windows(self):
        hold = FakeHold()
        _top, frame = self.build(hold)
        self.open_hold(frame)
        with patch(MOD + '.HoldLogWin') as win:
            frame._hold_log_btn()
            self.wait(frame)
        self.assertEqual(win.call_args[0][2][0]['bid'], '4711_MD3BBS')
        frame._hold_tree.selection_set(['4712_MD3BBS'])
        self.wait(frame)
        with patch(MOD + '.HoldReadWin') as win:
            frame._hold_view_btn()
            self.wait(frame)
        self.assertEqual(win.call_args[0][2]['bid'], '4712_MD3BBS')

    def test_tab_title_and_counter_from_held_summary(self):
        _top, frame = self.build(count=3)
        self.assertEqual(frame._tabControl.tab(4, 'text'), 'Hold (3)')
        self.assertTrue(frame._hold_count.winfo_ismapped())
        frame._hold_count.event_generate('<Button-1>')
        frame.update()
        self.assertEqual(frame._tabControl.index(frame._tabControl.select()), 4)
        frame._bbs_obj.held_summary.return_value = dict(count=0)
        frame._hold_count_task()
        frame.update()
        self.assertEqual(frame._tabControl.tab(4, 'text'), 'Hold')
        self.assertFalse(frame._hold_count.winfo_ismapped())

    def test_trash_restores_incoming_mails_only(self):
        hold = FakeHold()
        _top, frame = self.build(hold)
        frame._update_trash_tree_data()
        frame._trash_selected = [('7', 'IN'), ('8', 'OUT')]
        with patch(MOD + '.messagebox.showinfo') as info:
            frame._restore_trash_btn()
            self.wait(frame, lambda: info.called)
        self.assertIn(('apply', ['4711_MD3BBS'], 'restore', 'GUI', 'GUI'), hold.calls)
        frame._trash_selected = [('8', 'OUT')]
        calls = len(hold.calls)
        with patch(MOD + '.messagebox.showinfo') as info:
            frame._restore_trash_btn()
        info.assert_called_once()
        self.assertEqual(len(hold.calls), calls)


class TestHoldTabFits(HoldTabBase):
    """ the tab Hold with a selected mail (long address) at 1280x720 and 1536x810, all languages, +10 % """

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        rows = []
        for lang in sorted(set(LANG_IND.values())):
            with patch(LANG, return_value=lang):
                for width, height in SIZES:
                    top, frame = self.build(width=width, height=height)
                    self.open_hold(frame)
                    frame._hold_tree.selection_set(['4711_MD3BBS', '4712_MD3BBS'])
                    self.wait(frame, lambda: frame._hold_head[1].cget('text') and not frame._hold_runner.busy)
                    top.update()
                    rows += [(lang, width, r) for r in guiCL_fit.overflow(top)]
                    rows += [(lang, width, 'scroll', r) for r in guiCL_fit.form_scrolls(top)]
                    if frame._hold_text.winfo_height() < 40:
                        rows.append((lang, width, 'text', frame._hold_text.winfo_height()))
                    top.destroy()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()

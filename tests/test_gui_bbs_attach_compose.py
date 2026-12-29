import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 88 stage 5 (KOORDINATION>GUI-200 / GUI-202, sketch approved GUI-205): files as 7PLUS mails from the window
'New mail' (gui/bbs_gui/attach_compose.py, gui/bbs_gui/guiBBS_newMSG.py) over the facade of DEV-BBS (R69 BBS-160):
the button is off over a network and with the BBS off; the line shows names, size and the parts of bbs.attach_plan
(an upper bound with ZIP), red when too big, grey for a bulletin the sysop has off, and keeps 'Send' off then; the
text mail goes first, then bbs.attach_send with the mail's addresses and the subject as prefix; a refused sending
keeps the window open ('Send' sends only the attachment), a partial one clears the choice (nothing twice); the
arguments match the facade's. Calls invented (MD<n>xxx)."""
import os
import shutil
import tempfile
import time
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest import mock

from gui.bbs_gui import attach_compose as ac
from tests.display_ok import display_ok

TR = {'mc_att_files': '{} files', 'mc_att_parts': 'about {} parts', 'mc_att_parts_max': 'at most {} parts',
      'mc_att_tip': '{} minutes', 'mc_att_asking': 'asking'}


def tr(key):
    return TR.get(key, key)


def choice(*sizes):
    got = ac.AttachChoice(size_of=lambda p: sizes[int(os.path.basename(p)[1:].split('.')[0])])
    got.add([f'/data/f{n}.bin' for n in range(len(sizes))])
    return got


class TestModel(unittest.TestCase):
    def test_button_off(self):
        self.assertEqual(ac.button_off({'attach_on': True}, True), '')
        self.assertEqual(ac.button_off({'attach_on': True}, False), ac.OFF_REMOTE)
        self.assertEqual(ac.button_off({'attach_on': False}, True), ac.OFF_BBS)
        self.assertEqual(ac.button_off({}, True), ac.OFF_BBS)          # an older core without the key
        self.assertEqual(ac.button_off(None, True), ac.OFF_BBS)

    def test_types(self):
        self.assertEqual(ac.types_of({'attach_types': ['P', 'B']}), ('P', 'B'))
        self.assertEqual(ac.types_of({'attach_types': ['P', 'X']}), ('P',))
        self.assertEqual(ac.types_of({}), ('P',))

    def test_choice_once_each_and_limits(self):
        got = choice(10, 20)
        self.assertEqual(got.add(['/data/f0.bin']), '')             # chosen already
        self.assertEqual((got.names(), got.total()), (['f0.bin', 'f1.bin'], 30))

        def size(path):
            raise FileNotFoundError(path)
        self.assertEqual(ac.AttachChoice(size_of=size).add(['/x/gone']), ac.NO_FILE)
        many = ac.AttachChoice(size_of=lambda p: 1)
        self.assertEqual(many.add([f'/x/{n}' for n in range(ac.MAX_FILES + 3)]), ac.TOO_MANY)
        self.assertEqual(len(many.paths), ac.MAX_FILES)
        many.clear()
        self.assertFalse(many)

    def test_names_text(self):
        self.assertEqual(ac.names_text(['a', 'b']), 'a, b')
        self.assertEqual(ac.names_text(['a', 'b', 'c', 'd', 'e']), 'a, b, c +2')
        self.assertEqual(len(ac.names_text(['x' * 80])), ac.NAME_SHOWN_MAX)

    def test_line_states(self):
        one = choice(70000)
        self.assertEqual(ac.line(ac.AttachChoice(), None, 'P', ('P',), True, tr)[0], ac.EMPTY)
        self.assertEqual(ac.line(one, None, 'P', ('P',), True, tr)[0], ac.ASKING)
        state, text, tip = ac.line(one, {'parts': 9, 'too_big': False, 'minutes_1200': 12}, 'P', ('P',), False, tr)
        self.assertEqual((state, tip), (ac.OK, '12 minutes'))
        self.assertIn('f0.bin – 1 files, ', text)
        self.assertTrue(text.endswith('about 9 parts'), text)
        self.assertTrue(ac.line(one, {'parts': 9}, 'P', ('P',), True, tr)[1].endswith('at most 9 parts'))
        self.assertTrue(ac.line(choice(1, 2), {'parts': 1}, 'P', ('P',), False, tr)[1].endswith('at most 1 parts'))
        self.assertEqual(ac.line(one, {'parts': 300, 'too_big': True}, 'P', ('P',), True, tr)[:2][0], ac.BAD)
        self.assertTrue(ac.line(one, {'too_big': True}, 'P', ('P',), True, tr)[1].endswith(ac.TOO_BIG))
        self.assertTrue(ac.line(one, {'too_big': True}, 'B', ('P', 'B'), True, tr)[1].endswith(ac.BL_TOO_BIG))
        state, text, _tip = ac.line(one, {'parts': 9}, 'B', ('P',), True, tr)
        self.assertEqual(state, ac.OFF)
        self.assertTrue(text.endswith(ac.BL_OFF))
        self.assertEqual(ac.line(one, ac.FAILED, 'P', ('P',), True, tr)[0], ac.BAD)

    def test_send_args(self):
        msg = {'sender': 'MD1HST', 'receiver': 'MD2ABC', 'recipient_bbs': 'MD2BBS.#BY.DEU.EU',
               'subject': '  Bilder   vom Fieldday 2026 und der Antenne  ', 'message_type': 'P'}
        got = ac.send_args(msg, choice(5), True, 'AUTO')
        self.assertEqual(got, {'from_call': 'MD1HST', 'to_call': 'MD2ABC', 'to_bbs': 'MD2BBS.#BY.DEU.EU',
                               'paths': ['/data/f0.bin'], 'zip': True, 'prefix': 'Bilder vom Fieldday 2026 und d',
                               'home_bbs': 'AUTO', 'typ': 'P'})
        bl = ac.send_args(dict(msg, receiver='TECHNIK', recipient_bbs='WW', message_type='B'), choice(5), False, '')
        self.assertEqual((bl['to_call'], bl['to_bbs'], bl['typ'], bl['zip']), ('TECHNIK', 'WW', 'B', False))

    def test_arguments_of_the_facade(self):
        """ what the window sends is what the facade takes (names and types) """
        from bbs import bbs_ui_port  # noqa: F401  (registers the attachment facade)
        from core.ui_port import COMMANDS, QUERIES
        send = COMMANDS[ac.SEND]
        args = ac.send_args({'sender': 'MD1HST', 'receiver': 'MD2ABC', 'recipient_bbs': 'MD2BBS', 'subject': 's',
                             'message_type': 'P'}, choice(5), True, 'AUTO')
        self.assertEqual(set(args), set(send.args))
        plan = QUERIES[ac.PLAN]
        self.assertEqual(set(ac.plan_args(choice(5), 'P', True)), set(plan.args))
        self.assertTrue(send.local_only and plan.local_only)

    def test_result_key(self):
        self.assertEqual(ac.result_key('bbs_7p_partial: 41, 42'), (ac.PARTIAL, '41, 42'))
        self.assertEqual(ac.result_key('bbs_7p_no_route'), ('bbs_7p_no_route', ''))
        self.assertEqual(ac.result_key('BBS is off'), (ac.FAILED, 'BBS is off'))
        self.assertEqual(ac.result_key(''), (ac.FAILED, ''))

    def test_plan_ask_drops_a_stale_answer(self):
        asked = []
        plans = ac.PlanAsk(lambda q, done, **a: asked.append((q, done, a)) or 1)
        seen = []
        plans.ask({'sizes': [1]}, lambda: seen.append(plans.plan))
        plans.ask({'sizes': [2]}, lambda: seen.append(plans.plan))
        asked[0][1](True, '', {'parts': 1})                 # the first choice: stale
        self.assertEqual(seen, [])
        asked[1][1](True, '', {'parts': 2})
        self.assertEqual(seen, [{'parts': 2}])
        plans.ask({'sizes': [3]}, lambda: seen.append(plans.plan))
        asked[2][1](False, 'refused', None)
        self.assertEqual(seen[-1], ac.FAILED)
        refused = ac.PlanAsk(lambda q, done, **a: 0)
        refused.ask({'sizes': [1]}, lambda: seen.append(refused.plan))
        self.assertEqual(seen[-1], ac.FAILED)


class TestHelp(unittest.TestCase):
    """ data/help/<lang>/topics/attachments.txt: every language of the help, the button names of the windows as
        the GUI shows them, the limits and why there is no 'Open' """

    def test_every_language_names_the_buttons(self):
        from cfg.constant import LANG_IND
        from fnc.str_fnc import get_strTab
        from gui.msgcenter.attach_model import HELP_TOPIC
        from gui.msgcenter.signature_win import help_text
        for lang in sorted(LANG_IND.values()):
            with self.subTest(lang):
                text = help_text(lang, HELP_TOPIC)
                for key in ('new_pr_mail', 'mc_att_btn', 'send', 'mc_files_title', 'mc_files_open_btn',
                            'mc_files_save', 'mc_files_folder'):
                    self.assertIn(get_strTab(key, lang).replace('…', '...'), text, key)
                self.assertIn('512', text)
                self.assertIn('32', text)
                self.assertIn('PoPT', text)

    def test_files_of_the_help(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'help')
        langs = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
        self.assertEqual(len(langs), 11)
        for lang in langs:
            with open(os.path.join(root, lang, 'topics', 'attachments.txt'), encoding='utf-8') as fh:
                lines = fh.read().splitlines()
            self.assertTrue(lines[1].startswith('@short '), lang)
            self.assertEqual([n for n, line in enumerate(lines) if len(line) > 79 or '\t' in line], [], lang)


def flow_win(cc_add=''):
    """ the send flow of BBS_newMSG on a fake window (as test_gui_bbs_newmsg_send) """
    from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG as W
    log = []
    w = NS(_save_watch=NS(busy=False, msg_save=lambda fnc, **a: log.append(('cc', a['msg']['receiver']))),
           _save_msg=lambda: True, _dest_call_check=lambda *a: True, _close=lambda: log.append('close'),
           _remember_sender=lambda _s: None, _save_draft=lambda fnc, send=False: log.append(('save', send)),
           winfo_exists=lambda: True, _home_bbs_var=NS(get=lambda: 'AUTO'), _attach_zip=NS(get=lambda: True),
           _msg_data={'sender': 'MD1HST', 'receiver': 'MD2ABC', 'recipient_bbs': 'MD2BBS', 'subject': 'Bilder',
                      'message_type': 'P', 'cc_add': cc_add},
           _cc_msg=lambda: {'receiver': 'MD3ABC'}, _getTabStr=lambda k: f'{k} {{}}', _owner=None,
           _attach=choice(100), _attach_busy=False, _text_sent=False,
           _attach_show=lambda: log.append('show'), _attach_changed=lambda: None)
    for name in ('_on_sent', '_after_text', '_send_attach', '_on_attach_sent', '_btn_send_msg', '_on_cc_sent'):
        setattr(w, name, getattr(W, name).__get__(w))
    return w, log


class TestSendFlow(unittest.TestCase):
    def call(self, answer):
        """ core_call_then answering at once with answer (ok, error) or refusing (None) """
        sent = []

        def then(owner, name, done, /, **args):
            sent.append((name, args))
            if answer is None:
                return 0
            done(*answer)
            return 7
        return sent, mock.patch('gui.guiMain.ui_access.core_call_then', then)

    def test_text_then_files_then_closed(self):
        w, log = flow_win()
        sent, patch = self.call((True, ''))
        with patch:
            w._on_sent(True, '', 41)
        self.assertEqual([n for n, _a in sent], [ac.SEND])
        self.assertEqual(sent[0][1]['prefix'], 'Bilder')
        self.assertEqual(sent[0][1]['to_call'], 'MD2ABC')
        self.assertEqual(log[-1], 'close')
        self.assertFalse(w._attach)

    def test_cc_after_the_files(self):
        w, log = flow_win(cc_add='MD3ABC@MD3BBS.#NI.DEU.EU')
        sent, patch = self.call((True, ''))
        with patch:
            w._on_sent(True, '', 41)
        self.assertEqual(len(sent), 1)
        self.assertEqual(log[-1], ('cc', 'MD3ABC'))                    # the CC without the files

    def test_refused_window_stays_send_tries_only_the_files(self):
        w, log = flow_win()
        sent, patch = self.call((False, 'bbs_7p_no_route'))
        with patch, mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            w._on_sent(True, '', 41)
            message = box.showwarning.call_args[1]['message']
            self.assertNotIn('close', log)
            self.assertTrue(w._attach)                                  # kept for 'Send' again
            w._btn_send_msg()
        self.assertIn('bbs_7p_no_route', message)
        self.assertNotIn(('save', True), log)                           # the text is not saved again
        self.assertEqual(len(sent), 2)

    def test_partial_clears_the_choice_then_send_only_closes(self):
        w, log = flow_win()
        sent, patch = self.call((False, 'bbs_7p_partial: 41, 42'))
        with patch, mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            w._on_sent(True, '', 41)
            self.assertIn('41, 42', box.showwarning.call_args[1]['message'])
            self.assertFalse(w._attach)
            w._btn_send_msg()
        self.assertEqual((len(sent), log[-1]), (1, 'close'))

    def test_refused_at_once(self):
        w, log = flow_win()
        sent, patch = self.call(None)
        with patch, mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            w._on_sent(True, '', 41)
        self.assertIn(ac.FAILED, box.showwarning.call_args[1]['message'])
        self.assertFalse(w._attach_busy)
        self.assertNotIn('close', log)

    def test_busy_send_nothing(self):
        w, log = flow_win()
        w._attach_busy = True
        w._btn_send_msg()
        self.assertEqual(log, [])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindow(unittest.TestCase):
    """ the real window over the real facade (bbs.compose_cfg, bbs.attach_plan, bbs.msg_save, bbs.attach_send) """

    def setUp(self):
        import test_bbs_settings_bs3 as _bs3
        from bbs import bbs_ui_port  # noqa: F401  (the attachment facade)
        self.root = _bs3._tk_root()
        self.addCleanup(self.root.destroy)
        from test_bbs_ui_port_msg import World
        self.world = World(self)
        self.world.core.get_userDB = lambda: NS(get_all_PRmail=lambda: [], get_PRmail=lambda _c: '')
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.col = TkUiCollector(NS(), self.world.core.ui_events)
        self.addCleanup(self.col.close)
        self.parent = NS(main_win=self.root, style=ttk.Style(self.root), style_name='default', text_size=10,
                         ui_client=self.world.client, ui_collector=self.col,
                         toplevel_manager=NS(newPMS_MSG_win=None), on_bbsTab_select=lambda *_a: None)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = os.path.join(self.dir, 'logbuch.adi')
        with open(self.file, 'wb') as fh:
            fh.write(b'x' * 20000)

    def open(self):
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        win = BBS_newMSG(self.parent, {'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC',
                                       'to_bbs': 'MD2BBS.#BY.DEU.EU', 'subject': 'Logbuch', 'msg': 'Hallo'})
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.update()
        self.pump(win, win.compose_ready)       # PRIO 98 (R71): bbs.compose_cfg comes over query_async
        win._from_call_var.set('MD1HST')
        win.update()
        return win

    def pump(self, win, cond):
        end = time.time() + 3
        while time.time() < end and not cond():
            self.world.pump()
            self.col.drain()
            win.update()

    def choose(self, win, paths):
        with mock.patch('tkinter.filedialog.askopenfilenames', return_value=paths):
            win._btn_attach()

    def test_line_hidden_without_files_plan_of_the_core(self):
        win = self.open()
        self.assertFalse(win._attach_frame.winfo_ismapped())
        self.assertNotIn('disabled', win._attach_btn.state())
        self.choose(win, [self.file])
        self.pump(win, lambda: isinstance(win._attach_plan.plan, dict))
        win.update()
        self.assertTrue(win._attach_frame.winfo_ismapped())
        self.assertEqual(win._attach_plan.plan['parts'], 3)            # 20000 bytes: as bbs_attach.estimate
        self.assertIn('logbuch.adi', win._attach_lbl.cget('text'))
        self.assertNotIn('disabled', win._send_btn.state())
        win._btn_attach_remove()
        win.update()
        self.assertFalse(win._attach_frame.winfo_ismapped())

    def test_bulletin_off_keeps_send_off(self):
        win = self.open()
        win._pms_cfg['attach_types'] = ['P']
        self.choose(win, [self.file])
        win._msg_typ_var.set('B')
        win.update()
        self.assertIn('disabled', win._send_btn.state())
        win._msg_typ_var.set('P')
        self.pump(win, lambda: isinstance(win._attach_plan.plan, dict))
        self.assertNotIn('disabled', win._send_btn.state())

    def test_help_button_next_to_attachment(self):
        win = self.open()
        from gui.gui_classes.guiCL_tooltip import HelpButton
        helps = [w for w in win._attach_btn.master.winfo_children() if isinstance(w, HelpButton)]
        self.assertEqual(len(helps), 1)
        self.assertIn('512', helps[0].help_text)

    def test_remote_button_off(self):
        self.world.client.origin = 'net'
        try:
            win = self.open()
        finally:
            self.world.client.origin = 'local'
        self.assertIn('disabled', win._attach_btn.state())
        with mock.patch('tkinter.filedialog.askopenfilenames') as ask:
            win._btn_attach()
        ask.assert_not_called()

    def test_send_text_then_files_through_the_facade(self):
        win = self.open()
        self.choose(win, [self.file])
        writer = mock.Mock()
        writer.send_7plus.return_value = ('bbs_7p_ok', [43, 44, 45])
        closed = []
        win._close = lambda: closed.append(1)
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer), \
                mock.patch('gui.bbs_gui.guiBBS_newMSG.messagebox') as box:
            win._btn_send_msg()
            self.pump(win, lambda: closed)
        self.assertEqual(closed, [1])
        self.assertFalse(box.showwarning.called or box.showerror.called)
        self.assertEqual([c[1]['subject'] for c in self.world.bbs.calls if c[0] == 'new'], ['Logbuch'])
        row = writer.send_7plus.call_args[0][0]
        self.assertEqual((row['from_call'], row['to_call'], row['paths'], row['prefix'], row['typ']),
                         ('MD1HST', 'MD2ABC', [self.file], 'Logbuch', 'P'))


if __name__ == '__main__':
    unittest.main()

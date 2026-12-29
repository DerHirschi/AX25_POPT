"""PRIO 86 (N150) message center window: tree, list, preview, buttons per folder, compose texts, fit at
1280x720 / 1536x810 in 11 languages, built-in themes, +10 % fonts. A fake read facade stands for DEV-BBS'
BbsCenterRead. Calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import gc
import time
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from log_assert import assert_no_logs
import test_bbs_settings_bs3 as _bs3
from gui.msgcenter import center_win as cw
from gui.msgcenter import data_model as dm
from gui.msgcenter import folder_model as fm

THEMES = ('default', 'clam', 'alt', 'classic')
BODY = 'Hallo Max,\nSamstag passt.\n\nMD1HST schrieb:\n> Passt Samstag?\n\n-- \n73 de MD2ABC'.encode()


def cell(win, iid: str, col: str) -> str:
    """ a list cell by column name (the shown columns depend on the folder) """
    return win._list.set(iid, col)


class FakeFacade:
    """ the answers of BbsCenterRead (BBS>GUI-62) for a small mailbox """
    calls = []

    def __init__(self, get_bbs, own_calls=None, clock=time.time):
        self.get_bbs = get_bbs

    def own_call(self):
        """ the old path's own call (R65 B2: the window asks its facade, never the BBS object) """
        return (self.get_bbs().get_pms_cfg() or {}).get('user', '')

    def folders(self):
        return [{'id': 'pms_in', 'parent': 'pms', 'count': 2, 'new': 1},
                {'id': 'drafts', 'parent': 'pms', 'count': 1, 'new': None},
                {'id': 'fwd_q', 'parent': 'bbs', 'count': 3, 'new': None},
                {'id': 'hold', 'parent': 'bbs', 'count': 0, 'new': None}]

    def rubrics(self):
        return [{'rubric': 'TECHNIK', 'count': 4}]

    def queue_partners(self):
        return [{'partner': 'MD2BBS', 'count': 3}]

    def status(self):
        return {'new': 1, 'queue': 3, 'active': 0, 'hold': 0, 'fwd_on': True}

    def list(self, folder, before_id=None, limit=50, rubric=None, partner=None, query=None):
        FakeFacade.calls.append(('list', folder, partner, query))
        if query and 'text' in query:        # DEV-DB word search: bounded windows, one hit in the third
            step = 3 if before_id is None else before_id - 1
            hit = [{'mid': 7, 'bid': '7_MD2BBS', 'typ': 'P', 'from_call': 'MD2ABC', 'to_call': 'MD1HST',
                    'subject': b'Kabel', 'size': 10, 'time': '2026-12-20 10:00:00'}] if step == 1 else []
            return {'items': hit, 'next': step if step > 0 else None, 'total': None, 'done': step <= 0,
                    'scanned': 200}
        if folder == 'pms_in':
            return {'items': [{'mid': 2, 'bid': '2_MD2BBS', 'typ': 'P', 'from_call': 'MD2ABC', 'from_bbs': 'MD2BBS',
                               'to_call': 'MD1HST', 'to_bbs': '', 'subject': b'Treffen', 'size': 120,
                               'time': '2026-12-23 18:04:00', 'new': True},
                              {'mid': 1, 'bid': '1_MD3BBS', 'typ': 'P', 'from_call': 'MD3XYZ', 'to_call': 'MD1HST',
                               'subject': b'Antenne', 'size': 80, 'time': '2026-12-22 09:11:00', 'new': False}],
                    'next': None, 'total': 2}
        if folder == 'fwd_q':
            return {'items': [{'fwd_id': 9, 'bid': '9_MD1BBS', 'from_call': 'MD1HST', 'to_call': 'MD5XY',
                               'to_bbs_call': 'MD5BBS', 'partner': partner or 'MD2BBS', 'typ': 'P',
                               'subject': b'Ueber MD2BBS', 'size': 300, 'flag': 'F'}], 'next': None, 'total': 1}
        return {'items': [], 'next': None, 'total': 0}

    def read(self, folder, key):
        FakeFacade.calls.append(('read', folder, key))
        if folder == 'pms_in' and key == 2:
            return {'mid': 2, 'bid': '2_MD2BBS', 'typ': 'P', 'from_call': 'MD2ABC', 'from_bbs': 'MD2BBS',
                    'to_call': 'MD1HST', 'to_bbs': '', 'subject': b'Treffen', 'time': '2026-12-23 18:04:00',
                    'msg': BODY, 'header': b'Treffen\r\nR:261223/1803Z @:MD2BBS.#HH.DEU.EU $:2_MD2BBS\r\n'}
        return None


def old_bbs_path():
    """ R54: once a test imported DEV-BBS' area modules (core/ui_port/areas.py), has_query('bbs.msg_list') is true
    and the center takes the S2 path - the old path tests hide the bbs.* names (restored when the patch stops;
    the S2 path: test_gui_msgcenter_port) """
    from core.ui_port.queries import QUERIES
    return mock.patch.dict(QUERIES, {n: q for n, q in QUERIES.items() if not n.startswith('bbs.')}, clear=True)


class _Base(unittest.TestCase):
    def setUp(self):
        # TW-158: last cleanup - the closed windows' cycles go here, in the main thread; without the run's GC guard
        # the automatic GC frees them in a helper thread of a later test ('main thread is not in main loop')
        self.addCleanup(gc.collect)
        self.root = _bs3._tk_root()
        self.addCleanup(self.root.destroy)
        FakeFacade.calls = []
        old_path = old_bbs_path()            # the old facade path, whatever an earlier test imported
        old_path.start()
        self.addCleanup(old_path.stop)
        patch = mock.patch('bbs.bbs_center_facade.BbsCenterRead', FakeFacade)
        patch.start()
        self.addCleanup(patch.stop)
        # the old path's seam (R62b, R65 B2): the test builds the old facades of DEV-BBS on its BBS object
        self.read_cls = FakeFacade
        from bbs.bbs_center_write import BbsCenterWrite

        def facades(_root_win):
            get_bbs = lambda: self.bbs      # noqa: E731
            return self.read_cls(get_bbs), BbsCenterWrite(get_bbs)
        patch = mock.patch.object(cw.MessageCenter, 'FALLBACK', staticmethod(facades))
        patch.start()
        self.addCleanup(patch.stop)
        self.bbs = mock.Mock(spec=['get_pms_cfg', 'set_in_msg_notNew'])
        self.bbs.get_pms_cfg.return_value = {'user': 'MD1HST'}
        self.manager = SimpleNamespace(MSG_Center_win=None, newPMS_MSG_win=None)
        from gui_fake_client import CoreRowsClient
        self.root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                        toplevel_manager=self.manager, text_size=10,
                                        ui_client=CoreRowsClient(dict))

    def open(self):
        from gui.msgcenter.center_win import MessageCenter
        win = MessageCenter(self.root_win)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        self.pump(win)
        return win

    def pump(self, win, until=None, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end:
            for hook in getattr(self, 'pump_hooks', ()):
                hook()                      # the S2 tests: the core's round, the collector's drain
            win.update()
            if not win.busy and (until is None or until()):
                win.update()
                return
            time.sleep(0.01)
        self.fail('the reads did not finish')


class TestWindow(_Base):
    def test_open_resets_the_mail_alarm(self):
        """ Fern-GUI S2: the mail alarm goes off with the command alarm.reset, not with core.api """
        self.open()
        self.assertIn(('alarm.reset', {'name': 'pms_mail'}), self.root_win.ui_client.calls)

    def test_old_path_knows_the_own_bbs_for_times(self):
        """ KOORDINATION>GUI-172: the list page and the head get the own BBS call (an own local mail: local time) """
        win = self.open()
        self.assertEqual(win._page.own, 'MD1HST')
        mail = {'from_call': 'MD1HST', 'from_bbs': 'MD1HST', 'to_call': 'MD2ABC', 'time': '2026-12-24 17:30:00'}
        with mock.patch('gui.msgcenter.data_model.time_is_local', return_value=True) as rule:
            win._show_head(mail)
        self.assertEqual(rule.call_args[0][2:], ('pms_in', 'MD1HST'))

    def test_tree_list_preview(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            win = self.open()
        self.assertIs(self.manager.MSG_Center_win, win)
        tree = win._tree
        self.assertTrue(tree.exists('pms_in') and tree.exists('rubric:TECHNIK') and tree.exists('partner:MD2BBS'))
        self.assertIn('(1)', tree.item('pms_in', 'text'))             # one new
        self.assertIn('(3)', tree.item('fwd_q', 'text'))
        self.assertIn('3', win._status.cget('text'))
        self.assertEqual(len(win._list.get_children()), 2)
        self.assertEqual(cell(win, '0', 'from'), 'MD2ABC@MD2BBS')
        win._list.selection_set('0')
        self.pump(win, until=lambda: win._mail is not None)
        text = win._preview.get('1.0', 'end')
        self.assertIn('Samstag passt.', text)
        self.assertIn('Treffen', win._head_subj.cget('text'))
        self.assertIn('MD2ABC@MD2BBS', win._head_from.cget('text'))
        # E8: the way MD2BBS -> own BBS beside the head
        self.assertEqual([h['bbs'] for h in win.routes[0]], ['MD2BBS', 'MD1HST'])
        self.assertTrue(win._route.find_withtag('node'))
        win._route_var.set(False)
        win._toggle_route()
        self.assertFalse(win._route.winfo_ismapped())
        win._route_var.set(True)
        win._toggle_route()
        win.update()
        self.assertTrue(win._route.winfo_ismapped())
        # GUI-163: 'read' only after the delay (default 1.5 s), see test_gui_msgcenter_read_delay
        self.bbs.set_in_msg_notNew.assert_not_called()

    def test_folder_change_and_partner(self):
        win = self.open()
        win._tree.selection_set('partner:MD2BBS')
        self.pump(win)
        self.assertIn(('list', 'fwd_q', 'MD2BBS', None), FakeFacade.calls)
        self.assertEqual(cell(win, '0', 'to'), 'MD5XY@MD5BBS')

    def test_queue_has_its_own_columns(self):
        """ sketch 2.3 (KOORDINATION 24.12.): the forward queue shows BID, from, to / @BBS, type, waiting since,
            size; back in a mail folder the mail columns return """
        win = self.open()
        self.assertEqual(tuple(win._list['displaycolumns']), fm.MAIL_COLUMNS)
        win.show('partner:MD2BBS')
        self.pump(win)
        self.assertEqual(tuple(win._list['displaycolumns']), fm.QUEUE_COLUMNS)
        # the address column takes the free width (shot 24.12.: the right part of the list stayed empty)
        used = sum(int(win._list.column(c, 'width')) for c in fm.QUEUE_COLUMNS)
        self.assertGreater(used, win._list.winfo_width() - 30)
        self.assertEqual(win._list.heading('time', 'text'), win._getTabStr('mc_c_waiting'))
        self.assertEqual(win._list.heading('to', 'text'), win._getTabStr('mc_c_to_bbs'))
        first = win._list.get_children()[0]
        self.assertTrue(cell(win, first, 'bid'))
        self.assertIn(cell(win, first, 'typ'), ('P', 'B'))
        win.show('pms_in')
        self.pump(win)
        self.assertEqual(tuple(win._list['displaycolumns']), fm.MAIL_COLUMNS)
        self.assertEqual(int(win._list.column('to', 'width')), 160)             # back to its own width
        self.assertEqual(win._list.heading('time', 'text'), win._getTabStr('mc_c_date'))

    def test_rerouted_queue_row(self):
        """ KOORDINATION 24.12.: tx_time NULL in the queue (after a reroute) shows 'rerouted' with a tip; in a mail
            folder an empty time stays empty """
        from gui.msgcenter import center_win
        row = dm.row_of({'bid': '7_MD1BBS', 'tx_time': None, 'typ': 'P'})
        self.assertEqual(center_win.row_values(row)[7], '')
        self.assertEqual(center_win.row_values(row, 'x')[7], 'x')
        win = self.open()
        orig = win._facade.list

        def list_null(folder, *a, **kw):
            answer = orig(folder, *a, **kw)
            if folder == 'fwd_q':                   # one rerouted row (tx_time NULL), one waiting since 18:10
                first = dict(answer['items'][0], tx_time=None)
                answer = dict(answer, items=[first, dict(first, fwd_id=10, bid='10_MD1BBS',
                                                         tx_time='2026-12-23 18:10:00')], total=2)
            return answer
        win._facade.list = list_null
        win.show('partner:MD2BBS')
        self.pump(win)
        cells = [(i, cell(win, i, 'time')) for i in win._list.get_children()]
        rerouted = [i for i, t in cells if t == win._getTabStr('mc_rerouted')]
        self.assertEqual(len(rerouted), 1)
        self.assertEqual(win.cell_tip(rerouted[0], 'time'), win._getTabStr('mc_tip_rerouted'))
        other = next(i for i, _t in cells if i != rerouted[0])
        self.assertEqual(win.cell_tip(other, 'time'), '')
        self.assertEqual(win.cell_tip(rerouted[0], 'from'), '')

    def test_show_opens_the_parent(self):
        """ screenshot check 24.12.: a partner folder chosen from outside must not hide in a closed branch """
        win = self.open()
        win._tree.item('fwd_q', open=False)
        win.show('partner:MD2BBS')
        self.pump(win)
        self.assertTrue(win._tree.item('fwd_q', 'open'))
        self.assertEqual(win._tree.selection(), ('partner:MD2BBS',))

    def test_search_goes_to_the_facade(self):
        win = self.open()
        win._search_var.set('von:md2abc Treffen')
        win._load_list()
        self.pump(win)
        self.assertIn(('list', 'pms_in', None, {'from': 'MD2ABC', 'subject': 'Treffen'}), FakeFacade.calls)

    def test_search_in_text_goes_on_by_itself(self):
        win = self.open()
        win._search_var.set('Kabel')
        win._body_var.set(True)
        win._load_list()
        self.pump(win, until=lambda: not win._page.searching)
        texts = [c for c in FakeFacade.calls if c[0] == 'list' and c[3] and 'text' in c[3]]
        self.assertEqual(len(texts), 4)                                # windows until done, no click needed
        self.assertEqual([cell(win, i, 'subject') for i in win._list.get_children()], ['Kabel'])

    def test_buttons_follow_folder_and_writer(self):
        from gui.msgcenter import folder_model as fm
        win = self.open()
        self.assertIsNotNone(win._write_facade)                        # DEV-BBS' BbsCenterWrite (BBS>GUI-64)
        win._write_facade = None                                       # as without it: writing is grey
        acts = win.usable_actions()
        self.assertEqual(acts, {fm.A_NEW})                             # nothing selected
        win._list.selection_set('0')
        self.pump(win, until=lambda: win._mail is not None)
        acts = win.usable_actions()
        self.assertIn(fm.A_REPLY, acts)
        self.assertNotIn(fm.A_DELETE, acts)                            # no write facade yet: grey
        self.assertTrue(win._buttons[fm.A_DELETE].instate(['disabled']))
        self.assertIn(win._getTabStr('mc_not_yet'), win._button_tip(fm.A_DELETE, 'mc_a_delete'))
        writer = mock.Mock(spec=['set_flag', 'set_new', 'delete'])
        writer.delete.return_value = (False, 'DB busy')
        writer.set_flag.return_value = (True, '')
        win._write_facade = writer
        acts = win.usable_actions()
        self.assertIn(fm.A_DELETE, acts)
        self.assertNotIn(fm.A_RESTORE, acts)                           # not a method of this writer
        with mock.patch('tkinter.messagebox.askyesno', return_value=True) as ask:
            win._do(fm.A_DELETE)
            self.pump(win)
        ask.assert_called_once()                                       # deleting asks first (N5)
        writer.delete.assert_called_once_with('pms_in', [2])
        self.pump(win)
        self.assertIn('DB busy', win._status.cget('text'))             # the error stays on the status line
        win._list.selection_set('0')
        self.pump(win)
        with mock.patch('tkinter.messagebox.askyesno') as ask:
            win._do(fm.A_STAR)
            self.pump(win)
        ask.assert_not_called()
        writer.set_flag.assert_called_once_with('2_MD2BBS', 'I', True)
        self.assertNotIn('DB busy', win._status.cget('text'))

    def test_toolbar_shows_the_folders_buttons(self):
        from gui.msgcenter import folder_model as fm
        win = self.open()
        packed = lambda: [a for a, b in win._buttons.items() if b.winfo_manager()]
        self.assertEqual(packed(), [fm.A_NEW, fm.A_REPLY, fm.A_FORWARD, fm.A_DELETE, fm.A_STAR, fm.A_UNREAD,
                                    fm.A_ARCHIVE])
        win._tree.selection_set('partner:MD2BBS')
        self.pump(win)
        # R50 stage B: 'reroute...' with DEV-BBS' BbsCenterWrite.reroute
        self.assertEqual(packed(), [fm.A_NEW, fm.A_HOLD, fm.A_REROUTE, fm.A_DEQUEUE, fm.A_SEND_NOW])

    def test_reply_opens_compose_with_trimmed_quote(self):
        from gui.msgcenter import folder_model as fm
        win = self.open()
        win._list.selection_set('0')
        self.pump(win, until=lambda: win._mail is not None)
        with mock.patch('gui.bbs_gui.guiBBS_newMSG.BBS_newMSG') as compose:
            win._do(fm.A_REPLY)
        parent, msg = compose.call_args[0]
        self.assertIs(parent, win)
        self.assertEqual(msg['flag'], 'E')
        self.assertEqual((msg['to_call'], msg['to_bbs'], msg['subject']), ('MD2ABC', 'MD2BBS', 'Re: Treffen'))
        self.assertIn('> Samstag passt.', msg['msg'])
        self.assertNotIn('Passt Samstag', msg['msg'])                  # the older quote is cut (F4)
        self.assertNotIn('73 de MD2ABC', msg['msg'])

    def test_close_stops_helper(self):
        win = self.open()
        runner = win._runner
        win.destroy_win()
        self.assertIsNone(self.manager.MSG_Center_win)
        runner._thread.join(2)
        self.assertFalse(runner.is_alive())


class TestCompose(unittest.TestCase):
    MAIL = {'typ': 'P', 'from_call': 'MD2ABC', 'from_bbs': 'MD2BBS', 'to_call': 'MD1HST', 'to_bbs': '',
            'subject': b'Re: Treffen', 'time': '23.12.26 18:04', 'msg': BODY, 'mid': 5}

    def test_signature_and_quote_cfg(self):
        from gui.msgcenter import center_win as cw
        from gui.msgcenter import folder_model as fm
        sigs = {'sigs': [{'name': 'std', 'text': '73 de MD1HST'}], 'default': {'*': {'PN': 'std', 'BL': ''}}}
        with mock.patch.object(cw, 'signature_cfg', return_value=sigs), \
                mock.patch.object(cw, 'quote_cfg', return_value={'on': False, 'max_lines': 20, 'cut_old': True}):
            reply = cw.compose_msg(fm.A_REPLY, self.MAIL, 'MD1HST')
            new = cw.compose_msg(fm.A_NEW, {}, 'MD1HST')
            fwd = cw.compose_msg(fm.A_FORWARD, self.MAIL, 'MD1HST')
            edit = cw.compose_msg(fm.A_EDIT, self.MAIL, 'MD1HST')
        self.assertNotIn('>', reply['msg'])                            # quote switched off
        for msg in (reply, new, fwd, edit):                             # GUI-210 (c): the window adds it at sending
            self.assertNotIn('73 de MD1HST', msg['msg'])
        self.assertEqual(reply['subject'], 'Re^2: Treffen')      # PRIO 174: the mail was 'Re: Treffen'
        self.assertEqual(new['msg'], '')
        self.assertEqual((reply['from_call'], new['from_call']), ('MD1HST', ''))   # never the BBS call (b)
        self.assertEqual(fwd['subject'], 'Fwd: Treffen')
        self.assertIn('MD2ABC@MD2BBS', fwd['msg'])
        self.assertEqual(fwd['to_call'], '')
        self.assertEqual(edit['mid'], 5)                               # a draft is saved again, not copied

    def test_bulletin_reply_goes_to_the_bulletin(self):
        from gui.msgcenter import center_win as cw
        from gui.msgcenter import folder_model as fm
        mail = dict(self.MAIL, typ='B', to_call='ALLE', to_bbs='DEU')
        sigs = {'sigs': [{'name': 'std', 'text': '73 de MD1HST'}], 'default': {'*': {'PN': 'std', 'BL': ''}}}
        with mock.patch.object(cw, 'signature_cfg', return_value=sigs):
            msg = cw.compose_msg(fm.A_REPLY, mail, 'MD1HST')
        self.assertNotIn('-- ', msg['msg'])                            # no BL signature set ('' = none)
        self.assertEqual((msg['typ'], msg['to_call'], msg['to_bbs']), ('B', 'ALLE', 'DEU'))


class TestFit(_Base):
    def test_fits_all_languages_themes_wider_fonts(self):
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        bad = []
        try:
            with _bs3.wider_fonts(self.root):
                for theme in [t for t in THEMES if t in style.theme_names()]:
                    style.theme_use(theme)
                    for lang in sorted(LANG_IND.values()):
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            win = self.open()
                            bad += [dict(r, theme=theme, lang=lang) for r in guiCL_fit.fit_report(win)]
                            win.show('templates')       # other buttons
                            self.pump(win)
                            bad += [dict(r, theme=theme, lang=lang, folder='templates')
                                    for r in guiCL_fit.fit_report(win)]
                            win.show('partner:MD2BBS')  # queue columns and buttons
                            self.pump(win)
                            bad += [dict(r, theme=theme, lang=lang, folder='fwd_q')
                                    for r in guiCL_fit.fit_report(win)]
                            win.destroy_win()
        finally:
            style.theme_use(theme0)
        self.assertEqual(bad, [], bad[:5])

    def test_no_folder_name_cut(self):
        """ every tree row fits its column (screenshot 24.12.: 'Forward-Warteschlange (3' was cut), 11 languages,
            +10 % fonts """
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        cut = []
        with _bs3.wider_fonts(self.root):
            for lang in sorted(LANG_IND.values()):
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    win = self.open()
                    win.geometry('1280x720')
                    self.pump(win)
                    need, have = win.tree_need(), int(win._tree.column('#0', 'width'))
                    shown = win._tree.winfo_width()
                    if need > have or need > shown:
                        cut.append((lang, need, have, shown))
                    win.destroy_win()
        self.assertEqual(cut, [])

    def test_route_fits_with_a_long_chain(self):
        """ E8: the way of a mail with the longest chain shown (8 hops with times) stays inside its canvas at the
            two screen sizes, 11 languages, +10 % fonts; the head still fits """
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        lines = b''.join(b'R:261223/1%03dZ @:MD%dBBS.#NRW.DEU.EU $:1-MD9BBS\r' % (i, i % 10) for i in range(12, 0, -1))
        mail = dict(TestCompose.MAIL, header=b"Re: Treffen\r" + lines)
        bad = []
        with _bs3.wider_fonts(self.root):
            for geo in ('1280x720', '1536x810'):
                for lang in sorted(LANG_IND.values()):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        win = self.open()
                        win.geometry(geo)
                        self.pump(win)
                        win._list.selection_set(win._list.get_children()[0])
                        self.pump(win)
                        win._read_done(mail, None, dm.key_of(win._item, win.selected_rows()[0]))
                        self.pump(win)
                        self.assertEqual(len(win.routes[0]), 9)                     # 8 + own BBS
                        box = win._route.bbox('all')
                        if not box or box[0] < 0 or box[2] > win._route.winfo_width():
                            bad.append((geo, lang, box, win._route.winfo_width()))
                        bad += [dict(r, geo=geo, lang=lang) for r in guiCL_fit.fit_report(win)]
                        win.destroy_win()
        self.assertEqual(bad, [], bad[:5])


if __name__ == '__main__':
    unittest.main()

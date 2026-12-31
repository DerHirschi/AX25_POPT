"""PRIO 114 (user 28.12.): the message center's list - right click 'save mail' (a text file), 'save as template'
(DEV-BBS' bbs.template_save, as the compose window's button) and 'mark all as read' (bbs.msg_all_read, before only
on the folder in the tree). Remote GUI: its process has no BBS module, so the command table of the process does
not decide - the login's bbs.msg_list does. Over the facade stand-in of test_gui_msgcenter_port (Tk, xvfb).
Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

import bbs.bbs_ui_port_msg  # noqa: F401  (bbs.template_save)
from core.ui_port.queries import QUERIES
from gui.msgcenter import center_win as cw
from gui.msgcenter import folder_model as fm
from test_gui_msgcenter_port import REAL, PortClient

TEMPLATE = {'bbs.template_save': QUERIES['bbs.template_save']}


class _Client(PortClient):
    """ PortClient that also takes bbs.template_save (slow: its answer at deliver()) """
    def query(self, name, /, **a):
        if name != 'bbs.template_save':
            return super().query(name, **a)
        self.queries.append((name, a))
        job = next(self._jobs)
        self.waiting.append((job, name, a))
        return job

    def answer(self, name, a):
        if name == 'bbs.template_save':
            return {'mid': 41, 'sent': False, 'error': ''}
        return super().answer(name, a)


class _Win(unittest.TestCase):
    def setUp(self):
        import test_gui_msgcenter_window as tw
        self.tw = tw
        self.base = tw._Base('open')
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        reg = mock.patch.dict(QUERIES, dict(REAL, **TEMPLATE))
        reg.start()
        self.addCleanup(reg.stop)
        self.client = _Client(tw.FakeFacade(None))
        self.base.root_win.ui_client = self.client
        self.base.root_win.ui_collector = self.client.collector
        self.base.pump_hooks = [self.client.deliver]
        self.win = self.base.open()
        self.win.update()

    def menu(self, iid='0'):
        menu = getattr(self.win._list, '_popt_row_menu')
        return {label: enabled for kind, label, enabled, _p in menu.lines(iid) if kind != 'sep'}


class TestRowMenu(_Win):
    def test_entries_in_the_inbox(self):
        t = self.win._getTabStr
        with mock.patch.object(cw, 'remote', return_value=True):        # the command known by the login
            lines = self.menu()
        self.assertTrue(lines[t('mc_rm_save_file')])
        self.assertTrue(lines[t('mc_rm_save_template')])
        self.assertTrue(lines[t('mc_all_read')])                         # one new mail in the inbox

    def test_template_greyed_without_the_query(self):
        t = self.win._getTabStr
        with mock.patch.dict(QUERIES, {n: q for n, q in QUERIES.items() if n != 'bbs.template_save'}, clear=True):
            self.assertFalse(self.menu()[t('mc_rm_save_template')])

    def test_not_in_the_templates_and_all_read_only_on_incoming(self):
        t = self.win._getTabStr
        self.win._item = 'templates'
        lines = self.menu()
        self.assertNotIn(t('mc_rm_save_template'), lines)
        self.assertNotIn(t('mc_all_read'), lines)
        self.assertIn(t('mc_rm_save_file'), lines)


class TestSaveFile(_Win):
    def test_the_mail_as_text_file(self):
        with mock.patch('gui.guiMsgBoxes.save_file_dialog') as save:
            self.assertTrue(self.win.save_mail_file('0'))
            self.base.pump(self.win, until=lambda: save.called)
        text, parent = save.call_args[0]
        self.assertIs(parent, self.win)
        t = self.win._getTabStr
        self.assertIn(f"{t('mc_c_from')}: MD2ABC@MD2BBS", text)
        self.assertIn(f"{t('mc_c_subject')}: Treffen", text)
        self.assertIn(f"{t('mc_c_bid')}: 2_MD2BBS", text)
        self.assertIn('Samstag passt.', text)
        self.assertNotIn('\r', text)

    def test_unknown_row(self):
        self.assertFalse(self.win.save_mail_file('99'))

    def test_read_fails_status_says_why(self):
        self.client.fail = {'bbs.msg_read': 'limit 1..200'}
        with mock.patch('gui.guiMsgBoxes.save_file_dialog') as save:
            self.win.save_mail_file('0')
            self.base.pump(self.win, until=lambda: 'limit' in self.win._status.cget('text'))
        save.assert_not_called()


class TestSaveTemplate(_Win):
    def test_goes_out_as_template_save(self):
        self.assertTrue(self.win.save_as_template('0'))
        self.base.pump(self.win, until=lambda: any(n == 'bbs.template_save' for n, _a in self.client.queries))
        args = next(a for n, a in self.client.queries if n == 'bbs.template_save')
        self.assertEqual(args['mid'], 0)                                 # a new template, never an old one
        row = args['row']
        self.assertEqual(row['from_call'], 'MD1HST')                     # the own PMS call (bbs.compose_cfg)
        # a received PN goes back to its sender (DEV-BBS refuses a template without receiver)
        self.assertEqual((row['to_call'], row['to_bbs'], row['typ']), ('MD2ABC', 'MD2BBS', 'P'))
        self.assertEqual(row['subject'], 'Treffen')
        self.assertIn('Samstag passt.', row['msg'])
        # GCV-105: the save reads the tree again; the note stays beside its counts
        self.base.pump(self.win, until=lambda: self.win._status.cget('text').endswith(self.win._getTabStr(
            'mc_template_saved')))

    def test_refused_says_why(self):
        self.client.fail = {'bbs.template_save': 'from_call: not an own call'}
        self.win.save_as_template('0')
        self.base.pump(self.win, until=lambda: 'not an own call' in self.win._status.cget('text'))
        self.assertIn(self.win._getTabStr('mc_rm_template_failed'), self.win._status.cget('text'))

    def test_bulletin_keeps_its_address(self):
        mail = {'typ': 'B', 'from_call': 'MD2ABC', 'to_call': 'TECHNIK', 'to_bbs': 'DEU', 'subject': b'Antenne',
                'msg': b'Text\r\nzwei', 'enc': 'UTF-8'}
        row = cw.template_from_mail(mail, 'MD1HST')
        self.assertEqual((row['from_call'], row['to_call'], row['to_bbs'], row['typ']),
                         ('MD1HST', 'TECHNIK', 'DEU', 'B'))
        self.assertEqual((row['subject'], row['msg']), ('Antenne', 'Text\nzwei'))

    def test_pn_rows_pass_the_receiver_check_of_the_box(self):
        """ a PN template has a receiver: the own PN keeps its own, a received one gets its sender - the real
            write of DEV-BBS (BbsCenterWrite._base) takes both; without a receiver it says 'no receiver' """
        from bbs.bbs_center_write import BbsCenterWrite
        bbs = mock.MagicMock()
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': '#HH.DEU.EU'}
        write = BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1HST'])
        received = {'typ': 'P', 'from_call': 'MD2ABC', 'from_bbs': 'MD2BBS', 'to_call': 'MD1HST', 'to_bbs': '',
                    'subject': b'Treffen', 'msg': b'Text', 'enc': 'UTF-8'}
        own = dict(received, from_call='MD1HST', from_bbs='MD1BBS', to_call='MD5XYZ', to_bbs='MD5BBS')
        row = cw.template_from_mail(received, 'MD1HST', 'pms_in')
        self.assertEqual((row['to_call'], row['to_bbs']), ('MD2ABC', 'MD2BBS'))
        self.assertEqual(write._base(bbs, row)[1], '')
        row = cw.template_from_mail(own, 'MD1HST', 'sent')
        self.assertEqual((row['to_call'], row['to_bbs']), ('MD5XYZ', 'MD5BBS'))
        self.assertEqual(write._base(bbs, row)[1], '')
        row = cw.template_from_mail(dict(received, from_bbs=''), 'MD1HST', 'bbs_pn')
        self.assertEqual((row['to_call'], row['to_bbs']), ('MD2ABC', ''))
        self.assertEqual(write._base(bbs, dict(row, to_call=''))[1], 'no receiver')     # what it was before

    def test_templates_folder_refused(self):
        self.win._item = 'templates'
        self.assertFalse(self.win.save_as_template('0'))


class TestAllReadRemote(_Win):
    def test_remote_gui_without_the_bbs_module(self):
        """ the remote GUI's process: no bbs.msg_all_read in its own command table, the login has the box """
        from core.ui_port.commands import COMMANDS
        others = {n: c for n, c in COMMANDS.items() if n != 'bbs.msg_all_read'}
        with mock.patch.dict(COMMANDS, others, clear=True):
            self.assertFalse(self.win.can_all_read('pms_in'))           # local without the module: as before
            with mock.patch.object(cw, 'remote', return_value=True):
                self.assertTrue(self.win.can_all_read('pms_in'))
                self.win._port = False                                   # no bbs.msg_list for this login
                self.assertFalse(self.win.can_all_read('pms_in'))

    def test_from_the_list_menu(self):
        t = self.win._getTabStr
        menu = getattr(self.win._list, '_popt_row_menu')
        with mock.patch.object(cw, 'remote', return_value=True), \
                mock.patch('tkinter.messagebox.askyesno', return_value=True):
            entry = next(p for kind, label, _e, p in menu.lines('0') if label == t('mc_all_read'))
            callback, value = entry
            callback(value)
        self.assertEqual(self.client.calls[-1], ('bbs.msg_all_read', {'folder': fm.folder_of('pms_in')}))


if __name__ == '__main__':
    unittest.main()

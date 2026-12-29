"""PRIO 86 M5 (KOORDINATION>GUI-170): signatures of the message center.
- model (gui/msgcenter/signature_model, Tk-free): new / change / delete with the limits of cfg/pms_compose_cfg,
  default per own call and type, switching in a body without a second signature
- save and read again through the facade (cfg.set_many with the core's own command); no client: nothing written
- the dialog 'Signatures...' (list, editor, defaults, quote, save) and the menu 'Signature: <name>' of the
  compose window (needs a display, xvfb)
The main config is a copy per test (POPT_CFG._config patched), nothing is saved to disk. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import os
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg import pms_compose_cfg as pcc
from cfg.popt_config import POPT_CFG
from core.ui_port.client import UiClient
from core.ui_port.jobs import JobFailed
from gui.msgcenter import compose_model as cm
from gui.msgcenter import signature_model as sm
from log_assert import assert_no_logs
from tests.display_ok import display_ok

SIGS = {'sigs': [{'name': 'Funk', 'text': '73 de MD1HST\nOP Hans'},
                 {'name': 'Kurz', 'text': '73'}],
        'default': {'*': {'PN': 'Funk', 'BL': ''}, 'MD1HST': {'PN': 'Kurz', 'BL': 'Funk'}}}


def own_config(test):
    """ a copy of the main config for this test; request_save does nothing """
    patch = mock.patch.object(POPT_CFG, '_config', copy.deepcopy(POPT_CFG._config))
    patch.start()
    test.addCleanup(patch.stop)
    save = mock.patch.object(POPT_CFG, 'request_save', return_value=True)
    test.saves = save.start()
    test.addCleanup(save.stop)


class SetManyClient(UiClient):
    """ runs the core's own command cfg.set_many at once; the answer waits in owner.ui_collector.job_waiters """
    origin = 'local'
    role = 'admin'
    client_id = 'local1'

    def __init__(self):
        import core.ui_port  # noqa: F401  (registers every command)
        self.calls, self.results = [], {}

    def query(self, name, /, **args):
        raise AssertionError(name)

    def call(self, name, /, **args):
        from core.ui_port.commands import COMMANDS
        self.calls.append((name, args))
        cmd = COMMANDS[name]
        try:
            cmd.fnc(None, **cmd.check_args(args, 'local'))
            self.results[len(self.calls)] = (True, '')
        except JobFailed as ex:
            self.results[len(self.calls)] = (False, str(ex))
        return len(self.calls)

    def answer(self, owner):
        """ job_done of every job so far, as the collector would hand them out """
        for job, (ok, error) in sorted(self.results.items()):
            done = owner.ui_collector.job_waiters.pop(job, None)
            if done is not None:
                done(ok, error)
        self.results.clear()


class TestModel(unittest.TestCase):
    def test_new_change_delete(self):
        cfg, why = sm.add({}, ' Funk ', '73')
        self.assertEqual((why, sm.names(cfg)), ('', ['Funk']))
        self.assertEqual(sm.add(cfg, 'funk', 'x')[1], sm.R_TWICE)          # name without case
        self.assertEqual(sm.add(cfg, '  ', 'x')[1], sm.R_NAME)
        cfg = sm.set_default(cfg, '*', 'PN', 'Funk')
        cfg, why = sm.change(cfg, 'Funk', 'Radio', '73 de MD1HST')
        self.assertEqual(why, '')
        self.assertEqual(sm.text_of(cfg, 'radio'), '73 de MD1HST')
        self.assertEqual(sm.default_name(cfg, '*', 'PN'), 'Radio')         # the default follows the new name
        self.assertEqual(sm.change(cfg, 'Weg', 'X', '')[1], sm.R_GONE)
        cfg, _w = sm.add(cfg, 'Kurz', '73')
        self.assertEqual(sm.change(cfg, 'Kurz', 'RADIO', '')[1], sm.R_TWICE)
        cfg = sm.delete(cfg, 'Radio')
        self.assertEqual(sm.names(cfg), ['Kurz'])
        self.assertEqual(sm.default_name(cfg, '*', 'PN'), '')              # deleted: none

    def test_at_most_sig_max(self):
        cfg = {}
        for i in range(pcc.SIG_MAX):
            cfg, why = sm.add(cfg, f'S{i}', str(i))
            self.assertEqual(why, '')
        self.assertEqual(sm.add(cfg, 'one more', '')[1], sm.R_FULL)
        self.assertEqual(len(sm.names(cfg)), pcc.SIG_MAX)
        self.assertEqual(sm.change(cfg, 'S0', 'Neu', 'x')[1], '')          # a change is no new one

    def test_default_per_call_and_type(self):
        cfg = sm.norm(SIGS)
        self.assertEqual(pcc.default_signature(cfg, 'MD1HST', 'PN'), '73')
        self.assertEqual(pcc.default_signature(cfg, 'MD1HST-2', 'BL'), SIGS['sigs'][0]['text'])   # SSID: base call
        self.assertEqual(pcc.default_signature(cfg, 'MD2ABC', 'PN'), SIGS['sigs'][0]['text'])     # '*'
        self.assertEqual(pcc.default_signature(cfg, 'MD2ABC', 'BL'), '')
        cfg = sm.set_default(cfg, 'md1hst', 'PN', '')                       # '' = none, no fall back to '*'
        self.assertEqual(pcc.default_signature(cfg, 'MD1HST', 'PN'), '')
        self.assertEqual(sm.used_name(cfg, 'MD1HST', 'BL'), 'Funk')
        self.assertEqual(sm.rows(cfg, ['MD3ABC', 'MD1HST']), ['*', 'MD3ABC', 'MD1HST'])

    def test_switch_never_two_signatures(self):
        cfg = sm.norm(SIGS)
        body = sm.switch('Hallo Eva,\nbis Sonntag.\n', cfg, 'Funk')
        self.assertEqual(sm.name_in_body(cfg, body), 'Funk')
        body = sm.switch(body, cfg, 'Kurz')
        body = sm.switch(body, cfg, 'Kurz')
        self.assertEqual(body.count(cm.SIG_SEPARATOR), 1)
        self.assertEqual(body, 'Hallo Eva,\nbis Sonntag.\n\n-- \n73\n')
        self.assertEqual(sm.name_in_body(cfg, body), 'Kurz')
        body = sm.switch(body, cfg, '')
        self.assertEqual(body, 'Hallo Eva,\nbis Sonntag.\n')
        self.assertEqual(sm.name_in_body(cfg, body), '')
        self.assertEqual(sm.name_in_body(cfg, 'x\n-- \nfremd\n'), '')        # not one of the list


class TestSave(unittest.TestCase):
    def setUp(self):
        own_config(self)

    def read_back(self):
        from gui.msgcenter.center_win import quote_cfg, signature_cfg
        return signature_cfg(), quote_cfg()

    def test_roundtrip_through_the_facade(self):
        from gui.guiMain.ui_access import cfg_area_version, cfg_areas_set
        client = SetManyClient()
        owner = SimpleNamespace(ui_client=client, ui_collector=SimpleNamespace(job_waiters={}))
        bases = {k: cfg_area_version(owner, k) for k in (pcc.SIG_KEY, pcc.QUOTE_KEY)}
        answers = []
        quote = {'on': False, 'max_lines': 7, 'cut_old': False}
        job = cfg_areas_set(owner, {pcc.SIG_KEY: SIGS, pcc.QUOTE_KEY: quote},
                            lambda ok, err: answers.append((ok, err)), bases=bases)
        self.assertGreater(job, 0)
        self.assertEqual(client.calls[0][0], 'cfg.set_many')
        self.assertEqual({i['area']: i['base_version'] for i in client.calls[0][1]['items']}, bases)
        client.answer(owner)
        self.assertEqual(answers, [(True, '')])
        self.assertEqual(self.read_back(), (sm.norm(SIGS), quote))
        self.saves.assert_called()
        # a second window with the old versions: refused, nothing overwritten
        job = cfg_areas_set(owner, {pcc.SIG_KEY: {'sigs': [], 'default': {}}}, lambda ok, err: answers.append(
            (ok, err)), bases=bases)
        client.answer(owner)
        self.assertFalse(answers[-1][0])
        self.assertTrue(answers[-1][1].startswith('StaleVersion'), answers[-1])
        self.assertEqual(self.read_back()[0], sm.norm(SIGS))

    def test_without_client_nothing_is_written(self):
        """ the GUI never writes the core config itself: without a client the save is refused at once """
        from gui.guiMain.ui_access import cfg_areas_set
        before = self.read_back()
        answers = []
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(cfg_areas_set(SimpleNamespace(), {pcc.SIG_KEY: sm.norm(SIGS)},
                                           lambda ok, err: answers.append((ok, err))), 0)
        self.assertEqual(answers, [(False, '')])
        self.assertEqual(self.read_back(), before)
        self.saves.assert_not_called()


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        import test_bbs_settings_bs3 as _bs3
        own_config(self)
        POPT_CFG.set_CFG_by_key(pcc.SIG_KEY, copy.deepcopy(SIGS))
        POPT_CFG.set_CFG_by_key(pcc.QUOTE_KEY, {'on': True, 'max_lines': 20, 'cut_old': True})
        self.root = _bs3._tk_root()
        self.addCleanup(self.root.destroy)
        self.client = SetManyClient()
        self.manager = SimpleNamespace(signature_win=None, open_window=mock.Mock())
        self.root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                        toplevel_manager=self.manager, text_size=10, ui_client=self.client,
                                        ui_collector=SimpleNamespace(job_waiters={}))

    def open(self, **kw):
        from gui.msgcenter.signature_win import SignatureWin
        with mock.patch('gui.msgcenter.signature_win.own_station_calls', return_value=['MD1HST', 'MD3ABC']):
            win = SignatureWin(self.root_win, **kw)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        win.update()
        return win

    def test_edit_defaults_and_save(self):
        saved = []
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            win = self.open(on_saved=lambda: saved.append(1))
        self.assertIs(self.manager.signature_win, win)
        self.assertEqual([win._tree.set(i, 'name') for i in win._tree.get_children()], ['Funk', 'Kurz'])
        self.assertEqual(win._tree.set(win._tree.get_children()[0], 'text'), '73 de MD1HST')   # first line
        # new: a name twice is refused with the reason, nothing changes
        win._name_var.set('kurz')
        win._add()
        self.assertEqual(win._state.cget('text'), win._getTabStr('mc_sig_err_twice'))
        win._name_var.set('Contest')
        win._text.delete('1.0', 'end')
        win._text.insert('1.0', '5NN MD1HST')
        win._add()
        self.assertEqual(win.selected_name(), 'Contest')
        # change the chosen one
        win._tree.selection_set(win._tree.get_children()[1])
        win.update()
        self.assertEqual(win._name_var.get(), 'Kurz')
        win._text.delete('1.0', 'end')
        win._text.insert('1.0', '73!')
        win._change()
        self.assertEqual(sm.text_of(win._sig, 'Kurz'), '73!')
        # delete: a default that named it becomes none
        win._tree.selection_set(win._tree.get_children()[0])
        win.update()
        win._delete()
        self.assertEqual(sm.names(win._sig), ['Kurz', 'Contest'])
        # defaults: '*' first, then the own calls
        self.assertEqual(list(win._call_box.cget('values')), [win._all, 'MD1HST', 'MD3ABC'])
        self.assertEqual(win._type_vars['PN'].get(), win._none)               # '*' PN was 'Funk', deleted
        win._call_var.set('MD3ABC')
        win._show_defaults()
        win._type_vars['BL'].set('Contest')
        win._default_chosen('BL')
        win._quote_on.set(False)
        win._max_lines.set('abc')                                              # not a number: factory value
        win.save()
        self.assertEqual(str(win._save_btn.cget('state')), 'disabled')         # one save at a time
        self.client.answer(self.root_win)
        self.assertEqual(win._state.cget('text'), win._getTabStr('mc_sig_saved'))
        self.assertEqual(saved, [1])
        from gui.msgcenter.center_win import quote_cfg, signature_cfg
        self.assertEqual(signature_cfg(), sm.norm(win._sig))
        self.assertEqual(pcc.default_signature(signature_cfg(), 'MD3ABC', 'BL'), '5NN MD1HST')
        self.assertEqual(quote_cfg(), {'on': False, 'max_lines': 20, 'cut_old': True})
        # saved twice from the same window: the window's versions follow its own save
        win.save()
        self.client.answer(self.root_win)
        self.assertEqual(win._state.cget('text'), win._getTabStr('mc_sig_saved'))

    def test_stale_save_says_so(self):
        win = self.open()
        POPT_CFG.set_area(pcc.SIG_KEY, {'sigs': [], 'default': {}}, POPT_CFG.versions.get(pcc.SIG_KEY))
        win.save()
        self.client.answer(self.root_win)
        self.assertEqual(win._state.cget('text'), win._getTabStr('mc_sig_stale'))

    def test_help_page_in_every_language(self):
        from cfg.constant import LANG_IND
        from gui.msgcenter.signature_win import help_text
        texts = {lang: help_text(lang) for lang in LANG_IND.values()}
        self.assertTrue(all(len(t) > 300 for t in texts.values()), texts)
        self.assertEqual(len(set(texts.values())), len(texts))                 # each its own language

    def test_compose_menu_switches_the_signature(self):
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        bbs = mock.Mock(spec=['get_pms_cfg'])
        bbs.get_pms_cfg.return_value = {'user': 'MD1HST', 'regio': '#HH.DEU.EU', 'home_bbs': []}
        parent = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default', text_size=10,
                                 get_popt_handler=lambda: SimpleNamespace(get_bbs=lambda: bbs),
                                 toplevel_manager=SimpleNamespace(newPMS_MSG_win=None, open_window=mock.Mock()))
        win = BBS_newMSG(parent, {'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC',
                                  'to_bbs': 'MD2BBS', 'subject': 'Runde', 'msg': 'Hallo\n\n-- \n73\n'})
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.update()
        label = lambda: win._menubar.entrycget(win._sig_index, 'label')    # noqa: E731
        self.assertEqual(label(), win._getTabStr('mc_sig_menu').format('Kurz') + ' ▾')
        win._fill_sig_menu()
        menu = win._sig_menu
        self.assertEqual([menu.entrycget(i, 'label') for i in range(3)],
                         [win._getTabStr('mc_sig_none'), 'Funk', 'Kurz'])
        menu.invoke(menu.index(win._getTabStr('mc_sig_open')))
        parent.toplevel_manager.open_window.assert_called_once_with('pms_signatures')
        # GUI-210 (c): the signature the draft came with left the text; the choice changes only the grey preview
        self.assertEqual(win._text.get('1.0', 'end-1c'), 'Hallo\n')
        menu.invoke(1)                                                        # 'Funk'
        menu.invoke(1)
        self.assertEqual(win._text.get('1.0', 'end-1c'), 'Hallo\n')
        self.assertTrue(win._footer_lbl.cget('text').startswith('-- \n73 de MD1HST\nOP Hans'))
        self.assertEqual(label(), win._getTabStr('mc_sig_menu').format('Funk') + ' ▾')
        win.choose_signature('')
        self.assertEqual(win._text.get('1.0', 'end-1c'), 'Hallo\n')
        self.assertNotIn('73', win._footer_lbl.cget('text'))
        self.assertEqual(label(), win._getTabStr('mc_sig_menu').format(win._getTabStr('mc_sig_none')) + ' ▾')


if __name__ == '__main__':
    unittest.main()

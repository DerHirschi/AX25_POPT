"""
PRIO 104 K1b: settings sub tab PRP > Console (gui/settings/prp_shell_section.py) with a fake facade proxy - the
warning before switching on, the calls, the key buttons (shown once, pasted S29), a remote GUI without access,
the PRP tab save keeps the core's console values, texts in all languages. Needs DISPLAY (xvfb).
"""
import tkinter as tk
import unittest

from cfg.string_tab import STR_TABLE
from gui.settings import prp_shell_section as ps
from prp.prp_shell import keys

KEY = bytes(range(0x50, 0x60))
OWN, ADMIN = 'MD2XYZ', 'MD1ABC-2'
TEXT_KEYS = ('prp_sh_tab', 'prp_sh_title', 'prp_sh_enabled', 'prp_sh_hint', 'prp_sh_calls', 'prp_sh_admin',
             'prp_sh_warn_linux', 'prp_sh_warn_root', 'prp_sh_warn_sudo', 'prp_sh_warn_groups', 'prp_sh_warn_check',
             'prp_sh_warn_nocalls', 'prp_sh_warn_pw', 'prp_sh_warn_macos', 'prp_sh_root_ok', 'prp_sh_transcript',
             'prp_sh_apply', 'prp_sh_ask_on', 'prp_sh_saved', 'prp_sh_core_only', 'prp_sh_err', 'prp_sh_keys',
             'prp_sh_own', 'prp_sh_call', 'prp_sh_key_new', 'prp_sh_key_new_hint', 'prp_sh_key_paste',
             'prp_sh_key_set', 'prp_sh_key_remove', 'prp_sh_key_saved', 'prp_sh_removed', 'prp_sh_err_key',
             'prp_sh_err_call', 'prp_sh_check', 'prp_sh_no_warn', 'prp_sh_brake', 'prp_sh_brake_none',
             'prp_sh_brake_all', 'prp_sh_brake_lift', 'prp_sh_brake_tip', 'prp_sh_setup', 'prp_sh_quick',
             'prp_sh_limits', 'prp_sh_idle_short', 'prp_sh_session_short', 'prp_sh_out_short', 'prp_sh_rate_short',
             'prp_sh_idle_min', 'prp_sh_session_h', 'prp_sh_out_kb', 'prp_sh_rate_pct')
LIMITS0 = {'admin_shell_idle_min': 60, 'admin_shell_session_h': 8, 'admin_shell_out_kb': 16, 'admin_shell_rate_pct': 30}
LIMIT_ARGS0 = {'idle_min': 60, 'session_h': 8, 'out_kb': 16, 'rate_pct': 30}


def get(key):
    return STR_TABLE[key][1]


class FakeProxy:
    def __init__(self, state=None, fail=None):
        self.st = dict(state or {'on': False, 'calls': [], 'root_ok': False, 'transcript': False,
                                 'warnings': [], 'pairs': [], 'usable': True, 'limits': dict(LIMITS0)})
        self.fail = fail
        self.sent = []
        self.answer = (True, '', {})

    def state(self):
        if self.fail:
            raise RuntimeError(self.fail)
        return dict(self.st)

    def send(self, name, done, **args):
        self.sent.append((name, dict(args)))
        ok, error, result = self.answer
        if ok and name == 'prp.shell_set':
            self.st.update({k: v for k, v in args.items() if k in ('on', 'calls', 'root_ok', 'transcript')})
        done(ok, error, result)


class TkFreeTest(unittest.TestCase):
    def test_texts_all_languages(self):
        for key in TEXT_KEYS:
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)
            self.assertEqual({t.count('{}') for t in texts}, {texts[0].count('{}')}, key)

    def test_parse_calls(self):
        self.assertEqual(ps.parse_calls('md1abc-2, MD3QQQ;MD1ABC-2'), (['MD1ABC-2', 'MD3QQQ'], None))
        self.assertEqual(ps.parse_calls('MD1ABC, *'), (None, '*'))
        self.assertEqual(ps.parse_calls('all'), (None, 'ALL'))
        self.assertEqual(ps.parse_calls(''), ([], None))

    def test_brake_text(self):
        self.assertEqual(ps.brake_text(get, []), get('prp_sh_brake_none'))
        text = ps.brake_text(get, [['MD1ABC', 1790], ['all', 30]])
        self.assertIn('MD1ABC (30 min)', text)
        self.assertIn(get('prp_sh_brake_all') + ' (1 min)', text)

    def test_on_question(self):
        text = ps.on_question(get, {'warnings': [['prp_sh_warn_macos', '']]}, [])
        self.assertTrue(text.startswith(get('prp_sh_ask_on')))
        self.assertIn(get('prp_sh_warn_macos'), text)
        self.assertIn(get('prp_sh_warn_nocalls'), text)

    def test_warning_texts(self):
        out = ps.warning_texts(get, {'on': True, 'calls': [], 'warnings': [['prp_sh_warn_groups', 'docker'],
                                                                            ['prp_sh_warn_macos', '']]})
        self.assertIn('docker', out[0])
        self.assertEqual(out[1], get('prp_sh_warn_macos'))
        self.assertEqual(out[2], get('prp_sh_warn_nocalls'))


class SectionTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.asked = []
        self.yes = True

    def make(self, proxy):
        self.proxy = proxy
        self.sec = ps.PRPShellSection(self.root, get, own_calls=[OWN], proxy=proxy,
                                      ask=lambda t, text: self.asked.append(text) or self.yes)
        return self.sec

    def test_switch_on_asks_first(self):
        sec = self.make(FakeProxy())
        sec.on_var.set(True)
        sec.calls_var.set('md1abc-2')
        self.yes = False
        self.assertFalse(sec.apply())
        self.assertEqual(self.proxy.sent, [])
        self.assertFalse(sec.on_var.get())
        self.assertIn(get('prp_sh_ask_on'), self.asked[0])
        self.yes = True
        sec.on_var.set(True)
        self.assertTrue(sec.apply())
        self.assertEqual(self.proxy.sent[-1], ('prp.shell_set', dict({'on': True, 'calls': ['MD1ABC-2'],
                                                                      'root_ok': False, 'transcript': False},
                                                                     **LIMIT_ARGS0)))
        self.assertEqual(sec.msg.cget('text'), get('prp_sh_saved'))
        n = len(self.asked)
        sec.calls_var.set('MD1ABC-2, MD3QQQ')
        sec.apply()                                     # already on: no second question
        self.assertEqual(len(self.asked), n)

    def test_bad_calls_nothing_sent(self):
        sec = self.make(FakeProxy())
        sec.calls_var.set('MD1ABC, all')
        self.assertFalse(sec.apply())
        self.assertEqual(self.proxy.sent, [])

    def test_remote_gui_no_access(self):
        sec = self.make(FakeProxy(fail="prp.shell_state: only at the core's computer"))
        self.assertEqual(sec.msg.cget('text'), get('prp_sh_core_only'))
        self.assertTrue(all(w.instate(['disabled']) for w in sec._inputs))
        cfg = {'admin_shell': False, 'x': 1}
        sec.keep_into(cfg)
        self.assertEqual(cfg, {'admin_shell': False, 'x': 1})

    def test_keep_into_takes_the_core(self):
        proxy = FakeProxy()
        sec = self.make(proxy)
        proxy.st.update(on=False, calls=['MD1ABC-2'])           # switched off meanwhile (the tab copy says on)
        proxy.st['limits'] = dict(LIMITS0, admin_shell_rate_pct=10)    # lowered at the core meanwhile
        cfg = {'admin_shell': True, 'admin_shell_calls': [], 'handshake_always': True, 'admin_shell_rate_pct': 50}
        sec.keep_into(cfg)
        self.assertEqual(cfg, dict({'admin_shell': False, 'admin_shell_calls': ['MD1ABC-2'],
                                    'admin_shell_root_ok': False, 'admin_shell_transcript': False,
                                    'handshake_always': True}, **dict(LIMITS0, admin_shell_rate_pct=10)))

    def test_limits_row(self):
        """ KOORDINATION D5 (R72): the four limits shown from the core, sent with Apply; out of range nothing sent """
        proxy = FakeProxy()
        proxy.st['limits'] = dict(LIMITS0, admin_shell_idle_min=120)
        sec = self.make(proxy)
        self.assertEqual({k: v.get() for k, v in sec.limit_vars.items()},
                         {k: str(v) for k, v in dict(LIMITS0, admin_shell_idle_min=120).items()})
        sec.limit_vars['admin_shell_rate_pct'].set('15')
        self.assertTrue(sec.apply())
        self.assertEqual({k: self.proxy.sent[-1][1][k] for k in LIMIT_ARGS0},
                         dict(LIMIT_ARGS0, idle_min=120, rate_pct=15))
        for key, text in (('admin_shell_rate_pct', '51'), ('admin_shell_idle_min', '9'), ('admin_shell_out_kb', 'x'),
                          ('admin_shell_session_h', '')):
            with self.subTest(key=key, text=text):
                self.proxy.sent.clear()
                sec.refresh()
                sec.limit_vars[key].set(text)
                self.assertFalse(sec.apply())
                self.assertEqual(self.proxy.sent, [])
                self.assertIn('\u2013', sec.msg.cget('text'))      # the range is named
        self.assertEqual(ps.read_limits(get, {k: str(v) for k, v in LIMITS0.items()}), (LIMIT_ARGS0, None))

    def test_new_key_shown_once(self):
        sec = self.make(FakeProxy())
        texts = keys.key_texts(KEY)
        self.proxy.answer = (True, '', texts)
        sec.own_var.set(OWN)
        sec.peer_var.set(ADMIN.lower())
        self.assertTrue(sec.new_key())
        self.assertEqual(self.proxy.sent[-1], ('prp.shell_key_new', {'own': OWN, 'peer': ADMIN}))
        self.assertIn(texts['hex'], sec.shown_var.get())
        self.proxy.st['pairs'] = [[ADMIN, OWN]]
        sec.refresh()
        sec.own_var.set('')
        sec.peer_var.set('')
        sec.tree.selection_set(sec.tree.get_children()[0])
        sec.update()                    # R72 gap audit: the click itself fills own and peer (<<TreeviewSelect>>)
        self.assertEqual(sec.shown_var.get(), '')
        self.assertEqual((sec.own_var.get(), sec.peer_var.get()), (OWN, ADMIN))

    def test_paste_s29(self):
        sec = self.make(FakeProxy())
        sec.own_var.set(OWN)
        sec.peer_var.set(ADMIN)
        sec.paste_var.set(KEY.hex()[:31])
        self.assertFalse(sec.save_pasted())
        self.assertEqual(self.proxy.sent, [])
        self.assertEqual(sec.key_msg.cget('text'), get('prp_sh_err_key'))
        sec.paste_var.set(keys.key_texts(KEY)['b32'])
        self.assertTrue(sec.save_pasted())
        self.assertEqual(self.proxy.sent[-1][0], 'prp.shell_key_set')
        self.assertEqual(sec.paste_var.get(), '')

    def test_same_call_refused(self):
        sec = self.make(FakeProxy())
        sec.own_var.set(OWN)
        sec.peer_var.set(OWN)
        self.assertFalse(sec.new_key())
        self.assertFalse(sec.remove_key())
        self.assertEqual(self.proxy.sent, [])

    def test_lift_brake(self):
        proxy = FakeProxy(dict(FakeProxy().st, brake=[['MD1ABC', 600]]))
        sec = self.make(proxy)
        self.assertIn('MD1ABC', sec.brake_label.cget('text'))
        proxy.st['brake'] = []
        sec.lift_brake()
        self.assertEqual(proxy.sent[-1], ('prp.shell_brake_lift', {}))
        self.assertEqual(sec.brake_label.cget('text'), get('prp_sh_brake_none'))

    def test_error_answer_shown(self):
        sec = self.make(FakeProxy())
        self.proxy.answer = (False, "only at the core's computer", {})
        sec.own_var.set(OWN)
        sec.peer_var.set(ADMIN)
        sec.remove_key()
        self.assertEqual(sec.key_msg.cget('text'), get('prp_sh_core_only'))


class TabRowTest(unittest.TestCase):
    """ N189: the switch beside RUN_COMMAND in the existing PRP options - warning first, at once to the core """
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def make(self, proxy):
        from unittest import mock
        from gui.settings import guiPRPSettings
        with mock.patch.object(guiPRPSettings, 'ShellProxy', lambda _w: proxy), \
                mock.patch.object(guiPRPSettings, 'UiKeyProxy', lambda _w: mock.Mock(pairs=lambda: [], usable=True)):
            tab = guiPRPSettings.PRPSettings(self.root)
        self.asked, self.said, self.yes = [], [], True
        tab._shell_ask = lambda title, text: self.asked.append(text) or self.yes
        tab._shell_say = lambda title, text: self.said.append(text)
        return tab

    def test_no_sub_tab_and_switch_on_asks(self):
        proxy = FakeProxy()
        tab = self.make(proxy)
        self.assertEqual(len(tab.pages.tabs()), 2)
        self.assertFalse(tab._shell_on_var.get())
        tab._shell_on_var.set(True)
        self.yes = False
        self.assertFalse(tab._shell_toggled())
        self.assertEqual(proxy.sent, [])
        self.assertFalse(tab._shell_on_var.get())               # back to the core's state
        self.assertIn(get('prp_sh_ask_on'), self.asked[0])
        self.yes = True
        tab._shell_on_var.set(True)
        self.assertTrue(tab._shell_toggled())
        self.assertEqual(proxy.sent[-1], ('prp.shell_set', {'on': True}))
        self.assertTrue(tab._shell_on_var.get())

    def test_switch_off_without_question(self):
        proxy = FakeProxy(dict(FakeProxy().st, on=True, calls=['MD1ABC-2']))
        tab = self.make(proxy)
        self.assertTrue(tab._shell_on_var.get())
        tab._shell_on_var.set(False)
        tab._shell_toggled()
        self.assertEqual(self.asked, [])
        self.assertEqual(proxy.sent[-1], ('prp.shell_set', {'on': False}))

    def test_refused_answer_shows_and_resets(self):
        proxy = FakeProxy()
        proxy.answer = (False, "only at the core's computer", {})
        tab = self.make(proxy)
        tab._shell_on_var.set(True)
        tab._shell_toggled()
        self.assertTrue(self.said)
        self.assertFalse(tab._shell_on_var.get())

    def test_remote_gui_greyed_out(self):
        tab = self.make(FakeProxy(fail="only at the core's computer"))
        self.assertTrue(tab._shell_check.instate(['disabled']))


if __name__ == '__main__':
    unittest.main()

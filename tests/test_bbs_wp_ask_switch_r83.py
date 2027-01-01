"""
R83 P120 F5 (KOORDINATION>BBS-591, bbs_netx.md 3.11.2): the box key wp_ask - WP queries at all, kept and new off,
read fail closed. Off: the buttons Start / Restart are refused over the facade, the cron starts no automatic run and
sends no request PN (a running run waits), End the run stays; on: as before. An import never switches it on. The
GUI parts: the box keys dialog has the row, the WP panel locks Start / Restart with the hint, the NETX dialog greys
the automatic query. Every point with its counter test. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import shutil
import tempfile
import tkinter as tk
import unittest
from unittest import mock

from bbs import bbs_wp_link as link
from tests.test_bbs_wp_link_t4 import Base, FakeBBS, NOW, P1


class Core(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix='popt_wpsw_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def box(self, ask):
        return FakeBBS(data_dir=self.dir, ask=ask)

    def test_fail_closed_reading(self):
        for value, on in ((True, True), (False, False), (None, False), ('yes', False), (1, False)):
            with self.subTest(value=value):
                bbs = self.box(value)
                self.assertIs(link.ask_on(bbs), on)
        broken = self.box(True)
        broken._pms_cfg = None
        self.assertFalse(link.ask_on(broken))

    def test_default_off_in_compat(self):
        from bbs.bbs_cfg_compat import NEW_KEYS, new_key
        self.assertEqual((NEW_KEYS['wp_ask']['old'], NEW_KEYS['wp_ask']['factory']), (False, False))
        self.assertIs(new_key({}, 'wp_ask'), False)

    def test_buttons_refused_while_off_cancel_stays(self):
        bbs = self.box(False)
        with self.assertRaises(link.AskRefused) as got:
            link.button_start(bbs, P1, [])
        self.assertIn('wp_ask', str(got.exception))
        with self.assertRaises(link.AskRefused):
            link.button_restart(bbs, P1)
        self.assertIsNone(link.get_ask(bbs).state(P1))                          # nothing started
        self.assertEqual(self.sec.audits, [])                                    # refused before the audit line
        link.button_cancel(bbs, P1)                                              # stopping is never refused
        on = self.box(True)
        self.assertTrue(link.button_start(on, P1, []))                           # counter: on, it starts

    def test_cron_sends_nothing_while_off_and_goes_on_after(self):
        bbs = self.box(True)
        bbs._fwd_cfg[P1]['wp_ask_auto'] = True
        bbs.sid.get.return_value = {'software': 'FBB', 'version': '7.0.15'}
        self.assertTrue(link.button_start(bbs, P1, ['MD5USR']))
        bbs._pms_cfg['wp_ask'] = False
        self.assertEqual(link.ask_task(bbs, NOW), 0)
        self.assertEqual(bbs.queued, [])                                          # no request PN
        self.assertIsNotNone(link.get_ask(bbs).state(P1))                        # the run waits
        bbs._pms_cfg['wp_ask'] = True
        self.assertEqual(link.ask_task(bbs, NOW + 61), 1)                       # counter: on again, it goes on
        self.assertEqual(len(bbs.queued), 1)

    def test_no_automatic_start_while_off(self):
        bbs = self.box(False)
        bbs._fwd_cfg[P1]['wp_ask_auto'] = True
        bbs.sid.get.return_value = {'software': 'FBB', 'version': '7.0.15'}
        self.assertEqual(link.ask_task(bbs, NOW), 0)
        self.assertIsNone(link.get_ask(bbs).state(P1))

    def test_facade_refusal_is_a_job_failure(self):
        import bbs.bbs_ui_port  # noqa: F401  (registers the names)
        from core.ui_port.commands import COMMANDS
        from core.ui_port.jobs import JobFailed
        core = mock.Mock()
        core.get_bbs.return_value = self.box(False)
        cmd = COMMANDS['bbs.wp_ask_start']
        with self.assertRaises(JobFailed) as got:
            cmd.fnc(core, **cmd.check_args({'partner': P1, 'calls': []}))
        self.assertIn('switched off', str(got.exception))


class Import(unittest.TestCase):
    def test_an_import_never_switches_it_on(self):
        from cfg import cfg_transfer
        self.assertIn(('wp_ask',), cfg_transfer.IMPORT_NEVER_SWITCHED_ON['bbs_main'])


class Models(unittest.TestCase):
    def test_box_keys_dialog_has_the_row(self):
        from gui.bbs_gui.bbs_settings import box_keys_model as bm
        self.assertIn('wp_ask', dict(bm.GROUPS)['bbs_bk_grp_wp'])
        from cfg.string_tab_netx_auto import STR_TABLE_NETX_AUTO
        for key in (bm.label_key('wp_ask'), bm.tip_key('wp_ask')):
            self.assertEqual(len(STR_TABLE_NETX_AUTO[key]), 11)
            self.assertTrue(all(STR_TABLE_NETX_AUTO[key]))
        cfg = {}
        self.assertEqual(bm.apply_form(cfg, dict(bm.form_from_cfg(cfg), wp_ask=True)), ['wp_ask'])
        self.assertIs(cfg['wp_ask'], True)

    def test_wp_rows_of_netx_state(self):
        from fnc.str_fnc import get_strTab
        from gui.bbs_gui.bbs_window import model as bm
        tr = lambda k: get_strTab(k, 1)     # noqa: E731
        state = {'partners': [{'call': 'MD2BBS', 'popt': False, 'wp': {'out': 'on', 'interval': 'weekly',
                                                                        'last': 1_800_000_000, 'rx': 0,
                                                                        'ask_auto': True}},
                              {'call': 'MD3BBS', 'popt': True, 'wp': {'out': 'off'}},
                              {'call': ''}, 'md9bad']}
        rows = bm.wp_rows(state, tr)
        self.assertEqual([r[0] for r in rows], ['MD2BBS', 'MD3BBS'])
        values = rows[0][1]
        self.assertEqual((values[1], values[3], values[5], values[6]), ('FBB', 'weekly', '', '✓'))
        self.assertTrue(values[4])                                               # the time of the last WP mail
        self.assertEqual((rows[1][1][1], rows[1][1][6], rows[1][2]), ('PoPT', '–', ('off',)))
        self.assertEqual(bm.wp_rows(None, tr), [])


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class Panel(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.answers = {'bbs.wp_ask_state': {}, 'bbs.netx_state': {'box': {'wp_ask': False}, 'partners': []}}
        self.calls = []
        from gui.guiMain import ui_access

        def query_async(_o, name, done, /, **_a):
            value = self.answers.get(name)
            done(value is not None, '', value)
            return 3
        for patch in (mock.patch.object(ui_access, 'core_query_async', query_async),
                      mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: True),
                      mock.patch.object(ui_access, 'core_call_result_try',
                                        lambda *a, **k: self.calls.append(a[1]) or (1, '')),
                      mock.patch.object(ui_access, 'core_query_cancel', lambda *_a: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_start_restart_grey_with_the_hint_while_off(self):
        from gui.bbs_gui.guiBBS_wp_ask import WpAskEmbed
        seen = []
        panel = WpAskEmbed(self.root, self.root, partners=lambda: ['MD2BBS'], lang=1, on_netx=seen.append)
        self.assertEqual(panel.switch_on, None)                                  # not known yet: locked
        self.assertTrue(panel.buttons['start'].instate(['disabled']))
        panel.ask_state()
        self.assertIs(panel.switch_on, False)
        self.assertTrue(panel.buttons['start'].instate(['disabled']))
        self.assertTrue(panel.buttons['restart'].instate(['disabled']))
        self.assertFalse(panel.buttons['cancel'].instate(['disabled']))          # stopping stays
        self.assertIn('off', panel.off_label.cget('text'))
        self.assertFalse(panel.send('start'))
        self.assertEqual(self.calls, [])                                          # nothing sent
        self.assertEqual(len(seen), 1)                                            # the host gets netx_state
        self.answers['bbs.netx_state'] = {'box': {'wp_ask': True}, 'partners': []}
        panel.ask_state()
        self.assertFalse(panel.buttons['start'].instate(['disabled']))           # counter: on
        self.assertEqual(panel.off_label.cget('text'), '')
        self.assertTrue(panel.send('start'))
        self.assertEqual(self.calls, ['bbs.wp_ask_start'])
        self.assertFalse(panel.busy())
        panel.close()

    def test_a_string_is_not_on(self):
        from gui.bbs_gui.guiBBS_wp_ask import WpAskEmbed
        self.answers['bbs.netx_state'] = {'box': {'wp_ask': 'yes'}}
        panel = WpAskEmbed(self.root, self.root, lang=1)
        panel.ask_state()
        self.assertIs(panel.switch_on, False)
        panel.close()


if __name__ == '__main__':
    unittest.main()

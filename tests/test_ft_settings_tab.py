import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""S6: settings tab "File transfer" - Tk-free model (gui/settings/ft_model.py) and the tab itself."""
import os
import tempfile
import tkinter as tk
import unittest
from unittest import mock

from cfg.ft_cfg import RANGES, getNew_ft_cfg
from gui.settings import ft_model as fm


class TestModel(unittest.TestCase):
    def setUp(self):
        self.cfg = getNew_ft_cfg()
        self.form = fm.form_from_cfg(self.cfg, {'ft_log': False})

    def test_every_key_has_a_field_and_text(self):
        from cfg.string_tab_ft import STR_TABLE_FT
        keys = fm.shown_keys()
        self.assertEqual(keys - {fm.LOG_KEY}, set(self.cfg) - fm.CONFIG_ONLY - fm.PACSAT_TAB)
        self.assertFalse(fm.CONFIG_ONLY & fm.PACSAT_TAB)
        from gui.ft import ft_pacsat_view
        self.assertEqual({key for key, _kind, _unit in ft_pacsat_view.LIMITS}, set(fm.PACSAT_TAB),
                         'every PACSAT limit not on this page is in the PACSAT tab (R72)')
        self.assertTrue(set(k for k, t, _e in fm.fields() if t == 'int') <= set(RANGES))
        for key in keys:
            self.assertIn(fm.label_key(key), STR_TABLE_FT)
        for key, prefix in fm.CHOICE_TEXT.items():
            for value in dict((k, e) for k, _t, e in fm.fields())[key]:
                self.assertIn(prefix + value, STR_TABLE_FT)

    def test_unchanged_form(self):
        new, log_on, errors = fm.collect(self.form, self.cfg, {'ft_log': False})
        self.assertEqual((new, log_on, errors), (self.cfg, False, []))
        self.assertFalse(fm.has_changes(self.form, self.cfg, {'ft_log': False}))

    def test_values_and_limits(self):
        self.form.update(rx_ask_timeout_s='120', history_max='9', rx_max_size_kb='x',
                         rx_allow_calls='md1abc-7, MD2XYZ md1abc', rx_policy='known', ft_log=True)
        new, log_on, errors = fm.collect(self.form, self.cfg, {})
        self.assertEqual(sorted((f, k) for f, k, _a in errors), [('history_max', 'ft_err_range'),
                                                                 ('rx_max_size_kb', 'ft_err_int')])
        range_err = next(e for e in errors if e[0] == 'history_max')
        self.assertEqual(range_err[2][1:], RANGES['history_max'])
        self.assertEqual((new['rx_ask_timeout_s'], new['rx_allow_calls'], new['rx_policy'], log_on),
                         (120, ['MD1ABC', 'MD2XYZ'], 'known', True))
        self.assertTrue(fm.has_changes(self.form, self.cfg, {}))

    def test_bad_call_and_choice(self):
        self.form.update(rx_deny_calls='MD1ABC, 12345678', bin_tx_ok_line='bogus')
        new, _log, errors = fm.collect(self.form, self.cfg, {})
        self.assertEqual([(f, k) for f, k, _a in errors], [('rx_deny_calls', 'ft_err_call')])
        self.assertEqual(new['bin_tx_ok_line'], self.cfg['bin_tx_ok_line'])

    def test_rx_dir_not_in_file_area(self):
        from ax25.ax25_ft.share_area import SHARE_ROOT
        from ax25.ax25_ft.share_upload import UPLOAD_ROOT
        for bad in (SHARE_ROOT, os.path.join(UPLOAD_ROOT, 'MD1ABC'), 'dl\x07x'):
            self.form['rx_dir'] = bad
            self.assertEqual([k for _f, k, _a in fm.collect(self.form, self.cfg, {})[2]], ['ft_err_dir'], bad)
        # R83 (cfg/dir_rule.py): the parent lies in the program folder - refused as well; outside it is fine
        self.form['rx_dir'] = os.path.dirname(SHARE_ROOT)
        self.assertEqual([k for _f, k, _a in fm.collect(self.form, self.cfg, {})[2]], ['dir_err_inside'])
        self.form['rx_dir'] = os.path.join(tempfile.gettempdir(), 'popt_ft_rx_test')
        self.assertEqual(fm.collect(self.form, self.cfg, {})[2], [])


class TestPacsatSwitch(unittest.TestCase):
    """ RC gap audit: the PACSAT receiver can be switched on in the tab (one row: switch plus ports) """
    def setUp(self):
        self.cfg = getNew_ft_cfg()
        self.form = fm.form_from_cfg(self.cfg, {})
        self.start = dict(self.form)

    def test_off_from_the_factory(self):
        self.assertEqual((self.form['pb_rx_enabled'], self.form['pb_rx_ports']), (False, ''))

    def test_switch_to_config_to_reception(self):
        from ax25.ax25_ft.pacsat import pb_rx
        self.form.update(pb_rx_enabled=True, pb_rx_ports='3, 1 3')
        new, _log, errors = fm.collect(self.form, self.cfg, {}, start=self.start)
        self.assertEqual(errors, [])
        self.assertEqual((new['pb_rx_enabled'], new['pb_rx_ports']), (True, [3, 1]))
        eff = pb_rx.effective_cfg(new)
        self.assertEqual((eff['pb_rx_enabled'], eff['pb_rx_ports']), (True, [3, 1]))
        conf = {'pid': 0xBB, 'from_call_str': 'MD1ABC', 'to_call_str': 'QST-1', 'payload': b'x'}
        worker = mock.MagicMock()
        with mock.patch.object(pb_rx, 'frame_pid', return_value=0xBB), \
                mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=new), \
                mock.patch.object(pb_rx, 'rx_worker', return_value=worker):
            pb_rx.ui_rx(None, 3, conf)
            self.assertEqual(worker.offer.call_count, 1)
            worker.offer.reset_mock()
            with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=self.cfg):
                pb_rx.ui_rx(None, 3, conf)              # factory config: nothing collected
            worker.offer.assert_not_called()

    def test_on_without_port_is_refused(self):
        self.form['pb_rx_enabled'] = True
        new, _log, errors = fm.collect(self.form, self.cfg, {}, start=self.start)
        self.assertEqual([(f, k) for f, k, _a in errors], [('pb_rx_ports', 'ft_err_pb_noport')])
        self.assertFalse(new['pb_rx_enabled'])

    def test_bad_port(self):
        for bad in ('x', '-1', '10', '1,99'):
            self.form.update(pb_rx_enabled=True, pb_rx_ports=bad)
            errors = fm.collect(self.form, self.cfg, {}, start=self.start)[2]
            self.assertEqual([k for _f, k, _a in errors], ['ft_err_port'], bad)

    def test_ports_alone_count_as_a_change_and_off_keeps_them(self):
        self.form['pb_rx_ports'] = '2'
        new = fm.collect(self.form, self.cfg, {}, start=self.start)[0]
        self.assertEqual((new['pb_rx_enabled'], new['pb_rx_ports']), (False, [2]))
        self.assertTrue(fm.has_changes(self.form, self.cfg, {}, self.start))

    def test_texts_in_every_language(self):
        from cfg.string_tab_ft import STR_TABLE_FT
        for key in ('ft_f_pb_rx_enabled', 'ft_f_pb_rx_ports', 'ft_tip_pb_rx_ports', 'ft_err_port',
                    'ft_err_pb_noport'):
            self.assertEqual(len(STR_TABLE_FT[key]), 11, key)


class TestTab(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()

    def tearDown(self):
        self.tk.destroy()

    def test_build_change_save(self):
        from cfg.popt_config import POPT_CFG
        from gui.settings.guiFTSettings import FTSettings
        stored = {'ft': getNew_ft_cfg(), 'log': {'ft_log': False, 'level': 'INFO'}}
        with mock.patch.object(POPT_CFG, 'get_ft_cfg', lambda: dict(stored['ft'])), \
                mock.patch.object(POPT_CFG, 'set_ft_cfg', lambda c: stored.update(ft=c)), \
                mock.patch.object(POPT_CFG, 'get_logging_cfg', lambda: dict(stored['log'])), \
                mock.patch.object(POPT_CFG, 'set_logging_cfg', lambda c: stored.update(log=c)):
            tab = FTSettings(self.tk)
            self.assertFalse(tab.has_changes())
            self.assertFalse(tab.save_config())
            tab._vars['rx_policy'].set(fm.choice_text('rx_policy', 'known', tab._lang))
            self.assertTrue(tab._hint.cget('text'))                     # warning: calls can be spoofed
            tab._vars['ft_log'].set(True)
            self.assertTrue(tab.has_changes())
            self.assertTrue(tab.save_config())
            self.assertEqual(stored['ft']['rx_policy'], 'known')
            self.assertEqual(stored['log'], {'ft_log': True, 'level': 'INFO'})      # other log keys kept
            # R22c SOLL-1: a call remembered by the accept bar meanwhile is not overwritten by the open tab
            stored['ft']['rx_allow_calls'] = ['MD7NEW']
            tab._vars['rx_part_max'].set('7')
            self.assertTrue(tab.save_config())
            self.assertEqual((stored['ft']['rx_allow_calls'], stored['ft']['rx_part_max']), (['MD7NEW'], 7))
            tab._vars['history_days'].set('0')
            self.assertFalse(tab.save_config())
            self.assertIn('1', tab._error_label.cget('text'))
            self.assertEqual(stored['ft']['history_days'], 30)
            tab._vars['history_days'].set('30')
            tab._vars['pb_rx_enabled'].set(True)                        # PACSAT: switch plus ports
            tab._vars['pb_rx_ports'].set('1')
            self.assertTrue(tab.save_config())
            self.assertEqual((stored['ft']['pb_rx_enabled'], stored['ft']['pb_rx_ports']), (True, [1]))
            tab.destroy_win()

    def test_plain_ftp_password_asks_first(self):
        """ F1: the plain password switch goes on only after the warning is taken """
        from cfg.popt_config import POPT_CFG
        from gui.settings import guiFTSettings as G
        stored = {'ft': getNew_ft_cfg(), 'log': {'ft_log': False}}
        with mock.patch.object(POPT_CFG, 'get_ft_cfg', lambda: dict(stored['ft'])), \
                mock.patch.object(POPT_CFG, 'set_ft_cfg', lambda c: stored.update(ft=c)), \
                mock.patch.object(POPT_CFG, 'get_logging_cfg', lambda: dict(stored['log'])), \
                mock.patch.object(POPT_CFG, 'set_logging_cfg', lambda c: stored.update(log=c)):
            tab = G.FTSettings(self.tk)
            var = tab._vars['ftp_plain_enabled']
            with mock.patch.object(G.messagebox, 'askokcancel', return_value=False) as ask:
                var.set(True)
                tab._warn_on('ftp_plain_enabled')
            self.assertFalse(var.get(), 'cancelled: stays off')
            ask.assert_called_once()
            self.assertEqual(ask.call_args[0][1], tab._get('ft_warn_ftp_plain'))
            with mock.patch.object(G.messagebox, 'askokcancel', return_value=True):
                var.set(True)
                tab._warn_on('ftp_plain_enabled')
            self.assertTrue(var.get())
            tab._vars['ftp_lan_bind'].set('10.0.0.300')
            self.assertFalse(tab.save_config(), 'no IPv4 address')
            tab._vars['ftp_lan_bind'].set('10.0.0.5')
            self.assertTrue(tab.save_config())
            self.assertEqual((stored['ft']['ftp_plain_enabled'], stored['ft']['ftp_lan_bind']), (True, '10.0.0.5'))
            tab.destroy_win()


if __name__ == '__main__':
    unittest.main()

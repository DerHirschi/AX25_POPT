"""PRIO 43: port settings choice 'port counts as' auto / radio / IP (statistics only, DEV-Config cfg/port_kind.py).

Form logic in gui/settings/port_settings/model.py, the choice in the port tab (right column, under the
monitor colours). Never shown on a remote tab (PRP admin): the value is not remote.
"""
import unittest

from cfg.default_config import getNew_port_cfg
from cfg.port_kind import PORT_KIND_KEY
from gui.settings.port_settings import model

try:
    from tests import test_gui_settings_wrap as _wrap
except ImportError:                                     # run from tests/ (suite.sh)
    import test_gui_settings_wrap as _wrap


def _cfg(typ='KISSTCP', **kw):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=1, parm_PortName='VHF', parm_PortTyp=typ, parm_PortParm=('192.0.2.1', 10093))
    cfg.update(kw)
    return cfg


class TestModel(unittest.TestCase):
    def test_old_config_without_key_stays_without_key(self):
        cfg = _cfg()
        del cfg[PORT_KIND_KEY]
        form = model.form_from_cfg(cfg)
        self.assertEqual(form['port_kind'], 'auto')
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertNotIn(PORT_KIND_KEY, new)

    def test_set_value_is_saved_and_read_back(self):
        cfg = _cfg()
        form = model.form_from_cfg(cfg)
        form['port_kind'] = 'ip'
        new, _errors = model.collect(cfg, form)
        self.assertEqual(new[PORT_KIND_KEY], 'ip')
        self.assertEqual(model.form_from_cfg(new)['port_kind'], 'ip')
        form['port_kind'] = 'auto'
        self.assertEqual(model.collect(new, form)[0][PORT_KIND_KEY], 'auto')     # key known: written as auto

    def test_unknown_values_become_auto(self):
        self.assertEqual(model.form_from_cfg(_cfg(**{PORT_KIND_KEY: 'satellite'}))['port_kind'], 'auto')
        cfg = _cfg()
        form = model.form_from_cfg(cfg)
        form['port_kind'] = 'nonsense'
        self.assertEqual(model.collect(cfg, form)[0][PORT_KIND_KEY], 'auto')

    def test_a_change_of_the_kind_alone_does_not_restart_the_port(self):
        old = _cfg()
        self.assertFalse(model.needs_reinit(old, dict(old, **{PORT_KIND_KEY: 'ip'})))
        self.assertTrue(model.needs_reinit(old, dict(old, parm_TXD=old['parm_TXD'] + 1)))

    def test_auto_shows_what_the_chosen_type_counts_as(self):
        en = 1
        radio = dict(model.port_kind_choices('KISSSER', {}, en))['auto']
        ip = dict(model.port_kind_choices('AXIP', {}, en))['auto']
        self.assertTrue(radio.endswith(': radio'), radio)
        self.assertTrue(ip.endswith(': IP'), ip)
        self.assertEqual([value for value, _text in model.port_kind_choices('AXIP', {}, en)],
                         ['auto', 'radio', 'ip'])
        self.assertTrue(dict(model.port_kind_choices('KISSSER', {}, 0))['auto'].endswith(': Funk'))

    def test_type_of_choice(self):
        self.assertEqual(model.type_of_choice('AXIP', {}), 'AXIP')
        self.assertEqual(model.type_of_choice('DIREWOLF', {}), 'KISSTCP')          # saved as KISSTCP: radio
        self.assertTrue(dict(model.port_kind_choices('DIREWOLF', {}, 1))['auto'].endswith(': radio'))

    def test_texts_from_the_schema(self):
        texts = model.port_kind_texts(0)
        self.assertEqual(texts['label'], 'Port zählt als')
        self.assertIn('Statistik', texts['group'])
        self.assertTrue(texts['help'])


class TestTab(_wrap._Tk):
    make_tab = _wrap.TestPortTab.make_tab        # the helper only: the wrap tests run in their own module

    def test_choice_in_the_tab(self):
        tab = self.make_tab(1064, 570)
        var = tab._vars['port_kind']
        self.assertTrue(var.get().endswith(': radio') or var.get().endswith(': Funk'), var.get())
        texts = dict(tab._port_kind_choices)
        var.set(texts['ip'])
        tab._sync_form()
        self.assertEqual(tab._form['port_kind'], 'ip')
        new, errors = model.collect(tab.port_setting, tab._form)
        self.assertEqual((new[PORT_KIND_KEY], errors), ('ip', []))

    def test_main_frame_does_not_scroll_with_the_choice(self):
        from gui.gui_classes import guiCL_fit
        tab = self.make_tab(1064, 570)
        tab._inner_nb.select(0)
        self.top.update()
        self.assertIn('port_kind', tab._vars)
        self.assertEqual(guiCL_fit.overflow(self.top), [])

    def test_not_on_a_remote_tab(self):
        tab = self.make_tab(1064, 570)
        tab._remote = True
        self.assertIsNone(tab._build_port_kind(tab.tab, row=9))


if __name__ == '__main__':
    unittest.main()

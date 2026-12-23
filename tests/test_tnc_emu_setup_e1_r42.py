"""KOORDINATION, gap check of the setup (DEV-TNC) E1: TF start values (tf_defaults) in the port settings.

Before, the form had no field for them and a config import took any number (O 99, @T3 999999 started the
emulator with it). Now the field 'tf_text' is parsed and every value is checked with the TF command itself.
Counter checks: valid values are taken, the old form without 'tf_text' keeps its tf_defaults.
"""
import unittest

from ax25.ax25_ports.tnc_emu.config import normalize_tnc2emu_cfg, tf_default_value
from ax25.ax25_ports.tnc_emu.session import TncSession
from gui.settings.port_settings import tnc2emu_model as m


def form(**kw):
    f = m.tnc2emu_form({'radio_port': 1, 'mycalls': ['MD1ABC']}, {1: {'parm_PortName': 'R'}})
    f.update(kw)
    return f


class TestTfValue(unittest.TestCase):
    def test_limits_of_the_commands(self):
        self.assertEqual(tf_default_value('T', '30'), 30)
        self.assertEqual(tf_default_value('@t3', 30000), 30000)
        self.assertEqual(tf_default_value('O', '7'), 7)
        self.assertEqual(tf_default_value('m', 'iu'), 'IU')
        self.assertEqual(tf_default_value('M', ''), '')
        for key, value in (('O', 99), ('@T3', 70000), ('T', 'x'), ('W', '-1'), ('Q', 1), ('U', 1),
                           ('M', 'XZ'), ('P', 999999999), ('Y', 11)):
            self.assertIsNone(tf_default_value(key, value, channels=10), (key, value))
        self.assertEqual(tf_default_value('Y', 4, channels=10), 4)

    def test_import_drops_bad_values(self):
        cfg = normalize_tnc2emu_cfg({'channels': 4, 'tf_defaults': {'O': 99, 't': '30', '@T3': 999999,
                                                                     'Y': 9, 'M': 'IS', 'Q': 1}})
        self.assertEqual(cfg['tf_defaults'], {'T': 30, 'M': 'IS'})


class TestForm(unittest.TestCase):
    def test_text_round_trip(self):
        f = m.tnc2emu_form({'tf_defaults': {'@T3': 30000, 'T': 30, 'M': ''}})
        self.assertEqual(f['tf_text'], 'M -  T 30  @T3 30000')
        values, bad = m.parse_tf_text(f['tf_text'])
        self.assertEqual((values, bad), ({'M': '', 'T': 30, '@T3': 30000}, []))

    def test_collect_takes_the_field(self):
        cfg, errors = m.collect(form(tf_text='t=30, W 10; @T3 30000'), port_ids=(1,), own_id=5,
                                whitelist_active=False)
        self.assertEqual(errors, [])
        self.assertEqual(cfg['tf_defaults'], {'T': 30, 'W': 10, '@T3': 30000})
        cfg, errors = m.collect(form(tf_text=''), port_ids=(1,), own_id=5, whitelist_active=False)
        self.assertEqual((cfg['tf_defaults'], errors), ({}, []))

    def test_collect_refuses_bad_values(self):
        cfg, errors = m.collect(form(tf_text='T 30 O 99 @T2 x W'), port_ids=(1,), own_id=5,
                                whitelist_active=False)
        self.assertEqual(errors, [('tf_text', 't2e_err_tf', ('O 99; @T2 x; W',))])
        self.assertEqual(cfg['tf_defaults'], {'T': 30})

    def test_old_form_keeps_values(self):
        f = form()
        del f['tf_text']
        f['tf_defaults'] = {'T': 40}
        cfg, errors = m.collect(f, port_ids=(1,), own_id=5, whitelist_active=False)
        self.assertEqual((cfg['tf_defaults'], errors), ({'T': 40}, []))

    def test_session_starts_with_the_values(self):
        cfg, _ = m.collect(form(tf_text='T 30 @T3 30000'), port_ids=(1,), own_id=5, whitelist_active=False)
        session = TncSession(None, dict(channels=cfg['channels'], tf_defaults=cfg['tf_defaults']))
        self.assertEqual((session.state.v['T'], session.state.v['@T3']), (30, 30000))


if __name__ == '__main__':
    unittest.main()

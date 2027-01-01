"""KOORDINATION>DIREWOLF-77 (gap audit R83): help topic 'carrier' - carrier protection and TX lock between Dire Wolf
ports (P182, N3), de and en (the other languages fall back to en, data/help/README.txt). The labels it quotes are the
ones the GUI shows (cfg/string_tab_direwolf.py), the remote names exist, the log level of 'no PTT source' is the one
the port uses (DIREWOLF-75 050dd8681: WARNING only for PoPT's own Dire Wolf without -d o)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest

from cfg.string_tab_direwolf import STR_TABLE_DIREWOLF as T

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABELS = ('t2e_carrier_max', 'cg_btn', 'cg_release', 'dw_grp_status', 'dw_tl_btn')


def topic(lang: str, name: str = 'carrier') -> str:
    with open(os.path.join(ROOT, 'data', 'help', lang, 'topics', name + '.txt'), encoding='utf-8') as f:
        return f.read()


class TestCarrierTopic(unittest.TestCase):
    def test_labels_are_the_gui_ones(self):
        for idx, lang in enumerate(('de', 'en')):
            text = ' '.join(topic(lang).split())
            for key in LABELS:
                label = T[key][idx].rstrip('.') if key == 't2e_carrier_max' else T[key][idx]
                self.assertIn(label, text, (lang, key))
            self.assertIn(T['cg_st_no_source'][idx].split(',')[0], text, lang)

    def test_remote_names_exist(self):
        from core.ext_process import ext_ui_port  # noqa: F401 (registers ext.*)
        from core.ui_port import COMMANDS, QUERIES
        for lang in ('de', 'en'):
            text = topic(lang)
            for name in ('ext.carrier', 'ext.carrier_release', 'ext.txlock', 'ext.txlock_set'):
                self.assertIn(name, text)
                self.assertTrue(name in QUERIES or name in COMMANDS, name)

    def test_log_level_as_the_port_logs_it(self):
        self.assertIn('WARNING in the log only for PoPT', ' '.join(topic('en').split()))
        self.assertIn('WARNING im Log nur beim eigenen Dire Wolf', ' '.join(topic('de').split()))

    def test_tncterm_first_step_names_the_factory_call(self):
        for lang in ('de', 'en'):
            text = topic(lang, 'tncterm')
            self.assertIn('I TNC2', text)
            self.assertIn('INVALID CALLSIGN', text)


if __name__ == '__main__':
    unittest.main()

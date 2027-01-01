"""Audit part 5 (H1-H15, KOORDINATION>DOKU-18): the help and the docs no longer describe what is missing.
Reads files only (no PoPT module). Counter-check: on the state before the fixes every test fails."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELP = os.path.join(ROOT, 'data', 'help')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class TestHelpTopics(unittest.TestCase):
    def test_new_topics_de_en(self):
        # H1 PRP, H2 FWDNEG, H5 system web login
        for lang in ('de', 'en'):
            for topic in ('prp', 'fwdneg', 'sysweb'):
                with self.subTest(lang=lang, topic=topic):
                    text = _read('data', 'help', lang, 'topics', topic + '.txt')
                    self.assertIn('@short ', text)

    def test_sys_says_where_the_password_is_set(self):
        # H3 / N169: the SYS field of the rights tab and --for sys (the PRP password is apart)
        self.assertIn('Rahmen „Passwörter“, Feld „SYS“', _read('data', 'help', 'de', 'sys.txt'))
        self.assertIn('frame "Passwords", field "SYS"', _read('data', 'help', 'en', 'sys.txt'))
        for lang in ('de', 'en'):
            self.assertIn('--for sys', _read('data', 'help', lang, 'sys.txt'))

    def test_sp_promises_no_guest_switch(self):
        # H4 / A18: guest_sp_sysop has no setter
        self.assertNotIn('wenn der Sysop das erlaubt', _read('data', 'help', 'de', 'sp.txt'))
        self.assertNotIn('if the sysop allows it', _read('data', 'help', 'en', 'sp.txt'))

    def test_webcode_points_to_webuser(self):
        # H15
        for lang in ('de', 'en'):
            see = [ln for ln in _read('data', 'help', lang, 'webcode.txt').splitlines() if ln.startswith('@see')]
            self.assertIn('WEBUSER', see[0])


class TestDocs(unittest.TestCase):
    def test_umstieg(self):
        text = _read('doc', 'umstieg', 'umstieg_tnn_bbs_popt.md')
        self.assertNotIn('`TEXT AUTO`', text)                       # H6
        self.assertIn('PoPT.py --setup --call', text)               # H7 (since K12: --setup without --nogui)
        self.assertNotIn('TNN-Befehle wie CQ und', text)           # H9
        self.assertNotIn('Einstellungen › Stationen', text)        # H10
        self.assertNotIn('`FWDINFO STATUS ALL`) den ausgehenden Forward sperren', text)  # H11

    def test_specs(self):
        self.assertNotIn('Settings > BBS > Passive forward', _read('doc', 'protokolle', 'bbs_forward.md'))  # H12
        self.assertNotIn('Menü Tools → Mesh-Chat', _read('doc', 'specs', 'meshtastic_port.txt'))           # H13


if __name__ == '__main__':
    unittest.main()

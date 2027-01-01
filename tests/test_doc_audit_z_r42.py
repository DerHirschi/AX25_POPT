"""Audit part 7 (Z3, Z4, Z8-Z12, Z19, KOORDINATION>DOKU-22): manual, migration doc and help follow r42.
Reads files only (no PoPT module); the manual is read from the ODT content.xml.
Counter-check: on the state before the fixes every test fails."""
import os
import re
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANUALS = ('AX25_PoPT.odt', 'AX25_PoPT_en.odt', 'AX25_PoPT_nl.odt')


def _manual(name):
    with zipfile.ZipFile(os.path.join(ROOT, 'doc', name)) as z:
        return re.sub(r'<[^>]+>', '', z.read('content.xml').decode('utf-8'))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class TestManual(unittest.TestCase):
    def test_headless_tools(self):
        # Z3/Z4: --for web, the new tools, exit code 3; N169 (R67): --for sys is back, SYS and PRP password apart
        for name in MANUALS:
            with self.subTest(name=name):
                text = _manual(name)
                self.assertNotIn('--for prp|telnet|web', text)
                self.assertNotIn('--for sys gibt es nicht', text)
                for opt in ('--for prp|sys|telnet|web', '--add-station', '--set-level', '--bbs-partner', '--web sys|bbs',
                            '--extproc', '--status-report', '--start-blocked', '--cli SYSOP|NODE|BOX'):
                    self.assertIn(opt, text)
                self.assertRegex(text, r'3 = ')

    def test_pages_instead_of_config_keys(self):
        # Z10
        for name in MANUALS:
            with self.subTest(name=name):
                text = _manual(name)
                self.assertNotIn('db_maint_cfg', text)
                self.assertNotIn('(aprs_msg_path', text)
                self.assertNotRegex(text, r'(Abschnitt|section|sectie) db_cfg')

    def test_web_accounts_stage_a_inventory_dxmode(self):
        # Z8, Z9, Z12, Z19
        for name, accounts, inventory in ((MANUALS[0], '„Konten“', 'Netz-Inventar sammeln'),
                                          (MANUALS[1], '"Accounts"', 'Collect the network inventory'),
                                          (MANUALS[2], '"Accounts"', 'Netwerkinventaris verzamelen')):
            with self.subTest(name=name):
                text = _manual(name).replace('&quot;', '"')
                self.assertIn(accounts, text)
                self.assertIn(inventory, text)
                self.assertIn('DXMODE AUTO', text)
                # R66 manual block 4: System-Web stage B (actions) is described now, stage A is the default
                self.assertRegex(text, r'(Stufe|Stage|Fase) B, ')


class TestMigrationAndHelp(unittest.TestCase):
    def test_umstieg(self):
        # Z10, Z11
        text = _read('doc', 'umstieg', 'umstieg_tnn_bbs_popt.md')
        for opt in ('--setup --call MD1NOD --cli NODE', '--add-station', '--extproc', '--bbs-partner'):
            self.assertIn(opt, text)
        self.assertNotIn('one field with PRP until N50', text)
        self.assertNotIn('`db_cfg`', text)

    def test_sysweb_console(self):
        # Z19
        for lang in ('de', 'en'):
            self.assertIn('--for web --role', _read('data', 'help', lang, 'topics', 'sysweb.txt'))


if __name__ == '__main__':
    unittest.main()

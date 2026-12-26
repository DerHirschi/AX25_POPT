"""DEV-Rechte, rights gap check R43 (KOORDINATION 22.12.): rights without GUI, part two.

L-R2  PoPT.py --set-rights CALL --no-login A,B --with-login C   own rights of exactly this call ('Custom')
L-R4  PoPT.py --default-level LEVEL, --rights-block CALL[,CALL] add|remove
L-W1  rights_manager.rights_overview(): the data of the read-only System-Web section (no password, no hash)

Same rules as L-R1/L-R3 (SECURITY>RECHTE-12): what opens access asks at the terminal or needs --yes, else rc 2,
nothing written, no audit line; taking away asks nothing; --dry-run never asks or writes.

End-to-end runs are fresh interpreters in their own temporary working directory (like test_core_console_access),
tkinter blocked. Example values only: calls MD<n>xxx.
"""
import glob
import json
import os
import tempfile
import types
import unittest

from test_core_console_access import BLOCKER, MAIN, _run, _value

SHOW = BLOCKER + r'''
import json
from UserDB.UserDBmain import USER_DB
from cfg.popt_config import POPT_CFG
e = USER_DB.db.get('MD2XYZ')
print('RIGHTS', json.dumps(getattr(e, 'rights', None) if e else None))
glb = POPT_CFG.global_rights
print('GLB', json.dumps({'default_level': glb.get('default_level'), 'block_list': glb.get('block_list') or []}))
'''


def _levels():
    from cfg.default_config import getNew_RightLevelTab
    return getNew_RightLevelTab()


class OpenedTest(unittest.TestCase):
    """ rights_opened: what new rights give that the old ones did not """

    def test_levels_and_custom(self):
        from UserDB.rights_manager import rights_opened
        levels = _levels()
        self.assertEqual(rights_opened('basic', {'no_login': ['QUIT'], 'with_login': []}, levels), [])
        self.assertEqual(rights_opened('minimal', {'no_login': ['HELP', 'QUIT'], 'with_login': ['SEC']}, levels),
                         ['SEC'])
        # PRP admin: never through 'all' of another level (N54)
        self.assertEqual(rights_opened('extended', {'no_login': [], 'with_login': ['prp_admin']}, levels),
                         ['prp_admin'])
        self.assertTrue(rights_opened('basic', 'extended', levels))
        self.assertEqual(rights_opened('extended', 'basic', levels), [])
        self.assertEqual(rights_opened('admin', 'minimal', levels), [])
        # a right moved from 'with login' to 'without login' opens
        self.assertEqual(rights_opened({'no_login': [], 'with_login': ['SEC']},
                                       {'no_login': ['SEC'], 'with_login': []}, levels), ['SEC (without login)'])

    def test_items(self):
        from UserDB.rights_manager import custom_rights_items, normalize_custom_items
        from cli.cli_const import CLI_DEF_CMD_ALL, CLI_FUNCTION_RIGHTS
        from prp.prp_const import PRP_FNC_TAB
        items = custom_rights_items()
        for item in list(CLI_DEF_CMD_ALL) + list(PRP_FNC_TAB) + list(CLI_FUNCTION_RIGHTS) + ['all']:
            self.assertIn(item, items)          # everything the rights tab offers
        self.assertEqual(normalize_custom_items(['quit', 'Prp_Admin', 'xyz', 'QUIT', ' ']),
                         (['QUIT', 'prp_admin'], ['xyz']))


class OverviewTest(unittest.TestCase):
    """ L-W1: plain data, only entries with something set, never a password or hash """

    def test_overview(self):
        from UserDB.rights_manager import rights_overview
        from ax25.ax25_ports.telnet.telnet_auth import hash_password
        secret = 'geheim-und-lang'
        pw_hash = hash_password('telnet-pw-123', iterations=1000)
        db = {'MD2XYZ': types.SimpleNamespace(rights={'no_login': ['QUIT'], 'with_login': ['SEC', 'all']},
                                              auth_password=secret, blocked=False, gui_role='admin',
                                              gui_pw_hash=pw_hash, telnet_access='password', telnet_pw_hash=pw_hash),
              'MD3ABC': types.SimpleNamespace(rights=None, blocked=True),
              'MD4ABC': types.SimpleNamespace(rights='', blocked=False)}
        data = rights_overview(types.SimpleNamespace(db=db),
                               {'default_level': 'guest', 'block_list': ['md5bad'], 'remote_access_allowed': True},
                               _levels())
        text = json.dumps(data)
        self.assertNotIn(secret, text)
        self.assertNotIn(pw_hash, text)
        self.assertEqual(data['default_level'], 'guest')
        self.assertEqual(data['block_list'], ['MD5BAD'])
        self.assertEqual([c['call'] for c in data['calls']], ['MD2XYZ', 'MD3ABC'])     # MD4ABC: nothing set
        row = data['calls'][0]
        self.assertEqual((row['rights'], row['custom_no_login'], row['custom_with_login'], row['custom_all']),
                         ('custom', 1, 1, True))
        # N169: the fixture has only a SYS password (auth_password), no PRP secret
        self.assertEqual((row['prp_pw'], row['sys_pw'], row['gui_role'], row['gui_pw'], row['tn_pw']),
                         (False, True, 'admin', True, True))
        self.assertTrue(data['calls'][1]['blocked'])
        names = {lv['name']: lv for lv in data['levels']}
        self.assertTrue(names['admin']['all'])
        self.assertTrue(names['minimal']['protected'])


class OnlyLocalCallersTest(unittest.TestCase):
    """ set_custom_rights is called by the console alone (USERDB>RECHTE-10, pattern of test_rights_set_level_h3) """

    def test_callers(self):
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        allowed = {os.path.join('UserDB', 'rights_manager.py'), os.path.join('core', 'console_rights.py')}
        found = []
        for top in ('cli', 'web', 'prp', 'ax25', 'core', 'UserDB', 'gui', 'fnc', 'cfg', 'bbs', 'ax25aprs'):
            for folder, _dirs, files in os.walk(os.path.join(root, top)):
                for name in files:
                    if name.endswith('.py'):
                        path = os.path.join(folder, name)
                        with open(path, encoding='utf-8') as f:
                            if re.search(r'\bset_custom_rights\b', f.read()):
                                found.append(os.path.relpath(path, root))
        self.assertEqual(sorted(set(found) - allowed), [])


class ConsoleR43Test(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        # --setup alone would start PoPT: together with the first console tool it only sets up
        self._ok(self.main('--setup', '--call', 'MD1ABC', '--lang', 'EN', '--set-level', 'MD2XYZ', 'basic'))

    def main(self, *args, stdin=None):
        return _run(MAIN, self.dir, ['--nogui'] + list(args), stdin_text=stdin)

    def _ok(self, res):
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn('Traceback', res.stdout + res.stderr)
        return res

    def _refused(self, res, text):
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn(text, res.stdout + res.stderr)          # option errors come from argparse (stderr)

    def show(self):
        res = self._ok(_run(SHOW, self.dir))
        return _value(res.stdout, 'RIGHTS'), _value(res.stdout, 'GLB')

    def audit(self, action):
        lines = []
        for path in glob.glob(os.path.join(self.dir, 'data', 'security', 'audit_*.jsonl')):
            with open(path, encoding='utf-8') as f:
                lines += [json.loads(line) for line in f if line.strip()]
        return [dict(ln.get('detail') or {}, call=ln.get('call')) for ln in lines if ln.get('action') == action]

    def test_set_rights(self):
        # narrower than 'basic': no question
        res = self._ok(self.main('--set-rights', 'MD2XYZ', '--no-login', 'quit,help', '--with-login', '-'))
        self.assertEqual(self.show()[0], {'no_login': ['HELP', 'QUIT'], 'with_login': [], 'cli_rights': 2})
        self.assertIn('custom', res.stdout)
        self.assertEqual(len(self.audit('custom_set')), 1)
        # an opening: without --yes rc 2, nothing written, no audit; a dry run neither asks nor writes
        self._refused(self.main('--set-rights', 'MD2XYZ', '--no-login', 'QUIT,HELP', '--with-login', 'prp_admin'),
                      'needs --yes')
        res = self._ok(self.main('--set-rights', 'MD2XYZ', '--no-login', 'QUIT,HELP', '--with-login', 'prp_admin',
                                 '--dry-run'))
        self.assertIn('Gives MD2XYZ new: prp_admin', res.stdout)
        self.assertEqual(self.show()[0]['with_login'], [])
        self.assertEqual(len(self.audit('custom_set')), 1)
        res = self._ok(self.main('--set-rights', 'MD2XYZ', '--no-login', 'QUIT,routing_sysop', '--yes'))
        self.assertIn('without login', res.stdout)       # F-RM1 note: a writing right without login
        self.assertEqual(self.show()[0]['no_login'], ['QUIT', 'routing_sysop'])
        self.assertEqual(len(self.audit('custom_set')), 2)
        self.assertEqual(self.audit('custom_set')[-1]['no_login'], 'QUIT,routing_sysop')
        # checked against the registry; an item in both lists; options alone
        self._refused(self.main('--set-rights', 'MD2XYZ', '--no-login', 'QUIT,NOPE'), 'unknown right(s) NOPE')
        self._refused(self.main('--set-rights', 'MD2XYZ', '--no-login', 'QUIT', '--with-login', 'quit'),
                      'in both lists')
        self._refused(self.main('--set-rights', 'MD2XYZ'), 'needs --no-login and/or --with-login')
        self._refused(self.main('--no-login', 'QUIT'), '--no-login only goes with --set-rights')
        self._refused(self.main('--set-rights', 'X', '--no-login', 'QUIT'), "invalid call")

    def test_default_level(self):
        self._ok(self.main('--default-level', 'basic', '--yes'))                         # known start
        self.assertEqual(self.show()[1]['default_level'], 'basic')
        self._refused(self.main('--default-level', 'extended'), 'needs --yes')       # gives more
        self._refused(self.main('--default-level', 'root'), "unknown level 'root'")
        self._refused(self.main('--default-level', 'telnet_guest'), 'unknown level')     # fixed level
        start = len(self.audit('default_level_set'))
        self._ok(self.main('--default-level', 'extended', '--dry-run'))
        self.assertEqual(self.show()[1]['default_level'], 'basic')
        self.assertEqual(len(self.audit('default_level_set')), start)      # refused and dry run: no line
        self._ok(self.main('--default-level', 'guest'))                                  # less: no question
        self.assertEqual(self.show()[1]['default_level'], 'guest')
        self._ok(self.main('--default-level', 'basic', '--yes'))
        self.assertEqual(self.show()[1]['default_level'], 'basic')
        self.assertEqual([a.get('level') for a in self.audit('default_level_set')][-2:], ['guest', 'basic'])

    def test_rights_block(self):
        self._ok(self.main('--rights-block', 'md5bad,MD6BAD-2', 'add'))
        self.assertEqual(self.show()[1]['block_list'], ['MD5BAD', 'MD6BAD-2'])
        self._refused(self.main('--rights-block', 'MD1ABC-7', 'add'), 'is an own call')    # A23
        self._refused(self.main('--rights-block', 'MD5BAD,MD5BAD-99', 'add'), 'invalid call')
        self._refused(self.main('--rights-block', 'MD5BAD', 'remove'), 'needs --yes')     # an opening
        self._ok(self.main('--rights-block', 'MD5BAD', 'remove', '--dry-run'))
        self.assertEqual(self.show()[1]['block_list'], ['MD5BAD', 'MD6BAD-2'])
        self._ok(self.main('--rights-block', 'MD5BAD', 'remove', '--yes'))
        self.assertEqual(self.show()[1]['block_list'], ['MD6BAD-2'])
        self._refused(self.main('--rights-block', 'MD5BAD', 'drop'), 'add|remove')
        audits = self.audit('block_list_set')
        self.assertEqual([(a.get('added'), a.get('removed')) for a in audits],
                         [('MD5BAD,MD6BAD-2', ''), ('', 'MD5BAD')])


if __name__ == '__main__':
    unittest.main()

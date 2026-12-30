""" KOORDINATION>BBS-274 (user): the guestbook of the node (SHOUT / GUEST) in the box CLI too - the same module,
the same entries and the same setting (guestbook cfg 'on'), rights like in the node. In the box the short forms
SHO / GU are also the minimum: no BOX command changes its meaning ('G' stays GAME, 'S' stays S; FBB knows no
SH.../GU... command, its G is the gateway alone). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from unittest.mock import MagicMock, patch

from cfg.popt_config import POPT_CFG
from cli.cli_commands import cli_cmd_guestbook as gb
from cli.cli_const import CLI_DEF_CMD_BOX, CLI_DEF_CMD_NODE, CLI_GUEST_CMDS, CLI_TELNET_GUEST_CMDS
from cli_fake import make_cli, resolve
from test_cli_guestbook import GbSqlite

CFG_ON = {'on': True, 'flood_interval_min': 0, 'flood_per_day': 0, 'keep': 50}
CFG_OFF = dict(CFG_ON, on=False)
# words an FBB / BCM user types (besides every prefix of every BOX command)
FBB_WORDS = ('A', 'B', 'BYE', 'C', 'D', 'F', 'G', 'H', 'HELP', 'I', 'J', 'K', 'KM', 'L', 'LB', 'LL', 'LM', 'LN',
             'L<', 'L>', 'L@', 'M', 'N', 'NH', 'NL', 'NQ', 'NZ', 'O', 'P', 'R', 'RM', 'S', 'SB', 'SP', 'SR', 'ST',
             'SC', 'SX', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z')
# right sets: everything, the default of a user, a reader without SP/SB (then 'S' is no BOX command either)
RIGHTS = {
    'full': None,
    'basic': [cmd for cmd in CLI_DEF_CMD_BOX if cmd in CLI_GUEST_CMDS or cmd in ('SHOUT', 'GUEST', 'GAME', 'S')],
    'reader': ['QUIT', 'BYE', 'HELP', 'LB', 'LL', 'R', 'GAME', 'SHOUT', 'GUEST'],
}


class BoxGbCase(unittest.TestCase):
    cfg = CFG_ON

    def setUp(self):
        self.db = GbSqlite()
        gb.GB_LOG_THROTTLE.reset()
        patcher = patch.object(POPT_CFG, 'get_guestbook_cfg', create=True, side_effect=lambda: dict(self.cfg))
        patcher.start()
        self.addCleanup(patcher.stop)

    def session(self, typ='BOX', call='MD1ABC', sysop=False, guest=False, allowed=None):
        c, sent = make_cli(typ, sysop=sysop, call=call, allowed=allowed)
        c._connection.fixed_rights_level = 'telnet_guest' if guest else ''
        c._guestbook_cmds._popt_handler = MagicMock(get_database=MagicMock(return_value=self.db))
        c.change_cli_state(0)
        c.cli_exec(b'')
        sent.clear()
        return c, sent

    @staticmethod
    def run_line(c, sent, line: bytes) -> str:
        sent.clear()
        c.cli_exec(line)
        return b''.join(sent).decode('utf-8', 'replace')


class TestBoxGuestbookOff(BoxGbCase):
    cfg = CFG_OFF

    def test_no_command_while_off(self):
        c, sent = self.session()
        self.assertNotIn('SHOUT', c.get_allowed_cmds())
        self.assertNotIn('GUEST', c.get_allowed_cmds())
        out = self.run_line(c, sent, b'SHOUT hallo\r')
        self.assertIn('does not know this command', out)
        self.assertEqual(self.db.gb_total(), 0)
        self.assertIn('does not know this command', self.run_line(c, sent, b'GUEST\r'))


class TestBoxGuestbookOn(BoxGbCase):
    def test_shout_and_guest_like_the_node(self):
        box, box_sent = self.session()
        self.assertIn('Saved (nr 1)', self.run_line(box, box_sent, b'SHO Gruss aus der Box\r'))
        node, node_sent = self.session('NODE', call='MD2XYZ')
        self.assertIn('Saved (nr 2)', self.run_line(node, node_sent, b'SHOUT Gruss vom Knoten\r'))
        out_box = self.run_line(box, box_sent, b'GU\r')
        out_node = self.run_line(node, node_sent, b'GUEST\r')
        self.assertIn('=== Guestbook (2 of 2) ===', out_box)
        # one guestbook: the same entries, the same lines
        lines = [ln for ln in out_box.split('\r') if ln.strip() and 'Guestbook' not in ln and '>' not in ln]
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertIn(line, out_node)

    def test_unproven_guest_only_reads(self):
        self.db.gb_add('MD2XYZ', 'vorher', __import__('datetime').datetime(2026, 12, 1, 10, 0), 50)
        c, sent = self.session(guest=True, allowed=['QUIT', 'BYE', 'SHOUT', 'GUEST'])
        self.assertIn('Guests can only read', self.run_line(c, sent, b'SHOUT hallo\r'))
        self.assertEqual(self.db.gb_total(), 1)
        self.assertIn('vorher', self.run_line(c, sent, b'GUEST\r'))

    def test_delete_needs_the_sys_login(self):
        c, sent = self.session()
        self.run_line(c, sent, b'SHOUT weg damit\r')
        self.assertIn('Sysop login (SYS) required', self.run_line(c, sent, b'GUEST DEL 1\r'))
        self.assertEqual(self.db.gb_total(), 1)

    def test_guest_levels_get_no_guestbook(self):
        # SECURITY>BBS-141 1.: the levels guest and telnet_guest have no SHOUT / GUEST in the box either
        for name, level in (('guest', CLI_GUEST_CMDS), ('telnet_guest', CLI_TELNET_GUEST_CMDS)):
            rights = [cmd for cmd in CLI_DEF_CMD_BOX if cmd in level]
            c, sent = self.session(allowed=rights, guest=name == 'telnet_guest')
            with self.subTest(level=name):
                self.assertNotIn('SHOUT', c.get_allowed_cmds())
                self.assertIn('does not know this command', self.run_line(c, sent, b'SHOUT hallo\r'))
                self.assertIn('does not know this command', self.run_line(c, sent, b'GUEST\r'))
        self.assertEqual(self.db.gb_total(), 0)

    def test_one_limit_for_node_and_box(self):
        # SECURITY>BBS-141 3.: one module, one database: the limit per call counts node and box together
        self.cfg = dict(CFG_ON, flood_interval_min=10, flood_per_day=5)
        node, node_sent = self.session('NODE')
        self.assertIn('Saved (nr 1)', self.run_line(node, node_sent, b'SHOUT vom Knoten\r'))
        box, box_sent = self.session()
        self.assertIn('Please wait', self.run_line(box, box_sent, b'SHOUT aus der Box\r'))
        self.assertIn('Too long', self.run_line(box, box_sent, b'SHOUT ' + b'x' * 141 + b'\r'))
        self.assertEqual(self.db.gb_total(), 1)
        self.assertIs(box._guestbook_cmds.__class__, node._guestbook_cmds.__class__)

    def test_call_comes_from_the_connection(self):
        # SECURITY>BBS-141 4.: the call of the entry is the one of the connection (Telnet: its login), never text
        c, sent = self.session(call='MD1ABC-3')
        self.run_line(c, sent, b'SHOUT MD9EVL-1 schreibt hier\r')
        row = self.db.gb_list(1)[0]
        self.assertEqual(row[2], 'MD1ABC')
        self.assertEqual(row[3], 'MD9EVL-1 schreibt hier')

    def test_rights_like_the_node(self):
        for cmd in ('SHOUT', 'GUEST'):
            self.assertIn(cmd, CLI_DEF_CMD_BOX)
            self.assertIn(cmd, CLI_DEF_CMD_NODE)
            self.assertNotIn(cmd, CLI_GUEST_CMDS)               # level 'guest' (unknown stations): not in the node
            self.assertNotIn(cmd, CLI_TELNET_GUEST_CMDS)        # nor in the box


class TestBoxShortForms(BoxGbCase):
    """ every BOX word (each prefix of each command, plus the FBB words) means the same with the guestbook on as
        with it off - only words the box did not know before may now be SHOUT or GUEST """

    def table(self, rights):
        out = {}
        for sysop in (False, True):
            c, _sent = make_cli('BOX', sysop=sysop, allowed=rights)
            words = set(FBB_WORDS)
            for name in c._command_set:
                words.update(name[:i] for i in range(1, len(name) + 1))
            for word in words:
                out[(sysop, word)] = resolve(c, word)
        return out

    def test_no_box_word_changes(self):
        for name, rights in RIGHTS.items():
            self.cfg = CFG_OFF
            before = self.table(rights)
            self.cfg = CFG_ON
            after = self.table(rights)
            for key, was in before.items():
                now = after[key]
                if now == was:
                    continue
                with self.subTest(rights=name, sysop=key[0], word=key[1]):
                    self.assertIn('does not know this command', was)   # only an unknown word gets a meaning
                    self.assertNotIn(' ?', was)                         # ... never an ambiguous one
                    self.assertIn(now, ('SHOUT', 'GUEST'))

    def test_the_named_words(self):
        for name, rights in RIGHTS.items():
            c, _sent = make_cli('BOX', allowed=rights)
            with self.subTest(rights=name):
                self.assertEqual(resolve(c, 'G'), 'GAME')
                self.assertNotIn(resolve(c, 'S'), ('SHOUT', 'GUEST'))
                self.assertNotIn(resolve(c, 'SH'), ('SHOUT', 'GUEST'))
                self.assertEqual(resolve(c, 'SHO'), 'SHOUT')
                self.assertEqual(resolve(c, 'GU'), 'GUEST')
                self.assertEqual(resolve(c, 'SHOUT'), 'SHOUT')
                self.assertEqual(resolve(c, 'GUEST'), 'GUEST')
        c, _sent = make_cli('BOX')
        for word in ('S', 'SB', 'SP', 'SR'):
            self.assertEqual(resolve(c, word), word)

    def test_s_sh_g_ga_as_before(self):
        # SECURITY>BBS-141 2.: S, SH, G and GA hit what they hit before, with and without the right for SP/SB
        for name, rights in RIGHTS.items():
            self.cfg = CFG_OFF
            before = self.table(rights)
            self.cfg = CFG_ON
            after = self.table(rights)
            for sysop in (False, True):
                for word in ('S', 'SH', 'G', 'GA'):
                    with self.subTest(rights=name, sysop=sysop, word=word):
                        self.assertEqual(after[(sysop, word)], before[(sysop, word)])


if __name__ == '__main__':
    unittest.main()

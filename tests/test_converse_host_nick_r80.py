import cli  # noqa: F401  (import order as in PoPT)
""" R80 (KOORDINATION>CONVERSE-53, live replay PRIO 178): the host link command NICK <user> <host> <newnick> of
other hosts (211 lines in 60 h) was not read - passed on as unknown, the remote user table kept the old nick and
/who showed it. Now read and passed on unchanged as before. BAN and INFO stay unknown: passed on unchanged.
Made-up names only (MD<n>xxx). """
import unittest

from converse import hostproto as hp
from converse.engine import ConverseEngine
from tests.test_converse_hosts import Clock, User


class TestHostNick(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.A = ConverseEngine(hostname='md1nod', version='9.9', clock=self.clock)
        self.wire_y = []
        self.assertTrue(self.A.link_open('x', lambda d: None, peer='md4nod'))
        self.A.link_input('x', b'/\xff\x80HOST md4nod PP-3.14t Admpun')
        self.assertTrue(self.A.link_open('y', self.wire_y.append, peer='md5nod'))
        self.A.link_input('y', b'/\xff\x80HOST md5nod PP-3.14t Admpun')
        self.A.link_input('x', b'/\xff\x80USER md4aaa md4nod 1800000000 -1 0 Hallo')
        del self.wire_y[:]

    def y_text(self) -> str:
        return b''.join(self.wire_y).decode('latin-1')

    def test_command_is_known_and_the_prefix_match_unchanged(self):
        self.assertEqual(hp.split_command('/\xff\x80NICK md4aaa md4nod Fritz'), ('nick', 'md4aaa md4nod Fritz'))
        self.assertEqual(hp.split_command('/\xff\x80u x'), ('uadd', 'x'))
        self.assertEqual(hp.split_command('/\xff\x80i x'), ('invi', 'x'))
        self.assertEqual(hp.split_command('/\xff\x80BAN x'), (None, 'ban'))
        self.assertEqual(hp.split_command('/\xff\x80INFO x'), (None, 'info'))

    def test_nick_updates_the_remote_user_and_goes_on_unchanged(self):
        self.A.link_input('x', b'/\xff\x80NICK md4aaa md4nod Fritz')
        self.assertEqual(self.A._remote_find('md4aaa', 'md4nod').nick, 'Fritz')
        self.assertIn('/\xff\x80NICK md4aaa md4nod Fritz\r', self.y_text())
        user = User(self.A, 'MD1BBB')
        user.out()
        user.say('/who')
        self.assertIn('Fritz', user.out())
        # the name itself or no nick clears it, like UADD
        self.A.link_input('x', b'/\xff\x80NICK md4aaa md4nod md4aaa')
        self.assertEqual(self.A._remote_find('md4aaa', 'md4nod').nick, '')

    def test_nick_only_for_a_user_behind_this_link(self):
        user = User(self.A, 'MD1BBB')
        # a user of another link and a local user are never renamed by a line of link y
        self.A.link_input('y', b'/\xff\x80NICK md4aaa md4nod Falsch')
        self.A.link_input('y', b'/\xff\x80NICK md1bbb md1nod Falsch')
        self.assertEqual(self.A._remote_find('md4aaa', 'md4nod').nick, '')
        self.assertNotIn('Falsch', str(self.A.find_login('md1bbb').__dict__.get('nick', '')))
        user.out()

    def test_ban_of_the_call_holds_nick(self):
        self.A.guard.configure({'bans': [{'kind': 'call', 'value': 'md4aaa', 'reason': '', 'until': 0, 'on': True}]})
        self.A.link_input('x', b'/\xff\x80NICK md4aaa md4nod Fritz')
        self.assertEqual(self.A._remote_find('md4aaa', 'md4nod').nick, '')

    def test_ban_and_info_are_passed_on_unchanged(self):
        self.A.link_input('x', b'/\xff\x80BAN md4aaa md4nod 60 reason')
        self.A.link_input('x', b'/\xff\x80INFO md4nod some text')
        text = self.y_text()
        self.assertIn('/\xff\x80BAN md4aaa md4nod 60 reason\r', text)
        self.assertIn('/\xff\x80INFO md4nod some text\r', text)


if __name__ == '__main__':
    unittest.main()

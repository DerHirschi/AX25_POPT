"""
Converse interop with the TNN 1.79 and (X)NET 1.20 manuals (R75, DEV-TNC/berichte/CONVERSE_INTEROP_R75.md):
F1 abbreviations, F2 /who options, F4 greeting with a stored personal text, F5 personal text to foreign hosts,
F6 operator notice on a new channel. Engines in memory, no PoPT; calls MD<n>xxx, texts invented.
"""
import re
import unittest

from converse import hostproto as hp
from converse.commands import ConverseCommands, WHO_LINES_MAX
from converse.engine import ConverseEngine
from test_converse_engine import Clock, User
from test_converse_hosts import Net

# TNN manual: a command may be abbreviated to its capital letters
TNN_ABBREV = {
    'a': 'away', 'al': 'all', 'b': 'beep', 'c': 'channel', 'char': 'charset', 'd': 'destinations', 'h': 'help',
    'exc': 'exclude', 'f': 'filter', 'i': 'invite', 'l': 'links', 'lis': 'list', 'le': 'leave', 'm': 'msg',
    'me': 'me', 'mo': 'mode', 'nick': 'nickname', 'non': 'nonickname', 'no': 'notify', 'p': 'personal',
    'pr': 'prompt', 'q': 'quit', 'que': 'query', 'r': 'restart', 't': 'topic', 'up': 'uptime', 'v': 'verbose',
    'vers': 'version', 'w': 'who', 'wi': 'width',
}


class Abbreviations(unittest.TestCase):
    def test_manual_abbreviations(self):
        for word, name in TNN_ABBREV.items():
            with self.subTest(word=word):
                self.assertEqual(ConverseCommands.resolve(word)[0], name)

    def test_no_sets_a_notify_and_keeps_the_nick(self):
        eng = ConverseEngine(hostname='md1nod', version='9.9', clock=Clock())
        a = User(eng, 'MD1AAA')
        a.say('/nick maxi')
        a.out()
        a.say('/no md2bbb')
        self.assertEqual(eng.find_login('md1aaa').nick, 'maxi')
        self.assertIn('md2bbb', eng.find_login('md1aaa').notify)


class _Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.eng = ConverseEngine(hostname='md1nod', version='9.9', clock=self.clock)
        self.a = User(self.eng, 'MD1AAA')
        self.b = User(self.eng, 'MD2BBB')
        self.a.out()
        self.b.out()


class WhoOptions(_Base):
    def test_plain_who_is_the_channel_list(self):
        self.a.say('/who')
        self.assertTrue(self.a.out().startswith('Channel Flags  Topic'))

    def test_q_short(self):
        self.a.say('/who q')
        out = self.a.out()
        self.assertIn('md1aaa@md1nod', out)
        self.assertIn('md2bbb@md1nod', out)

    def test_a_away(self):
        self.a.say('/who a')
        self.assertIn('Nobody is away', self.a.out())
        self.b.say('/away lunch break')
        self.a.out()
        self.a.say('/w a')
        out = self.a.out()
        self.assertIn('md2bbb@md1nod', out)
        self.assertIn('lunch break', out)
        self.assertNotIn('md1aaa@', out)

    def test_l_long(self):
        self.a.say('/who l')
        out = self.a.out().split('\r')
        self.assertTrue(out[0].startswith('User') and 'Host' in out[0] and 'RX' in out[0], out)
        self.assertTrue(any(line.startswith('md2bbb') and ' 0 ' in line for line in out[1:]), out)

    def test_star_own_channel_with_pers(self):
        self.b.say('/pers QTH Testhausen')
        self.clock.t += 125
        self.a.say('/who *')
        out = self.a.out()
        self.assertIn('Channel 0', out)
        self.assertIn('QTH Testhausen', out)
        self.assertRegex(out, r'md2bbb\s+md1nod\s+2m')

    def test_u_users(self):
        self.b.say('/pers QTH Testhausen')
        self.a.say('/who u md2bbb md9zzz')
        out = self.a.out()
        self.assertIn('*** md2bbb@md1nod: channels 0', out)
        self.assertIn('QTH Testhausen', out)
        self.assertIn('No such user: md9zzz', out)

    def test_secret_channel_hidden(self):
        self.b.say('/c 77')
        self.b.say('/mode +s')
        self.a.say('/who u md2bbb')
        out = self.a.out()
        self.assertIn('channels 0,---', out)
        self.assertNotIn('77', out)

    def test_cut(self):
        cut = ConverseCommands._who_cut([f"line {n}\r" for n in range(WHO_LINES_MAX + 5)])
        self.assertEqual(cut.count('\r'), WHO_LINES_MAX + 1)
        self.assertTrue(cut.endswith('*** 5 more lines not shown.\r'))


class GreetingAndOp(unittest.TestCase):
    def test_stored_pers_tnn_form(self):
        eng = ConverseEngine(hostname='md1nod', version='9.9', clock=Clock())
        eng.pers_store.set_local('md1aaa', pers='QTH Testhausen', pers_max=256)
        a = User(eng, 'MD1AAA')
        out = a.out()
        self.assertIn('*** Personal text and data set.\rQTH Testhausen\r***\r', out)
        self.assertNotIn('Hello,', out)

    def test_new_channel_op_notice(self):
        eng = ConverseEngine(hostname='md1nod', version='9.9', clock=Clock())
        a = User(eng, 'MD1AAA')
        out = a.out()
        self.assertRegex(out, r'You created a new channel 0\.[^\r]*\r(.*\r)?\*\*\* \([ \d]\d:\d\d\) '
                              r'conversd made you a channel operator for channel 0\r')
        b = User(eng, 'MD2BBB')
        self.assertNotIn('channel operator', b.out())
        a.say('/c 55')
        self.assertIn('conversd made you a channel operator for channel 55', a.out())
        b.say('/c 55')
        self.assertNotIn('channel operator', b.out())


LONG_PERS = ('word ' * 30).strip()          # 149 characters, blanks every 5


class PersToForeignHosts(unittest.TestCase):
    def test_pers_for(self):
        self.assertEqual(hp.pers_for('PoPT-cv2', LONG_PERS), LONG_PERS)
        cut = hp.pers_for('pp-3.14c', LONG_PERS)
        self.assertLessEqual(len(cut), hp.PERS_FOREIGN_MAX)
        self.assertTrue(LONG_PERS.startswith(cut))
        self.assertTrue(cut.endswith('word'))
        self.assertEqual(hp.pers_for('pp-3.14c', 'x' * 130), 'x' * 118)
        self.assertEqual(hp.pers_for('', 'short'), 'short')
        self.assertEqual(hp.pers_for('pp-3.14c', None), '')

    def _wire_user_pers(self, net, src):
        out = []
        for host, data in net.wire:
            for line in data.split(b'\r'):
                if host == src and line.startswith(b'/\xff\x80USER md1aaa'):
                    out.append(line.decode('latin-1'))
        return out

    def test_user_line_cut_for_tnn_rev(self):
        clock = Clock()
        e1 = ConverseEngine(hostname='md1nod', version='9.9', clock=clock)
        e2 = ConverseEngine(hostname='md2nod', version='9.9', clock=clock)
        net = Net()
        id_a, _id_b = net.link(e1, e2)
        e1._links[id_a].rev = 'pp-3.14c'      # the partner as a TNN
        a = User(e1, 'MD1AAA')
        a.say('/pers ' + LONG_PERS)
        net.pump()
        lines = self._wire_user_pers(net, 'md1nod')
        self.assertTrue(lines)
        for line in lines:
            pers = re.split(r' ', line, 6)[6] if line.count(' ') >= 6 else ''
            self.assertLessEqual(len(pers), hp.PERS_FOREIGN_MAX, line)
            self.assertTrue(LONG_PERS.startswith(pers), line)
        self.assertTrue(any(re.split(r' ', line, 6)[6:] == [hp.pers_for('x', LONG_PERS)] for line in lines), lines)

    def test_popt_partner_gets_it_whole(self):
        clock = Clock()
        e1 = ConverseEngine(hostname='md1nod', version='9.9', clock=clock)
        e2 = ConverseEngine(hostname='md2nod', version='9.9', clock=clock)
        net = Net()
        net.link(e1, e2)
        a = User(e1, 'MD1AAA')
        a.say('/pers ' + LONG_PERS)
        net.pump()
        self.assertTrue(any(line.endswith(LONG_PERS) for line in self._wire_user_pers(net, 'md1nod')))


if __name__ == '__main__':
    unittest.main()

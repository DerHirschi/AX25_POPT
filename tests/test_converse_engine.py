"""Tests of the Tk-free converse engine (converse/). No PoPT, no connections:
users are plain handles with list sinks. Callsigns are invented (MD<n>xxx)."""
import threading
import unittest

from converse.engine import ConverseEngine
from converse import texts

TS = r'\*\*\* \([ \d]\d:\d\d\) '


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class User:
    def __init__(self, engine, call, channel=0, sysop=False, encoding='UTF-8'):
        self.engine = engine
        self.call = call
        self.sent = []
        self.ok = engine.login(self, call, self.sent.append, encoding=encoding, channel=channel, sysop=sysop)

    def say(self, line: str) -> bool:
        return self.engine.on_line(self, line.encode('UTF-8'))

    def out(self, clear=True) -> str:
        data = b''.join(self.sent).decode('UTF-8', 'replace')
        if clear:
            self.sent.clear()
        return data


class _Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.eng = ConverseEngine(hostname='md1nod', version='9.9', clock=self.clock)
        self.a = User(self.eng, 'MD1AAA-2')
        self.b = User(self.eng, 'MD2BBB')
        self.a.out(), self.b.out()


class TestLogin(_Base):

    def test_greeting_and_join_notice(self):
        c = User(self.eng, 'MD3CCC-7')
        out = c.out()
        self.assertIn('conversd @ md1nod PoPT-Converse 9.9 - Type /HELP for help.\r', out)
        self.assertRegex(out, TS + r"You are now talking to channel 0\. There are 3 users\.\r")
        self.assertIn('*** Please set your personal text. ( /H PERS )\r', out)
        self.assertRegex(self.a.out(), '^' + TS + r'md3ccc@md1nod joined channel 0\r$')

    def test_new_channel_is_created(self):
        c = User(self.eng, 'MD3CCC', channel=7)
        self.assertIn('*** You created a new channel 7.\r', c.out())
        self.assertEqual(self.a.out(), '')                  # not on channel 7, not verbose

    def test_name_is_call_without_ssid_lower(self):
        self.assertEqual(self.eng.get_user(self.a).name, 'md1aaa')

    def test_double_login_refused(self):
        dup = User(self.eng, 'MD1AAA-5')
        self.assertFalse(dup.ok)
        self.assertIn('none login possible', dup.out())
        self.assertEqual(self.eng.user_count(), 2)

    def test_nick_cannot_lock_out_a_station(self):
        # review CONVERSE-3: MD1AAA /nick md2bbb locked MD2BBB-3 out
        self.b.say('/q')
        self.a.say('/nick md2bbb')
        c = User(self.eng, 'MD2BBB-3')
        self.assertTrue(c.ok)
        self.assertEqual(self.eng.get_user(self.a).nick, '')     # nick cleared, a login name now
        self.assertIn('Nickname removed', self.a.out())
        c.out()
        self.a.say('/msg md2bbb hi')
        self.assertIn('<*md1aaa*>: hi', c.out())

    def test_nick_of_logged_in_name_refused(self):
        self.a.say('/nick md2bbb')
        self.assertIn('already in use', self.a.out())
        self.a.say('/nick MD2BBB-3')
        self.assertIn('already in use', self.a.out())
        self.assertEqual(self.eng.get_user(self.a).nick, '')

    def test_nick_ok(self):
        self.a.say('/nick Max')
        self.assertIn('Nickname set up: Max', self.a.out())
        self.a.say('hi')
        self.assertEqual(self.b.out(), '<md1aaa:Max>: hi\r')

    def test_hostname_from_first_login(self):
        eng = ConverseEngine(clock=self.clock)
        eng.login('h', 'MD5EEE', lambda d: None, host='MD9NOD-3')
        self.assertEqual(eng.hostname, 'md9nod')

    def test_bad_channel_number(self):
        c = User(self.eng, 'MD3CCC', channel=40000)
        self.assertIn('Channel numbers must be in the range 0..32767.', c.out())
        self.assertEqual(self.eng.get_user(c).channel, 0)


class TestMessages(_Base):

    def test_channel_message(self):
        self.a.say('Hello')
        self.assertEqual(self.b.out(), '<md1aaa>: Hello\r')
        self.assertEqual(self.a.out(), '')                  # no echo

    def test_message_on_other_channel_has_prefix(self):
        self.b.say('/join 5')
        self.b.say('/join 0')
        self.b.out()
        self.a.say('/join 5')
        self.a.say('on five')
        self.assertIn('<5:md1aaa>: on five\r', self.b.out())

    def test_private_message(self):
        self.a.say('/msg md2bbb psst')
        self.assertEqual(self.b.out(), '<*md1aaa*>: psst\r')

    def test_private_to_unknown(self):
        self.a.say('/m md9zzz hi')
        self.assertRegex(self.a.out(), TS + r'No such user: md9zzz\.\r')

    def test_me(self):
        self.a.say('/me waves')
        self.assertEqual(self.b.out(), '*** md1aaa@md1nod waves\r')

    def test_away_notice(self):
        self.b.say('/away lunch')
        self.assertRegex(self.b.out(), TS + 'You are marked as being away')
        self.assertRegex(self.a.out(), TS + r'md2bbb@md1nod has gone away:\r    lunch\r')
        self.a.say('/msg md2bbb hi')
        self.assertIn('md2bbb is away: lunch', self.a.out())

    def test_long_text_is_wrapped(self):
        self.eng.get_user(self.b).width = 40
        self.a.say(' '.join(['word'] * 20))
        lines = self.b.out().split('\r')[:-1]
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(line) <= 39 for line in lines))
        self.assertTrue(lines[1].startswith(' ' * 9))

    def test_query(self):
        self.a.say('/query md2bbb')
        self.a.say('only for you')
        self.assertEqual(self.b.out(), '<*md1aaa*>: only for you\r')

    def test_filter(self):
        self.b.say('/filter md1aaa')
        self.a.say('ignored')
        self.assertEqual(self.b.out(), '*** Filter: md1aaa\r')

    def test_charset_per_user(self):
        c = User(self.eng, 'MD3CCC', encoding='ISO-8859-1')
        c.out()
        self.a.say('Grüße')
        self.assertIn('Grüße'.encode('ISO-8859-1'), b''.join(c.sent))

    def test_flood_protection(self):
        self.assertEqual(self.eng.limits['rate_lines'], 20)     # default until configurable
        self.eng.limits['rate_lines'] = 5
        for i in range(8):
            self.a.say(f'line {i}')
        self.assertEqual(self.b.out().count('<md1aaa>:'), 5)
        self.assertEqual(self.a.out().count('Too many lines'), 1)
        self.clock.t += 11
        self.a.say('again')
        self.assertIn('<md1aaa>: again', self.b.out())

    def test_flood_protection_away_pers_invite(self):
        self.eng.limits['rate_lines'] = 2
        self.a.say('/join 5')
        for i in range(3):
            self.a.say(f'/away gone {i}')
            self.a.say('/away')
            self.a.say(f'/pers text {i}')
            self.a.say('/invite md2bbb 5')
        out_b = self.b.out()
        self.assertLessEqual(out_b.count('has gone away') + out_b.count('is back again')
                             + out_b.count('personal text') + out_b.count('Please join'), 2)
        self.assertIn('Too many lines', self.a.out())

    def test_no_user_text_in_log(self):
        with self.assertLogs('PoPT', level='DEBUG') as cm:
            self.a.say('secret words')
            self.a.say('/msg md2bbb secret too')
        self.assertFalse(any('secret' in line for line in cm.output))


class TestChannels(_Base):

    def test_join_and_list(self):
        self.a.say('/join 5')
        out = self.a.out()
        self.assertRegex(out, TS + r"You are now talking to channel 5\. You're alone\.\r")
        self.a.say('/list')
        out = self.a.out()
        self.assertTrue(out.startswith('Channel Flags  Topic\r        Users\r'))
        self.assertIn('      0 md1aaa(@) md2bbb\r', out)
        self.assertIn('      5 md1aaa(@)\r', out)

    def test_abbreviations_like_tnn(self):
        self.assertEqual(ConverseEngine.resolve('q')[0], 'quit')
        self.assertEqual(ConverseEngine.resolve('l')[0], 'links')
        self.assertEqual(ConverseEngine.resolve('lis')[0], 'list')
        self.assertEqual(ConverseEngine.resolve('c')[0], 'channel')
        self.assertEqual(ConverseEngine.resolve('w')[0], 'who')
        self.assertEqual(ConverseEngine.resolve('n')[0], 'name')        # TNN: name before nickname
        self.assertEqual(ConverseEngine.resolve('M')[0], 'msg')
        self.assertIsNone(ConverseEngine.resolve('xyz'))

    def test_unknown_command(self):
        self.a.say('/XYZ')
        self.assertEqual(self.a.out(), "*** Unknown command '/xyz'. Type /HELP for help.\r")
        self.assertEqual(self.b.out(), '')

    def test_sysop_command_hidden_for_users(self):
        self.a.say('/wall hello')
        self.assertIn('Unknown command', self.a.out())

    def test_leave_last_channel_quits(self):
        self.assertFalse(self.a.say('/leave'))
        self.assertRegex(self.b.out(), TS + r'md1aaa@md1nod left channel 0 \(/leave\)\.\r|'
                                       + TS + r'md1aaa@md1nod left channel 0 \(/quit\)\.\r')
        self.assertFalse(self.eng.is_logged_in(self.a))

    def test_leave_other_channel(self):
        self.a.say('/join 5')
        self.a.say('/leave 5')
        self.assertTrue(self.eng.is_logged_in(self.a))
        self.assertEqual(self.eng.get_user(self.a).channel, 0)
        self.assertNotIn(5, self.eng.channel_numbers())      # empty channel is removed

    def test_quit_notice(self):
        self.assertFalse(self.a.say('/q'))
        self.assertRegex(self.b.out(), '^' + TS + r'md1aaa@md1nod left channel 0 \(/quit\)\.\r$')
        self.assertEqual(self.eng.user_count(), 1)

    def test_logout_twice_is_silent(self):
        self.eng.logout(self.a)
        self.b.out()
        self.eng.logout(self.a)
        self.assertEqual(self.b.out(), '')

    def test_topic(self):
        self.a.say('/topic Funkwetter')
        self.assertRegex(self.a.out(), TS + 'Channel topic set on channel 0 from md1aaa')
        self.assertIn('Funkwetter', self.b.out())
        c = User(self.eng, 'MD3CCC')
        self.assertIn('*** current Topic by: md1aaa', c.out())

    def test_private_channel_needs_invitation(self):
        self.a.say('/join 5')
        self.a.say('/mode +p')
        self.b.say('/join 5')
        self.assertIn('You need an invitation', self.b.out())
        self.a.say('/invite md2bbb 5')
        self.b.out()
        self.b.say('/join 5')
        self.assertIn('You are now talking to channel 5', self.b.out())

    def test_no_flags_on_channel_0(self):
        self.a.say('/mode +m')
        self.assertEqual(texts.flags_str(self.eng._channels[0].flags), '')

    def test_moderated(self):
        self.a.say('/join 5')
        self.b.say('/join 5')
        self.a.say('/mode 5 +m')
        self.b.out()
        self.b.say('hello')
        self.assertIn('moderated channel', self.b.out())

    def test_op_never_global(self):
        self.a.say('/mode 0 +o md2bbb')
        user_b = self.eng.get_user(self.b)
        self.assertTrue(user_b.channels[0])
        self.assertFalse(user_b.sysop)

    def test_shutdown(self):
        self.eng.shutdown()
        self.assertIn('conversd is going down', self.a.out())
        self.assertEqual(self.eng.user_count(), 0)
        self.assertFalse(User(self.eng, 'MD4DDD').ok)

    def test_snapshot_has_no_texts(self):
        """ no user texts but the channel topic (KOORDINATION>CORE-143: the sysop's window shows it) """
        self.a.say('/topic shown topic')
        self.a.say('/away hidden away')
        snap = self.eng.snapshot()
        self.assertNotIn('hidden', repr(snap))
        self.assertEqual([c['topic'] for c in snap['channels'] if c['number'] == 0], ['shown topic'])
        self.assertEqual(len(snap['users']), 2)


class TestThreads(_Base):

    def test_concurrent_join_and_talk(self):
        self.eng.limits['rate_lines'] = 0
        errors = []

        def joiner():
            try:
                for i in range(300):
                    u = User(self.eng, 'MD3C%d' % i, channel=i % 3)
                    self.eng.logout(u)
            except Exception as ex:
                errors.append(ex)

        def talker():
            try:
                for _ in range(300):
                    self.a.say('x')
                    self.a.say('/list')
            except Exception as ex:
                errors.append(ex)

        threads = [threading.Thread(target=joiner), threading.Thread(target=talker)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(self.eng.user_count(), 2)

    def test_sink_may_call_back(self):
        """ Output is delivered outside the lock: a sink may log in another user """
        def sink(data, _done=[]):
            if not _done:
                _done.append(1)
                User(self.eng, 'MD9NEW')
        self.eng.get_user(self.b).sink = sink
        self.a.say('Hello')
        self.assertEqual(self.eng.user_count(), 3)


class TestFormat(unittest.TestCase):

    def test_formline_short(self):
        self.assertEqual(texts.formline('<a>:', 'Hi  there', 80), '<a>: Hi there\r')

    def test_formline_long_word(self):
        out = texts.formline('<a>:', 'x' * 50, 20)
        self.assertTrue(all(len(line) <= 19 for line in out.split('\r')))
        self.assertEqual(out.replace('\r', '').replace(' ', '').replace('<a>:', ''), 'x' * 50)

    def test_timestamp(self):
        self.assertRegex(texts.timestamp(0), '^' + TS + '$')


if __name__ == '__main__':
    unittest.main()

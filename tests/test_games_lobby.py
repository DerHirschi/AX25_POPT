"""PRIO 79 L1: game lobby - presence, first picture, WHO, QUIET, comings and goings, table commands."""
import cli  # noqa: F401
import unittest

from games.lobby import EXIT, LINE_MAX, TABLE, Lobby, wrap_words
from games_fake import FakeLink, make_manager


class Base(unittest.TestCase):
    def setUp(self):
        self.gm, self.clock = make_manager()
        self.lobby = self.gm.lobby

    def enter(self, call, lang=0):
        link = FakeLink(call, lang)
        self.assertTrue(self.lobby.enter(link))
        return link

    def tick(self, sec=31):
        self.clock.advance(sec)
        self.gm.tick()


class PictureTest(Base):
    def test_first_picture(self):
        a = self.enter('MD1ABC')
        txt = a.take()
        self.assertIn('Spielelobby', txt)
        self.assertIn('In der Lobby (1)', txt)
        self.assertIn('MD1ABC', txt)
        self.assertIn('Keine offenen Tische', txt)
        self.assertIn('NEW <spiel>', txt)
        for line in txt.split('\r'):
            self.assertLessEqual(len(line), LINE_MAX, line)
        txt.encode('ascii')

    def test_english_and_tables(self):
        b = FakeLink('MD2XYZ')
        self.gm.create(b, 'CHESS')
        a = self.enter('MD1ABC', lang=1)
        txt = a.take()
        self.assertIn('game lobby', txt)
        self.assertIn('In the lobby (2)', txt)
        self.assertIn('MD2XYZ*', txt)
        self.assertIn('#1', txt)
        self.assertIn('waiting', txt)
        for line in txt.split('\r'):
            self.assertLessEqual(len(line), LINE_MAX, line)

    def test_many_calls_wrap(self):
        for i in range(30):
            self.lobby.members[f'MD{i % 10}A{i:02d}'] = FakeLink(f'MD{i % 10}A{i:02d}')
        a = self.enter('MD1ABC')
        for line in a.take().split('\r'):
            self.assertLessEqual(len(line), LINE_MAX, line)

    def test_wrap_words(self):
        self.assertEqual(wrap_words([]), [])
        lines = wrap_words(['X' * 10] * 20, width=30)
        self.assertTrue(all(len(x) <= 30 for x in lines))
        self.assertEqual(sum(x.count('X' * 10) for x in lines), 20)

    def test_dot_shows_picture_again(self):
        a = self.enter('MD1ABC')
        a.take()
        self.assertIsNone(self.lobby.input(a, '.'))
        self.assertIn('Spielelobby', a.take())


class PresenceTest(Base):
    def test_who_only_lobby_and_tables(self):
        a = self.enter('MD1ABC')
        b = FakeLink('MD2XYZ')
        self.gm.create(b, 'CHESS')
        w = FakeLink('MD3QRS')
        self.gm.watch(w, 1)
        a.take()
        self.lobby.input(a, 'WHO')
        txt = a.take()
        self.assertIn('(3)', txt)
        self.assertIn('MD2XYZ*', txt)
        self.assertIn('MD3QRSW', txt)
        self.assertNotIn('BOT', txt)

    def test_ai_not_present(self):
        a = self.enter('MD1ABC')
        self.lobby.input(a, 'NEW C4 AI')
        self.assertEqual([c for c, _ in self.lobby.present()], ['MD1ABC'])

    def test_enter_at_table_is_refused(self):
        b = FakeLink('MD2XYZ')
        self.gm.create(b, 'CHESS')
        self.assertFalse(self.lobby.enter(FakeLink('MD2XYZ')))
        self.assertNotIn('MD2XYZ', self.lobby.members)

    def test_second_connection_takes_over(self):
        a1 = self.enter('MD1ABC')
        a2 = self.enter('MD1ABC')
        self.assertIs(self.lobby.members['MD1ABC'], a2)
        self.assertEqual(a1.detach_count, 1)

    def test_lost_link_leaves(self):
        a = self.enter('MD1ABC')
        b = self.enter('MD2XYZ')
        self.tick()
        b.take()
        self.gm.detach(a)
        self.assertNotIn('MD1ABC', self.lobby.members)
        self.tick()
        self.assertIn('MD1ABC geht', b.take())


class EventsTest(Base):
    def test_bundled_once_per_interval(self):
        a = self.enter('MD1ABC')
        self.tick()
        a.take()
        self.enter('MD2XYZ')
        self.enter('MD3QRS')
        self.tick(5)
        self.assertIn('MD2XYZ, MD3QRS kommen', a.take())
        self.enter('MD4ABC')
        self.tick(5)                                     # less than 30 s since the last line
        self.assertEqual(a.take(), '')
        self.tick(30)
        self.assertIn('MD4ABC kommt', a.take())

    def test_own_event_not_sent_to_self(self):
        self.enter('MD1ABC')
        b = self.enter('MD2XYZ')
        b.take()
        self.tick()
        out = b.take()
        self.assertIn('MD1ABC', out)
        self.assertNotIn('MD2XYZ', out)

    def test_came_and_went_cancel(self):
        a = self.enter('MD1ABC')
        self.tick()
        a.take()
        b = self.enter('MD2XYZ')
        self.lobby.input(b, 'EXIT')
        self.tick()
        self.assertEqual(a.take(), '')

    def test_quiet(self):
        a = self.enter('MD1ABC')
        self.tick()
        self.lobby.input(a, 'QUIET')
        self.assertIn('AUS', a.take())
        self.enter('MD2XYZ')
        self.tick()
        self.assertEqual(a.take(), '')
        self.lobby.input(a, 'QUIET')
        self.assertIn('AN', a.take())

    def test_going_to_table_is_no_leave(self):
        a = self.enter('MD1ABC')
        b = self.enter('MD2XYZ')
        self.tick()
        a.take()
        self.assertEqual(self.lobby.input(b, 'NEW CHESS'), TABLE)
        self.tick()
        self.assertNotIn('geht', a.take())
        self.assertIn(('MD2XYZ', '*'), self.lobby.present())


class CommandsTest(Base):
    def test_new_join_watch(self):
        a = self.enter('MD1ABC')
        b = self.enter('MD2XYZ')
        c = self.enter('MD3QRS')
        self.assertEqual(self.lobby.input(a, 'NEW CHESS'), TABLE)
        self.assertEqual(self.lobby.input(b, 'J 1'), TABLE)
        self.assertEqual(self.lobby.input(c, 'W #1'), TABLE)
        self.assertEqual(self.gm.tables[1].state, 'run')
        self.assertEqual(self.lobby.members, {})

    def test_bad_inputs_stay(self):
        a = self.enter('MD1ABC')
        a.take()
        for line in ('NEW', 'NEW XYZ', 'J', 'J x', 'J 9', 'FOO', 'RULES', 'RULES XYZ'):
            self.assertIsNone(self.lobby.input(a, line), line)
        self.assertIn('MD1ABC', self.lobby.members)
        self.assertIn('Unbekannt: FOO', a.take())

    def test_rules_and_help(self):
        a = self.enter('MD1ABC')
        a.take()
        self.lobby.input(a, 'RULES CHESS')
        self.assertTrue(a.take())
        self.lobby.input(a, '?')
        self.assertIn('EXIT', a.take())

    def test_exit(self):
        a = self.enter('MD1ABC')
        self.assertEqual(self.lobby.input(a, 'EXIT'), EXIT)
        self.assertEqual(a.detach_count, 1)
        self.assertNotIn('MD1ABC', self.lobby.members)

    def test_input_when_not_member(self):
        a = FakeLink('MD1ABC')
        self.assertEqual(self.lobby.input(a, 'WHO'), EXIT)
        b = FakeLink('MD2XYZ')
        self.gm.create(b, 'CHESS')
        self.assertEqual(self.lobby.input(b, 'WHO'), TABLE)

    def test_new_ai_starts(self):
        a = self.enter('MD1ABC')
        self.assertEqual(self.lobby.input(a, 'NEW C4 AI'), TABLE)
        self.assertEqual(self.gm.tables[1].state, 'run')

    def test_tick_error_does_not_stop_manager(self):
        a = self.enter('MD1ABC')
        self.lobby.tick_locked = None                   # broken lobby
        self.tick()                                     # logged, tables still ticked
        self.assertIn('MD1ABC', self.lobby.members)



class ChatTest(Base):
    def setUp(self):
        super().setUp()
        self.a = self.enter('MD1ABC')
        self.b = self.enter('MD2XYZ', lang=1)
        self.a.take(), self.b.take()

    def test_chat_to_lobby_only(self):
        p = FakeLink('MD3QRS')
        q = FakeLink('MD4ABC')
        self.gm.create(p, 'CHESS')
        self.gm.join(q, 1)
        p.take(), q.take()
        self.lobby.input(self.a, "'hallo zusammen")
        self.assertIn('<MD1ABC> hallo zusammen', self.b.take())
        self.assertEqual(self.a.take(), '')               # not back to the sender
        self.assertEqual(p.take() + q.take(), '')         # not to the table

    def test_from_table_double_quote(self):
        p = FakeLink('MD3QRS')
        q = FakeLink('MD4ABC')
        self.gm.create(p, 'CHESS')
        self.gm.join(q, 1)
        p.take(), q.take()
        self.gm.input(p, "''wer spielt mit?")
        self.assertIn('<MD3QRS> wer spielt mit?', self.a.take())
        self.assertEqual(q.take(), '')                    # table partner does not get it
        self.gm.input(p, "'nur der Tisch")
        self.assertIn('nur der Tisch', q.take())
        self.assertEqual(self.a.take(), '')

    def test_brake(self):
        for i in range(5):
            self.lobby.input(self.a, f"'zeile {i}")
        self.lobby.input(self.a, "'zu viel")
        got = self.b.take()
        self.assertEqual(got.count('<MD1ABC>'), 5)
        self.assertNotIn('zu viel', got)
        self.assertIn('warten', self.a.take())
        self.clock.advance(31)
        self.lobby.input(self.a, "'wieder da")
        self.assertIn('wieder da', self.b.take())

    def test_clean_and_cut(self):
        self.lobby.input(self.a, "'a\x07b\x1bc" + 'x' * 200)
        got = self.b.take().split('\r')[0]
        self.assertNotIn('\x07', got)
        self.assertNotIn('\x1b', got)
        self.assertLessEqual(len(got), len('<MD1ABC> ') + 79)

    def test_empty_and_alone(self):
        self.lobby.input(self.a, "'   ")
        self.assertIn("'text", self.a.take())
        self.lobby.input(self.b, 'EXIT')
        self.lobby.input(self.a, "'hallo?")
        self.assertIn('Niemand', self.a.take())

    def test_no_history(self):
        self.lobby.input(self.a, "'vorher")
        c = self.enter('MD3QRS')
        self.assertNotIn('vorher', c.take())

    def test_brake_state_is_forgotten(self):
        self.lobby.input(self.a, "'x")
        self.tick(60)
        self.assertNotIn('MD1ABC', self.lobby._chat_t)

    def test_text_not_logged(self):
        import logging
        log = logging.getLogger('games_test_chat')
        self.gm._log = log
        with self.assertLogs('games_test_chat', level='DEBUG') as cm:
            self.lobby.input(self.a, "'geheimes wort")
            log.debug('end')
        self.assertFalse(any('geheimes' in m for m in cm.output))


class ManagerIndependentTest(unittest.TestCase):
    def test_no_popt_imports(self):
        import games.lobby as mod
        with open(mod.__file__, encoding='utf-8') as f:
            src = f.read()
        for bad in ('import cli', 'from cli', 'import cfg', 'from cfg', 'import gui', 'from gui'):
            self.assertNotIn(bad, src)
        self.assertTrue(issubclass(Lobby, object))


if __name__ == '__main__':
    unittest.main()

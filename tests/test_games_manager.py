import cli  # noqa: F401
import random
import threading
import unittest

from games.game_manager import GameManager, RUN, OVER
from games.registry import game_list, find_game
from games_fake import FakeLink, make_manager


def chess_table(gm):
    a, b = FakeLink('DL1AAA'), FakeLink('DL2BBB', lang=1)
    gm.create(a, 'CHESS')
    gm.join(b, 1)
    a.take(), b.take()
    return a, b, gm.tables[1]


class TestLobbyAndSeats(unittest.TestCase):
    def test_registry(self):
        keys = [g.key for g in game_list()]
        self.assertEqual(keys, ['POKER', 'CHESS', 'DAME', 'MILL', 'C4', 'BS', 'CODE', 'TTT'])
        self.assertIs(find_game('schach'), find_game('CHESS'))
        self.assertIsNone(find_game('XYZ'))
        for g in game_list():
            for lang in (0, 1):
                for txt in (g.help_text(lang), g.rules_text(lang)):
                    self.assertTrue(txt)
                    self.assertTrue(all(len(x) <= 79 for x in txt.split('\r')), (g.key, txt))
                    txt.encode('ascii')

    def test_create_join_start(self):
        gm, _ = make_manager()
        a, b, tb = chess_table(gm)
        self.assertEqual(tb.state, RUN)
        self.assertEqual([s.name for s in tb.seats], ['DL1AAA', 'DL2BBB'])
        gm.input(a, 'e4')
        self.assertIn('DL1AAA: e4', b.text())
        gm.input(a, 'e5')
        self.assertIn('nicht am Zug', a.text())
        gm.input(b, 'xyz')
        self.assertIn('Invalid move', b.take())

    def test_unknown_game_and_table(self):
        gm, _ = make_manager()
        a = FakeLink('DL1AAA')
        self.assertFalse(gm.create(a, 'XYZ'))
        self.assertFalse(gm.join(a, 5))
        self.assertFalse(gm.watch(a, 5))
        self.assertIn('Unbekanntes Spiel', a.text())

    def test_one_table_per_call(self):
        gm, _ = make_manager()
        a, b, _ = chess_table(gm)
        self.assertFalse(gm.create(a, 'C4'))
        self.assertIn('Tisch 1', a.take())

    def test_full_table_and_waiting_room(self):
        gm, _ = make_manager()
        a, b, c = FakeLink('A1'), FakeLink('B1'), FakeLink('C1')
        gm.create(a, 'POKER')
        gm.join(b, 1)
        gm.input(b, 'START')
        self.assertIn('Nur A1', b.take())
        gm.input(a, 'AI')
        gm.input(a, 'START')
        self.assertEqual(gm.tables[1].state, RUN)
        self.assertFalse(gm.join(c, 1))

    def test_ai_table(self):
        gm, _ = make_manager()
        a = FakeLink('A1')
        gm.create(a, 'C4', ai=True)
        tb = gm.tables[1]
        self.assertEqual(tb.state, RUN)
        gm.input(a, '4')
        self.assertIn('BOT1:', a.take())        # computer answered at once
        self.assertEqual(tb.game.turn(), [0])

    def test_single_player_game(self):
        gm, _ = make_manager()
        a = FakeLink('A1')
        gm.create(a, 'MM')
        self.assertEqual(gm.tables[1].state, RUN)
        gm.input(a, '1234')
        self.assertIn('1. 1234:', a.text())

    def test_lobby_text(self):
        gm, _ = make_manager()
        a = FakeLink('A1')
        gm.create(a, 'CHESS')
        txt = gm.lobby_text(0)
        self.assertIn('  1 CHESS  wartet  1/2 A1', txt)
        self.assertTrue(all(len(x) <= 79 for x in txt.split('\r')))


class TestSessions(unittest.TestCase):
    def test_exit_running_game_resigns(self):
        gm, _ = make_manager()
        a, b, tb = chess_table(gm)
        gm.input(a, 'EXIT')
        self.assertEqual(a.detach_count, 1)
        self.assertIn('DL2BBB wins', b.text())
        self.assertEqual(tb.state, OVER)
        self.assertIsNone(gm.table_of('DL1AAA'))

    def test_disconnect_and_resume(self):
        gm, clock = make_manager()
        a, b, tb = chess_table(gm)
        gm.input(a, 'e4')
        a.take()
        gm.detach(a)
        self.assertIn('link lost', b.take())
        clock.advance(300)
        gm.tick()
        self.assertEqual(tb.state, RUN)
        a2 = FakeLink('DL1AAA')                  # new connection, same call
        self.assertTrue(gm.resume(a2))
        txt = a2.take()
        self.assertIn('Weiter an Tisch 1', txt)
        self.assertIn('8 r n b q k b n r', txt)  # board sent once on resume
        self.assertIn('is back', b.take())
        gm.input(b, 'e5')
        self.assertIn('DL2BBB: e5', a2.text())
        self.assertEqual(a.out, [])              # old link gets nothing any more

    def test_grace_expired_forfeits(self):
        gm, clock = make_manager()
        a, b, tb = chess_table(gm)
        gm.detach(b)
        clock.advance(GameManager.GRACE + 2)
        gm.tick()
        self.assertEqual(tb.game.winners, [0])
        self.assertIn('DL1AAA gewinnt', a.text())
        self.assertFalse(gm.resume(FakeLink('DL2BBB')))

    def test_second_connection_takes_seat(self):
        gm, _ = make_manager()
        a, b, tb = chess_table(gm)
        a2 = FakeLink('DL1AAA')
        gm.input(a2, 'e4')
        self.assertEqual(a.detach_count, 1)
        self.assertIs(tb.seats[0].link, a2)
        gm.detach(a)                             # old link vanishes: no effect
        self.assertIsNone(tb.seats[0].gone_since)

    def test_waiting_room_disconnect_closes(self):
        gm, _ = make_manager()
        a = FakeLink('A1')
        gm.create(a, 'CHESS')
        gm.detach(a)
        self.assertEqual(gm.tables, {})

    def test_rematch(self):
        gm, _ = make_manager()
        a, b, tb = chess_table(gm)
        gm.input(a, 'RESIGN')
        self.assertEqual(tb.state, OVER)
        gm.input(a, 'NEW')
        self.assertIn('rematch', b.take())
        gm.input(b, 'NEU')
        self.assertEqual(tb.state, RUN)
        self.assertEqual(tb.seats[0].name, 'DL2BBB')    # colours swapped
        gm.input(b, 'e4')
        self.assertIn('DL2BBB: e4', a.text())

    def test_over_table_closed_later(self):
        gm, clock = make_manager()
        a, b, tb = chess_table(gm)
        gm.input(a, 'RESIGN')
        clock.advance(GameManager.OVER_KEEP + 2)
        gm.tick()
        self.assertEqual(gm.tables, {})
        self.assertEqual((a.detach_count, b.detach_count), (1, 1))

    def test_wait_timeout(self):
        gm, clock = make_manager()
        a = FakeLink('A1')
        gm.create(a, 'CHESS')
        clock.advance(GameManager.WAIT_TIMEOUT + 2)
        gm.tick()
        self.assertEqual(gm.tables, {})
        self.assertEqual(a.detach_count, 1)


class TestTimeouts(unittest.TestCase):
    def test_reminder_then_loss(self):
        gm, clock = make_manager()
        a, b, tb = chess_table(gm)
        limit = tb.game.turn_timeout
        clock.advance(limit / 2 + 1)
        gm.tick()
        self.assertIn('Erinnerung', a.take())
        self.assertEqual(b.text(), '')
        clock.advance(limit / 2)
        gm.tick()
        self.assertEqual(tb.game.winners, [1])

    def test_move_resets_timer(self):
        gm, clock = make_manager()
        a, b, tb = chess_table(gm)
        limit = tb.game.turn_timeout
        clock.advance(limit - 10)
        gm.input(a, 'e4')
        clock.advance(limit - 10)
        gm.tick()
        self.assertEqual(tb.state, RUN)

    def test_poker_timeout_folds(self):
        gm, clock = make_manager()
        a, b = FakeLink('A1'), FakeLink('B1')
        gm.create(a, 'POKER')
        gm.join(b, 1)
        gm.input(a, 'START')
        tb = gm.tables[1]
        hand = tb.game.hand_no
        clock.advance(tb.game.turn_timeout + 1)
        gm.tick()
        self.assertEqual(tb.game.hand_no, hand + 1)
        self.assertEqual(tb.state, RUN)


class TestSpectatorsAndChat(unittest.TestCase):
    def test_watch_battleship_no_secrets(self):
        gm, _ = make_manager()
        a, b, w = FakeLink('A1'), FakeLink('B1'), FakeLink('W1')
        gm.create(a, 'BS')
        gm.join(b, 1)
        gm.watch(w, 1)
        self.assertNotIn('#', w.text())
        gm.input(w, '.')
        gm.input(w, 'a1')
        self.assertIn('Zuschauer', w.text())
        self.assertNotIn('#', w.text())
        self.assertNotIn('#', b.text().split('Eigene')[0])

    def test_s12_no_table_over_the_limit(self):
        """ S12 (spec finding 22.12.): at MAX_TABLES create() only cleaned up and then made a table anyway """
        gm, _ = make_manager()
        gm.MAX_TABLES = 3
        links = [FakeLink(f'MD{n}AAA') for n in range(1, 6)]
        for lk in links[:3]:
            self.assertTrue(gm.create(lk, 'CHESS'))
        self.assertFalse(gm.create(links[3], 'CHESS'))
        self.assertEqual(len(gm.tables), 3)
        self.assertIn('Alle 3 Tische', links[3].text())
        self.assertIsNone(gm._where.get('MD4AAA'))

    def test_s13_table_chat_without_control_characters(self):
        """ S13: the table chat let BEL/ESC through to the other players; the lobby chat filters them """
        gm, _ = make_manager()
        a, b, _tb = chess_table(gm)
        gm.input(a, "'hallo\x07\x1b[2J 73")
        got = b.take()
        self.assertIn('hallo', got)
        self.assertNotIn('\x07', got)
        self.assertNotIn('\x1b', got)
        gm.input(a, "'\x07\x07")              # nothing but control characters: no empty line to the others
        self.assertNotIn('DL1AAA>', b.take())

    def test_chat(self):
        gm, _ = make_manager()
        a, b, _ = chess_table(gm)
        gm.input(a, "'hallo 73")
        self.assertIn('DL1AAA> hallo 73', b.text())
        self.assertNotIn('hallo', a.text())

    def test_who_and_help(self):
        gm, _ = make_manager()
        a, b, _ = chess_table(gm)
        gm.input(a, 'WHO')
        self.assertIn('*DL1AAA', a.take())
        gm.input(a, '?')
        self.assertIn('Schach:', a.take())
        gm.input(a, 'RULES')
        self.assertIn('FIDE', a.take())


class TestConcurrency(unittest.TestCase):
    def test_parallel_inputs(self):
        """ many threads hammer one table: state stays consistent, no exception """
        gm = GameManager(rng_factory=lambda: random.Random(4))
        links = [FakeLink(f'P{i}') for i in range(4)]
        gm.create(links[0], 'POKER')
        for lk in links[1:]:
            gm.join(lk, 1)
        gm.input(links[0], 'START')
        tb = gm.tables[1]
        errors = []

        def worker(lk, seed):
            rng = random.Random(seed)
            try:
                for _ in range(300):
                    gm.input(lk, rng.choice(['C', 'C', 'F', 'R 10', '.', 'A']))
                    gm.tick()
            except Exception as ex:     # pragma: no cover
                errors.append(ex)

        threads = [threading.Thread(target=worker, args=(lk, i)) for i, lk in enumerate(links)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        if tb.game is not None:
            self.assertEqual(sum(tb.game.stacks) + sum(tb.game.contrib), 4 * 500)


class TestTraffic(unittest.TestCase):
    """ bytes per typical action (packet radio budget) """

    def test_move_traffic(self):
        gm, _ = make_manager()
        a, b, _ = chess_table(gm)
        gm.input(a, 'e4')
        self.assertLess(len(a.take()), 40)       # 'DL1AAA: e4\r', no board for the mover
        out_b = b.take()                         # move, 'Your move.' and the board
        self.assertLess(len(out_b), 260)


class TestBoardAfterMove(unittest.TestCase):
    def test_board_to_player_on_turn(self):
        gm, _ = make_manager()
        a, b, tb = chess_table(gm)
        gm.input(a, 'e4')
        self.assertNotIn(tb.game.view(0, 0), a.take())
        self.assertTrue(b.take().endswith(tb.game.view(1, 1) + '\r'))
        gm.input(b, 'e5')
        self.assertTrue(a.take().endswith(tb.game.view(0, 0) + '\r'))
        self.assertNotIn(tb.game.view(1, 1), b.take())

    def test_rejected_move_sends_no_board(self):
        gm, _ = make_manager()
        a, b, tb = chess_table(gm)
        gm.input(a, 'e5')
        self.assertNotIn(tb.game.view(0, 0), a.take())
        self.assertEqual(b.take(), '')

    def test_board_after_ai_move(self):
        for key in ('CHESS', 'DAME', 'MILL', 'BS', 'POKER'):
            gm = GameManager(rng_factory=lambda: random.Random(3))
            lk = FakeLink('DL1AAA', lang=0)
            gm.create(lk, key, ai=True)
            tb = gm.tables[1]
            if key == 'BS':
                gm.input(lk, 'OK')          # end of setup is no opponent move
            for _ in range(30):
                if tb.state != RUN or 0 not in tb.game.turn():
                    break
                lk.take()
                gm.input(lk, tb.game.ai_command(0))
                if tb.state == RUN and 0 in tb.game.turn():
                    self.assertTrue(lk.take().endswith(tb.game.view(0, 0) + '\r'), key)
                    break
            else:
                self.fail(key)

    def test_final_board_to_all_players(self):
        gm, _ = make_manager()
        a, b, tb = chess_table(gm)
        for lk, mv in ((a, 'f3'), (b, 'e5'), (a, 'g4'), (b, 'Qh4')):
            gm.input(lk, mv)
        self.assertEqual(tb.state, OVER)
        self.assertIn(tb.game.view(0, 0), a.take())
        self.assertIn(tb.game.view(1, 1), b.take())

    def test_all_output_ascii_and_narrow(self):
        for g in game_list():
            gm = GameManager(rng_factory=lambda: random.Random(2))
            lk = FakeLink('A1', lang=0)
            gm.create(lk, g.key, ai=g.has_ai)
            tb = gm.tables.get(1)
            for _ in range(40):
                if tb is None or tb.state != RUN:
                    break
                for i in tb.game.turn():
                    if tb.seats[i].link is lk:
                        cmd = tb.game.ai_command(i) if g.has_ai else '1234'
                        gm.input(lk, cmd)
                gm.input(lk, '.')
            txt = lk.text()
            txt.encode('ascii')
            self.assertTrue(all(len(x) <= 79 for x in txt.split('\r')), g.key)


if __name__ == '__main__':
    unittest.main()

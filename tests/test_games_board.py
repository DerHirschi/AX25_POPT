import cli  # noqa: F401
import random
import unittest

from games.game_base import GameError
from games.game_mill import Mill
from games.game_connect4 import Connect4
from games.game_battleship import Battleship, FLEET, SIZE, random_fleet
from games.game_mastermind import Mastermind, score
from games.game_tictactoe import TicTacToe
from games_fake import play_ai_game


def mill_with(stones, side=0, to_place=(0, 0)):
    g = Mill(['W', 'B'], rng=random.Random(1))
    for p, v in stones.items():
        g.board[p] = v
    g.to_place = list(to_place)
    g.side = side
    return g


class TestMill(unittest.TestCase):
    def test_placing_and_mill(self):
        g = Mill(['W', 'B'])
        g.start()
        for i, p in enumerate(['a1', 'a4', 'd1', 'b4']):
            g.action(i % 2, p)
        with self.assertRaises(GameError):
            g.action(0, 'a1')                    # occupied
        with self.assertRaises(GameError):
            g.action(0, 'z9')
        out = g.action(0, 'g1')                  # mill a1-d1-g1
        self.assertTrue(g.removing)
        self.assertIn((0, 'mill', ()), out.msgs)
        with self.assertRaises(GameError):
            g.action(0, 'd1')                    # own stone
        g.action(0, 'a4')
        self.assertIsNone(g.board['a4'])
        self.assertEqual(g.side, 1)

    def test_protected_mill_stones(self):
        g = mill_with({'a1': 1, 'd1': 1, 'g1': 1, 'g7': 1, 'b2': 0, 'f2': 0, 'd3': 0}, side=0)
        g.action(0, 'd3-d2')                     # mill b2-d2-f2
        with self.assertRaises(GameError):
            g.action(0, 'a1')                    # protected, g7 is free
        g.action(0, 'g7')
        self.assertFalse(g.removing)

    def test_combined_input_and_win(self):
        g = mill_with({'a1': 1, 'd1': 1, 'g1': 1, 'b2': 0, 'f2': 0, 'd3': 0}, side=0)
        out = g.action(0, 'd3-d2 a1')            # all of black in a mill -> any stone
        self.assertTrue(g.over)                  # black has 2 stones left
        self.assertEqual(g.winners, [0])
        self.assertTrue(any(m[1] == 'too_few' for m in out.msgs))

    def test_adjacent_and_flying(self):
        g = mill_with({'a1': 0, 'b2': 0, 'c3': 0, 'd3': 0, 'g7': 1, 'f6': 1, 'e5': 1}, side=0)
        with self.assertRaises(GameError):
            g.action(0, 'a1-g1')                 # not adjacent
        g.action(0, 'a1-d1')
        g.action(1, 'g7-a1')                     # black has 3 stones: may jump

    def test_blocked_loses(self):
        # white: the four corners, all neighbours black -> white cannot move after b2-b4
        g = mill_with({'a1': 0, 'g1': 0, 'a7': 0, 'g7': 0,
                       'd1': 1, 'a4': 1, 'g4': 1, 'd7': 1, 'b2': 1}, side=1)
        out = g.action(1, 'b2-b4')
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [1])
        self.assertTrue(any(m[1] == 'blocked' for m in out.msgs))
        # with 3 stones a player may jump and is never blocked
        g = mill_with({'a1': 0, 'g1': 0, 'a7': 0,
                       'd1': 1, 'a4': 1, 'g4': 1, 'd7': 1, 'b2': 1}, side=1)
        g.action(1, 'b2-b4')
        self.assertFalse(g.over)

    def test_ai_games(self):
        for seed in range(5):
            g = play_ai_game(Mill, ['A', 'B'], seed)
            self.assertTrue(g.over)

    def test_view(self):
        g = Mill(['W', 'B'])
        g.action(0, 'd2')
        lines = g.view(0, 0).split('\r')
        self.assertEqual(lines[5], '2 | o---O---o |'.replace('o', '.'))
        self.assertTrue(all(len(x) <= 60 for x in lines))


class TestConnect4(unittest.TestCase):
    def test_vertical(self):
        g = Connect4(['A', 'B'])
        for mv in ['1', '2', '1', '2', '1', '2']:
            g.action(g.side, mv)
        out = g.action(0, '1')
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [0])
        self.assertTrue(any(m[1] == 'wins' for m in out.msgs))

    def test_diagonal_and_horizontal(self):
        g = Connect4(['A', 'B'])
        for mv in ['1', '2', '2', '3', '3', '4', '3', '4', '4', '7', '4']:
            g.action(g.side, mv)
        self.assertTrue(g.over)
        g = Connect4(['A', 'B'])
        for mv in ['1', '1', '2', '2', '3', '3', '4']:
            g.action(g.side, mv)
        self.assertEqual(g.winners, [0])

    def test_invalid_and_full(self):
        g = Connect4(['A', 'B'])
        for bad in ('0', '8', 'x', ''):
            with self.assertRaises(GameError):
                g.action(0, bad)
        for _ in range(6):
            g.action(g.side, '5')
        with self.assertRaises(GameError) as e:
            g.action(g.side, '5')
        self.assertEqual(e.exception.key, 'e_full')

    def test_draw(self):
        g = Connect4(['A', 'B'])
        order = [1, 2, 1, 2, 1, 2, 2, 1, 2, 1, 2, 1, 3, 4, 3, 4, 3, 4, 4, 3, 4, 3, 4, 3,
                 5, 6, 5, 6, 5, 6, 6, 5, 6, 5, 6, 5, 7, 7, 7, 7, 7, 7]
        for c in order:
            g.action(g.side, str(c))
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [])

    def test_ai_blocks_and_wins(self):
        g = Connect4(['A', 'B'], rng=random.Random(1))
        for mv in ['1', '7', '1', '7', '1']:
            g.action(g.side, mv)
        self.assertEqual(g.ai_command(1), '1')   # block
        g = Connect4(['A', 'B'], rng=random.Random(1))
        for mv in ['1', '7', '2', '7', '3', '7']:
            g.action(g.side, mv)
        self.assertEqual(g.ai_command(0), '4')   # win


class TestBattleship(unittest.TestCase):
    def test_fleet_no_touch(self):
        rng = random.Random(5)
        for _ in range(30):
            f = random_fleet(rng)
            self.assertEqual(len(f), sum(FLEET))
            for (c, r), n in f.items():
                self.assertTrue(0 <= c < SIZE and 0 <= r < SIZE)
                for dc in (-1, 0, 1):
                    for dr in (-1, 0, 1):
                        other = f.get((c + dc, r + dr))
                        self.assertIn(other, (None, n))

    def test_secret_fleet_not_in_other_views(self):
        g = Battleship(['A', 'B'], rng=random.Random(3))
        g.start()
        own = g.view(0, 0)
        self.assertIn('#', own)
        # the enemy grid of B and the spectator view never show ships
        self.assertNotIn('#', g.view(1, 0).split('\r')[2][:16])
        self.assertNotIn('#', g.view(None, 0))

    def test_play(self):
        g = Battleship(['A', 'B'], rng=random.Random(3))
        g.start()
        with self.assertRaises(GameError):
            g.action(0, 'a1')                    # first OK
        g.action(0, 'NEU')
        g.action(0, 'OK')
        self.assertEqual(g.turn(), [1])
        g.action(1, 'OK')
        self.assertEqual(g.turn(), [0])
        with self.assertRaises(GameError):
            g.action(0, 'k1')
        ship_cell = next(iter(g.fleet[1]))
        from games.game_battleship import coord
        out = g.action(0, coord(*ship_cell))
        self.assertIn(out.msgs[0][2][2].key, ('hit', 'sunk'))
        with self.assertRaises(GameError) as e:
            g.action(0, 'a1')                    # B's turn now
        self.assertEqual(e.exception.key, 'not_your_turn')

    def test_ai_games(self):
        for seed in range(5):
            g = play_ai_game(Battleship, ['A', 'B'], seed)
            self.assertTrue(g.over)
            self.assertEqual(len(g.winners), 1)


class TestSmallGames(unittest.TestCase):
    def test_mastermind_score(self):
        self.assertEqual(score('1234', '1234'), (4, 0))
        self.assertEqual(score('1234', '4321'), (0, 4))
        self.assertEqual(score('1122', '1212'), (2, 2))
        self.assertEqual(score('1122', '3333'), (0, 0))
        self.assertEqual(score('1123', '1111'), (2, 0))

    def test_mastermind_game(self):
        g = Mastermind(['A'], rng=random.Random(1))
        g.start()
        with self.assertRaises(GameError):
            g.action(0, '1237')
        for _ in range(9):
            g.action(0, '6666' if g.secret != '6666' else '5555')
        g.action(0, g.secret)
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [0])

    def test_tictactoe_ai_never_loses(self):
        for seed in range(20):
            g = TicTacToe(['H', 'AI'], rng=random.Random(seed))
            rng = random.Random(seed + 100)
            while not g.over:
                if g.side == 0:
                    free = [i for i in range(9) if g.b[i] is None]
                    g.action(0, str(rng.choice(free) + 1))
                else:
                    g.action(1, g.ai_command(1))
            self.assertNotEqual(g.winners, [0])


if __name__ == '__main__':
    unittest.main()

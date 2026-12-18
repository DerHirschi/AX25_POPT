import cli  # noqa: F401
import random
import unittest

from games.game_base import GameError
from games.game_checkers import Checkers, parse_sq


def setup(pieces, side=0):
    g = Checkers(['W', 'B'], rng=random.Random(1))
    g.board.b = ['.'] * 64
    for sq, p in pieces.items():
        g.board.b[parse_sq(sq)] = p
    g.side = side
    return g


class TestCheckers(unittest.TestCase):
    def test_start(self):
        g = Checkers(['W', 'B'])
        self.assertEqual(g.board.count(0), 12)
        self.assertEqual(g.board.count(1), 12)
        self.assertEqual(len(g.board.moves(0)), 7)
        g.action(0, 'c3-d4')
        g.action(1, 'f6e5')
        with self.assertRaises(GameError) as e:
            g.action(0, 'g3-h4')                 # d4xf6 is mandatory
        self.assertEqual(e.exception.key, 'must_cap')
        g.action(0, 'd4xf6')
        self.assertEqual(g.board.count(1), 11)

    def test_men_move_forward_only(self):
        g = setup({'d4': 'o', 'a7': 'x'})
        with self.assertRaises(GameError):
            g.action(0, 'd4-c3')

    def test_backward_capture_by_man(self):
        g = setup({'d4': 'o', 'c3': 'x', 'h8': 'x'})
        g.action(0, 'd4xb2')
        self.assertEqual(g.board.count(1), 1)

    def test_multi_capture_and_path(self):
        g = setup({'a1': 'o', 'b2': 'x', 'd4': 'x', 'h8': 'x'})
        with self.assertRaises(GameError):
            g.action(0, 'a1xc3')                 # sequence must be completed
        g.action(0, 'a1xe5')                     # start/end is enough when unique
        self.assertEqual(g.board.b[parse_sq('e5')], 'o')
        self.assertEqual(g.board.count(1), 1)

    def test_flying_king(self):
        g = setup({'a1': 'O', 'e5': 'x', 'a7': 'x'})
        g.action(0, 'a1xg7')                     # long jump, landing f6/g7/h8 free choice
        self.assertEqual(g.board.b[parse_sq('g7')], 'O')
        g = setup({'a1': 'O', 'h8': 'x', 'b8': 'x'})
        g.action(0, 'a1-f6')                     # long move without capture

    def test_no_double_jump_of_same_piece(self):
        g = setup({'c3': 'O', 'd4': 'x', 'a7': 'x'})
        moves = g.board.moves(0)
        for path, taken in moves:
            self.assertEqual(len(taken), len(set(taken)))

    def test_promotion_only_at_end(self):
        g = setup({'f6': 'o', 'g7': 'x', 'a3': 'x'})
        out = g.action(0, 'f6xh8')
        self.assertEqual(g.board.b[parse_sq('h8')], 'O')
        self.assertIn(('all', 'crowned', ()), out.msgs)
        # passing the last row during a capture sequence: stays a man
        g = setup({'b6': 'o', 'c7': 'x', 'e7': 'x', 'a1': 'x'})
        g.action(0, 'b6xd8xf6')
        self.assertEqual(g.board.b[parse_sq('f6')], 'o')

    def test_win_no_pieces_and_blocked(self):
        g = setup({'c3': 'o', 'd4': 'x'})
        g.action(0, 'c3xe5')
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [0])
        g = setup({'a1': 'o', 'b2': 'x', 'c3': 'x', 'h8': 'x'}, side=1)
        g.action(1, 'h8-g7')                     # white a1 is blocked now
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [1])

    def test_ambiguous(self):
        g = setup({'a1': 'O', 'c3': 'x', 'f6': 'x', 'h8': 'x'})
        # two different paths over c3 to... check ambiguity reporting does not crash
        try:
            g.action(0, 'a1xe5')
        except GameError as e:
            self.assertIn(e.key, ('ambig', 'bad_move', 'must_cap'))

    def test_ai_random_games(self):
        for seed in range(4):
            g = Checkers(['W', 'B'], rng=random.Random(seed))
            steps = 0
            while not g.over and steps < 400:
                i = g.turn()[0]
                g.action(i, g.ai_command(i))
                steps += 1
            self.assertTrue(g.over)


if __name__ == '__main__':
    unittest.main()

import cli  # noqa: F401
import random
import unittest

from games.game_base import GameError
from games.game_chess import Chess, Position, sq_parse


def game_from(fen):
    g = Chess(['W', 'B'], rng=random.Random(1))
    g.pos = Position.from_fen(fen)
    g._legal = None
    return g


class TestMoveGenerator(unittest.TestCase):
    """ perft numbers of the chess programming wiki (exact rules check) """

    def test_start(self):
        self.assertEqual(Position().perft(3), 8902)

    def test_kiwipete(self):           # castling, en passant, promotions, pins
        p = Position.from_fen('r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1')
        self.assertEqual(p.perft(2), 2039)

    def test_position3(self):          # en passant discovered check
        p = Position.from_fen('8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1')
        self.assertEqual(p.perft(3), 2812)

    def test_position4(self):          # promotion with check
        p = Position.from_fen('r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1')
        self.assertEqual(p.perft(2), 264)


class TestChessGame(unittest.TestCase):
    def test_fools_mate(self):
        g = Chess(['W', 'B'])
        g.start()
        for i, mv in enumerate(['f2f3', 'e7-e5', 'g4', 'Qh4']):
            out = g.action(i % 2, mv)
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [1])
        self.assertIn(('all', 'move', ('B', 'Qh4#')), out.msgs)

    def test_turn_and_invalid(self):
        g = Chess(['W', 'B'])
        g.start()
        with self.assertRaises(GameError) as e:
            g.action(1, 'e7e5')
        self.assertEqual(e.exception.key, 'not_your_turn')
        for bad in ('e2e5', 'e1e2', 'xx', 'Nf4', 'e9e4', 'O-O', 'Nzf3', 'e2e4k'):
            with self.assertRaises(GameError):
                g.action(0, bad)

    def test_san_input_and_output(self):
        g = Chess(['W', 'B'])
        out = g.action(0, 'Nf3')
        self.assertEqual(out.msgs[0][2], ('W', 'Nf3'))
        g.action(1, 'd5')
        g.action(0, 'nc3')                  # lower case piece letter
        g.action(1, 'c6')
        out = g.action(0, 'Ne5')
        self.assertEqual(out.msgs[0][2][1], 'Ne5')

    def test_disambiguation(self):
        g = game_from('4k3/8/8/8/8/8/4K3/R6R w - - 0 1')
        self.assertEqual(g.pos.san((sq_parse('a1'), sq_parse('d1'), None)), 'Rad1')
        with self.assertRaises(GameError):
            g.action(0, 'Rd1')                   # ambiguous
        g.action(0, 'Rhf1')
        self.assertEqual(g.pos.board[sq_parse('f1')], 'R')

    def test_castling(self):
        g = game_from('r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1')
        g.action(0, 'O-O')
        self.assertEqual(g.pos.board[sq_parse('g1')], 'K')
        self.assertEqual(g.pos.board[sq_parse('f1')], 'R')
        g.action(1, '0-0-0')
        self.assertEqual(g.pos.board[sq_parse('c8')], 'k')
        self.assertEqual(g.pos.board[sq_parse('d8')], 'r')

    def test_no_castling_through_check(self):
        g = game_from('4kr2/8/8/8/8/8/8/R3K2R w KQ - 0 1')     # f1 attacked
        with self.assertRaises(GameError):
            g.action(0, 'O-O')
        g.action(0, 'O-O-O')

    def test_no_castling_in_check_or_after_king_move(self):
        g = game_from('4k3/8/8/8/8/8/4r3/R3K2R w KQ - 0 1')
        with self.assertRaises(GameError):
            g.action(0, 'e1g1')
        g = game_from('4k3/8/8/8/8/8/8/R3K2R w KQ - 0 1')
        g.action(0, 'Kf1')
        g.action(1, 'Kd7')
        g.action(0, 'Ke1')
        g.action(1, 'Ke8')
        with self.assertRaises(GameError):
            g.action(0, 'O-O')

    def test_en_passant(self):
        g = game_from('4k3/4p3/8/3P4/8/8/8/4K3 b - - 0 1')
        g.action(1, 'e5')
        out = g.action(0, 'dxe6')
        self.assertEqual(out.msgs[0][2][1], 'dxe6')
        self.assertEqual(g.pos.board[sq_parse('e5')], '.')
        # only directly after the double step
        g = game_from('4k3/4p3/8/3P4/8/8/8/4K3 b - - 0 1')
        g.action(1, 'e5')
        g.action(0, 'Kd2')
        g.action(1, 'Kd7')
        with self.assertRaises(GameError):
            g.action(0, 'dxe6')

    def test_promotion(self):
        g = game_from('4k3/1P6/8/8/8/8/8/4K3 w - - 0 1')
        out = g.action(0, 'b8')                 # default queen
        self.assertEqual(g.pos.board[sq_parse('b8')], 'Q')
        self.assertEqual(out.msgs[0][2][1], 'b8=Q+')
        g = game_from('4k3/1P6/8/8/8/8/8/4K3 w - - 0 1')
        g.action(0, 'b7b8n')
        self.assertEqual(g.pos.board[sq_parse('b8')], 'N')
        g = game_from('4k3/1P6/8/8/8/8/8/4K3 w - - 0 1')
        g.action(0, 'b8=R')
        self.assertEqual(g.pos.board[sq_parse('b8')], 'R')

    def test_stalemate(self):
        g = game_from('7k/8/6Q1/8/8/8/8/K7 w - - 0 1')
        g.action(0, 'Qf7')
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [])

    def test_insufficient_and_fifty(self):
        g = game_from('4k3/8/8/8/8/8/3n4/4K3 w - - 0 1')
        g.action(0, 'Kxd2')
        self.assertTrue(g.over)
        g = game_from('4k3/8/8/8/8/8/8/R3K3 w - - 99 80')
        g.action(0, 'Ra2')
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [])

    def test_threefold(self):
        g = Chess(['W', 'B'])
        for _ in range(2):
            for i, mv in enumerate(['Nf3', 'Nf6', 'Ng1', 'Ng8']):
                g.action(i % 2, mv)
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [])

    def test_draw_offer(self):
        g = Chess(['W', 'B'])
        g.action(0, 'DRAW')
        g.action(1, 'DRAW')
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [])

    def test_draw_offer_lapses(self):
        g = Chess(['W', 'B'])
        g.action(0, 'e4')
        g.action(0, 'DRAW')
        g.action(1, 'e5')                        # declined by moving
        g.action(0, 'DRAW')
        self.assertFalse(g.over)

    def test_views(self):
        g = Chess(['W', 'B'])
        white = g.view(0, 0).split('\r')
        black = g.view(1, 1).split('\r')
        self.assertEqual(white[1], '8 r n b q k b n r')
        self.assertEqual(black[1], '1 R N B K Q B N R')
        self.assertTrue(all(len(x) <= 20 for x in white))

    def test_ai_plays_legal(self):
        g = Chess(['W', 'B'], rng=random.Random(2))
        for _ in range(40):
            if g.over:
                break
            i = g.turn()[0]
            g.action(i, g.ai_command(i))

    def test_ai_takes_mate_in_one(self):
        g = game_from('6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1')
        self.assertEqual(g.ai_command(0), 'a1a8')


if __name__ == '__main__':
    unittest.main()

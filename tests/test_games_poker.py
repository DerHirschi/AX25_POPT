import cli  # noqa: F401  (import order of PoPT, see ENTWICKLER_HANDBUCH 5.3)
import random
import unittest

from games.game_base import GameError
from games.game_poker import Poker, eval5, best_hand, side_pots, hand_name
from games_fake import FakeLink, make_manager


def rank(cards):
    return eval5(cards.split())


class TestHandEval(unittest.TestCase):
    def test_categories(self):
        order = ['As Ks Qs Js Ts', '9h 8h 7h 6h 5h', 'Ac Ad Ah As 2c', 'Kc Kd Kh 2s 2c',
                 '2h 7h 9h Jh Ah', '5c 6d 7h 8s 9c', 'Qc Qd Qh 3s 2c', 'Jc Jd 4h 4s Ac',
                 'Tc Td 4h 5s Ac', 'Ac Kd 9h 5s 3c']
        ranks = [rank(h) for h in order]
        self.assertEqual(ranks, sorted(ranks, reverse=True))
        self.assertEqual(hand_name(ranks[0], 0), 'Royal Flush')
        self.assertEqual(hand_name(ranks[1], 1), 'Straight flush')

    def test_wheel(self):
        self.assertEqual(rank('Ah 2c 3d 4s 5h'), (4, 5))
        self.assertLess(rank('Ah 2c 3d 4s 5h'), rank('2c 3d 4s 5h 6c'))
        # steel wheel is a straight flush, not a royal flush
        r = rank('Ah 2h 3h 4h 5h')
        self.assertEqual(r, (8, 5))
        self.assertEqual(hand_name(r, 1), 'Straight flush')

    def test_kickers(self):
        self.assertGreater(rank('Ac Ad Kh 7s 2c'), rank('Ah As Qh 7d 2d'))
        self.assertGreater(rank('Kc Kd 5h 5s 2c'), rank('Kh Ks 4h 4d Ad'))
        self.assertEqual(rank('Kc Kd 5h 5s 2c'), rank('Kh Ks 5c 5d 2d'))
        self.assertGreater(rank('3c 3d 3h As Ac'), rank('2c 2d 2h Ks Kc'))

    def test_best_of_seven(self):
        self.assertEqual(best_hand('As Ks 2h 3d Qs Js Ts'.split())[0], 8)
        self.assertEqual(best_hand('2c 2d 2h 2s 9c 9d Ac'.split()), (7, 2, 14))

    def test_side_pots(self):
        # A all-in 50, B and C 200 each, C folded later
        self.assertEqual(side_pots([50, 200, 200], {0, 1}), [[150, [0, 1]], [300, [1]]])
        self.assertEqual(side_pots([100, 100, 100], {0, 1, 2}), [[300, [0, 1, 2]]])
        self.assertEqual(side_pots([10, 100, 40], {1, 2}), [[90, [1, 2]], [60, [1]]])


def fixed(game, holes, board):
    """ replace the dealt cards of the running hand """
    for i, h in enumerate(holes):
        if h:
            game.hole[i] = h.split()
    rest = [c for c in board.split()]
    game.deck = list(reversed(rest))


class TestHoldemFlow(unittest.TestCase):
    def new(self, n=2, seed=3):
        g = Poker([f'P{i}' for i in range(n)], rng=random.Random(seed))
        g.start()
        return g

    def test_heads_up_blinds_and_order(self):
        g = self.new(2)
        self.assertEqual(g.button, 0)
        self.assertEqual(g.bet, [5, 10])            # button = small blind
        self.assertEqual(g.turn(), [0])             # button acts first pre-flop
        g.action(0, 'C')
        self.assertEqual(g.turn(), [1])             # big blind option
        g.action(1, 'C')
        self.assertEqual(len(g.board), 3)
        self.assertEqual(g.turn(), [1])             # post-flop: big blind first

    def test_three_players_order(self):
        g = self.new(3)
        self.assertEqual(g.bet, [0, 5, 10])
        self.assertEqual(g.turn(), [0])             # UTG = button
        g.action(0, 'C')
        g.action(1, 'C')
        self.assertEqual(g.turn(), [2])
        g.action(2, 'R 20')
        self.assertEqual(g.cur_bet, 30)
        self.assertEqual(g.turn(), [0])             # betting reopened

    def test_invalid_actions(self):
        g = self.new(2)
        with self.assertRaises(GameError):
            g.action(1, 'C')                        # not his turn
        with self.assertRaises(GameError) as e:
            g.action(0, 'CHECK')                    # 5 to call
        self.assertEqual(e.exception.key, 'e_check')
        with self.assertRaises(GameError) as e:
            g.action(0, 'R 5')                      # min raise 10
        self.assertEqual(e.exception.key, 'e_minraise')
        with self.assertRaises(GameError):
            g.action(0, 'R 5000')
        with self.assertRaises(GameError):
            g.action(0, 'R x')
        with self.assertRaises(GameError):
            g.action(0, 'XYZ')
        self.assertEqual(g.stacks, [495, 490])      # nothing changed

    def test_fold_uncontested(self):
        g = self.new(2)
        g.action(0, 'F')
        self.assertEqual(g.hand_no, 2)              # next hand: blinds already posted again
        self.assertEqual([s + c for s, c in zip(g.stacks, g.contrib)], [495, 505])

    def test_showdown_and_split(self):
        g = self.new(2)
        fixed(g, ['Ah Kh', 'Ad Kd'], '2c 7s 9d Js 3h')
        out = g.action(0, 'C')
        while g.hand_no == 1:
            out.extend(g.action(g.turn()[0], 'C'))
        self.assertEqual(g.hand_no, 2)
        self.assertEqual(g.stacks[0] + g.stacks[1] + sum(g.contrib), 1000)
        texts = [m for m in out.msgs if m[1] == 'pot_win']
        self.assertEqual(sorted(texts[0][2][0].split(', ')), ['P0', 'P1'])  # split pot

    def test_all_in_run_out_and_side_pot(self):
        g = self.new(3)
        g.stacks[0] = 40                            # short stack (button, not in blinds)
        fixed(g, ['Ah As', 'Kh Ks', '2c 7d'], '3c 4d 9s Th Jc')
        g.action(0, 'A')
        g.action(1, 'A')
        g.action(2, 'F')
        # board run out, A wins the main pot 40+40+10, B gets back the rest
        self.assertEqual(g.hand_no, 2)
        self.assertEqual(g.stacks[0] + g.contrib[0], 90)
        self.assertEqual(sum(g.stacks) + sum(g.contrib), 1040)

    def test_leave_folds_and_ends_game(self):
        g = self.new(2)
        out = g.leave(0)
        self.assertTrue(g.over)
        self.assertEqual(g.winners, [1])
        self.assertTrue(any(m[1] == 'wins' for m in out.msgs))

    def test_timeout_checks_or_folds(self):
        g = self.new(2)
        g.timeout(0)                                # must call 5 -> fold
        self.assertEqual([s + c for s, c in zip(g.stacks, g.contrib)], [495, 505])
        for _ in range(10):                         # 3 timeouts in a row: the player leaves
            if g.over:
                break
            g.timeout(g.turn()[0])
        self.assertTrue(g.over)
        self.assertEqual(len(g.winners), 1)

    def test_chip_conservation_random(self):
        for seed in range(6):
            n = 2 + seed % 4
            g = Poker([f'P{i}' for i in range(n)], rng=random.Random(seed))
            g.start()
            steps = 0
            while not g.over and steps < 3000:
                i = g.turn()[0]
                g.action(i, g.ai_command(i))
                steps += 1
                self.assertEqual(sum(g.stacks) + sum(g.contrib), n * Poker.START_STACK)
                self.assertTrue(all(s >= 0 for s in g.stacks))


class TestPokerPrivacy(unittest.TestCase):
    def test_hole_cards_only_for_owner(self):
        gm, _ = make_manager(seed=7)
        links = [FakeLink(f'DL{i}ABC', lang=i % 2) for i in range(3)]
        gm.create(links[0], 'POKER')
        gm.join(links[1], 1)
        gm.join(links[2], 1)
        gm.input(links[0], 'START')
        watcher = FakeLink('DL9W')
        gm.watch(watcher, 1)
        tb = gm.tables[1]
        game = tb.game
        rng = random.Random(1)
        for _ in range(300):
            if game.over:
                break
            # before every action: nobody holds the hole cards of an active other player
            for i, lk in enumerate(links):
                txt = lk.take()
                seen_by = [j for j, other in enumerate(links) if j != i]
                for j in seen_by:
                    if game.hole[j] and j in game.in_hand:
                        self.assertNotIn(' '.join(game.hole[j]) + '  (', txt)
            w = watcher.take()
            for j in range(3):
                if game.hole[j]:
                    self.assertNotIn('Karten: ' + ' '.join(game.hole[j]), w)
                    self.assertNotIn('cards: ' + ' '.join(game.hole[j]), w)
            i = game.turn()[0]
            gm.input(links[i], rng.choice(['C', 'C', 'C', 'F', 'R 20']))
            gm.input(links[(i + 1) % 3], '.')       # views never contain foreign cards
            view = links[(i + 1) % 3].out[-1]
            for j in range(3):
                if j != (i + 1) % 3 and game.hole[j]:
                    self.assertNotIn(' '.join(game.hole[j]), view)


if __name__ == '__main__':
    unittest.main()

"""
Texas Hold'em (no limit), 2-6 seats, humans and computer players mixed.

Rules: blinds 5/10, start stack 500, dealer button moves every hand. Heads-up
the button posts the small blind and acts first before the flop. Betting:
F fold, C check/call, R <n> raise by n (or bet n), A all-in. Minimum raise =
the last raise (at least the big blind). Side pots for all-in players. The
next hand starts automatically; the game ends when only one player has chips.

Simplification (documented): an all-in that is smaller than a full raise also
reopens the betting for players that already acted.

Secrets: hole cards only go to their owner (Out.to(idx)); the public view
never contains them. At the showdown the hands of the remaining players are
shown to everybody (as at a real table), folded hands never.
"""
from itertools import combinations

from games.game_base import GameBase, GameError, Out, Tx, parse_words

RANKS = '23456789TJQKA'
SUITS = 'shdc'
RANK_VAL = {r: i + 2 for i, r in enumerate(RANKS)}

HAND_NAMES = (
    ('Hoechste Karte', 'High card'),
    ('Paar', 'Pair'),
    ('Zwei Paare', 'Two pair'),
    ('Drilling', 'Three of a kind'),
    ('Strasse', 'Straight'),
    ('Flush', 'Flush'),
    ('Full House', 'Full house'),
    ('Vierling', 'Four of a kind'),
    ('Straight Flush', 'Straight flush'),
    ('Royal Flush', 'Royal flush'),
)


def new_deck():
    return [r + s for r in RANKS for s in SUITS]


def cards_str(cards):
    return ' '.join(cards) if cards else '-'


def eval5(cards):
    """ -> comparable tuple (category, tie breakers ...) """
    vals = sorted((RANK_VAL[c[0]] for c in cards), reverse=True)
    flush = len(set(c[1] for c in cards)) == 1
    uniq = sorted(set(vals), reverse=True)
    straight_hi = 0
    if len(uniq) == 5:
        if uniq[0] - uniq[4] == 4:
            straight_hi = uniq[0]
        elif uniq == [14, 5, 4, 3, 2]:
            straight_hi = 5
    counts = {}
    for v in vals:
        counts[v] = counts.get(v, 0) + 1
    # groups sorted by (count, value)
    groups = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    shape = [c for _, c in groups]
    order = [v for v, _ in groups]
    if straight_hi and flush:
        return (8, straight_hi)
    if shape == [4, 1]:
        return (7,) + tuple(order)
    if shape == [3, 2]:
        return (6,) + tuple(order)
    if flush:
        return (5,) + tuple(vals)
    if straight_hi:
        return (4, straight_hi)
    if shape == [3, 1, 1]:
        return (3,) + tuple(order)
    if shape == [2, 2, 1]:
        return (2,) + tuple(order)
    if shape == [2, 1, 1, 1]:
        return (1,) + tuple(order)
    return (0,) + tuple(vals)


def best_hand(cards):
    if len(cards) < 5:
        return None
    return max(eval5(list(c)) for c in combinations(cards, 5))


def hand_name(rank, lang):
    if rank is None:
        return ''
    cat = rank[0]
    if cat == 8 and rank[1] == 14:
        cat = 9
    return HAND_NAMES[cat][0 if lang == 0 else 1]


def side_pots(contrib, live):
    """ contrib: list of chips per seat this hand; live: set of seats not folded
        -> list of [amount, [eligible seats]] """
    levels = sorted(set(c for c in contrib if c > 0))
    pots = []
    prev = 0
    for lv in levels:
        amount = sum(min(c, lv) - min(c, prev) for c in contrib)
        elig = sorted(i for i in live if contrib[i] >= lv)
        if not elig:
            if pots:
                pots[-1][0] += amount
            else:
                pots.append([amount, sorted(live)])
        elif pots and pots[-1][1] == elig:
            pots[-1][0] += amount
        else:
            pots.append([amount, elig])
        prev = lv
    return pots


class Poker(GameBase):
    key          = 'POKER'
    aliases      = ('HOLDEM', 'PK')
    title        = ("Texas Hold'em", "Texas Hold'em")
    min_players  = 2
    max_players  = 6
    has_ai       = True
    turn_timeout = 5 * 60
    start_view   = False        # the first hand announces everything
    START_STACK  = 500
    SB           = 5
    BB           = 10

    TXT = {
        'hand_start':  ('-- Hand {0}: Dealer {1}, SB {2} {3}, BB {4} {5}',
                        '-- Hand {0}: dealer {1}, SB {2} {3}, BB {4} {5}'),
        'your_cards':  ('Deine Karten: {0}  (Stack {1})', 'Your cards: {0}  (stack {1})'),
        'act':         ('{0}: {1}  (Pot {2})', '{0}: {1}  (pot {2})'),
        'a_fold':      ('Fold', 'fold'),
        'a_check':     ('Check', 'check'),
        'a_call':      ('Call {0}', 'call {0}'),
        'a_bet':       ('Bet {0}', 'bet {0}'),
        'a_raise':     ('Raise auf {0}', 'raise to {0}'),
        'a_allin':     ('All-in {0}', 'all-in {0}'),
        'street':      ('{0}: {1}  (Pot {2})', '{0}: {1}  (pot {2})'),
        'flop':        ('Flop', 'Flop'),
        'turn':        ('Turn', 'Turn'),
        'river':       ('River', 'River'),
        'prompt_chk':  ('Du: C=Check, R <n>=Bet, A=All-in ({0}), F=Fold', 'You: C=check, R <n>=bet, A=all-in ({0}), F=fold'),
        'prompt_call': ('Du: C=Call {0}, R <n>=Raise (min {1}), A=All-in ({2}), F=Fold',
                        'You: C=call {0}, R <n>=raise (min {1}), A=all-in ({2}), F=fold'),
        'show':        ('{0}: {1}  {2}', '{0}: {1}  {2}'),
        'pot_win':     ('{0} gewinnt {1}{2}', '{0} wins {1}{2}'),
        'with':        (' mit {0}', ' with {0}'),
        'returned':    ('{0} erhaelt {1} zurueck', '{0} gets {1} back'),
        'busted':      ('{0} ist pleite.', '{0} is broke.'),
        'e_check':     ('Check nicht moeglich, offen sind {0}. C = Call', 'Cannot check, {0} to call. C = call'),
        'e_amount':    ('Betrag fehlt/ungueltig: R <n>', 'Missing/invalid amount: R <n>'),
        'e_minraise':  ('Mindest-Erhoehung ist {0} (A = All-in).', 'Minimum raise is {0} (A = all-in).'),
        'e_stack':     ('Nicht genug Chips (Stack {0}). A = All-in', 'Not enough chips (stack {0}). A = all-in'),
        'timeout':     ('{0}: Zeit abgelaufen.', '{0}: time is up.'),
        'v_head':      ('Hand {0}  Pot {1}  Board: {2}', 'Hand {0}  pot {1}  board: {2}'),
        'v_cards':     ('Deine Karten: {0}  {1}', 'Your cards: {0}  {1}'),
        'v_fold':      ('fold', 'fold'),
        'v_allin':     ('all-in', 'all-in'),
        'v_out':       ('raus', 'out'),
        'help':        (
            "Poker: C = Check/Call   R <n> = Bet/Raise um n   A = All-in   F = Fold",
            "Poker: C = check/call   R <n> = bet/raise by n   A = all-in   F = fold"),
        'rules':       (
            "Texas Hold'em, No Limit. 2 verdeckte Karten je Spieler, 5 Gemeinschafts-\r"
            "karten (Flop 3, Turn 1, River 1). Blinds 5/10, Start 500 Chips.\r"
            "Setzrunden: Pre-Flop, Flop, Turn, River, dann Showdown. Die beste Hand aus\r"
            "5 der 7 Karten gewinnt den Pot (Side-Pots bei All-in).\r"
            "Reihenfolge: Royal Flush, Straight Flush, Vierling, Full House, Flush,\r"
            "Strasse, Drilling, Zwei Paare, Paar, hoechste Karte.\r"
            "Mindest-Erhoehung = letzte Erhoehung (mind. Big Blind).",
            "Texas Hold'em, no limit. 2 hole cards per player, 5 community cards\r"
            "(flop 3, turn 1, river 1). Blinds 5/10, start stack 500.\r"
            "Betting rounds: pre-flop, flop, turn, river, then showdown. The best hand\r"
            "of 5 out of 7 cards wins the pot (side pots for all-in players).\r"
            "Ranking: royal flush, straight flush, four of a kind, full house, flush,\r"
            "straight, three of a kind, two pair, pair, high card.\r"
            "Minimum raise = last raise (at least the big blind)."),
    }

    def __init__(self, names, rng=None):
        super().__init__(names, rng)
        n = len(self.names)
        self.stacks   = [self.START_STACK] * n
        self.gone     = set()       # left the table
        self.button   = -1
        self.hand_no  = 0
        self.timeouts = [0] * n
        self._reset_hand()

    def _reset_hand(self):
        n = len(self.names)
        self.deck     = []
        self.hole     = [[] for _ in range(n)]
        self.board    = []
        self.in_hand  = set()
        self.folded   = set()
        self.contrib  = [0] * n     # whole hand
        self.bet      = [0] * n     # this street
        self.cur_bet  = 0
        self.min_raise = self.BB
        self.acted    = set()
        self.to_act   = None

    # ------------------------------------------------------------ helpers
    def _seats_from(self, start, pool):
        """ seats of pool in table order after start """
        n = len(self.names)
        return [(start + k) % n for k in range(1, n + 1) if (start + k) % n in pool]

    def _live(self):
        return self.in_hand - self.folded

    def _can_act(self):
        return set(i for i in self._live() if self.stacks[i] > 0)

    def pot(self):
        return sum(self.contrib)

    def _put(self, i, amount):
        amount = max(0, min(amount, self.stacks[i]))
        self.stacks[i]  -= amount
        self.bet[i]     += amount
        self.contrib[i] += amount
        return amount

    # -------------------------------------------------------------- flow
    def start(self):
        return self._new_hand()

    def turn(self):
        if self.over or self.to_act is None:
            return []
        return [self.to_act]

    def _new_hand(self):
        out = Out()
        alive = [i for i in range(len(self.names)) if self.stacks[i] > 0 and i not in self.gone]
        self._reset_hand()
        if len(alive) < 2:
            return self.finish(out, alive)
        self.hand_no += 1
        self.in_hand = set(alive)
        self.button = self._seats_from(self.button, self.in_hand)[0]
        order = self._seats_from(self.button, self.in_hand)     # button is last
        if len(alive) == 2:
            sb, bb = self.button, order[0]
        else:
            sb, bb = order[0], order[1]
        sb_amt = self._put(sb, self.SB)
        bb_amt = self._put(bb, self.BB)
        self.cur_bet = max(self.bet)
        self.min_raise = self.BB
        self.deck = new_deck()
        self.rng.shuffle(self.deck)
        for i in order:
            self.hole[i] = [self.deck.pop(), self.deck.pop()]
        out.all('hand_start', self.hand_no, self.names[self.button],
                self.names[sb], sb_amt, self.names[bb], bb_amt)
        for i in order:
            out.to(i, 'your_cards', cards_str(self.hole[i]), self.stacks[i])
        self.to_act = None
        self._next_actor(bb, out)
        return out

    def _next_actor(self, last, out):
        """ find the next player to act after seat last or close the round """
        for i in self._seats_from(last, self._can_act()):
            if i not in self.acted or self.bet[i] < self.cur_bet:
                self.to_act = i
                self._prompt(out)
                return
        self.to_act = None
        self._end_round(out)

    def _prompt(self, out):
        i = self.to_act
        need = self.cur_bet - self.bet[i]
        if need <= 0:
            out.to(i, 'prompt_chk', self.stacks[i])
        else:
            out.to(i, 'prompt_call', min(need, self.stacks[i]), self.min_raise, self.stacks[i])
        out.others(i, 'turn_of', self.names[i])

    def _end_round(self, out):
        live = self._live()
        if len(live) == 1:
            return self._award_uncontested(out, live.pop())
        # next street
        self.bet = [0] * len(self.names)
        self.cur_bet = 0
        self.min_raise = self.BB
        self.acted = set()
        if len(self.board) == 5:
            return self._showdown(out)
        if len(self.board) == 0:
            self.board += [self.deck.pop(), self.deck.pop(), self.deck.pop()]
            name = 'flop'
        elif len(self.board) == 3:
            self.board.append(self.deck.pop())
            name = 'turn'
        else:
            self.board.append(self.deck.pop())
            name = 'river'
        out.all('street', Tx(name), cards_str(self.board), self.pot())
        if len(self._can_act()) < 2:
            return self._end_round(out)         # all-in: run the board out
        self._next_actor(self.button, out)

    def _award_uncontested(self, out, winner):
        amount = self.pot()
        self.stacks[winner] += amount
        out.all('pot_win', self.names[winner], amount, '')
        return self._hand_done(out)

    def _showdown(self, out):
        live = self._live()
        ranks = {}
        for i in self._seats_from(self.button, live):
            ranks[i] = best_hand(self.hole[i] + self.board)
            out.all('show', self.names[i], cards_str(self.hole[i]), Tx('hand_' + str(self._cat(ranks[i]))))
        for amount, elig in side_pots(self.contrib, live):
            if len(elig) == 1:              # uncalled chips go back
                self.stacks[elig[0]] += amount
                out.all('returned', self.names[elig[0]], amount)
                continue
            best = max(ranks[i] for i in elig)
            winners = [i for i in self._seats_from(self.button, set(elig)) if ranks[i] == best]
            share, rest = divmod(amount, len(winners))
            for k, w in enumerate(winners):
                self.stacks[w] += share + (1 if k < rest else 0)
            out.all('pot_win', ', '.join(self.names[w] for w in winners), amount,
                    Tx('with', Tx('hand_' + str(self._cat(best)))))
        return self._hand_done(out)

    @staticmethod
    def _cat(rank):
        return 9 if rank[0] == 8 and rank[1] == 14 else rank[0]

    def _hand_done(self, out):
        self.to_act = None
        for i in sorted(self.in_hand):
            if self.stacks[i] == 0 and i not in self.gone:
                out.all('busted', self.names[i])
        self.in_hand = set()
        return out.extend(self._new_hand())

    # ------------------------------------------------------------ input
    def action(self, idx, line):
        if self.over:
            raise GameError('game_over')
        if idx != self.to_act:
            raise GameError('not_your_turn')
        cmd, args = parse_words(line)
        need = self.cur_bet - self.bet[idx]
        stack = self.stacks[idx]
        if cmd in ('F', 'FOLD'):
            return self._do(idx, 'fold')
        if cmd in ('C', 'CHECK', 'CALL', 'K'):
            if cmd == 'CHECK' and need > 0:
                raise GameError('e_check', need)
            return self._do(idx, 'call')
        if cmd in ('A', 'ALLIN', 'ALL'):
            return self._do(idx, 'allin')
        if cmd in ('R', 'B', 'RAISE', 'BET'):
            try:
                n = int(args[0])
            except (IndexError, ValueError):
                raise GameError('e_amount')
            if n <= 0:
                raise GameError('e_amount')
            total = need + n
            if total > stack:
                raise GameError('e_stack', stack)
            if total == stack:
                return self._do(idx, 'allin')
            if n < self.min_raise:
                raise GameError('e_minraise', self.min_raise)
            return self._do(idx, 'raise', n)
        raise GameError('bad_cmd')

    def _do(self, idx, what, n=0):
        out = Out()
        self.timeouts[idx] = 0
        need = self.cur_bet - self.bet[idx]
        bet_before = self.cur_bet
        if what == 'fold':
            self.folded.add(idx)
            txt = Tx('a_fold')
        elif what == 'call':
            if need <= 0:
                txt = Tx('a_check')
            else:
                paid = self._put(idx, need)
                txt = Tx('a_allin', self.bet[idx]) if self.stacks[idx] == 0 else Tx('a_call', paid)
        else:
            amount = self.stacks[idx] if what == 'allin' else need + n
            self._put(idx, amount)
            if self.bet[idx] > self.cur_bet:
                raise_by = self.bet[idx] - self.cur_bet
                if raise_by >= self.min_raise:
                    self.min_raise = raise_by
                self.cur_bet = self.bet[idx]
                self.acted = set()              # betting reopened
            if what == 'allin':
                txt = Tx('a_allin', self.bet[idx])
            elif bet_before == 0:
                txt = Tx('a_bet', self.bet[idx])
            else:
                txt = Tx('a_raise', self.bet[idx])
        self.acted.add(idx)
        out.all('act', self.names[idx], txt, self.pot())
        if len(self._live()) == 1:
            self.to_act = None
            return self._award_uncontested(out, next(iter(self._live())))
        self._next_actor(idx, out)
        return out

    def leave(self, idx):
        """ player left the table: folds now, takes no part in later hands """
        out = Out()
        if self.over or idx in self.gone:
            return out
        self.gone.add(idx)
        out.all('resigned', self.names[idx])
        if idx in self.in_hand and idx not in self.folded:
            if self.to_act == idx:
                return out.extend(self._do(idx, 'fold'))
            self.folded.add(idx)
            if len(self._live()) == 1:
                self.to_act = None
                return self._award_uncontested(out, next(iter(self._live())))
        return out

    def timeout(self, idx):
        """ automatic check (or fold); the third timeout in a row removes the player """
        out = Out().all('timeout', self.names[idx])
        count = self.timeouts[idx] + 1
        if count >= 3:
            return out.extend(self.leave(idx))
        if idx == self.to_act:
            out.extend(self._do(idx, 'call' if self.cur_bet <= self.bet[idx] else 'fold'))
        self.timeouts[idx] = count
        return out

    # ------------------------------------------------------------- view
    def view(self, idx, lang):
        lines = [self.t('v_head', lang, self.hand_no, self.pot(), cards_str(self.board))]
        for i, name in enumerate(self.names):
            if i in self.gone:
                continue
            mark = '*' if i == self.to_act else ' '
            flags = []
            if i == self.button:
                flags.append('D')
            if i in self.folded:
                flags.append(self.t('v_fold', lang))
            elif i in self.in_hand and self.stacks[i] == 0:
                flags.append(self.t('v_allin', lang))
            elif i not in self.in_hand:
                flags.append(self.t('v_out', lang))
            if self.bet[i]:
                flags.append(str(self.bet[i]))
            lines.append(f'{mark}{name:<9}{self.stacks[i]:>5} {" ".join(flags)}'.rstrip())
        if idx is not None and self.hole[idx] and idx in self.in_hand:
            rank = best_hand(self.hole[idx] + self.board)
            lines.append(self.t('v_cards', lang, cards_str(self.hole[idx]), hand_name(rank, lang)).rstrip())
        return '\r'.join(lines)

    def status(self, idx, lang):
        if not self.over and idx == self.to_act:
            o = Out()
            self._prompt(o)
            return self.t(o.msgs[0][1], lang, *o.msgs[0][2])
        return super().status(idx, lang)

    # --------------------------------------------------------------- AI
    def _strength(self, idx):
        """ 0 .. ~1 """
        cards = self.hole[idx]
        if len(self.board) < 3:
            a, b = sorted((RANK_VAL[c[0]] for c in cards), reverse=True)
            s = (a + b) / 28.0
            if a == b:
                s = 0.55 + a / 30.0
            if cards[0][1] == cards[1][1]:
                s += 0.05
            if a - b == 1:
                s += 0.03
            return min(s, 1.0)
        rank = best_hand(cards + self.board)
        board_rank = best_hand(self.board) if len(self.board) == 5 else None
        s = 0.15 + rank[0] * 0.12 + rank[1] / 200.0
        if board_rank is not None and rank == board_rank:
            s = 0.2                 # we only play the board
        return min(s, 1.0)

    def ai_command(self, idx):
        s = self._strength(idx) + self.rng.uniform(-0.08, 0.08)
        need = self.cur_bet - self.bet[idx]
        stack = self.stacks[idx]
        pot = self.pot()
        if need <= 0:
            if s > 0.62 and stack > self.min_raise:
                n = max(self.min_raise, min(stack - 1, int(pot * (0.5 if s < 0.8 else 0.9))))
                return f'R {n}' if n < stack else 'A'
            return 'C'
        odds = need / float(pot + need)
        if s > 0.85 and stack > need + self.min_raise and self.rng.random() < 0.5:
            n = max(self.min_raise, int(pot * 0.7))
            return f'R {n}' if need + n < stack else 'A'
        if s > odds + 0.25 or (need <= self.BB and s > 0.3):
            return 'C'
        if self.rng.random() < 0.05:
            return 'C'
        return 'F'


# hand names as text keys (for Tx at the showdown)
for _i, (_de, _en) in enumerate(HAND_NAMES):
    Poker.TXT['hand_' + str(_i)] = (_de, _en)

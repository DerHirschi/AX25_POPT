"""
Tic-Tac-Toe for two players (or against the computer, which plays perfectly).
Input: field 1-9 (like a phone keypad: 1 = top left) or a1..c3.
"""
from games.game_base import GameBase, GameError, Out, parse_words

LINES = ((0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6))
PIECE = ('X', 'O')


def winner(b):
    for a, c, d in LINES:
        if b[a] is not None and b[a] == b[c] == b[d]:
            return b[a]
    return None


class TicTacToe(GameBase):
    key          = 'TTT'
    aliases      = ('TICTACTOE', 'XO')
    title        = ('Tic-Tac-Toe', 'Tic-tac-toe')
    has_ai       = True
    auto_default = True
    turn_timeout = 10 * 60

    TXT = {
        'you_play': ('Du spielst {0}.', 'You play {0}.'),
        'move':     ('{0}: {1}', '{0}: {1}'),
        'e_field':  ('Feld 1-9 angeben.', 'Give a field 1-9.'),
        'e_taken':  ('Feld {0} ist besetzt.', 'Field {0} is taken.'),
        'help':     ('Tic-Tac-Toe: Feld 1-9 (1 = oben links).', 'Tic-tac-toe: field 1-9 (1 = top left).'),
        'rules':    ('Tic-Tac-Toe: drei in einer Reihe gewinnt. Felder 1-9 von oben links.',
                     'Tic-tac-toe: three in a row wins. Fields 1-9 from the top left.'),
    }

    def __init__(self, names, rng=None):
        super().__init__(names, rng)
        self.b = [None] * 9
        self.side = 0

    def start(self):
        out = Out().to(0, 'you_play', 'X').to(1, 'you_play', 'O')
        return out.to(0, 'your_turn')

    def turn(self):
        return [] if self.over else [self.side]

    @staticmethod
    def _field(txt):
        txt = txt.lower()
        if len(txt) == 1 and txt in '123456789':
            return int(txt) - 1
        if len(txt) == 2 and txt[0] in 'abc' and txt[1] in '123':
            return (3 - int(txt[1])) * 3 + 'abc'.index(txt[0])
        return None

    def action(self, idx, line):
        if self.over:
            raise GameError('game_over')
        cmd, _ = parse_words(line)
        if cmd in ('RESIGN', 'AUFGEBEN'):
            return self.leave(idx)
        if idx != self.side:
            raise GameError('not_your_turn')
        f = self._field(cmd)
        if f is None:
            raise GameError('e_field')
        if self.b[f] is not None:
            raise GameError('e_taken', f + 1)
        self.b[f] = idx
        out = Out().all('move', self.names[idx], f + 1)
        if winner(self.b) is not None:
            return self.finish(out, [idx])
        if None not in self.b:
            return self.finish(out, [])
        self.side = 1 - idx
        return out.to(self.side, 'your_turn')

    def view(self, idx, lang):
        rows = []
        for r in range(3):
            rows.append(' ' + ' | '.join(PIECE[v] if v is not None else str(r * 3 + c + 1)
                                         for c, v in enumerate(self.b[r * 3:r * 3 + 3])))
        return '\r---+---+---\r'.join(rows)

    _memo = {}

    def _minimax(self, side):
        key = (tuple(self.b), side)
        val = self._memo.get(key)
        if val is None:
            val = self._memo[key] = self._minimax_calc(side)
        return val

    def _minimax_calc(self, side):
        w = winner(self.b)
        if w is not None:
            return 1 if w == side else -1
        if None not in self.b:
            return 0
        best = -2
        for f in range(9):
            if self.b[f] is None:
                self.b[f] = side
                best = max(best, -self._minimax(1 - side))
                self.b[f] = None
        return best

    def ai_command(self, idx):
        best, best_val = [], -3
        for f in range(9):
            if self.b[f] is None:
                self.b[f] = idx
                val = -self._minimax(1 - idx)
                self.b[f] = None
                if val > best_val:
                    best, best_val = [f], val
                elif val == best_val:
                    best.append(f)
        return str(self.rng.choice(best) + 1)

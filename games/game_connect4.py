"""
Vierer-Reihe / Four in a Row: 7 columns x 6 rows, two players.

Input: the column number 1-7. Four in a row (horizontal, vertical or
diagonal) wins, a full board is a draw.
"""
from games.game_base import GameBase, GameError, Out, parse_words

COLS, ROWS = 7, 6
PIECE = ('O', 'X')


class Connect4(GameBase):
    key          = 'C4'
    aliases      = ('VIER', 'CONNECT4', 'CONNECT', '4G')
    title        = ('Vierer-Reihe', 'Four in a Row')
    has_ai       = True
    turn_timeout = 15 * 60
    auto_default = True         # 9 short lines: the board after every move is cheap
    AI_DEPTH     = 4          # ~30 ms per move on a PC, also ok on a Raspberry Pi

    TXT = {
        'you_play': ('Du spielst {0}.', 'You play {0}.'),
        'move':     ('{0}: {1}', '{0}: {1}'),
        'e_col':    ('Spalte 1-7 angeben.', 'Give a column 1-7.'),
        'e_full':   ('Spalte {0} ist voll.', 'Column {0} is full.'),
        'help':     ('Vierer-Reihe: Spaltennummer 1-7 eingeben.', 'Four in a Row: enter the column 1-7.'),
        'rules':    ('Vierer-Reihe: 7 Spalten, 6 Reihen. Abwechselnd einen Stein in eine Spalte\r'
                     'werfen. Vier in einer Reihe (waagerecht, senkrecht, diagonal) gewinnt,\r'
                     'volles Brett = unentschieden.',
                     'Four in a Row: 7 columns, 6 rows. Drop a stone into a column in turn.\r'
                     'Four in a row (horizontal, vertical, diagonal) wins, full board = draw.'),
    }

    def __init__(self, names, rng=None):
        super().__init__(names, rng)
        self.grid = [[None] * COLS for _ in range(ROWS)]     # grid[row][col], row 0 = bottom
        self.side = 0
        self.moves = 0

    def start(self):
        out = Out()
        out.to(0, 'you_play', 'O')
        out.to(1, 'you_play', 'X')
        out.to(0, 'your_turn')
        return out

    def turn(self):
        return [] if self.over else [self.side]

    def drop_row(self, col):
        for r in range(ROWS):
            if self.grid[r][col] is None:
                return r
        return None

    def wins(self, r, c, side):
        for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
            n = 1
            for sgn in (1, -1):
                rr, cc = r + dr * sgn, c + dc * sgn
                while 0 <= rr < ROWS and 0 <= cc < COLS and self.grid[rr][cc] == side:
                    n += 1
                    rr += dr * sgn
                    cc += dc * sgn
            if n >= 4:
                return True
        return False

    def action(self, idx, line):
        if self.over:
            raise GameError('game_over')
        cmd, _ = parse_words(line)
        if cmd in ('RESIGN', 'AUFGEBEN'):
            return self.leave(idx)
        if idx != self.side:
            raise GameError('not_your_turn')
        try:
            col = int(cmd) - 1
        except ValueError:
            raise GameError('e_col')
        if not 0 <= col < COLS:
            raise GameError('e_col')
        r = self.drop_row(col)
        if r is None:
            raise GameError('e_full', col + 1)
        out = Out()
        self.grid[r][col] = idx
        self.moves += 1
        out.all('move', self.names[idx], col + 1)
        if self.wins(r, col, idx):
            return self.finish(out, [idx])
        if self.moves == ROWS * COLS:
            return self.finish(out, [])
        self.side = 1 - idx
        out.to(self.side, 'your_turn')
        return out

    def view(self, idx, lang):
        lines = [' 1 2 3 4 5 6 7']
        for r in range(ROWS - 1, -1, -1):
            lines.append('|' + ' '.join('.' if v is None else PIECE[v] for v in self.grid[r]) + '|')
        lines.append('+-------------+')
        return '\r'.join(lines)

    # ------------------------------------------------------------------ AI
    def _score_window(self, w, side):
        own, opp, empty = w.count(side), w.count(1 - side), w.count(None)
        if own == 4:
            return 1000
        if own == 3 and empty == 1:
            return 5
        if own == 2 and empty == 2:
            return 2
        if opp == 3 and empty == 1:
            return -4
        return 0

    def _heur(self, side):
        g = self.grid
        s = sum(3 for r in range(ROWS) if g[r][3] == side)
        for r in range(ROWS):
            for c in range(COLS):
                for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                    er, ec = r + 3 * dr, c + 3 * dc
                    if 0 <= er < ROWS and 0 <= ec < COLS:
                        s += self._score_window([g[r + k * dr][c + k * dc] for k in range(4)], side)
        return s

    def _negamax(self, depth, side, alpha, beta):
        cols = [c for c in (3, 2, 4, 1, 5, 0, 6) if self.grid[ROWS - 1][c] is None]
        if not cols:
            return 0
        if depth == 0:
            return self._heur(side) - self._heur(1 - side)
        best = -10 ** 9
        for c in cols:
            r = self.drop_row(c)
            self.grid[r][c] = side
            if self.wins(r, c, side):
                val = 100000 + depth
            else:
                val = -self._negamax(depth - 1, 1 - side, -beta, -alpha)
            self.grid[r][c] = None
            best = max(best, val)
            alpha = max(alpha, val)
            if alpha >= beta:
                break
        return best

    def ai_command(self, idx):
        best, best_val = None, None
        for c in (3, 2, 4, 1, 5, 0, 6):
            r = self.drop_row(c)
            if r is None:
                continue
            self.grid[r][c] = idx
            if self.wins(r, c, idx):
                val = 10 ** 7
            else:
                val = -self._negamax(self.AI_DEPTH - 1, 1 - idx, -10 ** 9, 10 ** 9)
            self.grid[r][c] = None
            val += self.rng.uniform(0, 1)
            if best_val is None or val > best_val:
                best, best_val = c, val
        return str(best + 1)

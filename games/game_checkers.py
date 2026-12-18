"""
Dame (checkers) for two players on 8x8.

Rule set "PoPT-Dame" (= the common German / international style on 8x8):
  * 12 pieces each on the dark squares (a1 is dark), white (o) starts at rows
    1-3 and moves first.
  * Men move one square diagonally forward and capture forward AND backward
    by jumping over an adjacent enemy piece.
  * Kings (O / X) are "flying": they move and capture over any distance along
    a diagonal (one enemy piece per jump, landing anywhere behind it).
  * Capturing is mandatory; with several captures the player chooses freely
    (no majority rule), but a started capture sequence must be completed.
  * Captured pieces are removed after the whole move and cannot be jumped
    twice (they block the path until then).
  * A man that ENDS its move on the last row becomes a king (passing the last
    row during a multi-capture does not promote).
  * A player without pieces or without a legal move loses.
  * Draw: by agreement (DRAW), or 25 moves of each side with kings only and
    without capture.

Input: 'c3-d4', 'c3d4', multiple captures 'a3xc5xe7' (every landing square);
start and end square are enough when the path is unique ('a3xe7').
"""
from games.game_base import GameBase, GameError, Out, Tx, parse_words

FILES = 'abcdefgh'
DIAG = ((1, 1), (-1, 1), (1, -1), (-1, -1))


def sq(f, r):
    return r * 8 + f


def name(s):
    return FILES[s % 8] + str(s // 8 + 1)


def parse_sq(t):
    if len(t) == 2 and t[0] in FILES and t[1] in '12345678':
        return FILES.index(t[0]) + 8 * (int(t[1]) - 1)
    return None


class Board:
    def __init__(self):
        self.b = ['.'] * 64
        for r in range(8):
            for f in range(8):
                if (f + r) % 2 == 0:
                    if r < 3:
                        self.b[sq(f, r)] = 'o'
                    elif r > 4:
                        self.b[sq(f, r)] = 'x'

    @staticmethod
    def side(p):
        return 0 if p in 'oO' else 1 if p in 'xX' else None

    def moves(self, side):
        """ -> list of (path squares, captured squares); captures only if any exist """
        caps = []
        steps = []
        for s, p in enumerate(self.b):
            if self.side(p) != side:
                continue
            king = p.isupper()
            caps += self._captures(s, s, p, king, side, [], [s])
            if not caps:
                steps += self._steps(s, king, side)
        return caps if caps else steps

    def _steps(self, s, king, side):
        res = []
        f, r = s % 8, s // 8
        fwd = 1 if side == 0 else -1
        for df, dr in DIAG:
            if not king and dr != fwd:
                continue
            ff, rr = f + df, r + dr
            while 0 <= ff < 8 and 0 <= rr < 8 and self.b[sq(ff, rr)] == '.':
                res.append(([s, sq(ff, rr)], []))
                if not king:
                    break
                ff += df
                rr += dr
        return res

    def _captures(self, start, s, p, king, side, taken, path):
        res = []
        f, r = s % 8, s // 8
        for df, dr in DIAG:
            ff, rr = f + df, r + dr
            # flying king: slide over empty squares (the start square counts as empty)
            if king:
                while 0 <= ff < 8 and 0 <= rr < 8 and (self.b[sq(ff, rr)] == '.' or sq(ff, rr) == start):
                    ff += df
                    rr += dr
            if not (0 <= ff < 8 and 0 <= rr < 8):
                continue
            victim = sq(ff, rr)
            if self.side(self.b[victim]) != 1 - side or victim in taken:
                continue
            lf, lr = ff + df, rr + dr
            landings = []
            while 0 <= lf < 8 and 0 <= lr < 8 and (self.b[sq(lf, lr)] == '.' or sq(lf, lr) == start):
                landings.append(sq(lf, lr))
                if not king:
                    break
                lf += df
                lr += dr
            for land in landings:
                more = self._captures(start, land, p, king, side, taken + [victim], path + [land])
                if more:
                    res += more
                else:
                    res.append((path + [land], taken + [victim]))
        return res

    def apply(self, path, taken):
        p = self.b[path[0]]
        self.b[path[0]] = '.'
        for t in taken:
            self.b[t] = '.'
        end = path[-1]
        if p == 'o' and end // 8 == 7:
            p = 'O'
        elif p == 'x' and end // 8 == 0:
            p = 'X'
        self.b[end] = p
        return p

    def count(self, side):
        return sum(1 for p in self.b if self.side(p) == side)


class Checkers(GameBase):
    key          = 'DAME'
    aliases      = ('CHECKERS', 'DRAUGHTS', 'DA')
    title        = ('Dame', 'Checkers')
    has_ai       = True
    turn_timeout = 30 * 60
    DRAW_MOVES   = 50          # half moves with kings only, without capture

    TXT = {
        'move':     ('{0}: {1}', '{0}: {1}'),
        'you_play': ('Du spielst {0} ({1}).', 'You play {0} ({1}).'),
        'must_cap': ('Schlagpflicht! Moeglich: {0}', 'You must capture: {0}'),
        'crowned':  ('Dame!', 'King!'),
        'no_moves': ('{0} kann nicht mehr ziehen.', '{0} cannot move.'),
        'ambig':    ('Mehrdeutig, bitte alle Felder angeben: {0}', 'Ambiguous, give every square: {0}'),
        'draw_rule': ('25 Damenzuege ohne Schlagen.', '25 king moves without capture.'),
        'v_count':  ('o: {0}  x: {1}  {2}', 'o: {0}  x: {1}  {2}'),
        'help':     ('Dame: Zug c3-d4, Schlagen a3xc5 oder a3xc5xe7\r'
                     'DRAW = Remis anbieten/annehmen, RESIGN = aufgeben',
                     'Checkers: move c3-d4, capture a3xc5 or a3xc5xe7\r'
                     'DRAW = offer/accept a draw, RESIGN = resign'),
        'rules':    ('Dame 8x8 (PoPT-Regeln): Steine ziehen 1 Feld diagonal vorwaerts, schlagen\r'
                     'vor- und rueckwaerts. Damen ziehen und schlagen beliebig weit (fliegend).\r'
                     'Schlagpflicht, freie Wahl bei mehreren Schlagzuegen, Schlagfolge muss zu\r'
                     'Ende gefuehrt werden. Geschlagene Steine verschwinden erst nach dem Zug.\r'
                     'Umwandlung zur Dame nur, wenn der Zug auf der letzten Reihe endet.\r'
                     'Wer keinen Stein oder keinen Zug mehr hat, verliert. Remis: DRAW oder\r'
                     '25 Damenzuege je Seite ohne Schlagen. o/O = Weiss, x/X = Schwarz.',
                     'Checkers 8x8 (PoPT rules): men move 1 square diagonally forward and capture\r'
                     'forward and backward. Kings move and capture any distance (flying kings).\r'
                     'Capturing is mandatory, free choice between captures, a capture sequence\r'
                     'must be completed. Captured pieces are removed after the move.\r'
                     'A man is crowned only if the move ends on the last row.\r'
                     'No pieces or no legal move = lost. Draw: DRAW or 25 king moves per side\r'
                     'without capture. o/O = white, x/X = black.'),
        'v_last':   ('Letzter Zug: {0}', 'Last move: {0}'),
    }

    def __init__(self, names, rng=None):
        super().__init__(names, rng)
        self.board = Board()
        self.side = 0
        self.quiet = 0
        self.last = ''

    def start(self):
        out = Out()
        out.to(0, 'you_play', Tx('white'), 'o')
        out.to(1, 'you_play', Tx('black'), 'x')
        out.to(0, 'your_turn')
        return out

    def turn(self):
        return [] if self.over else [self.side]

    @staticmethod
    def move_str(path, taken):
        return ('x' if taken else '-').join(name(s) for s in path)

    def action(self, idx, line):
        if self.over:
            raise GameError('game_over')
        cmd, _ = parse_words(line)
        if cmd in ('DRAW', 'REMIS'):
            return self.offer_draw(idx)
        if cmd in ('RESIGN', 'AUFGEBEN'):
            return self.leave(idx)
        if idx != self.side:
            raise GameError('not_your_turn')
        txt = line.strip().lower().replace(':', 'x')
        for sep in ('x', '-', ' ', ','):
            txt = txt.replace(sep, ' ')
        parts = txt.split()
        if len(parts) == 1 and len(parts[0]) % 2 == 0 and len(parts[0]) >= 4:
            parts = [parts[0][i:i + 2] for i in range(0, len(parts[0]), 2)]
        squares = [parse_sq(p) for p in parts]
        if len(squares) < 2 or None in squares:
            raise GameError('bad_move', line.strip()[:20])
        legal = self.board.moves(self.side)
        exact = [m for m in legal if m[0] == squares]
        if not exact and len(squares) == 2:
            exact = [m for m in legal if m[0][0] == squares[0] and m[0][-1] == squares[1]]
            if len(exact) > 1:
                raise GameError('ambig', ' '.join(self.move_str(*m) for m in exact[:4]))
        if not exact:
            if legal and legal[0][1]:
                raise GameError('must_cap', ' '.join(self.move_str(*m) for m in legal[:6]))
            raise GameError('bad_move', line.strip()[:20])
        return self._play(idx, *exact[0])

    def _play(self, idx, path, taken):
        out = Out()
        self.clear_draw_offer(idx)
        before = self.board.b[path[0]]
        after = self.board.apply(path, taken)
        self.last = self.move_str(path, taken)
        out.all('move', self.names[idx], self.last)
        if before != after:
            out.all('crowned')
        if taken or before.islower():
            self.quiet = 0
        else:
            self.quiet += 1
        self.side = 1 - self.side
        if not self.board.moves(self.side):
            out.all('no_moves', self.names[self.side])
            return self.finish(out, [idx])
        if self.quiet >= self.DRAW_MOVES:
            out.all('draw_rule')
            return self.finish(out, [])
        out.to(self.side, 'your_turn')
        return out

    def view(self, idx, lang):
        b = self.board.b
        flip = idx == 1
        ranks = range(8) if flip else range(7, -1, -1)
        files = range(7, -1, -1) if flip else range(8)
        head = '  ' + ' '.join(FILES[f] for f in files)
        lines = [head]
        for r in ranks:
            row = []
            for f in files:
                p = b[sq(f, r)]
                row.append(p if (f + r) % 2 == 0 else ' ')
            lines.append(str(r + 1) + ' ' + ' '.join(row))
        lines.append(head)
        lines.append(self.t('v_count', lang, self.board.count(0), self.board.count(1),
                            self.t('v_last', lang, self.last) if self.last else ''))
        return '\r'.join(x.rstrip() for x in lines)

    def ai_command(self, idx):
        legal = self.board.moves(idx)
        best, best_score = None, None
        for path, taken in legal:
            saved = list(self.board.b)
            self.board.apply(path, taken)
            score = self._eval(idx)
            replies = self.board.moves(1 - idx)
            if not replies:
                score += 1000
            else:
                worst = 0
                for rp, rt in replies:
                    if rt:
                        loss = sum(3 if self.board.b[t].isupper() else 1 for t in rt)
                        worst = max(worst, loss)
                score -= worst
            self.board.b = saved
            score += self.rng.uniform(0, 0.5)
            if best_score is None or score > best_score:
                best, best_score = (path, taken), score
        return self.move_str(*best)

    def _eval(self, side):
        s = 0
        for i, p in enumerate(self.board.b):
            sd = self.board.side(p)
            if sd is None:
                continue
            v = 3 if p.isupper() else 1 + (i // 8 if sd == 0 else 7 - i // 8) * 0.05
            s += v if sd == side else -v
        return s

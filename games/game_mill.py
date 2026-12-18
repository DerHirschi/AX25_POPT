"""
Muehle / Nine Men's Morris for two players.

Rules: 9 stones each. Phase 1 place, phase 2 move to an adjacent point,
with 3 stones left a player may jump to any free point. Closing a mill
(3 in a row on a line) removes an enemy stone; stones in a mill are protected
unless all enemy stones are in mills. A player with fewer than 3 stones or
without a legal move (phase 2) loses. Draw: DRAW by agreement or 50 moves of
each side without a mill.

Points as on a chess board: a1 d1 g1 / b2 d2 f2 / c3 d3 e3 / a4 b4 c4 e4 f4 g4
/ c5 d5 e5 / b6 d6 f6 / a7 d7 g7. Input: 'd2' (place), 'd2-d3' (move),
after a mill the stone to remove: 'a7' (or with the move: 'd2-d3 a7').
"""
from games.game_base import GameBase, GameError, Out, Tx, parse_words

POINTS = ('a1', 'd1', 'g1', 'b2', 'd2', 'f2', 'c3', 'd3', 'e3',
          'a4', 'b4', 'c4', 'e4', 'f4', 'g4', 'c5', 'd5', 'e5',
          'b6', 'd6', 'f6', 'a7', 'd7', 'g7')
MILLS = (
    ('a1', 'd1', 'g1'), ('b2', 'd2', 'f2'), ('c3', 'd3', 'e3'), ('a4', 'b4', 'c4'),
    ('e4', 'f4', 'g4'), ('c5', 'd5', 'e5'), ('b6', 'd6', 'f6'), ('a7', 'd7', 'g7'),
    ('a1', 'a4', 'a7'), ('b2', 'b4', 'b6'), ('c3', 'c4', 'c5'), ('d1', 'd2', 'd3'),
    ('d5', 'd6', 'd7'), ('e3', 'e4', 'e5'), ('f2', 'f4', 'f6'), ('g1', 'g4', 'g7'),
)
ADJ = {p: set() for p in POINTS}
for _m in MILLS:
    for _a, _b in ((_m[0], _m[1]), (_m[1], _m[2])):
        ADJ[_a].add(_b)
        ADJ[_b].add(_a)

PIECE = ('O', 'X')
# drawing: row -> template, the points are filled in at their columns
TEMPLATE = (
    ('7', 'o-----o-----o'),
    ('6', '| o---o---o |'),
    ('5', '| | o-o-o | |'),
    ('4', 'o-o-o   o-o-o'),
    ('3', '| | o-o-o | |'),
    ('2', '| o---o---o |'),
    ('1', 'o-----o-----o'),
)


class Mill(GameBase):
    key          = 'MILL'
    aliases      = ('MUEHLE', 'MORRIS', 'MI')
    title        = ('Muehle', 'Mill')
    has_ai       = True
    turn_timeout = 20 * 60
    STONES       = 9
    DRAW_MOVES   = 100      # half moves without a mill in the moving phase

    TXT = {
        'you_play':  ('Du spielst {0} ({1}).', 'You play {0} ({1}).'),
        'move':      ('{0}: {1}', '{0}: {1}'),
        'mill':      ('Muehle! Welchen Stein nimmst du? (Feld)', 'Mill! Which stone do you take? (point)'),
        'removed':   ('{0} nimmt {1}.', '{0} takes {1}.'),
        'place_hint': ('Setze einen Stein (z.B. d2), noch {0}.', 'Place a stone (e.g. d2), {0} left.'),
        'move_hint': ('Ziehe (z.B. d2-d3).', 'Move (e.g. d2-d3).'),
        'fly_hint':  ('Du darfst springen (z.B. a1-g7).', 'You may jump (e.g. a1-g7).'),
        'e_point':   ('Kein Feld: {0}', 'No point: {0}'),
        'e_occupied': ('Feld {0} ist besetzt.', 'Point {0} is occupied.'),
        'e_place':   ('Setzphase: nur ein Feld angeben (z.B. d2).', 'Placing phase: give one point (e.g. d2).'),
        'e_own':     ('Auf {0} steht kein eigener Stein.', 'No own stone on {0}.'),
        'e_adj':     ('{0} ist nicht benachbart.', '{0} is not adjacent.'),
        'e_remove':  ('Diesen Stein darfst du nicht nehmen: {0}', 'You cannot take that stone: {0}'),
        'blocked':   ('{0} kann nicht mehr ziehen.', '{0} cannot move.'),
        'too_few':   ('{0} hat nur noch 2 Steine.', '{0} has only 2 stones left.'),
        'draw_rule': ('50 Zuege ohne Muehle.', '50 moves without a mill.'),
        'v_info':    ('O: {0} ({1} zu setzen)  X: {2} ({3} zu setzen)', 'O: {0} ({1} to place)  X: {2} ({3} to place)'),
        'help':      ('Muehle: setzen d2, ziehen d2-d3, nach einer Muehle das Feld des\r'
                      'Steins, den du nimmst (a7). DRAW = Remis, RESIGN = aufgeben',
                      'Mill: place d2, move d2-d3, after a mill the point of the stone\r'
                      'you take (a7). DRAW = draw, RESIGN = resign'),
        'rules':     ('Muehle: je 9 Steine. Erst setzen, dann auf ein Nachbarfeld ziehen; mit 3\r'
                      'Steinen darf man springen. Drei in einer Reihe = Muehle: einen gegnerischen\r'
                      'Stein nehmen (nicht aus einer Muehle, ausser alle stehen in Muehlen).\r'
                      'Verloren hat, wer nur noch 2 Steine hat oder nicht mehr ziehen kann.\r'
                      'Remis: DRAW oder 50 Zuege je Seite ohne Muehle.',
                      'Mill (Nine Men\'s Morris): 9 stones each. Place them, then move to an\r'
                      'adjacent point; with 3 stones a player may jump. Three in a row = mill:\r'
                      'take an enemy stone (not from a mill unless all are in mills).\r'
                      'A player with 2 stones or without a legal move loses.\r'
                      'Draw: DRAW or 50 moves per side without a mill.'),
    }

    def __init__(self, names, rng=None):
        super().__init__(names, rng)
        self.board = {p: None for p in POINTS}
        self.to_place = [self.STONES, self.STONES]
        self.side = 0
        self.removing = False
        self.quiet = 0

    # -------------------------------------------------------------- rules
    def count(self, side):
        return sum(1 for v in self.board.values() if v == side)

    def in_mill(self, p, side=None):
        side = self.board[p] if side is None else side
        return any(p in m and all(self.board[q] == side for q in m) for m in MILLS)

    def removable(self, side):
        """ stones of side that may be taken """
        stones = [p for p in POINTS if self.board[p] == side]
        free = [p for p in stones if not self.in_mill(p)]
        return free or stones

    def flying(self, side):
        return self.to_place[side] == 0 and self.count(side) == 3

    def moves(self, side):
        """ -> list of (from or None, to) """
        empty = [p for p in POINTS if self.board[p] is None]
        if self.to_place[side]:
            return [(None, p) for p in empty]
        res = []
        for p in POINTS:
            if self.board[p] != side:
                continue
            targets = empty if self.flying(side) else [q for q in ADJ[p] if self.board[q] is None]
            res += [(p, q) for q in targets]
        return res

    # ---------------------------------------------------------------- flow
    def start(self):
        out = Out()
        out.to(0, 'you_play', Tx('white'), 'O')
        out.to(1, 'you_play', Tx('black'), 'X')
        out.to(0, 'place_hint', self.STONES)
        return out

    def turn(self):
        return [] if self.over else [self.side]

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
        parts = line.strip().lower().replace('-', ' ').replace(',', ' ').replace('x', ' ').split()
        for p in parts:
            if p not in self.board:
                raise GameError('e_point', p[:6])
        if not parts:
            raise GameError('bad_cmd')
        if self.removing:
            return self._remove(idx, parts[0])
        if self.to_place[idx]:
            fr, to, rest = None, parts[0], parts[1:]
            if self.board[to] is not None:
                raise GameError('e_occupied', to)
        else:
            if len(parts) < 2:
                raise GameError('move_hint')
            fr, to, rest = parts[0], parts[1], parts[2:]
            if self.board[fr] != idx:
                raise GameError('e_own', fr)
            if self.board[to] is not None:
                raise GameError('e_occupied', to)
            if not self.flying(idx) and to not in ADJ[fr]:
                raise GameError('e_adj', to)
        if rest:
            # combined 'd2-d3 a7': check the removal before changing anything
            self._do_move(idx, fr, to)
            ok = self.in_mill(to) and rest[0] in self.removable(1 - idx)
            self._undo_move(idx, fr, to)
            if not ok:
                raise GameError('e_remove', rest[0])
        out = self._move(idx, fr, to)
        if rest and self.removing:
            out.extend(self._remove(idx, rest[0]))
        return out

    def _do_move(self, idx, fr, to):
        if fr is None:
            self.to_place[idx] -= 1
        else:
            self.board[fr] = None
        self.board[to] = idx

    def _undo_move(self, idx, fr, to):
        self.board[to] = None
        if fr is None:
            self.to_place[idx] += 1
        else:
            self.board[fr] = idx

    def _move(self, idx, fr, to):
        out = Out()
        self.clear_draw_offer(idx)
        self._do_move(idx, fr, to)
        out.all('move', self.names[idx], to if fr is None else fr + '-' + to)
        if self.in_mill(to):
            self.removing = True
            self.quiet = 0
            out.to(idx, 'mill')
            return out
        if fr is not None:
            self.quiet += 1
        return self._next(out, idx)

    def _remove(self, idx, p):
        if self.board.get(p) != 1 - idx or p not in self.removable(1 - idx):
            raise GameError('e_remove', p)
        out = Out()
        self.board[p] = None
        self.removing = False
        out.all('removed', self.names[idx], p)
        return self._next(out, idx)

    def _next(self, out, idx):
        other = 1 - idx
        if self.to_place[other] == 0 and self.count(other) < 3:
            out.all('too_few', self.names[other])
            return self.finish(out, [idx])
        if not self.moves(other):
            out.all('blocked', self.names[other])
            return self.finish(out, [idx])
        if self.quiet >= self.DRAW_MOVES:
            out.all('draw_rule')
            return self.finish(out, [])
        self.side = other
        if self.to_place[other]:
            out.to(other, 'place_hint', self.to_place[other])
        elif self.flying(other):
            out.to(other, 'fly_hint')
        else:
            out.to(other, 'your_turn')
        return out

    # ---------------------------------------------------------------- view
    def view(self, idx, lang):
        lines = []
        for row, tpl in TEMPLATE:
            chars = list(tpl)
            for col, ch in enumerate(tpl):
                if ch == 'o':
                    p = 'abcdefg'[col // 2] + row
                    v = self.board[p]
                    chars[col] = '.' if v is None else PIECE[v]
            lines.append(row + ' ' + ''.join(chars))
        lines.append('  a b c d e f g')
        lines.append(self.t('v_info', lang, self.count(0), self.to_place[0], self.count(1), self.to_place[1]))
        return '\r'.join(lines)

    # ------------------------------------------------------------------ AI
    def ai_command(self, idx):
        other = 1 - idx
        if self.removing:
            cands = self.removable(other)
            # take a stone that is about to close a mill, else random
            best = [p for p in cands if self._threat(p, other)]
            return self.rng.choice(best or cands)
        best, best_score = None, None
        for fr, to in self.moves(idx):
            self._do_move(idx, fr, to)
            score = 0.0
            if self.in_mill(to):
                score += 10
            # block opponent: a point where the opponent would close a mill
            self.board[to] = other
            if self.in_mill(to, other):
                score += 6
            self.board[to] = idx
            score += 0.3 * len(ADJ[to]) + self.rng.uniform(0, 1)
            if fr is not None and self.in_mill(fr, idx):
                score += 1.5            # opening a mill to close it again later
            self._undo_move(idx, fr, to)
            if best_score is None or score > best_score:
                best, best_score = (fr, to), score
        fr, to = best
        return to if fr is None else fr + '-' + to

    def _threat(self, p, side):
        """ stone p of side is part of a line with 2 own stones and an empty point """
        for m in MILLS:
            if p in m:
                vals = [self.board[q] for q in m]
                if vals.count(side) == 2 and vals.count(None) == 1:
                    return True
        return False

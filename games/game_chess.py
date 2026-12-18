"""
Chess for two players (FIDE rules).

Legal move generation with check, castling (not out of/through/into check),
en passant, promotion (Q/R/B/N, default queen), checkmate, stalemate,
50-move rule, threefold repetition and insufficient material (automatic
draw). Draw by agreement with DRAW.

Input: coordinates 'e2e4', 'e2-e4', 'e7e8q', castling 'O-O' / '0-0-0' or
standard algebraic notation 'Nf3', 'exd5', 'O-O', 'e8=Q'. Moves are announced
in SAN ('Nf3+'), the shortest common form.

Board: index = rank * 8 + file (a1 = 0, h8 = 63); white = upper case.
"""
from games.game_base import GameBase, GameError, Out, Tx, parse_words

FILES = 'abcdefgh'
N_OFF = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
K_OFF = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
B_DIR = ((1, 1), (1, -1), (-1, 1), (-1, -1))
R_DIR = ((1, 0), (-1, 0), (0, 1), (0, -1))
VALUE = {'P': 100, 'N': 300, 'B': 315, 'R': 500, 'Q': 900, 'K': 0}
START = 'RNBQKBNRPPPPPPPP' + '.' * 32 + 'pppppppprnbqkbnr'


def sq_name(sq):
    return FILES[sq % 8] + str(sq // 8 + 1)


def sq_parse(txt):
    if len(txt) == 2 and txt[0] in FILES and txt[1] in '12345678':
        return FILES.index(txt[0]) + 8 * (int(txt[1]) - 1)
    return None


def is_white(p):
    return p.isupper()


class Position:
    """ board state + rules (no I/O) """

    def __init__(self):
        self.board = list(START)
        self.white = True               # side to move
        self.castle = set('KQkq')
        self.ep = None                  # en passant target square
        self.half = 0                   # half moves since capture/pawn move
        self.full = 1
        self.history = {}
        self._remember()

    @classmethod
    def from_fen(cls, fen):
        pos = cls()
        parts = fen.split()
        rows = parts[0].split('/')
        board = []
        for row in reversed(rows):
            for ch in row:
                board += ['.'] * int(ch) if ch.isdigit() else [ch]
        pos.board = board
        pos.white = parts[1] == 'w'
        pos.castle = set(parts[2]) - {'-'}
        pos.ep = sq_parse(parts[3]) if parts[3] != '-' else None
        pos.half = int(parts[4]) if len(parts) > 4 else 0
        pos.full = int(parts[5]) if len(parts) > 5 else 1
        pos.history = {}
        pos._remember()
        return pos

    def perft(self, depth):
        if depth == 0:
            return 1
        n = 0
        for mv in self.legal_moves():
            u = self.make(mv)
            n += self.perft(depth - 1) if depth > 1 else 1
            self.unmake(u)
        return n

    def key(self):
        return ''.join(self.board), self.white, ''.join(sorted(self.castle)), self.ep

    def _remember(self):
        k = self.key()
        self.history[k] = self.history.get(k, 0) + 1

    def own(self, p):
        return p != '.' and is_white(p) == self.white

    # ------------------------------------------------------------ attacks
    def attacked(self, sq, by_white):
        b = self.board
        f, r = sq % 8, sq // 8
        # pawns
        dr = -1 if by_white else 1
        pawn = 'P' if by_white else 'p'
        for df in (-1, 1):
            ff, rr = f + df, r + dr
            if 0 <= ff < 8 and 0 <= rr < 8 and b[rr * 8 + ff] == pawn:
                return True
        knight, king = ('N', 'K') if by_white else ('n', 'k')
        for df, dr2 in N_OFF:
            ff, rr = f + df, r + dr2
            if 0 <= ff < 8 and 0 <= rr < 8 and b[rr * 8 + ff] == knight:
                return True
        for df, dr2 in K_OFF:
            ff, rr = f + df, r + dr2
            if 0 <= ff < 8 and 0 <= rr < 8 and b[rr * 8 + ff] == king:
                return True
        for dirs, pieces in ((B_DIR, 'BQ'), (R_DIR, 'RQ')):
            if not by_white:
                pieces = pieces.lower()
            for df, dr2 in dirs:
                ff, rr = f + df, r + dr2
                while 0 <= ff < 8 and 0 <= rr < 8:
                    p = b[rr * 8 + ff]
                    if p != '.':
                        if p in pieces:
                            return True
                        break
                    ff += df
                    rr += dr2
        return False

    def king_sq(self, white):
        return self.board.index('K' if white else 'k')

    def in_check(self, white=None):
        if white is None:
            white = self.white
        return self.attacked(self.king_sq(white), not white)

    # -------------------------------------------------------------- moves
    def pseudo_moves(self):
        """ (from, to, promo) """
        b = self.board
        res = []
        for sq in range(64):
            p = b[sq]
            if p == '.' or is_white(p) != self.white:
                continue
            f, r = sq % 8, sq // 8
            up = p.upper()
            if up == 'P':
                d = 1 if self.white else -1
                last = 7 if self.white else 0
                start = 1 if self.white else 6
                promos = ('q', 'r', 'b', 'n')
                to = sq + 8 * d
                if 0 <= to < 64 and b[to] == '.':
                    if to // 8 == last:
                        res += [(sq, to, x) for x in promos]
                    else:
                        res.append((sq, to, None))
                        to2 = sq + 16 * d
                        if r == start and b[to2] == '.':
                            res.append((sq, to2, None))
                for df in (-1, 1):
                    ff = f + df
                    if not 0 <= ff < 8:
                        continue
                    to = (r + d) * 8 + ff
                    if not 0 <= to < 64:
                        continue
                    t = b[to]
                    if (t != '.' and is_white(t) != self.white) or to == self.ep:
                        if to // 8 == last:
                            res += [(sq, to, x) for x in promos]
                        else:
                            res.append((sq, to, None))
            elif up in 'NK':
                for df, dr in (N_OFF if up == 'N' else K_OFF):
                    ff, rr = f + df, r + dr
                    if 0 <= ff < 8 and 0 <= rr < 8:
                        to = rr * 8 + ff
                        if not self.own(b[to]):
                            res.append((sq, to, None))
                if up == 'K':
                    res += self._castle_moves(sq)
            else:
                dirs = B_DIR if up == 'B' else R_DIR if up == 'R' else B_DIR + R_DIR
                for df, dr in dirs:
                    ff, rr = f + df, r + dr
                    while 0 <= ff < 8 and 0 <= rr < 8:
                        to = rr * 8 + ff
                        if b[to] == '.':
                            res.append((sq, to, None))
                        else:
                            if not self.own(b[to]):
                                res.append((sq, to, None))
                            break
                        ff += df
                        rr += dr
        return res

    def _castle_moves(self, sq):
        res = []
        w = self.white
        home = 4 if w else 60
        if sq != home or self.in_check(w):
            return res
        b = self.board
        rook = 'R' if w else 'r'
        if ('K' if w else 'k') in self.castle and b[home + 3] == rook \
                and b[home + 1] == '.' and b[home + 2] == '.' \
                and not self.attacked(home + 1, not w) and not self.attacked(home + 2, not w):
            res.append((home, home + 2, None))
        if ('Q' if w else 'q') in self.castle and b[home - 4] == rook \
                and b[home - 1] == '.' and b[home - 2] == '.' and b[home - 3] == '.' \
                and not self.attacked(home - 1, not w) and not self.attacked(home - 2, not w):
            res.append((home, home - 2, None))
        return res

    def make(self, mv):
        """ -> undo info """
        fr, to, promo = mv
        b = self.board
        p = b[fr]
        undo = (mv, p, b[to], set(self.castle), self.ep, self.half, self.full, None)
        captured = b[to]
        b[to] = p
        b[fr] = '.'
        extra = None
        if p in 'Pp':
            if to == self.ep:
                cap_sq = to - 8 if p == 'P' else to + 8
                captured = b[cap_sq]
                b[cap_sq] = '.'
                extra = ('ep', cap_sq, captured)
            if promo:
                b[to] = promo.upper() if p == 'P' else promo.lower()
        if p in 'Kk' and abs(to - fr) == 2:
            if to > fr:
                b[fr + 1], b[fr + 3] = b[fr + 3], '.'
            else:
                b[fr - 1], b[fr - 4] = b[fr - 4], '.'
            extra = ('castle',)
        # castling rights
        for s, right in ((4, 'KQ'), (60, 'kq'), (0, 'Q'), (7, 'K'), (56, 'q'), (63, 'k')):
            if fr == s or to == s:
                self.castle -= set(right)
        self.ep = (fr + to) // 2 if p in 'Pp' and abs(to - fr) == 16 else None
        self.half = 0 if p in 'Pp' or captured != '.' else self.half + 1
        if not self.white:
            self.full += 1
        self.white = not self.white
        return undo[:-1] + (extra,)

    def unmake(self, undo):
        (fr, to, promo), p, old_to, castle, ep, half, full, extra = undo
        b = self.board
        b[fr] = p
        b[to] = old_to
        if extra:
            if extra[0] == 'ep':
                b[extra[1]] = extra[2]
            elif extra[0] == 'castle':
                if to > fr:
                    b[fr + 3], b[fr + 1] = b[fr + 1], '.'
                else:
                    b[fr - 4], b[fr - 1] = b[fr - 1], '.'
        self.castle, self.ep, self.half, self.full = castle, ep, half, full
        self.white = not self.white

    def legal_moves(self):
        res = []
        for mv in self.pseudo_moves():
            u = self.make(mv)
            if not self.in_check(not self.white):
                res.append(mv)
            self.unmake(u)
        return res

    def insufficient(self):
        pieces = [(p, i) for i, p in enumerate(self.board) if p not in '.Kk']
        if not pieces:
            return True
        if len(pieces) == 1 and pieces[0][0] in 'NBnb':
            return True
        if all(p in 'Bb' for p, _ in pieces):
            colors = set((i % 8 + i // 8) % 2 for _, i in pieces)
            return len(colors) == 1
        return False

    # ---------------------------------------------------------------- SAN
    def san(self, mv, legal=None):
        fr, to, promo = mv
        p = self.board[fr].upper()
        if p == 'K' and abs(to - fr) == 2:
            s = 'O-O' if to > fr else 'O-O-O'
        else:
            capture = self.board[to] != '.' or (p == 'P' and to == self.ep)
            if p == 'P':
                s = (FILES[fr % 8] + 'x' if capture else '') + sq_name(to)
                if promo:
                    s += '=' + promo.upper()
            else:
                legal = legal if legal is not None else self.legal_moves()
                others = [m for m in legal if m[1] == to and m[0] != fr and self.board[m[0]].upper() == p]
                dis = ''
                if others:
                    if all(m[0] % 8 != fr % 8 for m in others):
                        dis = FILES[fr % 8]
                    elif all(m[0] // 8 != fr // 8 for m in others):
                        dis = str(fr // 8 + 1)
                    else:
                        dis = sq_name(fr)
                s = p + dis + ('x' if capture else '') + sq_name(to)
        u = self.make(mv)
        if self.in_check():
            s += '#' if not self.legal_moves() else '+'
        self.unmake(u)
        return s

    def parse(self, text, legal):
        """ text -> legal move or None """
        t = text.strip().replace('+', '').replace('#', '').replace('!', '').replace('?', '')
        tl = t.lower().replace('0', 'o')
        if tl in ('o-o', 'oo', 'o-o-o', 'ooo'):
            home = 4 if self.white else 60
            to = home + 2 if tl in ('o-o', 'oo') else home - 2
            return self._pick(legal, home, to, None)
        # coordinates: e2e4 e2-e4 e2xe4 e7e8q e7-e8=q
        c = tl.replace('-', '').replace('x', '').replace('=', '').replace(':', '')
        if len(c) in (4, 5) and sq_parse(c[:2]) is not None and sq_parse(c[2:4]) is not None:
            fr, to = sq_parse(c[:2]), sq_parse(c[2:4])
            promo = c[4] if len(c) == 5 else None
            if promo is not None and promo not in 'qrbn':
                return None
            if promo is None and any(m[0] == fr and m[1] == to and m[2] for m in legal):
                promo = 'q'
            return self._pick(legal, fr, to, promo)
        return self._parse_san(t, legal)

    @staticmethod
    def _pick(legal, fr, to, promo):
        for m in legal:
            if m[0] == fr and m[1] == to and m[2] == promo:
                return m
        return None

    def _parse_san(self, t, legal):
        t = t.replace('x', '').replace(':', '').replace('-', '')
        promo = None
        if '=' in t:
            t, promo = t.split('=', 1)
            promo = promo[:1].lower()
        elif len(t) >= 3 and t[-1].upper() in 'QRBN' and t[-2] in '18':
            promo = t[-1].lower()
            t = t[:-1]
        if len(t) < 2:
            return None
        dest = sq_parse(t[-2:].lower())
        if dest is None:
            return None
        head = t[:-2]
        cands = []
        # piece letter: upper case, or lower case n/r/q/k (b is ambiguous: try pawn first)
        piece = None
        if head and head[0] in 'NBRQK':
            piece, head = head[0], head[1:]
        elif head and head[0] in 'nrqk':
            piece, head = head[0].upper(), head[1:]
        if len(head) > 2:
            return None
        if piece is None:
            if len(head) > 1 or (head and head[0].lower() not in FILES):
                return None
            cands = [m for m in legal if self.board[m[0]].upper() == 'P' and m[1] == dest]
            if head:
                cands = [m for m in cands if FILES[m[0] % 8] == head[0].lower()]
            if not cands and head and head[0] == 'b':
                piece, head = 'B', head[1:]
        if piece is not None:
            cands = [m for m in legal if self.board[m[0]].upper() == piece and m[1] == dest]
            for ch in head.lower():
                if ch in FILES:
                    cands = [m for m in cands if FILES[m[0] % 8] == ch]
                elif ch in '12345678':
                    cands = [m for m in cands if str(m[0] // 8 + 1) == ch]
                else:
                    return None
        if any(m[2] for m in cands):
            cands = [m for m in cands if m[2] == (promo or 'q')]
        if len(cands) == 1:
            return cands[0]
        return None

    # ----------------------------------------------------------- evaluate
    def material(self):
        s = 0
        for i, p in enumerate(self.board):
            if p == '.':
                continue
            v = VALUE[p.upper()]
            f, r = i % 8, i // 8
            if p.upper() in 'NBP':
                v += 10 - 3 * (abs(3.5 - f) + abs(3.5 - r))
            s += v if is_white(p) else -v
        return s


class Chess(GameBase):
    key          = 'CHESS'
    aliases      = ('SCHACH', 'CH')
    title        = ('Schach', 'Chess')
    has_ai       = True
    turn_timeout = 30 * 60

    TXT = {
        'move':      ('{0}: {1}', '{0}: {1}'),
        'you_play':  ('Du spielst {0}.', 'You play {0}.'),
        'check':     ('Schach!', 'Check!'),
        'mate':      ('Schachmatt.', 'Checkmate.'),
        'stalemate': ('Patt.', 'Stalemate.'),
        'fifty':     ('50-Zuege-Regel.', '50 move rule.'),
        'rep':       ('Dreifache Stellungswiederholung.', 'Threefold repetition.'),
        'material':  ('Kein Matt mehr moeglich.', 'Insufficient material.'),
        'help':      ('Schach: Zug e2e4, e2-e4, e7e8q, O-O, O-O-O oder Nf3, exd5\r'
                      'DRAW = Remis anbieten/annehmen, RESIGN = aufgeben',
                      'Chess: move e2e4, e2-e4, e7e8q, O-O, O-O-O or Nf3, exd5\r'
                      'DRAW = offer/accept a draw, RESIGN = resign'),
        'rules':     ('Schach nach FIDE-Regeln: Rochade, en passant, Umwandlung (Standard Dame),\r'
                      'Schachmatt, Patt, 50-Zuege-Regel, dreifache Wiederholung und zu wenig Material\r'
                      '(automatisch Remis). Grossbuchstaben = Weiss, Kleinbuchstaben = Schwarz.\r'
                      'K Koenig, Q Dame, R Turm, B Laeufer, N Springer, P Bauer.',
                      'Chess, FIDE rules: castling, en passant, promotion (default queen), checkmate,\r'
                      'stalemate, 50 move rule, threefold repetition and insufficient material\r'
                      '(automatic draw). Upper case = white, lower case = black.\r'
                      'K king, Q queen, R rook, B bishop, N knight, P pawn.'),
        'v_last':    ('Letzter Zug: {0}', 'Last move: {0}'),
    }

    def __init__(self, names, rng=None):
        super().__init__(names, rng)
        self.pos = Position()
        self.last = ''
        self._legal = None

    def legal(self):
        if self._legal is None:
            self._legal = self.pos.legal_moves()
        return self._legal

    def start(self):
        out = Out()
        out.to(0, 'you_play', Tx('white'))
        out.to(1, 'you_play', Tx('black'))
        out.to(0, 'your_turn')
        return out

    def turn(self):
        if self.over:
            return []
        return [0 if self.pos.white else 1]

    def action(self, idx, line):
        if self.over:
            raise GameError('game_over')
        cmd, _ = parse_words(line)
        if cmd in ('DRAW', 'REMIS'):
            return self.offer_draw(idx)
        if cmd in ('RESIGN', 'AUFGEBEN'):
            return self.leave(idx)
        if idx not in self.turn():
            raise GameError('not_your_turn')
        mv = self.pos.parse(line, self.legal())
        if mv is None:
            raise GameError('bad_move', line.strip()[:12])
        return self._play(idx, mv)

    def _play(self, idx, mv):
        out = Out()
        self.clear_draw_offer(idx)
        san = self.pos.san(mv, self.legal())
        self.pos.make(mv)
        self.pos._remember()
        self._legal = None
        self.last = san
        out.all('move', self.names[idx], san)
        legal = self.legal()
        nxt = 1 - idx
        if not legal:
            if self.pos.in_check():
                out.all('mate')
                return self.finish(out, [idx])
            out.all('stalemate')
            return self.finish(out, [])
        if self.pos.half >= 100:
            out.all('fifty')
            return self.finish(out, [])
        if self.pos.history.get(self.pos.key(), 0) >= 3:
            out.all('rep')
            return self.finish(out, [])
        if self.pos.insufficient():
            out.all('material')
            return self.finish(out, [])
        out.to(nxt, 'your_turn')
        return out

    def view(self, idx, lang):
        b = self.pos.board
        black_view = idx == 1
        ranks = range(8) if black_view else range(7, -1, -1)
        files = range(7, -1, -1) if black_view else range(8)
        head = '  ' + ' '.join(FILES[f] for f in files)
        lines = [head]
        for r in ranks:
            lines.append(str(r + 1) + ' ' + ' '.join(b[r * 8 + f] for f in files))
        lines.append(head)
        if self.last:
            lines.append(self.t('v_last', lang, self.last))
        return '\r'.join(lines)

    # ------------------------------------------------------------------ AI
    def ai_command(self, idx):
        pos = self.pos
        legal = self.legal()
        sign = 1 if pos.white else -1
        best, best_score = None, None
        for mv in legal:
            u = pos.make(mv)
            replies = pos.legal_moves()
            if not replies:
                score = 100000 if pos.in_check() else 0
            else:
                score = sign * pos.material()
                # worst case: the best capture of the opponent
                worst = 0
                for r in replies:
                    victim = pos.board[r[1]]
                    if victim != '.' or r[2]:
                        u2 = pos.make(r)
                        gain = sign * pos.material() - score
                        pos.unmake(u2)
                        worst = min(worst, gain)
                score += worst
                if pos.in_check():
                    score += 15
            pos.unmake(u)
            score += self.rng.uniform(0, 8)
            if best_score is None or score > best_score:
                best, best_score = mv, score
        return sq_name(best[0]) + sq_name(best[1]) + (best[2] or '')

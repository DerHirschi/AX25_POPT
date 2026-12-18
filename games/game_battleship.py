"""
Schiffe versenken / Battleship for two players, 10x10 (A-J, 1-10).

Fleet: 5, 4, 3, 3, 2 squares. Ships are placed at random and may not touch
each other (not even diagonally). Before the first shot every player can
re-roll his fleet (NEU/SHUFFLE) and confirms with OK. Then the players shoot
in turn ('b7'); answer: miss, hit or sunk. All ships sunk = lost.

Secret information: the own fleet is only in the own view. The opponent only
learns the result of each shot.
"""
from games.game_base import GameBase, GameError, Out, Tx, VIEW, parse_words

SIZE = 10
COLS = 'ABCDEFGHIJ'
FLEET = (5, 4, 3, 3, 2)


def coord(c, r):
    return COLS[c] + str(r + 1)


def parse_coord(t):
    t = t.strip().upper()
    if len(t) < 2 or t[0] not in COLS or not t[1:].isdigit():
        return None
    r = int(t[1:]) - 1
    if not 0 <= r < SIZE:
        return None
    return COLS.index(t[0]), r


def random_fleet(rng):
    while True:
        occ = {}
        ok = True
        for ship_no, length in enumerate(FLEET):
            for _ in range(200):
                horiz = rng.random() < 0.5
                c = rng.randrange(SIZE - (length - 1 if horiz else 0))
                r = rng.randrange(SIZE - (0 if horiz else length - 1))
                cells = [(c + k, r) if horiz else (c, r + k) for k in range(length)]
                if all((cc + dc, rr + dr) not in occ
                       for cc, rr in cells for dc in (-1, 0, 1) for dr in (-1, 0, 1)):
                    for cell in cells:
                        occ[cell] = ship_no
                    break
            else:
                ok = False
                break
        if ok:
            return occ


class Battleship(GameBase):
    key          = 'BS'
    aliases      = ('SCHIFFE', 'BATTLESHIP', 'SV')
    title        = ('Schiffe versenken', 'Battleship')
    has_ai       = True
    turn_timeout = 15 * 60

    TXT = {
        'setup':    ('Deine Flotte steht. NEU = neu verteilen, OK = fertig, . = ansehen',
                     'Your fleet is placed. NEW = re-roll, OK = ready, . = show'),
        'ready':    ('{0} ist bereit.', '{0} is ready.'),
        'wait_opp': ('Warte auf den Gegner.', 'Waiting for the opponent.'),
        'shot':     ('{0}: {1} - {2}', '{0}: {1} - {2}'),
        'miss':     ('Wasser', 'miss'),
        'hit':      ('Treffer', 'hit'),
        'sunk':     ('versenkt ({0})', 'sunk ({0})'),
        'again':    ('Schon beschossen: {0}', 'Already shot: {0}'),
        'e_coord':  ('Feld A1-J10 angeben.', 'Give a square A1-J10.'),
        'e_setup':  ('Erst OK (Flotte fertig).', 'First OK (fleet ready).'),
        'v_head':   ('   Gegner       Eigene', '   Enemy        Own'),
        'v_left':   ('Schiffe: du {0}, Gegner {1}', 'Ships: you {0}, enemy {1}'),
        'help':     ('Schiffe versenken: Schuss mit Feld (b7). Vorher NEU/OK.\r'
                     'Zeichen: o Wasser, X Treffer, # Schiff',
                     'Battleship: shoot with a square (b7). Before: NEW/OK.\r'
                     'Symbols: o miss, X hit, # ship'),
        'rules':    ('Schiffe versenken: 10x10, Flotte 5,4,3,3,2 Felder, die Schiffe beruehren\r'
                     'sich nicht.\r'
                     'Die Flotte wird zufaellig gesetzt (NEU = neu, OK = fertig). Dann wird\r'
                     'abwechselnd geschossen. Wer zuerst alle Schiffe versenkt, gewinnt.',
                     'Battleship: 10x10, fleet 5,4,3,3,2 squares, ships do not touch.\r'
                     'The fleet is placed at random (NEW = re-roll, OK = ready). Then the players\r'
                     'shoot in turn. Who sinks all enemy ships first wins.'),
    }

    def __init__(self, names, rng=None):
        super().__init__(names, rng)
        self.fleet = [random_fleet(self.rng), random_fleet(self.rng)]
        self.shots = [{}, {}]           # shots[i][(c, r)] = 'o' / 'X'  (shots BY player i)
        self.ready = [False, False]
        self.side = 0
        self.ai_targets = [[], []]

    def _alive(self, i):
        """ ships of player i not sunk """
        hits = self.shots[1 - i]
        return sum(1 for no in range(len(FLEET))
                   if any(cell not in hits for cell, n in self.fleet[i].items() if n == no))

    def start(self):
        out = Out()
        out.to(0, 'setup')
        out.to(1, 'setup')
        return out

    def turn(self):
        if self.over:
            return []
        if not all(self.ready):
            return [i for i in (0, 1) if not self.ready[i]]
        return [self.side]

    def action(self, idx, line):
        if self.over:
            raise GameError('game_over')
        cmd, _ = parse_words(line)
        if cmd in ('RESIGN', 'AUFGEBEN'):
            return self.leave(idx)
        if not all(self.ready):
            if self.ready[idx]:
                raise GameError('wait_opp')
            if cmd in ('NEU', 'NEW', 'SHUFFLE', 'N'):
                self.fleet[idx] = random_fleet(self.rng)
                return Out().to(idx, VIEW).to(idx, 'setup')
            if cmd in ('OK', 'READY', 'FERTIG'):
                self.ready[idx] = True
                out = Out().all('ready', self.names[idx])
                if all(self.ready):
                    out.to(self.side, 'your_turn')
                    out.others(self.side, 'turn_of', self.names[self.side])
                return out
            raise GameError('e_setup')
        if idx != self.side:
            raise GameError('not_your_turn')
        cell = parse_coord(cmd)
        if cell is None:
            raise GameError('e_coord')
        if cell in self.shots[idx]:
            raise GameError('again', coord(*cell))
        return self._shoot(idx, cell)

    def _shoot(self, idx, cell):
        out = Out()
        enemy = 1 - idx
        ship = self.fleet[enemy].get(cell)
        if ship is None:
            self.shots[idx][cell] = 'o'
            res = Tx('miss')
        else:
            self.shots[idx][cell] = 'X'
            cells = [c for c, n in self.fleet[enemy].items() if n == ship]
            if all(c in self.shots[idx] for c in cells):
                res = Tx('sunk', FLEET[ship])
                # the squares around a sunk ship are water for sure
                for cc, rr in cells:
                    for dc in (-1, 0, 1):
                        for dr in (-1, 0, 1):
                            nb = (cc + dc, rr + dr)
                            if 0 <= nb[0] < SIZE and 0 <= nb[1] < SIZE and nb not in self.shots[idx]:
                                self.shots[idx][nb] = 'o'
            else:
                res = Tx('hit')
        out.all('shot', self.names[idx], coord(*cell), res)
        if self._alive(enemy) == 0:
            return self.finish(out, [idx])
        self.side = enemy
        out.to(enemy, 'your_turn')
        return out

    def view(self, idx, lang):
        if idx is None:
            head = '   ' + self.names[0][:10].ljust(13) + self.names[1][:10]
        else:
            head = self.t('v_head', lang)
        lines = [head, '   ' + COLS + '   ' + COLS]
        for r in range(SIZE):
            if idx is None:
                left = ''.join(self.shots[0].get((c, r), '.') for c in range(SIZE))
                right = ''.join(self.shots[1].get((c, r), '.') for c in range(SIZE))
            else:
                left = ''.join(self.shots[idx].get((c, r), '.') for c in range(SIZE))
                right = ''
                for c in range(SIZE):
                    hit = self.shots[1 - idx].get((c, r))
                    if (c, r) in self.fleet[idx]:
                        right += 'X' if hit == 'X' else '#'
                    else:
                        right += 'o' if hit else '.'
            lines.append(f'{r + 1:>2} {left}   {right}')
        if idx is not None:
            lines.append(self.t('v_left', lang, self._alive(idx), self._alive(1 - idx)))
        return '\r'.join(lines)

    # ------------------------------------------------------------------ AI
    def ai_command(self, idx):
        if not self.ready[idx]:
            return 'OK'
        shots = self.shots[idx]
        # target mode: neighbours of hits of ships not yet sunk
        hits = [c for c, v in shots.items() if v == 'X']
        enemy = self.fleet[1 - idx]
        open_hits = [c for c in hits
                     if not all(x in shots for x, n in enemy.items() if n == enemy[c])]
        cands = []
        if open_hits:
            if len(open_hits) > 1:
                cs = set(c for c, _ in open_hits)
                rs = set(r for _, r in open_hits)
                if len(rs) == 1:
                    r = rs.pop()
                    cands = [(min(cs) - 1, r), (max(cs) + 1, r)]
                elif len(cs) == 1:
                    c = cs.pop()
                    cands = [(c, min(r for _, r in open_hits) - 1), (c, max(r for _, r in open_hits) + 1)]
            if not cands:
                c, r = open_hits[0]
                cands = [(c + 1, r), (c - 1, r), (c, r + 1), (c, r - 1)]
            cands = [x for x in cands if 0 <= x[0] < SIZE and 0 <= x[1] < SIZE and x not in shots]
        if not cands:
            cands = [(c, r) for c in range(SIZE) for r in range(SIZE)
                     if (c + r) % 2 == 0 and (c, r) not in shots]
        if not cands:
            cands = [(c, r) for c in range(SIZE) for r in range(SIZE) if (c, r) not in shots]
        return coord(*self.rng.choice(cands))

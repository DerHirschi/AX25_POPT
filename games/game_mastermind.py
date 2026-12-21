"""
Codeknacker / Code Breaker (Mastermind-like) for one player: guess the secret code of 4 digits 1-6
(repetitions allowed) in at most 10 tries.

Answer per guess: B = right digit on the right place, W = right digit on a
wrong place. 'Code 1234: 2B 1W' - about 20 bytes per try.
"""
from games.game_base import GameBase, GameError, Out, parse_words

LENGTH, DIGITS, TRIES = 4, '123456', 10


def score(secret, guess):
    black = sum(1 for s, g in zip(secret, guess) if s == g)
    common = sum(min(secret.count(d), guess.count(d)) for d in DIGITS)
    return black, common - black


class Mastermind(GameBase):
    key          = 'CODE'
    aliases      = ('MM', 'MASTERMIND', 'CODEKNACKER')
    title        = ('Codeknacker', 'Code Breaker')
    min_players  = 1
    max_players  = 1
    turn_timeout = 60 * 60

    TXT = {
        'start':  ('Geheimcode: {0} Ziffern 1-6. {1} Versuche. Tipp z.B. 1234',
                   'Secret code: {0} digits 1-6. {1} tries. Guess e.g. 1234'),
        'result': ('{0}. {1}: {2}B {3}W', '{0}. {1}: {2}B {3}W'),
        'solved': ('Geloest in {0} Versuchen!', 'Solved in {0} tries!'),
        'lost':   ('Leider nicht. Der Code war {0}.', 'Sorry. The code was {0}.'),
        'e_code': ('4 Ziffern 1-6 eingeben, z.B. 1234', 'Enter 4 digits 1-6, e.g. 1234'),
        'help':   ('Codeknacker: 4 Ziffern 1-6 tippen (z.B. 1123).\r'
                   'B = richtige Stelle, W = richtige Ziffer an falscher Stelle',
                   'Code Breaker: guess 4 digits 1-6 (e.g. 1123).\r'
                   'B = right place, W = right digit on a wrong place'),
        'rules':  ('Codeknacker: errate den Code aus 4 Ziffern 1-6 (Wiederholungen erlaubt) in\r'
                   'hoechstens 10 Versuchen. B = Ziffer an richtiger Stelle, W = Ziffer kommt\r'
                   'vor, aber an anderer Stelle.',
                   'Code Breaker: guess the code of 4 digits 1-6 (repetitions allowed) in at most\r'
                   '10 tries. B = digit on the right place, W = digit in the code, wrong place.'),
    }

    def __init__(self, names, rng=None):
        super().__init__(names, rng)
        self.secret = ''.join(self.rng.choice(DIGITS) for _ in range(LENGTH))
        self.guesses = []

    def start(self):
        return Out().to(0, 'start', LENGTH, TRIES)

    def turn(self):
        return [] if self.over else [0]

    def action(self, idx, line):
        if self.over:
            raise GameError('game_over')
        cmd, _ = parse_words(line)
        if cmd in ('RESIGN', 'AUFGEBEN'):
            return self.leave(idx)
        guess = cmd.replace('-', '').replace(',', '')
        if len(guess) != LENGTH or any(c not in DIGITS for c in guess):
            raise GameError('e_code')
        b, w = score(self.secret, guess)
        self.guesses.append((guess, b, w))
        out = Out().to(0, 'result', len(self.guesses), guess, b, w)
        if b == LENGTH:
            out.to(0, 'solved', len(self.guesses))
            self.over, self.winners = True, [0]
        elif len(self.guesses) >= TRIES:
            out.to(0, 'lost', self.secret)
            self.over, self.winners = True, []
        return out

    def leave(self, idx):
        if self.over:
            return Out()
        self.over, self.winners = True, []
        return Out().to(0, 'lost', self.secret)

    def view(self, idx, lang):
        lines = [self.t('result', lang, n + 1, g, b, w) for n, (g, b, w) in enumerate(self.guesses)]
        lines.append(f'{len(self.guesses)}/{TRIES}')
        return '\r'.join(lines)

"""
Common building blocks of the PoPT terminal games.

Pure core code: no CLI, GUI or PoPT imports, so every game can be tested with
plain unit tests (see tests/test_games_*.py).

A game is a small class derived from GameBase. It owns its rules and state and
answers every step with an Out object: a list of messages for single players,
for everybody, or for everybody except one player. Messages are text keys plus
arguments and are rendered per recipient in his CLI language (German or
English, all other languages fall back to English).

All texts are plain 7-bit ASCII (packet radio terminals, unknown code pages).
"""
import random

ALL = 'all'
VIEW = '\x00view'        # message key: the full view of the recipient

LANG_GER = 0


class GameError(Exception):
    """ Invalid move or command. The message is a text key (+ format args). """

    def __init__(self, key, *args):
        super().__init__(key)
        self.key = key
        self.fmt_args = args


class Tx:
    """ Text key used as a message argument, translated per recipient """
    __slots__ = ('key', 'args')

    def __init__(self, key, *args):
        self.key = key
        self.args = args


class Out:
    """ Messages produced by one game step """

    def __init__(self):
        self.msgs = []

    def to(self, idx, key, *args):
        self.msgs.append((idx, key, args))
        return self

    def all(self, key, *args):
        self.msgs.append((ALL, key, args))
        return self

    def others(self, idx, key, *args):
        """ to everybody except player idx (spectators included) """
        self.msgs.append((('x', idx), key, args))
        return self

    def extend(self, other):
        if other is not None:
            self.msgs.extend(other.msgs)
        return self

    def __bool__(self):
        return bool(self.msgs)


COMMON_TXT = {
    'not_your_turn':  ('Du bist nicht am Zug.', 'Not your turn.'),
    'bad_cmd':        ('Unbekannter Befehl. ? = Hilfe', 'Unknown command. ? = help'),
    'bad_move':       ('Ungueltiger Zug: {0}', 'Invalid move: {0}'),
    'your_turn':      ('Du bist am Zug.', 'Your move.'),
    'turn_of':        ('{0} ist am Zug.', '{0} to move.'),
    'wins':           ('*** {0} gewinnt! ***', '*** {0} wins! ***'),
    'draw':           ('*** Unentschieden ***', '*** Draw ***'),
    'resigned':       ('{0} gibt auf.', '{0} resigns.'),
    'timeout_lost':   ('{0}: Zeit abgelaufen.', '{0}: time is up.'),
    'draw_offer':     ('{0} bietet Remis an (DRAW = annehmen).', '{0} offers a draw (DRAW = accept).'),
    'draw_offered':   ('Remis angeboten.', 'Draw offered.'),
    'white':          ('Weiss', 'White'),
    'black':          ('Schwarz', 'Black'),
    'game_over':      ('Das Spiel ist beendet.', 'The game is over.'),
}


def lang_col(lang):
    return 0 if lang == LANG_GER else 1


def render(table, key, args, lang):
    """ Translate key with args. Unknown keys are used as format string. """
    col = lang_col(lang)
    ent = table.get(key) or COMMON_TXT.get(key)
    if ent is None:
        fmt = str(key)
    else:
        fmt = ent[col] if len(ent) > col else ent[0]
    if not args:
        return fmt
    args = tuple(render(table, a.key, a.args, lang) if isinstance(a, Tx) else a for a in args)
    try:
        return fmt.format(*args)
    except (IndexError, KeyError, ValueError):
        return fmt + ' ' + ' '.join(str(a) for a in args)


def parse_words(line):
    """ 'r 20' -> ('R', ['20']) """
    parts = line.strip().split()
    if not parts:
        return '', []
    return parts[0].upper(), parts[1:]


class GameBase:
    """
    Minimal interface of a game. Indices are seat numbers (0..n-1) at the table.

    Subclasses set the class attributes and implement start(), turn(),
    action(), view(). Everything else has sensible defaults for two-player
    board games.
    """
    key          = ''
    aliases      = ()
    title        = ('', '')         # (German, English)
    min_players  = 2
    max_players  = 2
    has_ai       = False
    turn_timeout = 15 * 60          # sec without a move -> game.timeout()
    start_view   = True             # send view() to everybody when the game starts
    auto_default = False            # AUTO (view after every move) for new seats
    TXT          = {}               # key -> (German, English)

    def __init__(self, names, rng=None):
        self.names   = list(names)
        self.rng     = rng or random.Random()
        self.over    = False
        self.winners = []           # over and no winners = draw
        self._draw_offer = None

    # ---------------------------------------------------------------- texts
    def t(self, key, lang, *args):
        return render(self.TXT, key, args, lang)

    @classmethod
    def help_text(cls, lang):
        return render(cls.TXT, 'help', (), lang)

    @classmethod
    def rules_text(cls, lang):
        return render(cls.TXT, 'rules', (), lang)

    @classmethod
    def name(cls, lang):
        return cls.title[lang_col(lang)] or cls.key

    # ------------------------------------------------------- to implement
    def start(self):
        """ -> Out (first messages, at least who is to move) """
        raise NotImplementedError

    def turn(self):
        """ -> list of seat indices that have to act now """
        raise NotImplementedError

    def action(self, idx, line):
        """ -> Out; raises GameError for invalid input """
        raise NotImplementedError

    def view(self, idx, lang):
        """ full picture for seat idx (None = spectator), without secrets of others """
        raise NotImplementedError

    def status(self, idx, lang):
        """ one line """
        tr = self.turn()
        if self.over:
            return self.t('game_over', lang)
        if idx in tr:
            return self.t('your_turn', lang)
        if tr:
            return self.t('turn_of', lang, ', '.join(self.names[i] for i in tr))
        return ''

    def ai_command(self, idx):
        raise NotImplementedError

    # ------------------------------------------------------------ defaults
    def finish(self, out, winners):
        self.over    = True
        self.winners = list(winners)
        if self.winners:
            out.all('wins', ', '.join(self.names[i] for i in self.winners))
        else:
            out.all('draw')
        return out

    def leave(self, idx):
        """ player gives up or is removed. Default: the others win. """
        out = Out()
        if self.over:
            return out
        out.all('resigned', self.names[idx])
        return self.finish(out, [i for i in range(len(self.names)) if i != idx])

    def timeout(self, idx):
        out = Out().all('timeout_lost', self.names[idx])
        return out.extend(self.leave(idx))

    def offer_draw(self, idx):
        """ DRAW command of two-player games """
        out = Out()
        other = 1 - idx
        if self._draw_offer == other:
            return self.finish(out, [])
        self._draw_offer = idx
        out.to(idx, 'draw_offered')
        out.others(idx, 'draw_offer', self.names[idx])
        return out

    def clear_draw_offer(self, idx):
        if self._draw_offer is not None and self._draw_offer != idx:
            self._draw_offer = None

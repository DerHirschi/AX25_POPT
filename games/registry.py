"""
List of all games. A new game = new module games/game_<name>.py with a
GameBase subclass + one line in _GAME_MODULES.
"""
import importlib

_GAME_MODULES = (
    ('games.game_poker',      'Poker'),
    ('games.game_chess',      'Chess'),
    ('games.game_checkers',   'Checkers'),
    ('games.game_mill',       'Mill'),
    ('games.game_connect4',   'Connect4'),
    ('games.game_battleship', 'Battleship'),
    ('games.game_mastermind', 'Mastermind'),
    ('games.game_tictactoe',  'TicTacToe'),
)

_GAMES = None


def game_list():
    global _GAMES
    if _GAMES is None:
        res = []
        for mod_name, cls_name in _GAME_MODULES:
            try:
                mod = importlib.import_module(mod_name)
            except ImportError:
                continue
            res.append(getattr(mod, cls_name))
        _GAMES = res
    return list(_GAMES)


def find_game(key):
    key = str(key).upper().strip()
    if not key:
        return None
    for gcls in game_list():
        if key == gcls.key or key in gcls.aliases:
            return gcls
    return None

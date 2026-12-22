"""
F-texts (Shift+F1 ... Shift+F12): which F key an event is, on every platform (Plattform-Audit R42 P10).

Tk names the key in event.keysym ('F1' ... 'F12') on Linux, Windows and macOS alike; event.keycode is the
platform's own number (X11 67-76/95/96, Windows 112-123, macOS something else again). Before, a keycode table
per platform decided: Windows knew only F1-F10 (F11/F12 dead), macOS took the Windows table (every F-text
dead). The keycode tables are only the fallback for an event without keysym. Tk-free.
"""
from cfg.constant import F_KEY_TAB_LINUX, F_KEY_TAB_WIN

F_TEXT_KEYS = tuple(range(1, 13))       # the settings offer F1-F12


def f_key_number(event, linux: bool = True):
    """ 1-12 for the F key of a key event, else None. keysym first; the keycode only without a keysym """
    keysym = str(getattr(event, 'keysym', '') or '')
    if keysym[:1] in ('F', 'f') and keysym[1:].isdigit():
        number = int(keysym[1:])
        return number if number in F_TEXT_KEYS else None
    if keysym and keysym != '??':
        return None             # another key: never guessed from its keycode
    table = F_KEY_TAB_LINUX if linux else F_KEY_TAB_WIN
    try:
        number = table.get(int(getattr(event, 'keycode', -1)))
    except (TypeError, ValueError):
        return None
    return number if number in F_TEXT_KEYS else None


def ftext_binds() -> list:
    """ the sequences for the F-texts: Shift+F1 ... Shift+F12 on every platform """
    return [f'<Shift-F{number}>' for number in F_TEXT_KEYS]

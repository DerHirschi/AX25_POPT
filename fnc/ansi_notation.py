"""
R83-2 D4 (user 02.01.): station texts written with an ESC in notation - "\\033[", "\\x1b[" / "\\x1B[", "\\e[" (a
backslash and the letters, as an editor keeps them) - go out as ESC + '[' (CSI). Live a C-text had "\\033[1;36m"
and PoPT sent the nine characters. Only before '[' (CSI), so a path like "C:\\etc" stays; a real ESC stays; the
stored text is never changed - the CLI converts what it loads (cliMain.load_fm_file, the user DB C-text) and the
preview of the station text tab shows the same. A peer without ANSI gets the sequence removed by the send filter
afterwards (fnc/ansi_strip, doc/protokolle/cli_station_ident_login.md 2.5) as with a real ESC.
Standard library only (Python >= 3.8), no Tk.
"""
import re

ESC = '\x1b'
_NOTATION = re.compile(r'(?:\\033|\\x1[bB]|\\e)\[')


def ansi_notation_to_esc(text):
    """ the text with every ESC notation before '[' as ESC + '['; anything but a str comes back as it is """
    if not isinstance(text, str) or '\\' not in text:
        return text
    return _NOTATION.sub(ESC + '[', text)

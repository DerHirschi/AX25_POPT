"""
Charset choice of the MSG center (KOORDINATION, 22.12., proposal DEV-BBS): 'Auto' in front of the fixed charsets,
the default. Auto keeps a text that is valid UTF-8 and guesses the others like the subject (bbs_charset.display_text:
CP437 / cp1252 / latin-1), so the umlauts of a mail from another box are no longer dropped ('Gre' for 'Grüße').
A fixed charset decodes as before ('ignore'). Tk-free.
In bbs/ since R82 (B34 T1, KOORDINATION>BBS-258): the mail server (maildrop) uses it in the core;
gui/bbs_gui/bbs_MSGcenter_gui/msg_charset.py re-exports it for the GUI.

PRIO 211 (user 31.12., KOORDINATION>BBS-312), PR mails (typ P) only, bulletins as before:
    mail_charset(raw)   what Auto reads a mail in: the rule of GCV-55 (valid UTF-8 is UTF-8, else CP437); the old
                        guess (cp1252 / latin-1) only where CP437 is plainly wrong; None for plain ASCII
    auto_label(found)   'Auto (CP437)' - the entry of the charset choice that stands for Auto
    out_charset(...)    the charset a PR mail is written in with Auto: the hand value of the station in the user
                        DB, else the charset of the mail answered, else the user DB value (found / station ID),
                        else UTF-8; a choice by hand always wins (the window keeps it)
"""
from bbs.bbs_charset import _CP1252_UNDEFINED, _plausible, display_text
from fnc.charset_detect import detect_bytes
from cfg.constant import ENCODINGS

ENC_AUTO = 'Auto'
OUT_DEFAULT = 'UTF-8'       # a new mail (reply) is written in this when the read one was shown with Auto
UTF8, CP437, LATIN_1 = 'UTF-8', 'CP437', 'LATIN_1'
CP1252 = 'cp1252'           # read only (Windows text): written as LATIN_1, the choice has no cp1252
SRC_MANUAL, SRC_FOUND = ('manual',), ('auto', 'sid')     # user DB Client.encoding_src (fnc/charset_detect)


def enc_choices() -> list:
    return [ENC_AUTO] + [e for e in ENCODINGS if e != ENC_AUTO]


def mail_charset(raw) -> str:
    """ PRIO 211: what Auto reads the bytes in - fnc.charset_detect.detect_bytes (GCV-64: 'UTF-8', 'CP437',
        'LATIN_1'); a text it finds no clear charset for (no umlaut of either, or both) reads as CP437, the old
        boxes. Only on top: a Windows text with bytes 0x80-0x9F that reads plainly better in cp1252 (bbs_charset,
        R42). None for plain ASCII """
    if isinstance(raw, str):
        return None
    raw = bytes(raw or b'')
    found = detect_bytes(raw)
    if found == UTF8:
        return found
    if not any(b > 0x7F for b in raw):
        return None
    windows = any(0x80 <= b <= 0x9F for b in raw) and not any(b in _CP1252_UNDEFINED for b in raw)
    if found == LATIN_1:
        return CP1252 if windows else LATIN_1      # latin-1 with the Windows signs (EUR, quotes) in 0x80-0x9F
    if windows and _plausible(raw.decode('cp1252')) > _plausible(raw.decode('cp437')):
        return CP1252
    return CP437


def decode_body(raw, enc: str = ENC_AUTO, errors: str = 'ignore') -> str:
    """ mail bytes -> text; enc 'Auto' (or empty / unknown) reads in mail_charset, a fixed charset decodes as
        chosen """
    if isinstance(raw, str):
        return raw
    raw = bytes(raw or b'')
    if enc and enc != ENC_AUTO:
        try:
            return raw.decode(enc, errors)
        except LookupError:         # unknown name (old setting): guess instead of showing nothing
            pass
    found = mail_charset(raw)
    if found is None:
        return raw.decode('ascii')
    if found == UTF8:
        return display_text(raw)            # also drops a cut last character
    return raw.decode({CP437: 'cp437', LATIN_1: 'latin-1'}.get(found, found), errors)


def auto_label(found) -> str:
    """ the entry of the charset choice that stands for Auto, with what Auto found: 'Auto (CP437)' """
    found = writable(found)
    return f'{ENC_AUTO} ({found})' if found else ENC_AUTO


def is_auto(value) -> bool:
    """ the choice is Auto (its plain name or the label of auto_label) """
    value = str(value or '')
    return value == ENC_AUTO or value.startswith(ENC_AUTO + ' (')


def writable(enc) -> str:
    """ a found charset as the choice names it ('' when none): cp1252 is written as LATIN_1 """
    enc = str(enc or '')
    if not enc or enc == ENC_AUTO:
        return ''
    if enc.lower() in ('cp1252', 'latin-1', 'latin_1', 'iso-8859-1'):
        return LATIN_1
    return next((e for e in ENCODINGS if e.upper() == enc.upper()), enc)


def out_charset(station=None, answered='') -> str:
    """ PRIO 211 rule 2 / 3: the charset a PR mail is written in with Auto. station: (Encoding, encoding_src) of the
        addressee's user DB entry or None; answered: what Auto found in the mail answered ('' for a new mail).
        a) a hand value of the station, b) the charset of the mail answered, c) the station's found / station ID
        value, d) UTF-8 """
    enc, src = (tuple(station) + ('', ''))[:2] if station else ('', '')
    enc = writable(enc)
    if enc and src in SRC_MANUAL:
        return enc
    if writable(answered):
        return writable(answered)
    if enc and src in SRC_FOUND:
        return enc
    return OUT_DEFAULT


def out_encoding(enc: str) -> str:
    """ the charset a reply is written in: the one of the read mail, UTF-8 for Auto """
    return OUT_DEFAULT if (not enc or enc == ENC_AUTO) else enc

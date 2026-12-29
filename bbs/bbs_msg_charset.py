"""
Charset choice of the MSG center (KOORDINATION, 22.12., proposal DEV-BBS): 'Auto' in front of the fixed charsets,
the default. Auto keeps a text that is valid UTF-8 and guesses the others like the subject (bbs_charset.display_text:
CP437 / cp1252 / latin-1), so the umlauts of a mail from another box are no longer dropped ('Gre' for 'Grüße').
A fixed charset decodes as before ('ignore'). Tk-free.
In bbs/ since R82 (B34 T1, KOORDINATION>BBS-258): the mail server (maildrop) uses it in the core;
gui/bbs_gui/bbs_MSGcenter_gui/msg_charset.py re-exports it for the GUI.
"""
from bbs.bbs_charset import display_text
from cfg.constant import ENCODINGS

ENC_AUTO = 'Auto'
OUT_DEFAULT = 'UTF-8'       # a new mail (reply) is written in this when the read one was shown with Auto


def enc_choices() -> list:
    return [ENC_AUTO] + [e for e in ENCODINGS if e != ENC_AUTO]


def decode_body(raw, enc: str = ENC_AUTO, errors: str = 'ignore') -> str:
    """ mail bytes -> text; enc 'Auto' (or empty / unknown) guesses, a fixed charset decodes as chosen """
    if isinstance(raw, str):
        return raw
    raw = bytes(raw or b'')
    if enc and enc != ENC_AUTO:
        try:
            return raw.decode(enc, errors)
        except LookupError:         # unknown name (old setting): guess instead of showing nothing
            pass
    return display_text(raw)


def out_encoding(enc: str) -> str:
    """ the charset a reply is written in: the one of the read mail, UTF-8 for Auto """
    return OUT_DEFAULT if (not enc or enc == ENC_AUTO) else enc

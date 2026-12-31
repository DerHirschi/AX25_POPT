"""
PRIO 211 (user 31.12., KOORDINATION>BBS-312): the charset of the mail being written, for the compose window. Tk-free.

    cc = ComposeCharset(answered_raw=b'...', answered_enc='Auto')   # a reply; ComposeCharset() for a new mail
    cc.station_came(call, entry)    the user DB entry of the addressee (bbs.addressee_charset: encoding, src)
    cc.pick(value)                  the user chose in the charset choice: 'Auto (..)' / 'Auto' = automatic again,
                                    any other = by hand for this mail, never changed by the window again
    cc.effective(typ)               the charset the mail is written in
    cc.label(typ)                   what the choice shows: the hand value or 'Auto (CP437)'
    cc.entries(typ)                 the entries of the choice: the Auto label first, then the fixed charsets

PR mails (typ P): bbs_msg_charset.out_charset - a hand value of the station, the charset of the mail answered,
the station's found value, UTF-8. Bulletins as before: the charset the answered mail was read in, UTF-8 for Auto.
A hand choice never goes into the user DB (only UM / ENCODER / the user DB window set it).
"""
from gui.bbs_gui.bbs_MSGcenter_gui import msg_charset as mc       # the GUI bridge (arch S2: no bbs import)
from cfg.constant import ENCODINGS


class ComposeCharset:
    __slots__ = ('hand', 'answered', 'answered_enc', 'station', 'station_call')

    def __init__(self, answered_raw=None, answered_enc: str = mc.ENC_AUTO, hand: str = ''):
        self.hand = mc.writable(hand)               # a draft keeps the charset it was saved in
        self.answered_enc = str(answered_enc or mc.ENC_AUTO)
        if answered_raw is None:
            self.answered = ''
        elif mc.is_auto(self.answered_enc):
            self.answered = mc.writable(mc.mail_charset(answered_raw))
        else:
            self.answered = mc.writable(self.answered_enc)     # read in a fixed charset: that one
        self.station = None                         # (Encoding, encoding_src) of the addressee
        self.station_call = ''

    def station_came(self, call: str, entry) -> bool:
        """ the user DB entry of call (None: no entry); True when the charset of the window may change """
        self.station_call = str(call or '').upper()
        if hasattr(entry, 'get') and entry.get('encoding'):
            self.station = (str(entry.get('encoding') or ''), str(entry.get('src') or ''))     # bbs.addressee_charset
        else:
            self.station = None
        return not self.hand

    def pick(self, value: str):
        self.hand = '' if mc.is_auto(value) else mc.writable(value)

    def automatic(self, typ: str) -> str:
        if str(typ or 'P').upper()[:1] != 'P':
            return mc.out_encoding(self.answered_enc)           # bulletins: as before
        return mc.out_charset(self.station, self.answered)

    def effective(self, typ: str) -> str:
        return self.hand or self.automatic(typ)

    def label(self, typ: str) -> str:
        return self.hand or mc.auto_label(self.automatic(typ))

    def entries(self, typ: str) -> list:
        return [mc.auto_label(self.automatic(typ))] + list(ENCODINGS)


def addressee_call(to_field: str) -> str:
    """ the call of the 'To' field (before '@'), '' when it is no call """
    call = str(to_field or '').split('@')[0].strip().upper()
    return call if 2 < len(call) <= 10 and call.replace('-', '').isalnum() else ''

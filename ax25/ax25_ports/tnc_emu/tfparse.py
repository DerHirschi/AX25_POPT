"""
Parameter parsing for TF commands (spec §5, §7.1).

A command line is bytes (hostmode: the data of a command block; terminal mode: the line after ESC
without CR). The cursor reads numbers, callsigns and digipeater lists the way TF 2.7 does:
  - numbers: leading spaces skipped, decimal digits read, no digit -> 0 (TF behaviour)
  - callsigns: up to 6 characters + optional -SSID (0..15), ended by space, comma or end of line
  - digipeater list: optional word "V", "VI" or "VIA" first, at most 8 calls, nothing else may follow
"""

TRUE, FALSE, ERROR = 1, 0, -1

CALL_LEN = 6
MAX_DIGIS = 8


def ascii_upper(byte: int) -> str:
    """ One byte as one character, a-z in capitals. str.upper() is not used: it maps 0xDF to 'SS' (two
    characters, crashed the command dispatch, Fehlerjagd R42 B1) and other non-ASCII letters to letters. """
    return chr(byte - 0x20) if 0x61 <= byte <= 0x7A else chr(byte)


class Cursor:
    def __init__(self, data: bytes):
        self.data = bytes(data)
        self.pos = 0

    def left(self) -> int:
        return len(self.data) - self.pos

    def peek(self):
        if self.pos < len(self.data):
            return self.data[self.pos]
        return None

    def take(self):
        char = self.peek()
        if char is not None:
            self.pos += 1
        return char

    def skip_spaces(self) -> bool:
        """ Skip spaces; True if something is left. """
        while self.peek() == 0x20:
            self.pos += 1
        return self.left() > 0

    def rest(self) -> bytes:
        return self.data[self.pos:]

    def get_number(self) -> int:
        self.skip_spaces()
        value = 0
        char = self.peek()
        while char is not None and 0x30 <= char <= 0x39:
            value = value * 10 + (char - 0x30)
            self.pos += 1
            char = self.peek()
        return value

    def get_call(self, check: bool = False):
        """
        Read one callsign. Returns (TRUE, 'CALL' / 'CALL-n'), (FALSE, '') if there is none,
        (ERROR, '') if it is malformed.
        [PoPT] Only A-Z and 0-9 are accepted (TF takes any printable character).
        """
        self.skip_spaces()
        base = ''
        ssid = 0
        while self.left():
            char = self.peek()
            if char in (0x20, 0x2C):
                break
            upper = ascii_upper(char)
            if char < 0x20:
                return ERROR, ''
            if upper == '-':
                if not base:
                    return ERROR, ''
                self.pos += 1
                first = self.peek()
                if first is None or not 0x30 <= first <= 0x39:
                    return ERROR, ''
                self.pos += 1
                ssid = first - 0x30
                second = self.peek()
                if second is not None and 0x30 <= second <= 0x39:
                    ssid = ssid * 10 + (second - 0x30)
                    if ssid > 15:
                        return ERROR, ''
                    self.pos += 1
                break
            if len(base) == CALL_LEN or not (upper.isascii() and upper.isalnum()):
                return ERROR, ''
            base += upper
            self.pos += 1
        # separators: spaces, at most one comma
        while self.left():
            char = self.peek()
            if char not in (0x20, 0x2C):
                break
            self.pos += 1
            if char == 0x2C:
                break
        if not base:
            return FALSE, ''
        if check and not is_amateur_call(base):
            return ERROR, ''
        return TRUE, (base if not ssid else f'{base}-{ssid}')

    def skip_via_word(self):
        """ Skip a leading "V", "VI" or "VIA" (TF accepts all three). """
        start = self.pos
        state, word = self.get_call(False)
        if state == TRUE and word in ('V', 'VI', 'VIA'):
            return
        self.pos = start

    def get_via_list(self, check: bool = False):
        """ Returns (ERROR, []) or (TRUE/FALSE, [calls]). Nothing but spaces may follow the list. """
        self.skip_via_word()
        digis = []
        for _ in range(MAX_DIGIS):
            state, call = self.get_call(check)
            if state == ERROR:
                return ERROR, []
            if state == FALSE:
                break
            digis.append(call)
        while self.left():
            if self.peek() != 0x20:
                return ERROR, []
            self.pos += 1
        return (TRUE if digis else FALSE), digis


def is_amateur_call(base: str) -> bool:
    """
    Plausibility check for @V 1 (as TF): 4..6 characters, letters and 1..2 digits,
    the last digit neither first nor last character.
    """
    if not 4 <= len(base) <= CALL_LEN:
        return False
    digits = [i for i, c in enumerate(base) if c.isdigit()]
    if not digits or len(digits) > 2:
        return False
    if any(not (c.isdigit() or 'A' <= c <= 'Z') for c in base):
        return False
    last = digits[-1]
    return last != 0 and last != len(base) - 1


def call_base(call: str) -> str:
    """ Call without SSID (monitor filter compares without SSID). """
    return call.split('-')[0]

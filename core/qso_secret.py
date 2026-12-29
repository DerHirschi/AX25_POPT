"""
Password lines out of the QSO (SECURITY>KOORDINATION-753 MUSS, KOORDINATION>CORE-200).

A CLI dialog that asks the other station for a password (MAILPW of the BBS, TELPW of the UserDB) arms its
connection before it sends the question: the next RX line - from its first byte other than CR, LF, NUL up to
its line end, also over several frames, and further lines of the same frame - is replaced by MASK before it
reaches anything that shows or keeps the QSO: the channel buffer of the GUI (rx_tx_buf_guiData), and through it
the QSO ring of the facade (core/ui_port/streams, remote GUI), the core's QSO store and the channel log; also
the box mail and converse taps, and the monitor of a Telnet port (peek). The CLI itself gets the real bytes
(it reads them on its own way). Line ends stay as they are.

    from core import qso_secret
    qso_secret.arm(conn)                 # the next RX line is a password (at most ARM_S, then off by itself)
    data = qso_secret.mask(conn, data)   # the connection's RX to the QSO (ax25Connection, l4_session)

A command that carries a password in its own line (ALTER PW <new>, KOORDINATION>CORE-201) has no question
before it: register_command() lists it, and a line that starts with it shows the command and '***' for the
rest (the user's abbreviations of the words count, as the CLI takes them). A line split over frames goes on
masked through the same mark; a split inside the command words themselves is not caught. The list is filled
by the owners of the commands (DEV-BBS, DEV-UserDB) at import of their CLI module.

TX (BBS>CORE-27): a line the station itself sends that carries a secret (the answer to the forward partner's
password challenge) is sent in clear - that is the protocol - but its echo in the QSO is MASK:
hide_next_tx(conn) right before conn.send_data(line); mask_tx() on the TX echo path takes the mark with the next
echo (one send_data call; line ends kept). It ends after ARM_S unused.

One mark and one line flag at the connection, a list of commands. Never raises: a connection that takes no
attribute is not masked (it logs once). Tk-free, standard library only (Python >= 3.8).
"""
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

MASK = b'***'
ARM_S = 120.0           # as long as a CLI waits for the answer (MAILPW_WAIT_S, TELPW)
_ATTR = '_qso_secret_until'
_MID = '_qso_secret_mid_line'
_LINES = '_qso_secret_lines'    # the armed lines still to mask (arm lines=)
_TX = '_qso_secret_tx_until'
_BLANK = (13, 10, 0)
_SPACE = (32, 9)
_COMMANDS = []          # (verb, verb_min, sub, sub_min, sub_alias): register_command


def register_command(verb: str, verb_min: int = 1, sub: str = '', sub_min: int = 1, sub_alias=()):
    """ a line '<verb> [<sub>] <secret...>' shows '<verb> [<sub>] ***'. verb/sub match when the typed word
    (any case) is a prefix of at least *_min letters, or one of sub_alias. Again with the same words: once """
    entry = (verb.upper(), max(1, int(verb_min)), sub.upper(), max(1, int(sub_min)),
             tuple(a.upper() for a in sub_alias))
    if entry not in _COMMANDS:
        _COMMANDS.append(entry)


def _word_ok(word: bytes, full: str, least: int, alias=()) -> bool:
    try:
        typed = word.decode('ascii').upper()
    except UnicodeDecodeError:
        return False
    return typed in alias or (len(typed) >= least and full.startswith(typed))


def _words(line: bytes, count: int):
    """ (word, end) of the first count words of line; None if fewer """
    out, i, n = [], 0, len(line)
    while len(out) < count:
        while i < n and line[i] in _SPACE:
            i += 1
        start = i
        while i < n and line[i] not in _SPACE:
            i += 1
        if start == i:
            return None
        out.append((line[start:i], i))
    return out


def secret_from(line: bytes):
    """ where the secret of a command line starts (the first byte after the command words and their space),
    None if the line is no listed command or carries nothing after it """
    for verb, verb_min, sub, sub_min, alias in _COMMANDS:
        words = _words(line, 2 if sub else 1)
        if words is None or not _word_ok(words[0][0], verb, verb_min):
            continue
        if sub and not _word_ok(words[1][0], sub, sub_min, alias):
            continue
        end = words[-1][1]
        while end < len(line) and line[end] in _SPACE:
            end += 1
        if end < len(line):
            return end
    return None


def _segments(data: bytes):
    """ (content, line ends) runs of data; content is empty only at the start """
    i, n = 0, len(data)
    while i < n:
        start = i
        while i < n and data[i] not in _BLANK:
            i += 1
        mid = i
        while i < n and data[i] in _BLANK:
            i += 1
        yield data[start:mid], data[mid:i]


def arm(conn, seconds: float = ARM_S, clock=time.monotonic, lines: int = 1) -> bool:
    """ the next RX line of conn is a password: masked in the QSO. lines: so many lines (a dialog that asks the
    secret twice: both answers typed ahead in one frame); a line after them is shown (KOORDINATION>CORE-212: the
    command after a login answer). False when conn cannot be armed """
    try:
        setattr(conn, _LINES, max(1, int(lines)))
        setattr(conn, _ATTR, clock() + max(0.0, float(seconds)))
        return True
    except Exception as ex:     # noqa: BLE001  a connection without attributes: the line is not masked, logged
        log_throttled(logger, logging.WARNING, ('qso_secret_arm', type(conn).__name__),
                      f'QSO: password line of {type(conn).__name__} cannot be masked ({ex!r})')
        return False


def _is_local_link(conn) -> bool:
    check = getattr(conn, 'is_local_link', None)
    try:
        return bool(callable(check) and check() is True)
    except Exception:           # noqa: BLE001  unknown: no link to follow
        return False


def _legs(conn):
    """ conn and, while it is a local link (NODE -> BBS / CLI), the legs back to the user's own connection,
    which shows the line too (as cliBOX._origin_conn follows them); at most 8, no loop """
    seen = set()
    for _ in range(8):
        if conn is None or id(conn) in seen:
            return
        seen.add(id(conn))
        yield conn
        if not _is_local_link(conn):
            return
        conn = getattr(getattr(conn, '_wire', None), 'LINK_Connection', None)


def arm_line(conn, seconds: float = ARM_S, lines: int = 1) -> int:
    """ arm() for conn and its legs back to the user (_legs). Returns the number armed """
    return sum(bool(arm(leg, seconds, lines=lines)) for leg in _legs(conn))


def disarm_line(conn):
    """ disarm() for every leg arm_line armed (SECURITY>CORE-158) """
    for leg in _legs(conn):
        disarm(leg)


def disarm(conn):
    """ the dialog ended without a line (cancel, timeout): nothing more is masked """
    try:
        if getattr(conn, _ATTR, None) is not None:
            setattr(conn, _ATTR, None)
    except Exception:           # noqa: BLE001  nothing armed that could be cleared
        pass


def armed(conn, clock=time.monotonic) -> bool:
    until = getattr(conn, _ATTR, None)
    return isinstance(until, float) and clock() <= until


def hide_next_tx(conn, seconds: float = ARM_S, clock=time.monotonic) -> bool:
    """ the next TX echo of conn (one send_data call) is MASK in the QSO; False when conn cannot be marked """
    try:
        setattr(conn, _TX, clock() + max(0.0, float(seconds)))
        return True
    except Exception as ex:     # noqa: BLE001  a connection without attributes: the echo is not masked, logged
        log_throttled(logger, logging.WARNING, ('qso_secret_tx', type(conn).__name__),
                      f'QSO: secret TX line of {type(conn).__name__} cannot be masked ({ex!r})')
        return False


def mask_tx(conn, data, clock=time.monotonic):
    """ the TX echo as the QSO shows it: marked by hide_next_tx - every line MASK, line ends kept, the mark
    used up; else data unchanged """
    until = getattr(conn, _TX, None)
    if until is None or not isinstance(data, (bytes, bytearray)) or not data:
        return data
    try:
        setattr(conn, _TX, None)
    except Exception:           # noqa: BLE001  it could be set, so it can be cleared
        pass
    if not isinstance(until, float) or clock() > until:
        return data
    out = bytearray()
    for content, ends in _segments(bytes(data)):
        out += (MASK if content else b'') + ends
    return bytes(out)


def peek(conn, data, clock=time.monotonic):
    """ data as mask() would show it, without using up the mark (the monitor of a Telnet port, which sees the
    frame before the connection does - SECURITY>CORE-152 question) """
    return mask(conn, data, clock=clock, keep=True)


def mask(conn, data, clock=time.monotonic, keep: bool = False):
    """ data (RX bytes) as the QSO shows them, line ends kept.
    Armed conn: line ends and NUL before the first byte of the line pass and keep it armed (the rest of the
    command's CRLF, a client sending CR and LF apart); from the first other byte on, the armed number of lines
    (arm lines=, default 1) is MASK, also typed ahead in one frame (SECURITY>CORE-152); a line after them is
    shown as not armed (KOORDINATION>CORE-212). The frame ends inside an armed line - armed for its rest.
    Not armed: a line that starts with a registered command shows the command words and MASK; ends the frame
    inside it, the rest of that line in the next frames is MASK too. Anything else, not bytes: unchanged.
    keep: change nothing at conn (peek) """
    if not isinstance(data, (bytes, bytearray)) or not data:
        return data
    until = getattr(conn, _ATTR, None)
    armed_now = until is not None
    if armed_now and (not isinstance(until, float) or clock() > until):
        if not keep:
            disarm(conn)
        armed_now = False
    line = getattr(conn, _MID, None)         # None: at a line start, 'plain' / 'secret': inside a line
    if not armed_now and not _COMMANDS and line is None:
        return data
    was_armed = armed_now
    left = _lines_left(conn) if armed_now else 0
    data = bytes(data)
    out = bytearray()
    masked = False
    for content, ends in _segments(data):
        if content:
            if armed_now or line == 'secret':
                out += MASK
                masked = True
                state = 'secret'
                if armed_now and ends:
                    left -= 1
                    armed_now = left > 0
            elif line is None and secret_from(content) is not None:
                pos = secret_from(content)
                out += content[:pos] + MASK
                masked = True
                state = 'secret'
            else:
                out += content
                state = 'plain'
            line = None if ends else state
        out += ends
        if ends:
            line = None
    if not keep:
        if was_armed and not armed_now:
            disarm(conn)
        elif was_armed and left != _lines_left(conn):
            _set_lines(conn, left)
        _set_line(conn, line if not armed_now else None)
    return bytes(out) if masked else data


def _lines_left(conn) -> int:
    left = getattr(conn, _LINES, 1)
    return left if isinstance(left, int) and left > 0 else 1


def _set_lines(conn, left):
    try:
        setattr(conn, _LINES, left)
    except Exception:           # noqa: BLE001  armed without the count: one line
        pass


def _set_line(conn, line):
    try:
        if line is not None or getattr(conn, _MID, None) is not None:
            setattr(conn, _MID, line)
    except Exception:           # noqa: BLE001  no attributes: arm() logged that already
        pass

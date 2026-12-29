""" conversd host-to-host protocol (Ping-Pong, as TNN implements it): framing and argument parsing.

Pure functions, no I/O. A host command is '/' + 0xFF 0x80 + name + arguments, ended by CR.
On the wire the text is ISO-8859-1 (TNN never converts host links); the engine works on str,
so a link line is decoded with the link's encoding (default latin-1, lossless).
"""
import re

PREFIX      = '/\xff\x80'               # as str after latin-1 decoding
PREFIX_B    = b'/\xff\x80'
REV         = 'PoPT-cv2'                # software string, at most 8 characters (spec)
PERS_FOREIGN_MAX = 118                  # TNN keeps a personal text of at most 118 characters (R75 interop F5)
FEATURES    = 'Admpun'                  # as TNN: Away new, dest, modes, ping, udat/user, nick
LINK_ENCODING = 'ISO-8859-1'

# TNN host command table (cvs_cmds.h), in table order: prefix match, the first entry wins
COMMANDS = ('away', 'cmsg', 'dest', 'host', 'invi', 'link', 'mode', 'oper',
            'ping', 'pong', 'rout', 'topi', 'uadd', 'udat', 'umsg', 'user',
            # R80 (live replay PRIO 178): NICK <user> <host> <newnick> of other hosts; last, so that the prefix
            # match of the commands before stays as it was (no other name starts with 'n')
            'nick')

# An outgoing link that gets protocol lines but no answer to our HOST: the partner still holds the
# link of before our restart (TNN takes our SABM as a reset of its old L2 session, the old host
# session goes on). Dropped at once, so the partner sees the old link end; dialed again soon.
STALE_REASON = 'stale host session'

NAME_LEN  = 15      # TNN NAMESIZE-1: names are cut to this length
FROM_LEN  = 64      # CMSG/UMSG sender
TEXT_LEN  = 255     # away and personal text
TOPIC_LEN = 511
MAX_CHANNEL = 32767

_HOST_RE = re.compile(r'^[A-Za-z0-9.\-]+\Z')


def is_host_line(text: str) -> bool:
    return text.startswith(PREFIX)


def split_command(text: str):
    """ '/\\xff\\x80USER a b' -> ('user', 'a b'). The command is resolved like TNN (prefix,
    first table entry); unknown commands come back as (None, word). """
    body = text[len(PREFIX):]
    word, _, rest = body.partition(' ')
    word = word.lower()
    if word:
        for name in COMMANDS:
            if name.startswith(word):
                return name, rest
    return None, word


def fmt(cmd: str, *args) -> str:
    """ One host command line: TNN sends the name in upper case """
    line = PREFIX + cmd.upper()
    if args:
        line += ' ' + ' '.join(str(a) for a in args)
    return line + '\r'


class Args:
    """ TNN getarg(): GET_NXTLC (lower case up to the first ':'), GET_NXTCS, GET_ALL """

    def __init__(self, rest: str):
        self._rest = rest

    def _next(self) -> str:
        self._rest = self._rest.lstrip(' ')
        word, _, self._rest = self._rest.partition(' ')
        return word

    def lc(self) -> str:
        word = self._next()
        head, sep, tail = word.partition(':')
        return head.lower() + sep + tail

    def cs(self) -> str:
        return self._next()

    def sender(self, ends) -> str:
        """ CMSG/UMSG sender as lc(). TNN sends a nickname unquoted ('call:Nick with blanks',
        cvs_cvsd.c fromname), and a nickname may contain blanks: when the first word has a ':', the
        next words belong to it up to the first word for which ends(word) is true (that word stays).
        No such word within FROM_LEN: only the first word, as TNN reads it. """
        first = self.lc()
        if ':' not in first:
            return first
        words = self._rest.lstrip(' ').split(' ')
        name = first
        for i, word in enumerate(words):
            if word and ends(word):
                self._rest = ' '.join(words[i:])
                return name
            name = f'{name} {word}' if word else name
            if len(name) > FROM_LEN:
                break
        return first

    def num(self, default: int = 0) -> int:
        """ atol(): leading sign and digits, else default """
        m = re.match(r'^[+-]?\d+', self._next())
        return int(m.group(0)) if m else default

    def blank_first(self) -> bool:
        """ The next argument is empty: the rest starts with a blank (TNN 'DEST  28 rev', no name) """
        return self._rest[:1] in (' ', '\t')

    def all(self) -> str:
        return self._rest.lstrip(' ')


def cut_name(name: str) -> str:
    return str(name)[:NAME_LEN]


def host_ok(host: str) -> bool:
    """ Like TNN host_ok() ([A-Za-z0-9.-], at least one letter), but from 1 character on: TNN wants
    4, yet its CONV H allows 1..9, and real TNN hosts have 3-character names (user report 21.12.);
    with 4 their users would be dropped. Our own host name stays 4..9 (cfg/converse_cfg.py). """
    return (1 <= len(host) <= NAME_LEN and bool(_HOST_RE.match(host))
            and any(c.isalpha() for c in host))


def channel_ok(number: int) -> bool:
    return 0 <= number <= MAX_CHANNEL


def clean(text: str, limit: int) -> str:
    """ Removes line ends and control characters from a field that is shown to users """
    text = ''.join(c for c in str(text) if c >= ' ' or c == '\t')
    return text[:limit]


def pers_for(rev: str, pers: str) -> str:
    """ the personal text for a host with this REV: whole to a PoPT, else at most PERS_FOREIGN_MAX characters,
        cut at the last blank so no word is cut in the middle (R75 converse interop F5) """
    pers = pers or ''
    if len(pers) <= PERS_FOREIGN_MAX or str(rev or '').startswith('PoPT'):
        return pers
    cut = pers[:PERS_FOREIGN_MAX + 1]
    blank = cut.rfind(' ')
    cut = cut[:blank] if blank > 0 else pers[:PERS_FOREIGN_MAX]
    return cut.rstrip()

# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
""" Output formats of the converse, taken from TNN (cvs_cmds.c / cvs_cvsd.c).

Lines end with CR. Formats marked 'approx.' are not yet compared character by character
against a TNN capture (interop round V3).
"""
import time

MAX_CHANNEL = 32767
CONVTYPE    = 'conversd'


def timestamp(now: float) -> str:
    """ TNN ts2(): '*** (hh:mm) ' with a blank padded hour """
    tm = time.localtime(now)
    return f"*** ({tm.tm_hour:2d}:{tm.tm_min:02d}) "


def ts(then: float, now: float) -> str:
    """ TNN ts(): ' hh:mm' within the last 24 h, else 'Mon dd' """
    try:
        tm = time.localtime(then)
    except (OverflowError, OSError, ValueError):
        return ' --:--'                 # a time from the net out of range (SECURITY>CONVERSE-10 MUSS-2)
    if then + 86400 > now:
        return f" {tm.tm_hour:2d}:{tm.tm_min:02d}"
    return f"{time.strftime('%b', tm)[:3]:<3} {tm.tm_mday:2d}"


def op_text(ts: str, channel: int) -> str:
    """ (X)NET: the user is told when conversd makes it a channel operator (R75 converse interop F6) """
    return f"{ts}conversd made you a channel operator for channel {channel}\r"


def fmt_idle(seconds: float) -> str:
    """ idle time in 4 characters for /who *: '  5s', ' 12m', '  3h', ' 2d' (R75 converse interop F2) """
    seconds = int(max(0, seconds))
    for size, unit in ((86400, 'd'), (3600, 'h'), (60, 'm')):
        if seconds >= size:
            return f"{min(seconds // size, 999):3d}{unit}"
    return f"{seconds:3d}s"


def duration(seconds: float) -> str:
    """ TNN ts4(): '1 day, 2 hours, 3 minutes' style (approx.) """
    seconds = int(max(0, seconds))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes = seconds // 60
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return ', '.join(parts)


def duration_short(seconds: float) -> str:
    """ TNN ts3(): '42s', '5m', '3h', '2d' """
    seconds = int(seconds)
    if seconds < 100:
        return f"{seconds}s"
    if seconds < 6000:
        return f"{seconds // 60}m"
    if seconds < 360000:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def formline(prefix: str, text: str, width: int) -> str:
    """ TNN appendformline(): 'prefix text' wrapped at word boundaries to width-1 columns,
    continuation lines indented by the prefix length. Words longer than a line are split. """
    linelen = max(int(width) - 1, len(prefix) + 10)
    indent  = ' ' * len(prefix)
    lines   = []
    cur, has_word = prefix, False
    for word in text.split():
        while word:
            if len(cur) + 1 + len(word) <= linelen:
                cur += ' ' + word
                has_word, word = True, ''
            elif has_word:
                lines.append(cur)
                cur, has_word = indent, False
            else:
                take = linelen - len(cur) - 1
                cur += ' ' + word[:take]
                word = word[take:]
                lines.append(cur)
                cur, has_word = indent, False
    if has_word or not lines:
        lines.append(cur)
    return '\r'.join(lines) + '\r'


def flags_str(flags: set) -> str:
    """ channel flags in TNN order, lower case """
    return ''.join(f for f in 'sptiml' if f in flags)

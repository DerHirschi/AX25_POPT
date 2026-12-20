"""
MAIL beacon of the BBS in the format of FBB BEACONx.SYS (PRIO 9, KOORDINATION>BBS-29).
Pure functions, no Tk, no core objects. Source: FBB 7.0.10 (DEV-BBS/fbb/fbb-7.0.10/src):

    balise.c:267-270   '%<n>' at the start of a line: interval in minutes (default 15 min, init_srv.c:239)
    balise.c:271-275   '!<dest> [V|VIA] <digi>...' at the start of a line: one UI path (several allowed,
                       up to 8 digis, set_beacon balise.c:128-157)
    balise.c:280-284   no '!' line: destination MAIL
    balise.c:295-321   '$x' variables (variable.c:279), LF -> CR, CR in the file is dropped
    balise.c:324-341   cut into frames of exactly beacon_paclen bytes (port PacLen, default 128,
                       initport.c:712-715), the rest last; every frame goes to every path
    variable.c:611     unknown variable: '$x' stays as it is
    arbre.c:336-373    $Q list: private mail with status N (unread), not held, not to WP, only for
                       this BBS; bulletins only with 'B' in the init line (init_srv.c:504-514)
    arbre.c:377-411    $Q: ' CALL' per call, sorted, at most max_indic calls per beacon; the next
                       beacon goes on after the last call given (rotation); empty list -> ' None'
"""
import time

DEFAULT_INTERVAL_MIN = 15
DEFAULT_DEST = 'MAIL'
DEFAULT_PACLEN = 128
DEFAULT_MAX_CALLS = 20
# The example of the FBB manual (fmtbeaco.htm)
DEFAULT_TEMPLATE = ('%30\n'
                    '! MAIL\n'
                    '$d $T <<< Mailbox $O $c >>> $N active messages.\n'
                    'Messages for$W$Q\n')

_MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def _ax25_call(word: str) -> str:
    """ set_bcall (balise.c:96-125): leading non alnum skipped, call max. 6 chars, SSID 0..15. """
    word = (word or '').upper()
    i = 0
    while i < len(word) and not word[i].isalnum():
        i += 1
    call = ''
    while i < len(word) and word[i].isalnum():
        if len(call) < 6:
            call += word[i]
        i += 1
    while i < len(word) and not word[i].isdigit():
        i += 1
    num = ''
    while i < len(word) and word[i].isdigit():
        num += word[i]
        i += 1
    ssid = int(num) if num else 0
    if not call:
        return ''
    return f"{call}-{ssid}" if 0 < ssid <= 15 else call


def parse_path(line: str):
    """ '! MAIL v MD9DIG' -> ('MAIL', ['MD9DIG']) """
    words = [w for w in line.replace(',', ' ').split() if w]
    if not words:
        return None
    dest = _ax25_call(words[0])
    rest = words[1:]
    if rest and rest[0].upper() in ('V', 'VIA'):
        rest = rest[1:]
    digis = [d for d in (_ax25_call(w) for w in rest[:8]) if d]
    return (dest, digis) if dest else None


def parse_beacon_file(text: str) -> dict:
    """ BEACONx.SYS -> {'interval': minutes, 'paths': [(dest, [digis])], 'body': text with CR} """
    interval = DEFAULT_INTERVAL_MIN
    paths = []
    body = ''
    lines = (text or '').replace('\r\n', '\n').split('\n')
    last_has_lf = len(lines) > 1 and lines[-1] == ''
    if last_has_lf:
        lines.pop()
    for n, line in enumerate(lines):
        if line.startswith('%'):
            digits = ''
            for char in line[1:].strip():
                if not char.isdigit():
                    break
                digits += char
            if digits:
                interval = int(digits)
            continue
        if line.startswith('!'):
            path = parse_path(line[1:])
            if path:
                paths.append(path)
            continue
        body += line.replace('\r', '')
        if n < len(lines) - 1 or last_has_lf:
            body += '\r'                     # LF -> CR (balise.c:313-317)
    if not paths:
        paths = [(DEFAULT_DEST, [])]
    return {'interval': interval, 'paths': paths, 'body': body}


class CallRotation:
    """ $Q like FBB list_new (arbre.c:377-411): sorted list, max_calls per beacon, the next beacon
        goes on after the last call given. """
    def __init__(self):
        self._last = ''

    def take(self, calls, max_calls=DEFAULT_MAX_CALLS) -> str:
        calls = sorted({str(c).upper() for c in calls if c})
        if not calls:
            self._last = ''
            return ' None'
        max_calls = max(1, int(max_calls or DEFAULT_MAX_CALLS))
        start = 0
        for i, call in enumerate(calls):
            if call > self._last:
                start = i
                break
        else:
            start = 0
        ordered = calls[start:] + calls[:start]
        chosen = ordered[:max_calls]
        self._last = chosen[-1]
        return ''.join(' ' + call for call in chosen)


def render(body: str, values: dict, now=None) -> str:
    """ Replaces $x like FBB variable(): d T O c N E W Q; unknown -> '$x' (variable.c:611). """
    now = time.localtime() if now is None else now
    fixed = {
        'd': f"{now.tm_mday:02d}-{_MONTHS[now.tm_mon - 1]}",      # variable.c:118-136
        'T': f"{now.tm_hour:02d}:{now.tm_min:02d}",               # variable.c:166-177
        'W': '\r',                                                 # variable.c:537-540
    }
    out = ''
    i = 0
    while i < len(body):
        char = body[i]
        if char == '$' and i + 1 < len(body):
            var = body[i + 1]
            if var in fixed:
                out += fixed[var]
            elif var in values:
                out += str(values[var])
            else:
                out += '$' + var
            i += 2
            continue
        out += char
        i += 1
    return out


def split_frames(text: str, paclen=DEFAULT_PACLEN, encoding='ascii'):
    """ Frames of exactly paclen bytes, the rest last (balise.c:324-341). """
    data = text.encode(encoding, 'replace')
    paclen = max(30, min(256, int(paclen or DEFAULT_PACLEN)))
    return [data[i:i + paclen] for i in range(0, len(data), paclen)]


def build_beacon(cfg_text: str, calls, values: dict, rotation: CallRotation,
                 max_calls=DEFAULT_MAX_CALLS, paclen=DEFAULT_PACLEN, send_if_empty=False, now=None):
    """ -> (paths, [frames]) or (paths, []) if there is nothing to send.
        values: O (BBS call), c (city), N (active messages), E (version). """
    parsed = parse_beacon_file(cfg_text or DEFAULT_TEMPLATE)
    if not calls and not send_if_empty:
        return parsed['paths'], []
    values = dict(values)
    if '$Q' in parsed['body']:
        values['Q'] = rotation.take(calls, max_calls)
    text = render(parsed['body'], values, now=now)
    return parsed['paths'], split_frames(text, paclen)


# ===========================================================================
# Receiving: MAIL beacons of other boxes (PoPT as terminal/PMS and forward trigger)
BEACON_DESTS = ('MAIL', 'MAILS')
_LIST_HEADS = ('MESSAGES FOR', 'MAIL FOR')
MIN_TRIGGER_GAP = 15 * 60           # user decision F7: at least 15 min per partner


def beacon_calls(text: str):
    """ Calls after 'Messages for' (FBB $Q, also over $W in the next line) or 'Mail for'.
        -> sorted list, [] for ' None' or no list. Only words in call form are taken. """
    flat = ' '.join((text or '').replace('\r', '\n').split('\n'))
    upper = flat.upper()
    pos = -1
    for head in _LIST_HEADS:
        found = upper.find(head)
        if found != -1 and (pos == -1 or found < pos):
            pos = found + len(head)
    if pos == -1:
        return []
    calls = set()
    for word in upper[pos:].replace(':', ' ').replace(',', ' ').split():
        call = word.split('-')[0]
        if 3 <= len(call) <= 6 and call.isalnum() and any(c.isdigit() for c in call) \
                and any(c.isalpha() for c in call):
            calls.add(call)
    return sorted(calls)


class FwdTrigger:
    """ Forward start after a MAIL beacon of a partner (user decision F7): off by default per
        partner; a random delay in [delay_min, delay_max] seconds so that not all stations connect at
        once; at most one start per partner within MIN_TRIGGER_GAP. A beacon never sends a beacon. """
    def __init__(self, rng=None):
        import random
        self._rng = rng or random.SystemRandom()
        self._due = {}          # partner -> time the forward should start
        self._last = {}         # partner -> time of the last start

    def on_beacon(self, partner: str, now: float, delay_min=60, delay_max=600) -> bool:
        """ True if a start was planned. """
        partner = str(partner).upper()
        if partner in self._due:
            return False
        last = self._last.get(partner)
        if last is not None and now - last < MIN_TRIGGER_GAP:
            return False
        lo, hi = sorted((max(0, int(delay_min)), max(0, int(delay_max))))
        self._due[partner] = now + self._rng.uniform(lo, hi)
        return True

    def due(self, now: float):
        """ Partners whose forward should start now (each once). """
        ret = sorted(p for p, at in self._due.items() if at <= now)
        for partner in ret:
            del self._due[partner]
            self._last[partner] = now
        return ret

    def pending(self) -> dict:
        return dict(self._due)

"""
MAIL beacon of the BBS in the format of FBB BEACONx.SYS (PRIO 9, KOORDINATION>BBS-29).
Pure functions, no Tk, no core objects. Source: FBB 7.0.10 (DEV-BBS/fbb/fbb-7.0.10/src):

    balise.c:267-270   '%<n>' at the start of a line: interval in minutes (default 15 min, init_srv.c:239);
                       '%0' = no beacon (k_tasks.c:326)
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
    balise.c:285-289   the first text character adds the path MAIL if no '!' line came before, so a
                       '!' line after text gives MAIL plus that path
    balise.c:301-306   '%x' in the text: alt_variable (variable.c:620ff); only the ones that make sense
                       without a message are filled (%% %O %R), the others stay '%x' (default case)
PoPT on purpose: interval at least MIN_INTERVAL_MIN (review R17b), each call at most once per beacon,
nothing sent for an empty list unless send_if_empty, text sent as Latin-1 (FBB sends the file's bytes).
"""
import datetime
import re
import time

DEFAULT_INTERVAL_MIN = 15
DEFAULT_DEST = 'MAIL'
DEFAULT_PACLEN = 128
DEFAULT_MAX_CALLS = 20
MIN_INTERVAL_MIN = 10           # review R17b: '%0'/'%1' must not flood the channel
DEFAULT_MAX_AGE_DAYS = 7        # user decision F5: unread private mail younger than 7 days
# Limits of the settings, one source for the GUI tab and cfg/schema/bbs.py (DEV-Config, CONFIG>BBS-1)
RANGES = {'mail_beacon_calls': (1, 50), 'mail_beacon_days': (1, 60), 'mail_beacon_fwd_delay': (0, 3600)}
TEXT_MAX = 2000         # characters of the beacon text (FBB has no limit; sent in PacLen frames)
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
                # E6: '%0' switches the beacon off like FBB; any other value at least MIN_INTERVAL_MIN
                interval = 0 if int(digits) == 0 else max(MIN_INTERVAL_MIN, int(digits))
            continue
        if line.startswith('!'):
            path = parse_path(line[1:])
            if path:
                paths.append(path)
            continue
        if not paths:
            paths.append((DEFAULT_DEST, []))  # first text character without a path (balise.c:285-289)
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


ALT_VARS = ('O', 'R')       # %O sysop call, %R BBS address with hierarchy (variable.c alt_variable)


def render(body: str, values: dict, now=None) -> str:
    """ Replaces $x like FBB variable(): d D T H O V c N L E W Q and '$$' -> '$' (E7); unknown -> '$x'
        (variable.c:611). E8: $D date YYMMDD, $H time HH:MM, $L number of the newest message, $V BBS call.
        '%x' like alt_variable: %% -> %, %O / %R from values['%O'] / values['%R'], others stay.
        $d / $T in UTC like the FBB beacon and the R: lines (R37, TESTBBS>BBS-25). """
    now = time.gmtime() if now is None else now
    fixed = {
        'd': f"{now.tm_mday:02d}-{_MONTHS[now.tm_mon - 1]}",      # variable.c:118-136
        'T': f"{now.tm_hour:02d}:{now.tm_min:02d}",               # variable.c:166-177
        'W': '\r',                                                 # variable.c:537-540
        'D': f"{now.tm_year % 100:02d}{now.tm_mon:02d}{now.tm_mday:02d}",
        'H': f"{now.tm_hour:02d}:{now.tm_min:02d}",
        '$': '$',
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
        if char == '%' and i + 1 < len(body):
            var = body[i + 1]
            if var == '%':
                out += '%'
            elif var in ALT_VARS and ('%' + var) in values:
                out += str(values['%' + var])
            else:
                out += '%' + var
            i += 2
            continue
        out += char
        i += 1
    return out


def split_frames(text: str, paclen=DEFAULT_PACLEN, encoding='latin-1'):
    """ Frames of exactly paclen bytes, the rest last (balise.c:324-341). """
    data = text.encode(encoding, 'replace')
    paclen = max(30, min(256, int(paclen or DEFAULT_PACLEN)))
    return [data[i:i + paclen] for i in range(0, len(data), paclen)]


def build_beacon(cfg_text: str, calls, values: dict, rotation: CallRotation,
                 max_calls=DEFAULT_MAX_CALLS, paclen=DEFAULT_PACLEN, send_if_empty=False, now=None):
    """ -> (paths, [frames]) or (paths, []) if there is nothing to send.
        values: O (BBS call), c (city), N (active messages), E (version). """
    parsed = parse_beacon_file(cfg_text or DEFAULT_TEMPLATE)
    if not parsed['interval']:              # '%0': beacon off (E6)
        return parsed['paths'], []
    if not calls and not send_if_empty:
        return parsed['paths'], []
    values = dict(values)
    if '$Q' in parsed['body']:
        values['Q'] = rotation.take(calls, max_calls)
    text = render(parsed['body'], values, now=now)
    return parsed['paths'], split_frames(text, paclen)


def base_call(call) -> str:
    return str(call or '').upper().split('-')[0].strip()


def beacon_calls_from_rows(pn_rows, rx_time_by_bid: dict, own_bbs: str,
                           max_age_days=DEFAULT_MAX_AGE_DAYS, now=None):
    """ Calls for $Q from the PN table of the BBS (db bbs_get_pn_msg_Tab_for_GUI: MSGID, BID,
        from_call, from_bbs, to_call, to_bbs, subject, time, new, flag) like FBB ins_iliste
        (arbre.c:336-373): unread (new=1), not held, not deleted, not to WP, for this BBS (to_bbs
        empty or our call), received less than max_age_days ago (rx_time 'YYYY-MM-DD HH:MM:SS' by BID;
        no time known -> counted), not sent by this BBS itself (system notices). -> sorted base calls. """
    now = datetime.datetime.now() if now is None else now
    oldest = now - datetime.timedelta(days=max(1, int(max_age_days or DEFAULT_MAX_AGE_DAYS)))
    own = base_call(own_bbs)
    calls = set()
    for row in pn_rows or ():
        try:
            _msg_id, bid, frm, _frm_bbs, to_call, to_bbs, _subj, _time, new, flag = row[:10]
        except (TypeError, ValueError):
            continue
        if int(new or 0) != 1 or str(flag or '').upper() in ('H', 'DL'):
            continue
        # R37 (TESTBBS>BBS-25): notices of the box itself (sender = own BBS call) are no mail from people
        if own and base_call(frm) == own:
            continue
        to = base_call(to_call)
        if not to or to == 'WP':
            continue
        bbs = base_call(str(to_bbs or '').split('.')[0])
        if bbs and own and bbs != own:
            continue
        rx = rx_time_by_bid.get(bid)
        if rx:
            try:
                if datetime.datetime.strptime(str(rx)[:19], '%Y-%m-%d %H:%M:%S') < oldest:
                    continue
            except ValueError:
                pass
        calls.add(to)
    return sorted(calls)


class SendTimer:
    """ When is the next MAIL beacon of a port due? The first one an interval after start. """
    def __init__(self):
        self._next = {}

    def due(self, port_id, interval_min: int, now: float) -> bool:
        step = max(MIN_INTERVAL_MIN, int(interval_min or DEFAULT_INTERVAL_MIN)) * 60
        nxt = self._next.get(port_id)
        if nxt is None:
            self._next[port_id] = now + step
            return False
        if now < nxt:
            return False
        self._next[port_id] = now + step
        return True

    def next_due(self, port_id):
        """ epoch of the next beacon of the port, None before the first check """
        return self._next.get(port_id)

    def forget(self, keep_ports):
        for port_id in [p for p in self._next if p not in keep_ports]:
            del self._next[port_id]


# ===========================================================================
# Receiving: MAIL beacons of other boxes (PoPT as terminal/PMS and forward trigger)
BEACON_DESTS = ('MAIL', 'MAILS')
_LIST_HEADS = ('MESSAGES FOR', 'MAIL FOR')
MIN_TRIGGER_GAP = 15 * 60           # user decision F7: at least 15 min per partner


def _head_pos(upper: str) -> int:
    """ Position after the first list head that starts a word (M5: not 'E-MAIL FOR'), -1 if none. """
    best = -1
    for head in _LIST_HEADS:
        start = 0
        while True:
            found = upper.find(head, start)
            if found == -1:
                break
            before = upper[found - 1] if found else ' '
            if not (before.isalnum() or before in '-_/@.'):
                if best == -1 or found + len(head) < best:
                    best = found + len(head)
                break
            start = found + 1
    return best


def has_call_list(text: str) -> bool:
    """ True if the text carries a call list head ('Messages for' / 'Mail for') at the start of a word. """
    return _head_pos((text or '').upper()) != -1


_CALL_WORD_RE = re.compile(r'^[A-Z0-9]{3,6}(-([0-9]|1[0-5]))?$')


def _call_word(word: str) -> str:
    """ 'MD2ABC' / 'MD2ABC-5' -> base call, '' if the word is no call. ASCII only (SECURITY>BBS-25 S1: the
        beacon is latin-1, '²'.isdigit() is True but int('²') raises). """
    if not _CALL_WORD_RE.match(word or ''):
        return ''
    base = word.split('-')[0]
    if any(c.isdigit() for c in base) and any(c.isalpha() for c in base):
        return base
    return ''


def beacon_calls(text: str):
    """ Calls after 'Messages for' (FBB $Q, also over $W in the next line) or 'Mail for'.
        -> sorted list, [] for ' None' or no list. M5: the list ends at the first word that is no call
        ('73 de ...' after the list is not taken). """
    flat = ' '.join((text or '').replace('\r', '\n').split('\n'))
    upper = flat.upper()
    pos = _head_pos(upper)
    if pos == -1:
        return []
    calls = set()
    for word in upper[pos:].replace(':', ' ').replace(',', ' ').split():
        call = _call_word(word.rstrip('.;'))
        if not call:
            break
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


class BeaconWatch:
    """ Note 'new mail for <call> at <bbs>' once per (bbs, call) (user decision F6: only own calls, only listed
        stations). M3: FBB rotates long lists (max_indic calls per beacon), so a beacon without our call does not
        mean the mail is read. A call is forgotten only by a beacon with an empty list (' None') or when no
        beacon of that BBS listed it for FORGET_AFTER_S. """
    FORGET_AFTER_S = 12 * 3600
    NOTE_GAP_S = 3600           # N1: at most one note per (bbs, call) and hour (faked empty lists in between)
    MAX_BBS = 200               # S3: memory bound, also with mail_beacon_rx_known_only off

    def __init__(self):
        self._listed = {}       # bbs -> {own call: time it was last listed}, never empty
        self._noted = {}        # (bbs, call) -> time of the last note

    def on_beacon(self, bbs: str, listed_calls, own_calls, now=None):
        """ -> own calls that are new in this beacon of `bbs` (to be noted now) """
        import time as _time
        now = _time.time() if now is None else now
        bbs = base_call(bbs)
        listed = {base_call(c) for c in listed_calls}
        mine = listed & {base_call(c) for c in own_calls if c}
        known = self._listed.get(bbs, {})
        if not listed:
            known = {}
        known = {c: t for c, t in known.items() if now - t < self.FORGET_AFTER_S}
        new = sorted(c for c in mine - set(known) if now - self._noted.get((bbs, c), -self.NOTE_GAP_S)
                     >= self.NOTE_GAP_S)
        for call in mine:
            known[call] = now
        for call in new:
            self._noted[(bbs, call)] = now
        if known:
            self._listed[bbs] = known
        else:
            self._listed.pop(bbs, None)
        self._bound(now)
        return new

    def _bound(self, now):
        if len(self._listed) > self.MAX_BBS:        # drop the BBS listed longest ago
            by_age = sorted(self._listed, key=lambda b: max(self._listed[b].values()))
            for bbs in by_age[:len(self._listed) - self.MAX_BBS]:
                del self._listed[bbs]
        if len(self._noted) > self.MAX_BBS:
            self._noted = {k: t for k, t in self._noted.items() if now - t < self.NOTE_GAP_S}
        if len(self._noted) > self.MAX_BBS:         # hard cap (SECURITY>BBS-27 NIT): drop the oldest notes
            keep = sorted(self._noted.items(), key=lambda kv: kv[1])[-self.MAX_BBS:]
            self._noted = dict(keep)

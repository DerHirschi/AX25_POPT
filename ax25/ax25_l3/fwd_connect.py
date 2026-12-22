"""
Onward connect through a node on a link WE built (KOORDINATION>AX25-34, user finding 22.12.).

A node reports the next hop of a connect the user typed into the link:
  TNN / Xnet / FlexNet         '*** connected to [ALIAS:]CALL'      '*** reconnected to [ALIAS:]CALL'
  TheNet / NET/ROM / BPQ       'ALIAS:CALL} Connected to [ALIAS:]CALL'   'ALIAS:CALL} Reconnected to ...'
(case does not matter). The link then takes CALL as its remote call (user DB entry, CLI, logbook, sound, live path).

Before R42 every such line at the start of a line was taken, also one in text the node only passed on (its monitor,
a mail, a foreign station's text): the link took a call it never connected to. Now:
1. 'connected to' counts only when it is expected: our side sent a connect command over this link at most
   FWD_CONNECT_WINDOW_S before. The first answer uses the expectation up; 'busy from', 'failure with',
   'link failure', 'no route' end it without a change.
   A connect command (KOORDINATION>AX25-36, Security SOLL S1) is the whole line: C, CO, CONN or CONNECT, an optional
   port number, exactly one destination (a call with SSID, ALIAS:CALL, or an alias of 2 to 6 characters), then
   optionally 'via'/'v' and digis - nothing else. A chat line like 'c u later' is none.
   Destination typed as a call (it has a digit): the call of the answer must be the same, SSID exact (-0 = none);
   another call is foreign text in the window and only logged at DEBUG. Destination typed as an alias: the call of
   the answer is its resolution and is taken.
2. 'reconnected to X' counts only when X is the hop directly below the current one (hop stack, the start call at
   the bottom), its call SSID exact (an answer with the alias only: the alias of that hop). The link goes back to
   the STORED hop (call, alias), never to the call of the answer line (Security MUSS AX25-36). A call we went back
   to this way is unproven (conn.call_by_reconnect): no SYS auto login, the line may be foreign text.
   KOORDINATION>AX25-44: like a connect, a reconnect counts only after our own leave command over this link
   (LEAVE_WORDS: B, BYE, Q, QUIT, D, DISC, ... as the whole line) within FWD_CONNECT_WINDOW_S; a hop that ends by
   itself leaves the link on its call (only a debug line). No SYS auto login after any call change by a node's
   line (conn.call_by_line).
3. Lines that are plainly monitor output ('fm X to Y ctl ...', a time stamp, 'X>Y') are never looked at, nor the
   lines after such a head in the same frame (its payload; a head as the last line of a frame: also the first line
   of the next one, Security SOLL 3).
4. A line counts only from a real line start: each link keeps its own line buffer (rx_lines, at most
   RX_LINE_MAX bytes; longer, or data that did not pass here (file transfer, PRP, BBS forward: rx_gap), and the
   line in work is no line start any more, Security SOLL 2). CR, CR LF and LF end a line (NIT 7).
5. A connect script's exact destination (expect_onward_connect with a call) is not replaced by an alias of the
   command line sent after it (Security SOLL 5).
Formats from the node manuals and own captures, no foreign source code. Protocol code, no Tk.
"""
import re

FWD_CONNECT_WINDOW_S = 180.0
CONNECT_WORDS = frozenset(('c', 'co', 'conn', 'connect'))
# a whole line that leaves the current hop of a node (TNN, TheNet/NET/ROM, BPQ, FlexNet): the node answers
# 'reconnected to' the hop below (KOORDINATION>AX25-44)
LEAVE_WORDS = frozenset(('b', 'bye', 'q', 'quit', 'd', 'disc', 'disconnect', 'e', 'exit', 'end', 'logout'))
_SKIP_WORDS = frozenset(('via', 'v'))
_TX_TAIL_MAX = 256
RX_LINE_MAX = 512
# words that are no alias in a connect line ('c ok', 'co hi': chat, Security NIT 6)
_NO_ALIAS = frozenset(('OK', 'HI', 'NO', 'YES', 'JA', 'NEIN', 'THX', 'TNX', 'BYE', 'HELLO', 'HALLO', 'DANKE', 'MAL',
                       'DA', 'DU', 'ICH', 'YOU', 'ME', 'UP', 'IT', 'IS', 'TO', 'AT', 'ON', 'IN', 'SO', 'GN', 'GM',
                       'GA', 'GE', 'CU', 'CUL', 'AGN', 'QRT', 'QRV', 'QRX', 'BIS', 'GLEICH', 'SPAETER', 'LATER'))

# node prefix of an answer: 'ALIAS:CALL}' (TheNet, NET/ROM, BPQ) or 'ALIAS:CALL>' (TNN 1.79 manual: 'BS:DB0FC>
# Connected to H:DB0FD', spec WEITER_CONNECT 19c79da9 section 8.2; with '>' only the colon form, so that a monitor
# line 'X>Y' never looks like one)
_NODE = (rb'(?:[A-Za-z0-9#_\-]{1,9}(?::[A-Za-z0-9#_\-]{1,9})?\}'
         rb'|[A-Za-z0-9#_\-]{1,9}:[A-Za-z0-9#_\-]{1,9}>(?=\s))')
_ANSWER = re.compile(rb'^\s*(?:\*\*\*\s*|' + _NODE + rb'\s*)(?P<again>re)?connected\s+to\s+(?P<dest>\S+)', re.I)
# answers that end the wait without a change (spec 8.3, TNN 1.79 manual; 'avilabile' is the manual's spelling).
# 'LOOP DETECTED' is only a warning of TNN and ends nothing
_END = re.compile(rb'^\s*(?:\*\*\*\s*|' + _NODE + rb'\s*)?(?:busy\s+from|failure\s+with|link\s+failure|no\s+route'
                  rb'|node\s+not\s+(?:available|avilabile)|node\s+busy|link\s+table\s+full'
                  rb'|circuit\s+table\s+full|port\s+not\s+in\s+use)\b', re.I)
_MONITOR_HEAD = re.compile(rb'^\s*(?:fm\s+\S+\s+to\s|\d{1,2}:\d{2}(?::\d{2})?\s|[A-Za-z0-9\-]{1,9}>[A-Za-z0-9\-]{1,9})',
                           re.I)
_MONITOR_CTL = re.compile(rb'\sctl\s', re.I)
_CALL = re.compile(r'^[A-Z0-9]{1,6}(?:-(?:[0-9]|1[0-5]))?$')
_ALIAS = re.compile(r'^[A-Z0-9#_\-]{2,6}$')


def is_monitor_line(line: bytes) -> bool:
    return bool(_MONITOR_HEAD.match(line) or _MONITOR_CTL.search(line))


def parse_answer(line: bytes):
    """ (again, call, alias) of a node's '[re]connected to [ALIAS:]CALL' line, else None """
    if is_monitor_line(line):
        return None
    m = _ANSWER.match(line)
    if m is None:
        return None
    dest = m.group('dest').decode('ASCII', 'ignore').strip('.,;()[]<>')
    alias, _sep, call = dest.rpartition(':')
    call = call.upper()
    if not _CALL.match(call):
        return None
    return bool(m.group('again')), call, alias


def is_end_answer(line: bytes) -> bool:
    """ the node's answer that the connect did not come off ('busy from', 'failure with', ...) """
    return not is_monitor_line(line) and bool(_END.match(line))


def command_target(line: bytes):
    """ destination of a connect command line ('C MD1ABC', 'connect 2 MD1ABC via MD2DIG'), else None """
    try:
        words = bytes(line).decode('ASCII').upper().split()
    except UnicodeDecodeError:
        return None                     # not a typed command (Security NIT 8: b'\xc3C MD1ABC' counted)
    if len(words) < 2 or words[0].lower() not in CONNECT_WORDS:
        return None
    rest = words[1:]
    if rest[0].isdigit() and len(rest[0]) <= 2:
        rest = rest[1:]                 # port number of the node (BPQ 'C 2 CALL')
    if not rest or not _is_destination(rest[0]):
        return None
    target, rest = rest[0], rest[1:]
    if rest:
        digis = [d for word in rest[1:] for d in word.split(',') if d]
        if rest[0].lower() not in _SKIP_WORDS or not digis or not all(_is_destination(d) for d in digis):
            return None
    return target


def is_leave_command(line: bytes) -> bool:
    """ the whole line is a leave command of a node ('B', 'quit') """
    try:
        words = bytes(line).decode('ASCII').split()
    except UnicodeDecodeError:
        return False
    return len(words) == 1 and words[0].lower() in LEAVE_WORDS


def is_call(text: str) -> bool:
    """ a call (letters and a digit, optional SSID), not an alias like 'BOX' """
    text = (text or '').upper()
    return bool(_CALL.match(text)) and any(ch.isdigit() for ch in text.split('-')[0]) and \
        any(ch.isalpha() for ch in text)


def _is_destination(word: str) -> bool:
    alias, sep, call = word.upper().rpartition(':')
    if sep:
        return bool(_ALIAS.match(alias) or alias.isalnum()) and is_call(call)
    return is_call(call) or _is_alias(call)


def _is_alias(word: str) -> bool:
    """ a node alias (BOX, DB0XYZ's 'HAM'): 2 to 6 characters with a letter, not a chat word (Security NIT 6) """
    return bool(_ALIAS.match(word)) and any(ch.isalpha() for ch in word) and word not in _NO_ALIAS


def _norm(call: str) -> str:
    call = (call or '').upper()
    return call[:-2] if call.endswith('-0') else call


def norm_call(call: str) -> str:
    """ upper case, an SSID -0 dropped (Security SOLL 4) """
    return _norm(str(call or ''))


def target_matches(target: str, call: str, alias: str) -> bool:
    """ the answer's call fits the typed destination: a typed call SSID exact (-0 = none), a typed alias any call
        (the node resolved it) """
    typed = (target or '').upper().rpartition(':')[2]
    if is_call(typed):
        return _norm(typed) == _norm(call)
    return bool(typed)


def by_alias(target: str) -> bool:
    """ the typed destination is an alias: the call of the answer is the node's word only, not ours (Security NIT to
        7dd85bd2, R43): CLI rights and user DB type take it as unproven (conn.call_by_alias, DEV-CLI) """
    typed = (target or '').upper().rpartition(':')[2]
    return bool(typed) and not is_call(typed)


class FwdConnect:
    """ per link: the expected onward connect and the hop stack """

    def __init__(self):
        self.tx_tail = b''
        self.tx_broken = False      # the tail is cut (longer than _TX_TAIL_MAX): its line is no command
        self.expect = None          # dict(target, until, explicit)
        self.expect_back = 0.0      # our leave command: a 'reconnected to' counts until then (0: none)
        self.hops = []              # [(call, alias, call_by_alias)], the start call at the bottom
        self.rx_buf = b''           # the line in work (no CR yet)
        self.rx_broken = False      # ... does not start at a line start (too long, data passed by: rx_gap)
        self.rx_mon_carry = False   # the last line of the last frame was a monitor head: skip the next line

    def note_tx(self, data: bytes, now: float):
        """ text our side sends over the link: a connect command line sets the expectation """
        text = self.tx_tail + bytes(data).replace(b'\r\n', b'\r').replace(b'\n', b'\r')
        lines = text.split(b'\r')
        tail = lines.pop()
        first_broken = self.tx_broken
        if len(lines):
            self.tx_broken = False
        if len(tail) > _TX_TAIL_MAX:
            tail, self.tx_broken = b'', True        # NIT 8: a cut tail must not look like a line start
        self.tx_tail = tail
        for i, line in enumerate(lines):
            if i == 0 and first_broken:
                continue
            target = command_target(line)
            if target:
                self.expect_target(target, now)
            elif is_leave_command(line):
                self.expect_back = now + FWD_CONNECT_WINDOW_S

    def note_tx_gap(self):
        """ text of our CLI went out (from_cli): it may mirror the remote side ('ECHO C BOX'), so it sets nothing, and
            the line our operator is typing is no line start any more """
        if self.tx_tail:
            self.tx_broken = True
        self.tx_tail = b''

    def expect_target(self, target: str, now: float, explicit=False):
        """ an onward connect to target is on its way (a connect command, or a node command of a connect script
            that has no 'C' in it, e.g. a bare alias; explicit: told by the program, expect_onward_connect).
            SOLL 5: an explicit call stays when the command line sent after it names an alias """
        target = str(target).upper()
        old = self.expecting(now)
        if old is not None and old.get('explicit') and not explicit and is_call(old['target'].rpartition(':')[2]) \
                and by_alias(target):
            old['until'] = now + FWD_CONNECT_WINDOW_S
            return
        self.expect = dict(target=target, until=now + FWD_CONNECT_WINDOW_S, explicit=bool(explicit))

    def expecting_back(self, now: float) -> bool:
        if self.expect_back and now > self.expect_back:
            self.expect_back = 0.0
        return bool(self.expect_back)

    def rx_lines(self, data: bytes) -> list:
        """ the complete lines this data ends, each only if it starts at a real line start and is no monitor
            output or monitor payload (Security SOLL 2, 3; NIT 7) """
        text = self.rx_buf + bytes(data).replace(b'\r\n', b'\r').replace(b'\n', b'\r')
        parts = text.split(b'\r')
        tail = parts.pop()
        lines, skip = [], self.rx_mon_carry
        for i, line in enumerate(parts):
            if i == 0 and self.rx_broken:
                continue
            if is_monitor_line(line):
                skip = True
                continue
            if skip:
                if i == 0 and self.rx_mon_carry:
                    skip = False                # the payload line of a head at the end of the last frame
                continue
            lines.append(line)
        if parts:
            self.rx_broken = False
            self.rx_mon_carry = is_monitor_line(parts[-1])
        if len(tail) > RX_LINE_MAX:
            tail, self.rx_broken = b'', True
        self.rx_buf = tail
        return lines

    def rx_gap(self):
        """ link data went past the detection (file transfer, PRP, BBS forward): the line in work is no line start """
        self.rx_buf = b''
        self.rx_broken = True
        self.rx_mon_carry = False

    def expecting(self, now: float):
        if self.expect is not None and now > self.expect['until']:
            self.expect = None
        return self.expect

    def back_to(self, call: str, alias: str):
        """ 'reconnected to': the hop directly below (call, alias, call_by_alias), taken off the stack, else None.
            Security MUSS AX25-36: only that hop, its call SSID exact; an alias of the answer must be its alias too;
            an answer with the alias only (no call) must name its alias. The caller takes the STORED hop. """
        if not self.hops:
            return None
        h_call, h_alias = self.hops[-1][:2]
        h_alias = (h_alias or '').upper()
        alias = (alias or '').upper()
        if is_call(call):
            ok = _norm(h_call) == _norm(call) and (not alias or not h_alias or alias == h_alias)
        else:
            ok = bool(h_alias) and (call or '').upper() == h_alias and not alias
        if not ok:
            return None
        return self.hops.pop()


def fwd_state(conn) -> FwdConnect:
    st = getattr(conn, '_fwd_connect', None)
    if st is None:
        st = FwdConnect()
        conn._fwd_connect = st
    return st

"""
Onward connect through a node on a link WE built (KOORDINATION>AX25-34, user finding 22.12.).

A node reports the next hop of a connect the user typed into the link:
  TNN / Xnet / FlexNet         '*** connected to [ALIAS:]CALL'      '*** reconnected to [ALIAS:]CALL'
  TheNet / NET/ROM / BPQ       'ALIAS:CALL} Connected to [ALIAS:]CALL'   'ALIAS:CALL} Reconnected to ...'
  BPQ / TNN, FlexNet           -                                    'Returned to Node [ALIAS:]CALL', 'Reconnected to'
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
2. 'reconnected to X' counts when X is a hop below the current one on the hop stack (the start call at the bottom),
   also without a leave command of ours and over several hops (the remote side ends by itself, the node reports
   the way back: KOORDINATION>AX25-46, PLAN-PROTOKOLL>AX25-50; before: AX25-44). Its call SSID exact; an answer
   with the alias only must name the alias of that hop. The link goes back to the STORED hop (call and alias),
   never to the call of the answer line, and the hops above it are gone (Security MUSS AX25-36, AX25-39). A call
   that was never on the stack is never taken. A call we went back to this way is unproven (call_by_reconnect):
   the line may be foreign text, so no SYS auto login, no rights above the level. No SYS auto login after any call
   change by a node's line (conn.call_by_line, for the whole connection).
3. Lines that are plainly monitor output ('fm X to Y ctl ...', a time stamp, 'X>Y') are never looked at, nor the
   lines after such a head in the same frame (its payload; a head as the last line of a frame: also the first line
   of the next one, Security SOLL 3).
4. A line counts only from a real line start: each link keeps its own line buffer (rx_lines, at most
   RX_LINE_MAX bytes; longer, or data that did not pass here (file transfer, PRP, BBS forward: rx_gap), and the
   line in work is no line start any more, Security SOLL 2). CR, CR LF and LF end a line (NIT 7).
5. A connect script's exact destination (expect_onward_connect with a call) is not replaced by an alias of the
   command line sent after it (Security SOLL 5).
6. 'connected to' after any whole line of ours that is no connect command (a node's short command like 'm' for its
   box, KOORDINATION>CORE R65, Security SECURITY>CORE-32/33): taken within FWD_TYPED_WINDOW_S, always unproven
   (call_by_alias), and only when the current hop is a node the sysop set (user DB TYP NODE of source M: the caller
   checks). The first answer uses it up, so do an end answer and any other line of the node but a progress line
   ('Link setup', 'Trying'). An expected connect (1.) goes first; its destination check is never bypassed.
7. CORE-FWDCONN-R83 (user decision 31.12., table tests/fixtures/fwd_connect_expect.json):
   a) a bare 'Connected to [ALIAS:]CALL' (no '***', no node prefix: Linux NET/ROM, unknown nodes) is an answer
      only while our own connect waits for it (1., or a script's expect_onward_connect), never in the short
      command's window (6.) nor on a running link.
   b) back lines and end lines count at a line start of the joined stream (4.), never quoted ('> ...': no match)
      and never in a read window: after a line of ours that reads (READ_WORDS: R 12, RN, L, LM ...) until the next
      prompt of the remote side, our next other line, or READ_WINDOW_S. GCV-100: in the window that prompt names
      the current call or is learnt for a hop of the link; a bare prompt-shaped frame end ('see https:') is text.
      GCV-103: a back / end line in the window waits for the prompt of the hop it goes to (its call, or its
      learnt prompt): then it counts; the window ends without it: 'nicht eindeutig', no change.
   c) end: 'Link to X lost', 'Disconnected fm X', '*** X disconnected' with X the CURRENT call (and a hop below
      it): the hop goes, the link is back on the hop below, unproven as after a reconnect. During an expectation
      such a line stays the end answer of 1.
      KOORDINATION 31.12. (proposals TNN-22, M-12, V-18): 'Node / User unknown!' and 'Link to X lost' end an open
      expectation (fail); a back line ends it too; during an expectation an answer may follow a progress text in
      the same line ('Link setup to X ...*** connected to X'), with the normal destination check.
   d) the call changes at once (channel, live path), the ROUTE (live edge, NETZ_LAGEBILD 3.3) only after the
      next lines confirm it (RouteCheck): the expected call in a following line or prompt, or the prompt learnt
      for it. Another call in the prompt, a prompt without it, ROUTE_CHECK_LINES lines or ROUTE_CHECK_S without
      it: 'nicht eindeutig' (uncertain), no edge.
   e) prompts are learnt per link in memory only (PromptBook): a prompt-shaped frame end seen twice on one hop;
      digit fields (time, date, counter, channel) become variable fields, calls stay fixed; ASCII art (frames,
      pictures, runs of one sign) never; at most PROMPT_LEN chars, PROMPTS_PER_HOP per hop, PROMPT_HOPS hops.
Formats from the node manuals and own captures, no foreign source code. Protocol code, no Tk.
"""
import re

from cfg.logger_config import logger
from fnc.line_end import to_cr

FWD_CONNECT_WINDOW_S = 180.0
FWD_TYPED_WINDOW_S = 30.0      # 6.: a node's short command is answered at once
CONNECT_WORDS = frozenset(('c', 'co', 'conn', 'connect'))
# a whole line that leaves the current hop of a node (TNN, TheNet/NET/ROM, BPQ, FlexNet): the node answers
# 'reconnected to' the hop below (KOORDINATION>AX25-44)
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
# the way back (R68, user finding): BPQ/TNN 'Returned to Node [ALIAS:]CALL' and a bare 'Reconnected to [ALIAS:]CALL'
# (FlexNet and others) come without '***' or node prefix. Only as a reconnect: it is taken only for a hop below on the
# stack (rule 2), never a new call
_BACK = re.compile(rb'^\s*(?:\*\*\*\s*|' + _NODE + rb'\s*)?(?:reconnected\s+to|returned\s+to(?:\s+node)?)\s+'
                   rb'(?P<dest>(?!node\s*$)\S+)', re.I)        # GCV-112 C: 'Returned to Node ' (cut) names no hop
# answers that end the wait without a change (spec 8.3, TNN 1.79 manual; 'avilabile' is the manual's spelling).
# 'LOOP DETECTED' is only a warning of TNN and ends nothing
# R50 (BBS-84): also the answers of a PoPT node ('*** Failed to connect to X > Port n' handle_N2_fail, '*** Link Busy:'
# cliMain, 'Busy fm' / 'Disconnected fm' l4_session) and TNN's bare '*** DISCONNECTED'; all of them are read only while
# a connect waits for its answer (fwd.expecting), never on a running link
# GCV-112 (live): Xnet puts its call behind the stars, '*** MD5ABC: link failure with MD5XYZ'
_END = re.compile(rb'^\s*(?:\*\*\*\s*(?:[A-Za-z0-9#_\-]{1,9}:\s+)?|' + _NODE + rb'\s*)?'
                  rb'(?:(?:busy\s+f(?:ro)?m|failure\s+with|link\s+failure|no\s+route'
                  rb'|node\s+not\s+(?:available|avilabile)|node\s+busy|link\s+table\s+full'
                  rb'|circuit\s+table\s+full|port\s+not\s+in\s+use|failed\s+to\s+connect\s+to|link\s+busy'
                  rb'|disconnected\s+fm|link\s+to\s+\S+\s+lost|node\s*/\s*user\s+unknown'
                  # GCV-108 (A2-I island): LinBPQ and XRouter refuse a downlink connect without port number
                  rb'|downlink\s+connect\s+needs\s+port|port\s+number\s+required)\b'
                  rb'|disconnected\s*$)', re.I)
# progress lines of a node while it builds the onward connect (TNN 'Link setup...', TheNet/BPQ 'Trying ...',
# 'Connecting ...'): they do not use up the typed window (6.); A2E-2 (209 A2-M): also TNN/BPQ/XRouter
# 'Interlink setup (...)', 'Downlink setup (...)' and TNN's loop warning ('WARNING: Loop detected',
# '*** LOOP DETECTED'), also behind a bare 'CALL> ' (PK-02; only here: a progress line keeps the window, it never
# takes an answer)
_PROGRESS = re.compile(rb'^\s*(?:\*\*\*\s*|' + _NODE + rb'\s*|[A-Za-z0-9#_\-]{1,9}>\s+)?(?:warning:\s*)?'
                       rb'(?:(?:(?:inter|down)?link\s+setup|local\s+setup|loop\s+detected|trying|connecting'
                       rb'|please\s+wait|wait)\b|downlink\s+@)', re.I)    # GCV-111 (live): 'Local setup', 'Downlink @'
_MONITOR_HEAD = re.compile(rb'^\s*(?:fm\s+\S+\s+to\s|\d{1,2}:\d{2}(?::\d{2})?\s|[A-Za-z0-9\-]{1,9}>[A-Za-z0-9\-]{1,9})',
                           re.I)
_MONITOR_CTL = re.compile(rb'\sctl\s', re.I)
_PORT_NAME = re.compile(r'[A-Z0-9_\-]{1,10}')      # fullmatch (R73 RE-DOLLAR: '$' lets '\n' through)
_CALL = re.compile(r'[A-Z0-9]{1,6}(?:-(?:[0-9]|1[0-5]))?')
_ALIAS = re.compile(r'[A-Z0-9#_\-]{2,6}')
# GCV-73: in the CB net a pure number is a call ('C 1234'); 1 or 2 digits are a node port ('C 2 MD1ABC'), 3 digits
# chat (Security NIT 6: 'C 123')
_NUMBER_CALL = re.compile(r'[0-9]{4,6}(?:-(?:[0-9]|1[0-5]))?')


# 7a: the bare answer (no '***', no node prefix); only while our own connect waits (onward_rx)
_BARE_CONNECT = re.compile(rb'^\s*connected\s+to\s+(?P<dest>\S+)', re.I)
# 7c: the end of the current hop, the node below speaks again (Q-NE 3)
_END_HOP = re.compile(rb'^\s*(?:\*\*\*\s*|' + _NODE + rb'\s*)?(?:link\s+to\s+(?P<a>\S+)\s+lost\b'
                      rb'|disconnected\s+fm\s+(?P<b>\S+)|(?P<c>[A-Za-z0-9:\-]{1,16})\s+disconnected\s*$)', re.I)
# 7b: lines of ours that read a mail or a list: until the next prompt their text is no node's line
READ_WORDS = frozenset(('R', 'RN', 'RM', 'RA', 'READ', 'L', 'LM', 'LN', 'LL', 'LB', 'LR', 'LA', 'LIST'))
READ_WINDOW_S = 600.0
ROUTE_CHECK_LINES = 12
ROUTE_CHECK_S = 60.0
PROMPT_LEN = 80
PROMPTS_PER_HOP = 4
PROMPT_HOPS = 8
ALIASES_PER_LINK = 16           # GCV-107: learnt ALIAS -> CALL pairs per link
_LINE_CALL = re.compile(r'\s*[\[(]?([A-Z0-9#_\-]{1,9})(?::([A-Z0-9#_\-]{1,9}))?(?=[\s\])>}]|$)')     # GCV-107
CAND_GREETING_LINES = 3         # GCV-107 (CORE-309): a line starting with the call confirms only among the first 3
_ONE_WORD = re.compile(rb'\s*([A-Za-z0-9#_\-]{1,9})\s*')       # GCV-110: a line of one word ('BOX')
_PROMPT_CANDIDATES = 8
_PROMPT_END = frozenset('>}]:#$?')
# GCV-101: the side stop of a box (PoPT op_prompt_0/1 in all languages: ' # (A)=Cancel, ... (Return)=continue -->')
_SIDE_STOP = re.compile(r'-->\s*$|\(A\)\s*=', re.I)
_SIDE_STOP_ANSWER = 1           # a side stop answer: Return, or one letter (A, O, R ...)
_ART_RUN = re.compile(r'([^\w\s])\1{3,}')
_WORDS = re.compile(r'[A-Z0-9][A-Z0-9\-]*')
_DIGIT_FIELD = re.compile(r'(?<![A-Za-z0-9\-])\d+(?![A-Za-z0-9])')


def is_monitor_line(line: bytes) -> bool:
    return bool(_MONITOR_HEAD.match(line) or _MONITOR_CTL.search(line))


def parse_answer(line: bytes):
    """ (again, call, alias) of a node's '[re]connected to [ALIAS:]CALL' line, else None """
    if is_monitor_line(line):
        return None
    m = _ANSWER.match(line)
    again = m is not None and bool(m.group('again'))
    bare = m is None
    if bare:
        m = _BACK.match(line)
        again = True
    if m is None:
        return None
    dest = m.group('dest').decode('ASCII', 'ignore').strip('.,;()[]<>')
    alias, _sep, call = dest.rpartition(':')
    call = call.upper()
    if not _CALL.fullmatch(call):
        return None
    if bare and not any(c.isdigit() for c in call):
        return None         # 'Returned to the menu', 'Returned to Node': a bare form needs a real call (with a digit)
    return again, call, alias


def parse_bare_connect(line: bytes):
    """ 7a: (call, alias) of a bare 'Connected to [ALIAS:]CALL' line, else None (parse_answer: None for it) """
    if is_monitor_line(line):
        return None
    m = _BARE_CONNECT.match(line)
    if m is None:
        return None
    dest = m.group('dest').decode('ASCII', 'ignore').strip('.,;()[]<>')
    alias, _sep, call = dest.rpartition(':')
    call = call.upper()
    if not (is_call(call) or _NUMBER_CALL.fullmatch(call)):
        return None
    return call, alias


# V-18 (KOORDINATION 31.12.): 'Link setup to X ...*** connected to X' - the node's status behind its own progress
# text in the same line, only while our connect waits (onward_rx)
_STATUS_IN_LINE = re.compile(rb'(?:\*\*\*\s*|' + _NODE + rb'\s*)(?:re)?connected\s+to\s', re.I)


def answer_after_progress(line: bytes):
    """ V-18: (again, call, alias) of an answer that follows a progress text in the same line, else None """
    if not is_progress_line(line):
        return None
    m = _STATUS_IN_LINE.search(line, 1)
    return parse_answer(line[m.start():]) if m is not None else None


def parse_end_hop(line: bytes):
    """ 7c: the call of an end line ('Link to X lost', 'Disconnected fm X', '*** X disconnected'), else None """
    if is_monitor_line(line):
        return None
    m = _END_HOP.match(line)
    if m is None:
        return None
    dest = (m.group('a') or m.group('b') or m.group('c') or b'').decode('ASCII', 'ignore').strip('.,;()[]<>')
    call = dest.rpartition(':')[2].upper()
    if not (is_call(call) or _NUMBER_CALL.fullmatch(call)):
        return None
    return call


def is_read_command(line: bytes) -> bool:
    """ 7b: a line of ours that reads a mail or a list (R 12, RN, L, LM ...) """
    try:
        words = bytes(line).decode('ASCII').upper().split()
    except UnicodeDecodeError:
        return False
    return bool(words) and words[0] in READ_WORDS


def names_call(text: str, call: str) -> bool:
    """ the text names call as a word (SSID exact, -0 = none): 'NOA:MD2NOA} ' names MD2NOA """
    want = _norm(call)
    return bool(want) and any(_norm(w) == want for w in _WORDS.findall(str(text or '').upper()))


def calls_in(text: str) -> list:
    return [_norm(w) for w in _WORDS.findall(str(text or '').upper()) if is_call(w)]


def is_ascii_art(text: str) -> bool:
    """ 7e: frames, banners and pictures: runs of one sign, more signs than letters and digits """
    body = str(text or '').strip()
    if not body or _ART_RUN.search(body):
        return True
    if len(body) > 2 and body[0] == body[-1] and not body[0].isalnum():
        return True                 # '| ... |', '* ... *': a frame line
    signs = sum(1 for c in body if not c.isalnum() and not c.isspace())
    return signs * 2 > sum(1 for c in body if c.isalnum())


def prompt_shape(tail: bytes):
    """ 7b/7e: the text of a frame end without CR that looks like a prompt ('NOA:MD2NOA} ', '(12) MD4USR BBS> ',
        'MD2NOA 12:03:44> '), else None. Never a quote ('> ...') nor ASCII art """
    text = bytes(tail or b'').decode('ASCII', 'ignore').strip()
    if len(text) < 2 or len(text) > PROMPT_LEN or text[-1] not in _PROMPT_END or text[0] == '>':
        return None
    if not any(c.isalnum() for c in text) or is_ascii_art(text):
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None                 # GCV-115: control characters are never a prompt
    return text


def is_call_prompt(text: str, call: str) -> bool:
    """ GCV-114: a prompt that is only the call of the hop ('MD2NOA> ', 'NOA:MD2NOA} ', '[MD2NOA]', with digit
        fields 'MD2NOA 12:03:44>'), not a line of text that names it ('Msg #12 MD4USR> ', '(12) MD4USR BBS> ') """
    words = [w.strip('()[]{}<>') for w in prompt_pattern(str(text or ''))[:-1].split()]
    words = [w for w in words if w.strip('#:./-')]
    if len(words) != 1:
        return False
    want = _norm(call)
    return bool(want) and want in {_norm(w) for w in words[0].upper().split(':') if w}


def is_side_stop(text: str) -> bool:
    """ GCV-101: the page stop of a box in the middle of a text ('(A)=Cancel, (O)=continue ... -->'): no prompt """
    return bool(_SIDE_STOP.search(str(text or '')))


def prompt_pattern(text: str) -> str:
    """ 7e: the prompt with its digit fields (time, date, counter, channel) as '#'; calls stay as they are """
    return _DIGIT_FIELD.sub('#', text.replace('#', '\\#'))


class PromptBook:
    """ 7e: the prompts of the remote hops of one link, in memory only, bounded """

    def __init__(self):
        self.seen = {}          # hop -> {pattern: count}
        self.learnt = {}        # hop -> [pattern]

    def note(self, hop: str, text: str) -> bool:
        """ a prompt-shaped frame end on this hop; True when it is (now) a learnt prompt of the hop """
        pattern = prompt_pattern(text)
        known = self.learnt.get(hop, [])
        if pattern in known:
            return True
        seen = self.seen.setdefault(hop, {})
        seen[pattern] = seen.get(pattern, 0) + 1
        if seen[pattern] >= 2:
            del seen[pattern]
            if len(known) >= PROMPTS_PER_HOP:
                known.pop(0)
            self.learnt[hop] = known + [pattern]
            self._trim(self.learnt)
            return True
        while len(seen) > _PROMPT_CANDIDATES:
            seen.pop(next(iter(seen)))
        self._trim(self.seen)
        return False

    @staticmethod
    def _trim(book: dict):
        while len(book) > PROMPT_HOPS:
            book.pop(next(iter(book)))

    def matches(self, hop: str, text: str) -> bool:
        return bool(text) and prompt_pattern(text) in self.learnt.get(hop, ())

    def was_seen(self, hop: str, text: str) -> bool:
        """ GCV-114: the prompt was seen on this hop at least once (not learnt yet) """
        return bool(text) and prompt_pattern(text) in self.seen.get(hop, {})


class RouteCheck:
    """ 7d: a call change that waits for its confirmation (the route only then) """

    def __init__(self, call: str, prev: str, kind: str, back: bool, now: float):
        self.call, self.prev, self.kind, self.back = call, prev, kind, back
        self.until = now + ROUTE_CHECK_S
        self.lines = 0


def is_end_answer(line: bytes) -> bool:
    """ the node's answer that the connect did not come off ('busy from', 'failure with', ...) """
    return not is_monitor_line(line) and bool(_END.match(line))


def is_progress_line(line: bytes) -> bool:
    """ the node's 'Link setup...' / 'Trying ...' while the onward connect is built """
    return not is_monitor_line(line) and bool(_PROGRESS.match(line))


def command_target(line: bytes):
    """ destination of a connect command line ('C MD1ABC', 'connect 2 MD1ABC via MD2DIG', 'C MD1ABC 2'), else None """
    try:
        words = bytes(line).decode('ASCII').upper().split()
    except UnicodeDecodeError:
        return None                     # not a typed command (Security NIT 8: b'\xc3C MD1ABC' counted)
    if len(words) < 2 or words[0].lower() not in CONNECT_WORDS:
        return None
    rest = words[1:]
    if rest[0].isdigit() and len(rest[0]) <= 2:
        rest = rest[1:]                 # port number of the node (BPQ 'C 2 CALL')
    target = _target_of(rest)
    if target is None and len(rest) > 1 and _is_port_word(rest[-1]) and (rest[-1].isdigit() or is_call(rest[0])) \
            and not _is_port_number(rest[-2]):
        # the port after the call: TNN 'C MD1ABC 2', 'C MD1ABC axip', PoPT 'C call port'. At most one port word
        # after the call (R52-FWD-1): 'C MD1ABC 2 3', 'C MD1ABC 2 axip', chat 'c md1abc 73 88' are no connect
        target = _target_of(rest[:-1])
    return target


def _is_port_number(word: str) -> bool:
    return word.isdigit() and len(word) <= 2


def _target_of(rest: list):
    """ 'CALL [via DIGI,DIGI ...]' -> CALL, else None """
    if not rest or not _is_destination(rest[0]):
        return None
    target, rest = rest[0], rest[1:]
    if rest and rest[-1].isdigit() and len(rest[-1]) <= 2:
        rest = rest[:-1]                # port number at the end (TNN, PoPT node: 'C MD1ABC 2', 'C MD1ABC via X 2')
    if rest:
        digis = [d for word in rest[1:] for d in word.split(',') if d]
        if rest[0].lower() not in _SKIP_WORDS or not digis or not all(_is_destination(d) for d in digis):
            return None
    return target


def _is_port_word(word: str) -> bool:
    """ a port of the node after the destination: its number (1 or 2 digits) or its name ('axip', 'TestBBS'),
        never a call (that would be a digi) nor a chat word """
    if word.isdigit():
        return len(word) <= 2
    return bool(_PORT_NAME.fullmatch(word)) and any(ch.isalpha() for ch in word) and not is_call(word) and \
        word not in _NO_ALIAS and word.lower() not in _SKIP_WORDS


def is_call(text: str) -> bool:
    """ a call (letters and a digit, optional SSID), not an alias like 'BOX' """
    text = (text or '').upper()
    return bool(_CALL.fullmatch(text)) and any(ch.isdigit() for ch in text.split('-')[0]) and \
        any(ch.isalpha() for ch in text)


def _is_destination(word: str) -> bool:
    alias, sep, call = word.upper().rpartition(':')
    if sep:
        return bool(_ALIAS.fullmatch(alias) or alias.isalnum()) and is_call(call)
    return is_call(call) or _is_alias(call) or bool(_NUMBER_CALL.fullmatch(call))


def _is_alias(word: str) -> bool:
    """ a node alias (BOX, DB0XYZ's 'HAM'): 2 to 6 characters with a letter, not a chat word (Security NIT 6) """
    return bool(_ALIAS.fullmatch(word)) and any(ch.isalpha() for ch in word) and word not in _NO_ALIAS


def _norm(call: str) -> str:
    call = (call or '').upper()
    return call[:-2] if call.endswith('-0') else call


def norm_call(call: str) -> str:
    """ upper case, an SSID -0 dropped (Security SOLL 4) """
    return _norm(str(call or ''))


def target_matches(target: str, call: str, alias: str, known: str = None) -> bool:
    """ the answer fits the typed destination (GCV-73, KOORDINATION>CORE-291): the answer's ALIAS:CALL is taken
        apart, the destination is reached when it is the call or the alias, SSID exact (-0 = none) - a digit says
        nothing (CB net: calls without one, pure numbers; aliases with one, 'ZZZ3'). An answer with an alias that is
        neither: not clear, not taken. GCV-107 (KOORDINATION>CORE-303/304, user 31.12.): an answer without alias to
        another word than typed fits only the KNOWN assignment of the typed word (known: its call from the NODES
        table, the neighbours or a pair learnt on this link) - never by the look of the word (BOX, BBS, TNN5 can be
        aliases or calls); unknown: target_candidate """
    typed = _norm((target or '').upper().rpartition(':')[2])
    if not typed:
        return False
    if typed == _norm(call) or (alias and typed == _norm(alias)):
        return True
    if alias:
        logger.info(f'fwd_connect: answer {str(alias)[:9]}:{str(call)[:9]} to {typed[:9]} not clear, not taken')
        return False
    return bool(known) and _norm(known) == _norm(call)


def _first_word_calls(text: str) -> set:
    """ GCV-107: the calls a line starts with ('MD5LBQ LinBPQ ...', '[MD5ABC] ...', 'MD5XRT:XRT5} ...',
        'XRT5:MD5XRT ...': either part of ALIAS:CALL) """
    m = _LINE_CALL.match(str(text or '').upper())
    if m is None:
        return set()
    return {norm_call(word) for word in m.groups() if word and is_call(word)}


def known_alias_call(conn, fwd, typed: str):
    """ GCV-107/110: the call PoPT knows for the typed word on the current node: a pair learnt on this link
        (ALIAS:CALL answers, confirmed candidates), else the routing table (NODES, the neighbours:
        routing_db.find_alias); None: unknown """
    word = str(typed or '').upper().rpartition(':')[2]
    if not word:
        return None
    learnt = fwd.known_call(getattr(conn, 'to_call_str', ''), word)
    if learnt:
        return learnt
    get_engine = getattr(getattr(conn, '_popt_handler', None), 'get_routing_engine', None)
    try:
        engine = get_engine() if callable(get_engine) else None
        node = engine.db.find_alias(word) if engine is not None and getattr(engine, 'db', None) is not None \
            else None
    except Exception as ex:
        logger.debug(f"fwd_connect: alias {word[:9]} not looked up in the routing table: {ex!r}")
        return None
    call = getattr(node, 'call', None)
    return norm_call(call) if call else None


def target_candidate(target: str, call: str, alias: str, known: str = None) -> bool:
    """ GCV-107: an answer without alias naming another call than the typed word whose assignment is unknown - a
        candidate: the next line or prompt naming that call confirms it (as 7e), else 'nicht eindeutig'. A typed
        number call (GCV-73) and a known assignment to another call: never """
    typed = _norm((target or '').upper().rpartition(':')[2])
    if not typed or alias or known or typed == _norm(call):
        return False
    return not _NUMBER_CALL.fullmatch(typed)


def answer_by_alias(target: str, call: str) -> bool:
    """ GCV-73: the answer's call is not the typed destination itself (an alias led to it): the node's word only,
        unproven (as by_alias, which judges the typed word alone) """
    typed = _norm((target or '').upper().rpartition(':')[2])
    return bool(typed) and typed != _norm(call)


def alias_hop_is_own(target: str, call: str, own_calls=None) -> bool:
    """ BBS-243 a) (live 2.127.97): a typed alias fits any call (target_matches), so a node's 'connected to' naming
        one of our own station calls (core.routing.config.get_own_calls: station configs with the node station,
        the station calls of all ports; exact SSID) would make us our own next hop. True: such an answer of an alias
        target, never taken. own_calls: for tests; unreadable config: no own calls known (nothing refused) """
    if not answer_by_alias(target, call):
        return False
    if own_calls is None:
        try:
            from cfg.popt_config import POPT_CFG
            from core.routing.config import get_own_calls
            own_calls = get_own_calls(POPT_CFG)
        except Exception as ex:     # noqa: BLE001 - the answer is judged as before
            logger.debug(f'fwd_connect: own calls not read: {ex!r}')
            return False
    return _norm(str(call or '')) in {_norm(str(c)) for c in own_calls or ()}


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
        self.typed_until = 0.0      # 6.: a whole line of ours without connect command, until then
        self.hops = []              # [(call, alias, call_by_alias)], the start call at the bottom
        self.rx_buf = b''           # the line in work (no CR yet)
        self.rx_broken = False      # ... does not start at a line start (too long, data passed by: rx_gap)
        self.rx_mon_carry = False   # the last line of the last frame was a monitor head: skip the next line
        self.read_until = 0.0       # 7b: a read command of ours, its text is no node's line until the prompt
        self.read_back = None       # GCV-103: (line, call) a back / end line in the read window, waits for the prompt
        self.side_stop = False      # GCV-101: the last frame end was the side stop of a box
        self.prompt_tail_n = 0      # GCV-113: length of the line in work when its frame end was a prompt shape
        self.read_tail = None       # GCV-113/114: dict(n, back) a prompt of the read window waiting for its line end
        self.answer_cand = None     # GCV-107/110: an answer waiting for the prompt of its call (answer_check)
        self.confirmed = None       # GCV-110: the candidate the prompt confirmed, taken by the next _onward_line
        self.aliases = {}           # GCV-107/110: (node, word) -> call learnt on this link
        self.typed_word = None      # GCV-110: the one word of our last line (alias command of the node, 'BOX')
        self.prompts = PromptBook()  # 7e
        self.route = None           # 7d: RouteCheck of the last call change
        self.route_result = None    # 7d: 'confirmed' / 'uncertain' of the last finished check (tests, log)

    def note_tx(self, data: bytes, now: float):
        """ text our side sends over the link: a connect command line sets the expectation """
        text = self.tx_tail + to_cr(data)
        lines = text.split(b'\r')
        tail = lines.pop()
        first_broken = self.tx_broken
        if len(lines):
            self.tx_broken = False
        if len(tail) > _TX_TAIL_MAX:
            tail, self.tx_broken = b'', True        # NIT 8: a cut tail must not look like a line start
        self.tx_tail = tail
        if lines and self.read_tail is not None and len(self.rx_buf) == self.read_tail['n']:
            # GCV-113/114: our line answers the prompt of the read window: it ends before our line counts (a read
            # command opens a new one); a back / end line it confirmed is taken by onward_rx / onward_tx
            back = self.read_tail['back']
            self.read_until = 0.0
            if back is None:
                self.drop_read_back()
            self.read_back = None
            self.read_tail = dict(self.read_tail, ok=True) if back is not None else None
        for i, line in enumerate(lines):
            if i == 0 and first_broken:
                continue
            target = command_target(line)
            if line.strip() and not (self.side_stop and len(line.strip()) <= _SIDE_STOP_ANSWER):
                # GCV-101: the answer to a side stop (Return, A, O) reads on: the window stays
                self.read_until = now + READ_WINDOW_S if is_read_command(line) else 0.0
                if not self.read_until:
                    self.drop_read_back()
            self.side_stop = False
            self.typed_word = None
            if target:
                self.expect_target(target, now)
            elif line.strip():
                self.typed_until = now + FWD_TYPED_WINDOW_S
                word = _ONE_WORD.fullmatch(line)
                if word is not None and not is_read_command(line):
                    self.typed_word = word.group(1).decode('ASCII').upper()      # GCV-110: weak expectation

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

    def rx_lines(self, data: bytes) -> list:
        """ the complete lines this data ends, each only if it starts at a real line start and is no monitor
            output or monitor payload (Security SOLL 2, 3; NIT 7) """
        text = self.rx_buf + to_cr(data)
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
            self.prompt_tail_n = 0          # GCV-113: a new line in work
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

    def typed(self, now: float) -> bool:
        """ a line of ours without connect command went out at most FWD_TYPED_WINDOW_S ago (6.) """
        if self.typed_until and now > self.typed_until:
            self.typed_until = 0.0
        return bool(self.typed_until)

    def typed_used(self):
        self.typed_until = 0.0
        self.typed_word = None

    def weak_word(self, now: float):
        """ GCV-110: the word of a weak expectation (a one-word line of ours, the short command window) """
        return self.typed_word if self.typed(now) else None

    def reading(self, now: float) -> bool:
        """ 7b: a read command of ours went out and no prompt came since """
        if self.read_until and now > self.read_until:
            self.read_until = 0.0
            self.drop_read_back()
        return bool(self.read_until)

    def learn_alias(self, node: str, alias: str, call: str):
        """ GCV-107/110: on node, the word alias is call (a taken ALIAS:CALL answer, a confirmed candidate) """
        alias = str(alias or '').strip().upper()
        if not alias or _norm(alias) == _norm(call):
            return
        key = (_norm(node), alias)
        self.aliases.pop(key, None)
        self.aliases[key] = norm_call(call)
        while len(self.aliases) > ALIASES_PER_LINK:
            self.aliases.pop(next(iter(self.aliases)))

    def known_call(self, node: str, typed: str):
        return self.aliases.get((_norm(node), str(typed or '').upper().rpartition(':')[2]))

    def answer_wait(self, line: bytes, call: str, typed: str, node: str, text: str, now: float, weak=False):
        """ GCV-107/110: an answer to a word whose call we do not know waits for the prompt of that call """
        self.answer_cand = dict(line=bytes(line), call=norm_call(call), typed=str(typed).upper(), node=str(node),
                                text=text, until=now + ROUTE_CHECK_S, lines=0, weak=weak)
        self.confirmed = None

    def take_confirmed(self, call: str):
        """ GCV-110: the confirmed weak candidate of call (once), else None """
        cand, self.confirmed = self.confirmed, None
        return cand if cand is not None and cand['call'] == norm_call(call) else None

    def answer_check(self, text: str, now: float, prompt: bool = False, reading: bool = False):
        """ GCV-107/110: a line (prompt=False) or a prompt-shaped frame end (prompt=True) after a candidate answer.
            The prompt confirms (its call, or the learnt prompt of the call, 7e), or a line that starts with the call
            (the greeting of a node without prompt, LinBPQ 'MD5LBQ LinBPQ ...') among the first CAND_GREETING_LINES
            lines after the answer and not in the read window (CORE-309): its answer line (bytes), the caller
            takes it; a prompt without it, ROUTE_CHECK_LINES lines or the time: 'nicht eindeutig' """
        cand = self.answer_cand
        if cand is None:
            return None
        if (names_call(text, cand['call']) or self.prompts.matches(cand['call'], text)) if prompt \
                else (cand['lines'] < CAND_GREETING_LINES and not reading and cand['call'] in _first_word_calls(text)):
            self.answer_cand = None
            self.learn_alias(cand['node'], cand['typed'], cand['call'])
            self.confirmed = cand if cand['weak'] else None      # for the next _onward_line only (the caller's)
            return cand['line']
        cand['lines'] += 1
        if prompt or now > cand['until'] or cand['lines'] >= ROUTE_CHECK_LINES:
            logger.info(f"FwdConnect: answer '{cand['text']}' to {cand['typed']} not confirmed by a line or prompt "
                        f"of {cand['call']} (nicht eindeutig): not taken")
            self.answer_cand = None
        return None

    def drop_read_back(self):
        """ GCV-103: the read window ended without the prompt of the hop: the back / end line stays text """
        if self.read_back is not None:
            logger.info(f"FwdConnect: '{self.read_back[0]}' in the read window not confirmed by a prompt of "
                        f"{self.read_back[1]} (nicht eindeutig): no change")
        self.read_back = None

    def hop_below(self, call: str, alias: str):
        """ GCV-103: the hop back_to would take, without taking it (None: no hop below) """
        hops = list(self.hops)
        try:
            return self.back_to(call, alias)
        finally:
            self.hops = hops

    def end_hop(self, call: str, current: str):
        """ 7c: an end line naming the CURRENT call: the hop below (call, alias, call_by_alias), taken off the stack;
            else None (a call deeper on the stack, a foreign one, no hop below) """
        if not self.hops or _norm(call) != _norm(current):
            return None
        return self.hops.pop()

    def check_route(self, call: str, prev: str, kind: str, back: bool, now: float):
        """ 7d: a call change waits for its confirmation; an open check before it ends 'uncertain' """
        finished = self.route_done('uncertain') if self.route is not None else None
        self.route = RouteCheck(norm_call(call), norm_call(prev), kind, back, now)
        self.route_result = None
        return finished

    def route_done(self, result: str):
        check, self.route = self.route, None
        self.route_result = result
        return check, result

    def route_line(self, text: str, now: float, prompt: bool = False):
        """ 7d: a line (or, prompt=True, a prompt-shaped frame end) after the change: (check, result) when it decides
            the open check, else None """
        check = self.route
        if check is None:
            return None
        if names_call(text, check.call) or self.prompts.matches(check.call, text):
            return self.route_done('confirmed')
        check.lines += 1
        if prompt or now > check.until or check.lines >= ROUTE_CHECK_LINES:
            return self.route_done('uncertain')
        return None

    def frame_prompt(self):
        """ the frame end (the line in work, no CR yet) as a prompt, else None. GCV-113: a line that already had a
            prompt-shaped frame end and goes on in a later frame is no prompt ('(12) MD4USR BBS> From:'), and the
            same line with only a space more is not looked at again """
        if self.rx_broken or not self.rx_buf:
            return None
        if self.prompt_tail_n and len(self.rx_buf) > self.prompt_tail_n:
            return None
        text = prompt_shape(self.rx_buf)
        if text is not None:
            self.prompt_tail_n = len(self.rx_buf)
        return text

    def _read_prompt(self, text: str, hops) -> bool:
        """ GCV-114: in the read window only the prompt of a hop: learnt, seen on it before the read command (the
            box prompt we typed the read command at, RS-08), or only its call (is_call_prompt); a line of the text
            naming the call ('Msg #12 MD4USR> ') is none """
        return any(self.prompts.matches(_norm(h), text) or self.prompts.was_seen(_norm(h), text)
                   or is_call_prompt(text, h) for h in hops)

    def pend_check(self, data: bytes):
        """ GCV-113/114: a prompt of the read window counts once its line ended with it (the next data starts a new
            line) or our side answered it (note_tx): the window ends, dict(n, back) is returned (back: the back /
            end line to take now, or None); data that goes on in the same line: it was text """
        cand, self.read_tail = self.read_tail, None
        if cand is None:
            return None
        if cand.get('ok'):
            return cand                     # answered by our line (note_tx): the window ended there
        if len(self.rx_buf) == cand['n'] and bytes(data[:1]) in (b'\r', b'\n'):
            self.read_until = 0.0
            if cand['back'] is None:
                self.drop_read_back()       # the prompt of the current hop: a back line waiting stays text
            self.read_back = None
            return cand
        return None

    def frame_end(self, current: str, now: float):
        """ 7b/7d/7e: the tail of the frame (no CR yet) is looked at as a prompt: it learns the prompt of the hop,
            ends a read window and decides an open route check. Returns the decided check or None """
        text = self.frame_prompt()
        if text is not None and is_side_stop(text):
            self.side_stop = True       # GCV-101: a page of the text we read, no prompt: never learnt
            text = None
        if text is None:
            if self.route is not None and now > self.route.until:
                return self.route_done('uncertain')
            return None
        hop = _norm(current)
        if self.reading(now):
            # GCV-100: in the read window only a prompt naming the current call or a learnt prompt of a hop of the
            # link (this one or one below) ends it, never a frame end in the middle of the text ('see https:',
            # 'Subject:', 'what do you think?' cut by paclen)
            # GCV-114: only the prompt of a hop of the link (_read_prompt), never a line of the text naming a call;
            # GCV-103: the prompt of the hop a back / end line goes to confirms that line. GCV-113: only once its
            # line ended with it (pend_check); GCV-115: nothing is learnt in the read window
            back = None
            if self.read_back is not None and self._read_prompt(text, [self.read_back[1]]):
                back = self.read_back[2]
            elif not self._read_prompt(text, [hop] + [h[0] for h in self.hops]):
                return None
            self.read_tail = dict(n=len(self.rx_buf), back=back)
            return None
        self.prompts.note(hop, text)
        return self.route_line(text, now, prompt=True)

    def back_to(self, call: str, alias: str):
        """ 'reconnected to': the nearest hop below that matches (call, alias, call_by_alias); it and the hops above
            it are taken off the stack, else None (PLAN-PROTOKOLL>AX25-50). Security MUSS AX25-36: its call SSID
            exact; an alias of the answer must be its alias too; an answer with the alias only (no call) must name
            its alias. The caller takes the STORED hop. """
        alias = (alias or '').upper()
        for i in range(len(self.hops) - 1, -1, -1):
            h_call, h_alias = self.hops[i][:2]
            h_alias = (h_alias or '').upper()
            if is_call(call):
                ok = _norm(h_call) == _norm(call) and (not alias or not h_alias or alias == h_alias)
            else:
                ok = bool(h_alias) and (call or '').upper() == h_alias and not alias
            if ok:
                hop = self.hops[i]
                del self.hops[i:]
                return hop
        return None


def fwd_state(conn) -> FwdConnect:
    st = getattr(conn, '_fwd_connect', None)
    if st is None:
        st = FwdConnect()
        conn._fwd_connect = st
    return st

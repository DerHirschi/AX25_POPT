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
2. 'reconnected to X' counts only when X is an earlier hop of this link (hop stack, the start call at the bottom):
   the link goes back to that hop.
3. Lines that are plainly monitor output ('fm X to Y ctl ...', a time stamp, 'X>Y') are never looked at.
Formats from the node manuals and own captures, no foreign source code. Protocol code, no Tk.
"""
import re

FWD_CONNECT_WINDOW_S = 180.0
CONNECT_WORDS = frozenset(('c', 'co', 'conn', 'connect'))
_SKIP_WORDS = frozenset(('via', 'v'))
_TX_TAIL_MAX = 256

_NODE = rb'[A-Za-z0-9#_\-]{1,9}(?::[A-Za-z0-9#_\-]{1,9})?\}'
_ANSWER = re.compile(rb'^\s*(?:\*\*\*\s*|' + _NODE + rb'\s*)(?P<again>re)?connected\s+to\s+(?P<dest>\S+)', re.I)
_END = re.compile(rb'^\s*(?:\*\*\*\s*|' + _NODE + rb'\s*)?(?:busy\s+from|failure\s+with|link\s+failure|no\s+route)',
                  re.I)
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
    words = line.decode('ASCII', 'ignore').upper().split()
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


def is_call(text: str) -> bool:
    """ a call (letters and a digit, optional SSID), not an alias like 'BOX' """
    text = (text or '').upper()
    return bool(_CALL.match(text)) and any(ch.isdigit() for ch in text.split('-')[0]) and \
        any(ch.isalpha() for ch in text)


def _is_destination(word: str) -> bool:
    alias, sep, call = word.upper().rpartition(':')
    if sep:
        return bool(_ALIAS.match(alias) or alias.isalnum()) and is_call(call)
    return is_call(call) or bool(_ALIAS.match(call))


def _norm(call: str) -> str:
    call = (call or '').upper()
    return call[:-2] if call.endswith('-0') else call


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
        self.expect = None          # dict(target, until)
        self.hops = []              # [(call, alias, call_by_alias)], the start call at the bottom

    def note_tx(self, data: bytes, now: float):
        """ text our side sends over the link: a connect command line sets the expectation """
        text = self.tx_tail + bytes(data).replace(b'\n', b'\r')
        lines = text.split(b'\r')
        self.tx_tail = lines.pop()[-_TX_TAIL_MAX:]
        for line in lines:
            target = command_target(line)
            if target:
                self.expect_target(target, now)

    def expect_target(self, target: str, now: float):
        """ an onward connect to target is on its way (a connect command, or a node command of a connect script
            that has no 'C' in it, e.g. a bare alias) """
        self.expect = dict(target=str(target).upper(), until=now + FWD_CONNECT_WINDOW_S)

    def expecting(self, now: float):
        if self.expect is not None and now > self.expect['until']:
            self.expect = None
        return self.expect

    def back_to(self, call: str, alias: str):
        """ 'reconnected to': the earlier hop (call, alias, call_by_alias) and the stack back to it, else None """
        for i in range(len(self.hops) - 1, -1, -1):
            h_call, h_alias = self.hops[i][:2]
            if _norm(h_call) == _norm(call) or (alias and h_alias and h_alias.upper() == alias.upper()):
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

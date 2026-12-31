"""
TESTWACHE-225 (user 31.12.): inputs, link states and oracle of the false hit test of the onward connect detection
(tests/test_fwd_connect_false_hits.py). Driver: tests/fwd_connect_matrix.Link (ax25Connection.onward_rx on a stand-in
connection, start MD1ABC -> MD2NOA).

Inputs: the C-/bye-/info text templates of the string table (all languages, placeholders filled with invented calls),
the node prompts and side stops of the string table, box/node greetings found in the tests (read at run time), mails
and bulletins with quoted status lines, random bytes 0-255, random printable text with sprinkled pieces of node
answers, all cut by paclen at any position and with CR, LF and CR LF mixed. Long form only: payloads of the
anonymised live captures (POPT_FUNK_TEST_CORPUS, a folder in the copy root).

States: frisch (no hop, nothing typed), hop (one onward hop MD4USR, route confirmed), c_offen (hop + 'C MD3TGT'
waits), schwach (hop + a one word line, GCV-110; the hop counts as a node the sysop set), lesen (hop + 'R 12', the
read window), gelernt (hop + its prompt learnt), gelernt_lesen (both).

Oracle (genuine): the generator never builds a genuine onward connect on purpose - calls of the link (R_CALLS) come
only in forms that must never count in that state (quoted, mid line, an answer form without an open C, any form in a
read window). Random data may still form one by chance: genuine() looks for it with the user rules (a line start of
the joined stream, not quoted; the expected call; a hop below / the current hop) and over-includes; such a case is
excluded and counted, never judged.
"""
import ast
import glob
import gzip
import json
import os
import random
import re

from fnc.line_end import to_cr
import fwd_connect_matrix as M

START, TARGET, HOP2 = M.START, M.TARGET, M.HOP2          # MD2NOA (bottom), MD4USR (current hop), MD2NOB
C_TARGET = 'MD3TGT'                                       # the destination of the open C
R_CALLS = (START, TARGET, HOP2, C_TARGET)
HOP_PROMPT = '({n}) MD4USR BBS> '
STATES = ('frisch', 'hop', 'c_offen', 'schwach', 'lesen', 'gelernt', 'gelernt_lesen', 'c_alias')
ALIAS_CMDS = ('C USR', 'C BOX', 'C CELLE', 'C BBS', 'c stadt')
READ_STATES = frozenset(('lesen', 'gelernt_lesen'))
WEAK_WORDS = ('BOX', 'BBS', 'CELLE', 'HALLO', 'm', 'XNET7')
HERE = os.path.dirname(os.path.abspath(__file__))
OWN_FILES = frozenset(('fwd_false_hits_gen.py', 'test_fwd_connect_false_hits.py'))

# ---------------------------------------------------------------------------------------------------------- calls

_LET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def foreign_call(rng) -> str:
    """ an invented call that is never one of the link (MD5..MD9: R_CALLS have 2..4) """
    call = f'MD{rng.randint(5, 9)}' + ''.join(rng.choice(_LET) for _ in range(rng.randint(1, 3)))
    r = rng.random()
    if r < 0.2:
        call += f'-{rng.randint(1, 15)}'
    elif r < 0.25:
        call += '-0'
    return call


def alias(rng) -> str:
    return rng.choice(('BOX', 'BBS', 'NOA', 'XRA', 'CELLE', 'GW', 'DOR1', 'ZZZ3', 'KNOT', 'HAM', 'A1B', 'X',
                       'stadt', 'orta', 'md5akn', 'ha-qa'))      # TESTWACHE-226: live aliases in lower case


def any_call(rng) -> str:
    return foreign_call(rng) if rng.random() < 0.7 else rng.choice(R_CALLS)


# ------------------------------------------------------------------------------------------------------ fragments

# answer forms that count only while a C (or a weak expectation) waits: may stand at a line start in every state
ANSWER_FORMS = ('connected to {c}', 'Connected to {c}', 'CONNECTED TO {a}:{c}', '*** connected to {c}',
                '*** Connected to {a}:{c}', '{a}:{d}}} Connected to {c}', '{a}:{d}> Connected to {a}:{c}',
                'Link setup to {c} ...*** connected to {c}', 'Trying {c}*** connected to {c}', '***connected to {c}.',
                'stadt:{d}}} Connected to {c}', '*** Connected to {a}:{c}')
# back / end forms: count at a line start outside a read window when the call is a hop below / the current hop
BACK_FORMS = ('*** reconnected to {c}', '*** Reconnected to {a}:{c}', 'Reconnected to {c}', 'Returned to Node {a}:{c}',
              'returned to {c}', '{a}:{d}}} Reconnected to {c}', 'Link to {c} lost', 'Disconnected fm {c}',
              '*** {c} disconnected', '{a}:{d}}} Disconnected fm {c}', '*** DISCONNECTED',
              '*** reconnected to stadt:{c}')
OTHER = ('Link setup ({c})...', 'Interlink setup ({c})', 'Downlink setup ({c})', 'Failure with {c}', 'Busy fm {c}',
         'Link failure with {c}', 'No route to {c}', 'Node / User unknown!', 'Invalid command', '?',
         'WARNING: Loop detected',
         '*** LOOP DETECTED', 'Trying {c}', 'please wait', '*** ', 'ALIAS:CALL}}', 'connected to', 'Connected to',
         'reconnected', 'Link setup', 'Failure with', '>', '=>', '{c}> ', '{a}:{c}}} ', '({n}) {c} BBS> ',
         '{c} de {d} {n}:{n}:{n}> ', '{a}:{c}> ', 'fm {c} to {d} ctl I{n}^ pid F0', '{n}:{n}:{n} {c}>{d}',
         '{c}>{d},{a}*', 'C {c}', 'c u later', 'connect {c} via {d}', ' # (A)=Cancel, (O)=continue -->',
         '-=-=-=-=-', '|  {c}  |', 'de {c} {n}', '73 de {c}', 'Hello {c}, welcome to {d}', 'Last connected to {c}',
         # TESTWACHE-226 (GCV-111, GCV-108): live forms, pseudonymised
         '{a}:{d}> Local setup (Interlink) ...', 'Downlink @ {a}:{d}', 'orta:{d}> Interlink setup (Internet) ...',
         '{a}:{d}}} Downlink connect needs port number - 1 2 3', '{a}:{d}}} Downlink connect nee',
         '*** Link Setup to {c} > Port 3', 'stadt:{d}> Failure with {c}', 'C 1', 'C 0', '*** Connected to ')


def fill(form: str, rng, call=None) -> str:
    return form.format(c=call or any_call(rng), d=foreign_call(rng), a=alias(rng), n=rng.randint(0, 99))


def quoted(text: str, rng) -> str:
    return rng.choice(('> ', '>', '>> ', ' > ', '> > ')) + text


def midline(text: str, rng) -> str:
    return rng.choice(('he wrote: ', 'Re: ', 'x', 'line 3 ', '"', '(', 'see ', '1. ', 'From MD7ABC: ')) + text


LIVE_FIXTURE = os.path.join(HERE, 'fixtures', 'fwd_live_answer_forms_anon.json')
_LIVE = []
_LAST_CALL = re.compile(r'MD\d[A-Z0-9]{1,4}(?:-\d{1,2})?(?!.*MD\d)', re.I)


def live_lines() -> list:
    """ (line, kind) of tests/test_fwd_live_answer_forms (its fixture, read here: 207 answer lines of real nodes,
        pseudonymised); [] on a base without it """
    if not _LIVE and os.path.isfile(LIVE_FIXTURE):
        with open(LIVE_FIXTURE, encoding='ascii') as f:
            _LIVE.extend((str(r[0]), str(r[1])) for r in json.load(f)['zeilen'])
    return _LIVE


def with_call(line: str, call: str) -> str:
    """ the live line with its last call replaced (a call of the link as bait) """
    return _LAST_CALL.sub(call, line, count=1)


def live_bait(line: str, kind: str, rng, read: bool) -> str:
    """ a live answer line, perhaps naming a call of the link: then a back / end line only quoted or mid line
        outside a read window (it would be genuine there) """
    if rng.random() < 0.4 and _LAST_CALL.search(line):
        line = with_call(line, rng.choice((START, TARGET, HOP2)))
        if kind in ('back', 'end') and not read:
            line = quoted(line, rng) if rng.random() < 0.6 else midline(line, rng)
    return line


def fragment(rng, read: bool) -> str:
    """ a piece of node text; R_CALLS in back/end forms only quoted or mid line outside a read window """
    r = rng.random()
    if r < 0.15 and live_lines():
        return live_bait(*rng.choice(live_lines()), rng, read)
    if r < 0.4:
        return fill(rng.choice(ANSWER_FORMS), rng)
    if r < 0.68:
        call = any_call(rng)
        text = fill(rng.choice(BACK_FORMS), rng, call)
        if call in R_CALLS and not read:
            text = quoted(text, rng) if rng.random() < 0.6 else midline(text, rng)
        return text
    return fill(rng.choice(OTHER), rng)


# --------------------------------------------------------------------------------------------------------- texts

_WORDS = ('the', 'mail', 'node', 'link', 'BBS', 'hello', 'test', 'Packet', 'Radio', 'QSO', 'Funk', 'heute', 'wetter',
          '73', '55', 'gn', 'port', 'axip', 'digi', 'via', 'connect', 'Connected', 'to', 'lost', 'from', 'Subject:',
          'https:', 'what?', 'ok>', 'menu]', 'cost$', 'nr#', '}', 'Datei', 'Bulletin', 'ALL', '@', 'WW', 'DL')
_EOLS = ('\r', '\n', '\r\n')


def eol(rng) -> str:
    return rng.choice(_EOLS)


def printable(rng, n: int) -> str:
    return ''.join(chr(rng.randint(32, 126)) for _ in range(n))


def words(rng, n: int) -> str:
    return ' '.join(rng.choice(_WORDS) if rng.random() < 0.8 else foreign_call(rng) for _ in range(n))


def text_case(rng, read: bool) -> str:
    """ printable lines with sprinkled pieces, mixed line ends, maybe leading blanks, maybe an open last line """
    out = []
    for _ in range(rng.randint(1, 12)):
        r = rng.random()
        if r < 0.45:
            line = fragment(rng, read)
        elif r < 0.7:
            line = words(rng, rng.randint(1, 10))
        elif r < 0.85:
            line = printable(rng, rng.randint(0, 80))
        else:
            line = words(rng, 3) + ' ' + fragment(rng, read)
        if rng.random() < 0.15:
            line = rng.choice((' ', '  ', '\t')) + line
        out.append(line + eol(rng))
    if rng.random() < 0.3:
        last = fragment(rng, read)               # an open last line (a prompt-shaped tail, perhaps)
        if rng.random() < 0.4:
            last = last[:rng.randint(1, max(1, len(last)))]      # TESTWACHE-226: cut in the middle of a word
        out.append(last)
    elif rng.random() < 0.05:
        out.append('*** Connected to ')         # live: the frame ends before the destination
    return ''.join(out)


def bytes_case(rng, read: bool) -> bytes:
    """ bytes 0-255, pieces put in at random places (also right after a line end) """
    data = bytearray(rng.randint(0, 255) for _ in range(rng.randint(1, 600)))
    for _ in range(rng.randint(0, 4)):
        piece = (fragment(rng, read) + eol(rng)).encode('latin-1', 'replace')
        ends = [i + 1 for i, b in enumerate(data) if b in (10, 13)]
        pos = rng.choice(ends) if ends and rng.random() < 0.5 else rng.randint(0, len(data))
        data[pos:pos] = piece
    return bytes(data)


SIDE_STOPS = None


def side_stops() -> list:
    global SIDE_STOPS
    if SIDE_STOPS is None:
        from cfg.string_tab import STR_TABLE
        SIDE_STOPS = [s for k in ('op_prompt_0', 'op_prompt_1') for s in STR_TABLE[k]]
    return SIDE_STOPS


def mail_case(rng, read: bool) -> list:
    """ a mail or bulletin with quoted status lines; in a read window also unquoted ones of the link's calls, and the
        box's side stop between two pages (our Return after it). Items: bytes (a frame) or ('tx', line) """
    head = (f'From: {foreign_call(rng)}{eol(rng)}To: {rng.choice(("ALL@WW", "MD7ABC", "SYSOP"))}{eol(rng)}'
            f'Subject: {words(rng, 4)}{eol(rng)}Msg #{rng.randint(1, 9999)}{eol(rng)}{eol(rng)}')
    body = []
    for _ in range(rng.randint(2, 14)):
        r = rng.random()
        if r < 0.3:
            call = rng.choice(R_CALLS) if rng.random() < 0.6 else foreign_call(rng)
            form = rng.choice(BACK_FORMS + ANSWER_FORMS)
            line = fill(form, rng, call)
            if not read and call in R_CALLS and form in BACK_FORMS:
                line = quoted(line, rng)
            elif rng.random() < 0.4:
                line = quoted(line, rng)
        elif r < 0.45:
            line = quoted(fragment(rng, read), rng)
        elif r < 0.55 and read:
            line = '\x00SIDESTOP'
        else:
            line = words(rng, rng.randint(1, 12))
        body.append(line)
    text = head + ''.join(b + ('' if b == '\x00SIDESTOP' else eol(rng)) for b in body)
    items = []
    for i, part in enumerate(text.split('\x00SIDESTOP')):
        if i:
            items.append(('tx', ''))            # the user's Return at the side stop
        enc = 'utf-8' if rng.random() < 0.7 else 'latin-1'
        data = part.encode(enc, 'replace')
        if i < text.count('\x00SIDESTOP'):
            items.extend(cut(rng, data + rng.choice(side_stops()).encode(enc, 'replace'), last_whole=True))
        else:
            items.extend(cut(rng, data))
    return items


# ------------------------------------------------------------------------------------------------------ templates

_PLACE = re.compile(r'\$[A-Za-z]*')


def _fill_places(text: str, i: int) -> str:
    calls = ('MD7ABC', 'MD8XYZ-3', 'MD9Q', 'MD6KL-0')
    return _PLACE.sub(lambda m: calls[(i + len(m.group(0))) % len(calls)] if 'all' in m.group(0).lower()
                      or 'name' in m.group(0).lower() else str(10 + len(m.group(0))), text).replace('{}', 'MD7ABC')


_TPL_KEYS = ('ctext', 'btext', 'itext', 'litext', 'op_prompt', 'new_mail', 'stx_prompt')
_GREETING = re.compile(r'welcome|willkommen|hello|hallo|bbs|node|knoten|tnn|xnet|flexnet|bpq|thenet|box|\}\s|>\s*$',
                       re.I)
_LITERAL = re.compile(r"""(?<![A-Za-z0-9_])b(['"])((?:\\.|(?!\1)[^\\\n])*)\1""")


def templates() -> list:
    """ (name, bytes): the string table's station text templates and remote prompts (all languages), the CLI/box
        texts sent to the remote side, box/node greetings found in the tests """
    from cfg.string_tab import STR_TABLE
    out = []
    for key in sorted(STR_TABLE):
        if not (any(s in key for s in _TPL_KEYS) or key.startswith(('cli_', 'box_'))):
            continue
        val = STR_TABLE[key]
        for li, text in enumerate(val if isinstance(val, (tuple, list)) else (val,)):
            if isinstance(text, str) and 3 <= len(text) <= 1200:
                out.append((f'tab:{key}:{li}', _fill_places(text, li).encode('utf-8', 'replace')))
    seen = set()
    for path in sorted(glob.glob(os.path.join(HERE, '*.py'))):
        if os.path.basename(path) in OWN_FILES:
            continue
        with open(path, encoding='utf-8', errors='replace') as f:
            src = f.read()
        if "b'" not in src and 'b"' not in src:
            continue
        for m in _LITERAL.finditer(src):
            body = m.group(2)
            if not (12 <= len(body) <= 400) or not _GREETING.search(body) or body in seen:
                continue
            if '\\r' not in body and '\\n' not in body:
                continue                # a node's or box's text as bytes with its line ends
            try:
                val = ast.literal_eval(m.group(0))
            except (ValueError, SyntaxError):
                continue
            seen.add(body)
            data = val if isinstance(val, bytes) else str(val).encode('utf-8', 'replace')
            out.append((f'test:{os.path.basename(path)}', data))
    return out


# --------------------------------------------------------------------------------------------------------- corpus

def corpus_streams(folder: str) -> list:
    """ long form: (name, [frames]) of the anonymised live captures (payloads only, at run time) """
    out = []
    for path in sorted(glob.glob(os.path.join(folder, 'conv_host_anon_*.json'))):
        with open(path, encoding='utf-8') as f:
            rows = json.load(f)
        lines = [' '.join([str(r.get('cmd', ''))] + [str(a) for a in r.get('args') or []]) for r in rows]
        for i in range(0, len(lines), 8):
            out.append((f'{os.path.basename(path)}:{i}', [(x + '\r').encode('utf-8', 'replace')
                                                         for x in lines[i:i + 8]]))
    for path in sorted(glob.glob(os.path.join(folder, 'fbb_fwd_live_anon_*.json'))):
        with open(path, encoding='utf-8') as f:
            rows = json.load(f)
        texts = [str(r['fbb']) for via in ('axip', 'funk') for r in rows.get(via, ()) if r.get('fbb')]
        for i in range(0, len(texts), 8):
            out.append((f'{os.path.basename(path)}:{i}', [(x + '\r').encode('utf-8', 'replace')
                                                         for x in texts[i:i + 8]]))
    for path in sorted(glob.glob(os.path.join(folder, 'tnn_axip_anon_*.jsonl.gz'))):
        infos = []
        with gzip.open(path, 'rt', encoding='utf-8') as g:
            for row in g:
                info = ax25_info(bytes.fromhex(json.loads(row).get('hex', '')))
                if info:
                    infos.append(info)
        for i in range(0, len(infos), 8):
            out.append((f'{os.path.basename(path)}:{i}', infos[i:i + 8]))
    return out


def ax25_info(frame: bytes) -> bytes:
    """ the info field of an I or UI frame (address field, control, PID; the CRC cut off) """
    frame = frame[:-2]
    end = next((i for i in range(6, len(frame), 7) if frame[i] & 1), None)
    if end is None or end + 3 > len(frame):
        return b''
    ctl = frame[end + 1]
    if ctl & 1 and ctl & 0xEF != 0x03:
        return b''                  # S frame or U frame other than UI
    return frame[end + 3:]


# ------------------------------------------------------------------------------------------------------- frames

def cut(rng, data: bytes, last_whole=False) -> list:
    """ the data in frames of a random paclen (1..256, sometimes a new one each frame) """
    out, i, fixed = [], 0, rng.random() < 0.6
    paclen = rng.choice((1, 2, 3, 7, 16, 32, 64, 80, 128, 200, 236, 256)) if fixed else 0
    while i < len(data):
        n = paclen or rng.randint(1, 256)
        out.append(data[i:i + n])
        i += n
    if last_whole and len(out) > 1 and rng.random() < 0.5:
        out[-2:] = [out[-2] + out[-1]]
    return out


def items_of(rng, kind: str, state: str) -> list:
    read = state in READ_STATES
    if kind == 'bytes':
        return cut(rng, bytes_case(rng, read))
    if kind == 'mail':
        return mail_case(rng, read)
    enc = 'utf-8' if rng.random() < 0.8 else 'latin-1'
    return cut(rng, text_case(rng, read).encode(enc, 'replace'))


# --------------------------------------------------------------------------------------------------------- oracle

_PFX = rb'\s*(?:\*\*\*\s*|\S{1,24}[}>]\s*)?'
_PROG = _PFX + rb'(?:warning:\s*)?(?:(?:inter|down)?link\s+setup|loop\s+detected|trying|connecting|please\s+wait|wait)'


def _c(call: str) -> bytes:
    return re.escape(call.encode())


_BACK = {c: re.compile(_PFX + rb'(?:reconnected\s+to|returned\s+to(?:\s+node)?)\s+\S*' + _c(c), re.I)
         for c in R_CALLS}
_ENDL = {c: re.compile(_PFX + rb'(?:link\s+to\s+\S*' + _c(c) + rb'|disconnected\s+fm\s+\S*' + _c(c) + rb'|\S*' + _c(c)
                       + rb'\S*\s+disconnected)', re.I) for c in R_CALLS}
_ANS = {c: re.compile(_PFX + rb'(?:re)?connected\s+to\s+\S*' + _c(c), re.I) for c in R_CALLS}
_ANS_IN = {c: re.compile(rb'(?:\*\*\*|[}>])\s*(?:re)?connected\s+to\s+\S*' + _c(c), re.I) for c in R_CALLS}
_PROG_RE = re.compile(_PROG, re.I)
_WEAK_START = re.compile(rb'\s*(?:\*\*\*|\S{1,24}[}>])')
_WEAK_ANY = re.compile(rb'connected\s+to\s+\S', re.I)


_ANY_ANS = re.compile(_PFX + rb'(?:re)?connected\s+to\s+(\S+)', re.I)
_ANY_IN = re.compile(rb'(?:\*\*\*|[}>])\s*(?:re)?connected\s+to\s+(\S+)', re.I)


def _dest(raw: bytes) -> str:
    call = raw.decode('ascii', 'ignore').strip('.,;()[]<>').rpartition(':')[2].upper()
    return call[:-2] if call.endswith('-0') else call


def answer_calls(items: list, prefix: bytes = b'') -> list:
    """ (line number, call) of the answer lines at a line start (also behind a progress text, V-18) """
    out = []
    for i, line in enumerate(to_cr(bytes(prefix) + stream(items)).split(b'\r')[:-1]):
        if line.lstrip().startswith(b'>'):
            continue
        m = _ANY_ANS.match(line) or (_ANY_IN.search(line) if _PROG_RE.match(line) else None)
        if m and _dest(m.group(1)):
            out.append((i, _dest(m.group(1))))
    return out


def stream(items: list) -> bytes:
    return b''.join(x for x in items if isinstance(x, (bytes, bytearray)))


def genuine(items: list, state: str, prefix: bytes = b''):
    """ a reason when the input could hold a genuine onward connect / back / end of this state, else None.
        prefix: the line in work before the input (a prompt of the setup) """
    if state in READ_STATES or state == 'frisch':
        return None                 # read window: no line counts; frisch: no hop, nothing typed
    back, end = (START,), (TARGET,)
    for line in to_cr(bytes(prefix) + stream(items)).split(b'\r')[:-1]:
        if line.lstrip().startswith(b'>'):
            continue
        for c in back:
            if _BACK[c].match(line):
                return f'back {c}'
        for c in end:
            if _ENDL[c].match(line):
                return f'end {c}'
        if state == 'c_offen' and (_ANS[C_TARGET].match(line) or
                                   (_PROG_RE.match(line) and _ANS_IN[C_TARGET].search(line))):
            return f'answer {C_TARGET}'
        # GCV-107 decision A (KOORDINATION>CORE-315): another call answering a typed call is a candidate (in the
        # CB net a "call" may be an alias, CORE-304); its own prompt or greeting confirms it
        if state in ('c_offen', 'c_alias') and _alias_confirmed(items, prefix):
            return 'candidate confirmed'
        if state == 'schwach' and _WEAK_ANY.search(line) and (_WEAK_START.match(line) or _PROG_RE.match(line)):
            return 'weak answer'
    return None


def _alias_confirmed(items: list, prefix: bytes) -> bool:
    """ GCV-107 (TESTWACHE-227, CORE-315 A): 'C <word>' (alias or call) with an unknown assignment - an answer is
        a candidate, the hop counts only
        when a later line or the prompt names its call (over-included: the call anywhere after the answer line) """
    data = to_cr(bytes(prefix) + stream(items))
    lines = data.split(b'\r')
    for i, call in answer_calls(items, prefix):
        if call and call.encode() in b'\r'.join(lines[i + 1:]).upper():
            return True
    typed = {c.split()[-1].upper().encode() for c in ALIAS_CMDS}
    for line in lines[:-1]:
        m = _ANY_ANS.match(line) or (_ANY_IN.search(line) if _PROG_RE.match(line) else None)
        if m and m.group(1).rpartition(b':')[0].upper().lstrip(b'(') in typed:
            return True                 # 'ALIAS:CALL' naming the typed alias: fits at once (GCV-107)
    return False

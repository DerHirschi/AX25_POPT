""" PRIO 86 (N150): reply and forward texts, quote trimming and signatures - Tk-free.

Reply quote (user F4): only the last message is quoted - nested quotes ('>>', '> >'), the quote head of an older
message ('MD2ABC wrote:'), and a signature below '-- ' are cut; at most QUOTE_MAX lines, switchable. Radio
bandwidth is small: an answer must not carry the whole history again. """
import re

QUOTE_MAX = 20
QUOTE_PREFIX = '> '
SIG_SEPARATOR = '-- '
# 'MD2ABC wrote:', 'MD2ABC schrieb am 23.12.:', 'On ... MD2ABC wrote:' - a line that introduces a quote
_QUOTE_HEAD = re.compile(r'^\s*(?:am |on )?.{0,60}\b(?:schrieb|wrote|écrit|schreef|napsal|napisał|escreveu|'
                         r'scrive|ha scritto|написал|написав|escribió)\b.{0,40}:\s*$', re.IGNORECASE)
_SUBJ_PREFIX = re.compile(r'^\s*((?:re|aw|fwd?|wg)\s*(?:\[\d+\])?\s*:\s*)+', re.IGNORECASE)


def is_quote_line(line: str) -> bool:
    return line.lstrip().startswith('>')


def strip_signature(lines: list) -> list:
    """ the lines above the last signature separator ('-- ' or '--' alone on a line) """
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].rstrip() in ('--', SIG_SEPARATOR.rstrip()):
            return lines[:i]
    return lines


def own_text(body: str) -> list:
    """ the lines the author of this message wrote himself: no quotes of older messages, no quote heads before
        them, no signature; empty lines at both ends dropped """
    lines = strip_signature(str(body or '').replace('\r\n', '\n').replace('\r', '\n').split('\n'))
    out = []
    for i, line in enumerate(lines):
        if is_quote_line(line):
            continue
        if _QUOTE_HEAD.match(line) and any(is_quote_line(x) for x in lines[i + 1:i + 3]):
            continue
        out.append(line.rstrip())
    while out and not out[0].strip():
        out.pop(0)
    while out and not out[-1].strip():
        out.pop()
    # several empty lines where a quote was: one
    squeezed = []
    for line in out:
        if line or (squeezed and squeezed[-1]):
            squeezed.append(line)
    return squeezed


def reply_quote(body: str, author: str = '', enabled: bool = True, max_lines: int = QUOTE_MAX) -> str:
    """ the quote for an answer: '' when switched off; a head line naming the author, then at most max_lines
        lines of the last message ('[...]' when cut) """
    if not enabled:
        return ''
    lines = own_text(body)
    if not lines:
        return ''
    cut = max_lines > 0 and len(lines) > max_lines
    if max_lines > 0:
        lines = lines[:max_lines]
    quoted = [(QUOTE_PREFIX + line).rstrip() for line in lines]
    if cut:
        quoted.append(QUOTE_PREFIX + '[...]')
    head = [f'{author}:'] if author else []
    return '\n'.join(head + quoted) + '\n'


def base_subject(subject: str) -> str:
    """ the subject without Re:/AW:/Fwd:/WG: prefixes """
    return _SUBJ_PREFIX.sub('', str(subject or '')).strip()


def reply_subject(subject: str) -> str:
    return f'Re: {base_subject(subject)}'.rstrip()


def forward_subject(subject: str) -> str:
    return f'Fwd: {base_subject(subject)}'.rstrip()


def forward_body(msg: dict, labels: dict = None) -> str:
    """ the forwarded message under a short head (from, to, date, subject); its own quotes stay - a forward
        passes the message on as it is """
    labels = labels or {}
    head = [f"---- {labels.get('fwd_head', 'Forwarded message')} ----"]
    for key, default in (('from', 'From'), ('to', 'To'), ('time', 'Date'), ('subject', 'Subject')):
        value = str(msg.get(key) or '').strip()
        if value:
            head.append(f"{labels.get(key, default)}: {value}")
    return '\n'.join(head) + '\n\n' + str(msg.get('body') or '').rstrip() + '\n'


# ------------------------------------------------------------------ signatures
def pick_signature(signatures: list, call: str, typ: str) -> dict:
    """ the signature to insert for a new message of call and typ ('P'/'B'): an entry of that call and typ, then
        of that call, then the default one; {} when there is none. Entry: {name, text, call, typ, default}. """
    call = str(call or '').upper().split('-')[0]
    typ = str(typ or '').upper()
    best, rank = {}, 0
    for sig in signatures or []:
        s_call = str(sig.get('call') or '').upper().split('-')[0]
        s_typ = str(sig.get('typ') or '').upper()
        if (s_call and s_call != call) or (s_typ and s_typ != typ):
            continue                                    # meant for another call or type
        if s_call or s_typ:
            r = 2 * bool(s_call) + bool(s_typ) + 1      # call+typ 4, call 3, typ 2
        elif sig.get('default'):
            r = 1
        else:
            continue                                    # a named signature only for picking by hand
        if r > rank:
            best, rank = sig, r
    return best


def insert_signature(body: str, signature_text: str) -> str:
    """ body with the signature below '-- '; an old signature of the body is replaced, so switching the
        signature in the compose window never stacks two """
    text = str(signature_text or '').strip('\n')
    lines = str(body or '').replace('\r\n', '\n').split('\n')
    lines = strip_signature(lines)
    while lines and not lines[-1].strip():
        lines.pop()
    if not text:
        return '\n'.join(lines) + ('\n' if lines else '')
    return '\n'.join(lines + ['', SIG_SEPARATOR] + text.split('\n')) + '\n'


def reply_body(msg: dict, signature_text: str = '', quote: bool = True, max_lines: int = QUOTE_MAX) -> str:
    """ start text of an answer: quote of the last message, an empty line to write in, the signature """
    q = reply_quote(msg.get('body', ''), str(msg.get('from') or ''), quote, max_lines)
    body = (q + '\n') if q else ''
    return insert_signature(body + '\n', signature_text) if signature_text else body + '\n'

""" PRIO 86 (N150): reply and forward texts, quote trimming and signatures - Tk-free.

Reply quote (user F4): only the last message is quoted - nested quotes ('>>', '> >'), the quote head of an older
message ('MD2ABC wrote:'), and a signature below '-- ' are cut; at most QUOTE_MAX lines, switchable. Radio
bandwidth is small: an answer must not carry the whole history again. """
import re

from bbs.bbs_subject import clean_subject, reply_subject as _reply_subject
from bbs.bbs_mail_footer import HUMAN as FOOTER_HUMAN, MACHINE as FOOTER_MACHINE, SEP as FOOTER_SEP, strip_footer

QUOTE_MAX = 20
QUOTE_PREFIX = '> '
SIG_SEPARATOR = '-- '
# 'MD2ABC wrote:', 'MD2ABC schrieb am 23.12.:', 'On ... MD2ABC wrote:' - a line that introduces a quote
_QUOTE_HEAD = re.compile(r'^\s*(?:am |on )?.{0,60}\b(?:schrieb|wrote|écrit|schreef|napsal|napisał|escreveu|'
                         r'scrive|ha scritto|написал|написав|escribió)\b.{0,40}:\s*\Z', re.IGNORECASE)
_SUBJ_PREFIX = re.compile(r'^\s*((?:re|aw|fwd?|wg)\s*(?:\[\d+\])?\s*:\s*)+', re.IGNORECASE)


def is_quote_line(line: str) -> bool:
    return line.lstrip().startswith('>')


def is_quoted_footer_line(line: str) -> bool:
    """ PRIO 90 (bbs_mail_fusszeile 3.3): a line of a quoted footer ('> ----...', '> ** This message is generated
        with PoPT ...', '> PoPT: ...'); left out of every quote, also with cut_old off """
    if not is_quote_line(line):
        return False
    rest = line.lstrip('> \t')
    return rest == FOOTER_SEP or rest.startswith((FOOTER_HUMAN, FOOTER_MACHINE + ' '))


def strip_signature(lines: list) -> list:
    """ the lines above the last signature separator ('-- ' or '--' alone on a line) """
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].rstrip() in ('--', SIG_SEPARATOR.rstrip()):
            return lines[:i]
    return lines


def own_text(body: str, cut_old: bool = True) -> list:
    """ the lines the author of this message wrote himself: no quotes of older messages, no quote heads before
        them, no signature; empty lines at both ends dropped. cut_old False (DEV-Config pms_quote): older quotes
        and their heads stay, only the signature goes """
    text = str(body or '').replace('\r\n', '\n').replace('\r', '\n')
    text = strip_footer(text.replace('\n', '\r')).replace('\r', '\n')     # PRIO 90: the mail's own footer
    lines = strip_signature([ln for ln in text.split('\n') if not is_quoted_footer_line(ln)])
    out = []
    for i, line in enumerate(lines):
        if cut_old and is_quote_line(line):
            continue
        if cut_old and _QUOTE_HEAD.match(line) and any(is_quote_line(x) for x in lines[i + 1:i + 3]):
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


def reply_quote(body: str, author: str = '', enabled: bool = True, max_lines: int = QUOTE_MAX,
                cut_old: bool = True) -> str:
    """ the quote for an answer: '' when switched off; a head line naming the author, then at most max_lines
        lines of the last message ('[...]' when cut) """
    if not enabled:
        return ''
    lines = own_text(body, cut_old)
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
    """ PRIO 174: one rule for every reply (bbs.bbs_subject): 'Re: X' -> 'Re^2: X' ... """
    return _reply_subject(subject)


def forward_subject(subject: str) -> str:
    # KOORDINATION>BBS-289: a control character of the received subject becomes a blank (a new one is refused)
    return f'Fwd: {base_subject(clean_subject(subject))}'.rstrip()


def forward_body(msg: dict, labels: dict = None) -> str:
    """ the forwarded message under a short head (from, to, date, subject); its own quotes stay - a forward
        passes the message on as it is, only the mail footer of the original goes (BBS-hunt R65, spec 3.3: the
        sent mail carries exactly one block, ours; with a signature the old one stood in the middle of the text,
        without one the send replaced it silently) """
    labels = labels or {}
    head = [f"---- {labels.get('fwd_head', 'Forwarded message')} ----"]
    for key, default in (('from', 'From'), ('to', 'To'), ('time', 'Date'), ('subject', 'Subject')):
        value = str(msg.get(key) or '').strip()
        if value:
            head.append(f"{labels.get(key, default)}: {value}")
    return '\n'.join(head) + '\n\n' + without_footer(msg.get('body')).rstrip() + '\n'


def without_footer(body) -> str:
    """ the text (LF line ends) without the mail footer block at its end (spec 3.3): forwards, and drafts or
        templates opened to edit (BBS hunt R65: a draft whose send was not queued kept its block) """
    body = str(body or '').replace('\r\n', '\n').replace('\r', '\n')
    return strip_footer(body.replace('\n', '\r')).replace('\r', '\n')


# ------------------------------------------------------------------ signatures
# which signature: cfg/pms_compose_cfg.default_signature (DEV-Config, one place for the rule)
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


# GUI-210 (c): drafts and templates are saved without the signature; the one chosen for them is kept in the GUI's
# own area (gui_main_parm, never sent to the core): {'D<mid>' draft / 'T<mid>' template: name, '' = none}
SIG_MEMO_KEY = 'guiMsgC_parm_sig_memo'
SIG_MEMO_MAX = 200


def sig_memo_key(kind: str, mid) -> str:
    """ 'D41' / 'T9'; '' without a real mid """
    if isinstance(mid, bool) or not isinstance(mid, int) or mid <= 0 or kind not in ('D', 'T'):
        return ''
    return f'{kind}{mid}'


def sig_memo_set(memo, key: str, name) -> dict:
    """ a copy of memo with key -> name (None: dropped); the newest SIG_MEMO_MAX entries stay """
    out = {str(k): str(v) for k, v in dict(memo or {}).items() if isinstance(k, str) and isinstance(v, str)}
    out.pop(key, None)
    if key and name is not None:
        out[key] = str(name)
    return dict(list(out.items())[-SIG_MEMO_MAX:])


def template_row(from_call: str, to_field: str, typ: str, subject: str, text: str, mid=None) -> dict:
    """ the row of DEV-BBS' save_template / save_draft from the compose window's fields; the To field may carry
        '@BBS' ('MD2ABC@MD2BBS.#HH.DEU.EU', spaces around the @ allowed) """
    to_call, _sep, to_bbs = str(to_field or '').replace(' ', '').upper().partition('@')
    row = {'from_call': str(from_call or '').strip().upper(), 'to_call': to_call, 'to_bbs': to_bbs,
           'typ': str(typ or 'P').strip().upper()[:1] or 'P', 'subject': str(subject or ''),
           'msg': str(text or '')}
    if isinstance(mid, int) and not isinstance(mid, bool) and mid > 0:
        row['mid'] = mid
    return row


def reply_body(msg: dict, signature_text: str = '', quote: bool = True, max_lines: int = QUOTE_MAX,
               cut_old: bool = True) -> str:
    """ start text of an answer: quote of the last message, an empty line to write in, the signature """
    q = reply_quote(msg.get('body', ''), str(msg.get('from') or ''), quote, max_lines, cut_old)
    body = (q + '\n') if q else ''
    return insert_signature(body + '\n', signature_text) if signature_text else body + '\n'

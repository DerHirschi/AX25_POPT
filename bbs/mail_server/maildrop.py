"""
PN mailbox of a call -> RFC 5322 messages for POP3 (doc/protokolle/bbs_pop3.md 2.3, 3.3, 3.5). Tk-free.

- Every message is rendered from the pms_in_msg row on each request; nothing is stored twice.
- No header injection (SECURITY>KOORDINATION-273 M5): every value from a mail loses its control characters
  (TAB -> space) before it goes into a header, then it is cut to its limit; non-ASCII becomes RFC 2047.
- Body: decoded like the message center (decode_body 'Auto'), CRLF, UTF-8, lines over 79 wrapped soft
  (format=flowed, RFC 3676). Lines are never longer than 998 octets.
- Attachments the BBS already decoded (7PLUS inbox) go into multipart/mixed, base64, a safe file name and a
  mime type from a fixed list only.
- Size = octets of exactly this rendering (CRLF, before dot-stuffing).
"""
import base64
import logging
import os
import re
import secrets
from datetime import datetime
from email.header import Header
from email.utils import format_datetime
from urllib.parse import quote

from bbs.bbs_charset import display_text
from cfg.constant import SQL_TIME_FORMAT
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

CRLF = '\r\n'
SUBJECT_MAX = 200
# PRIO 163 (bbs_nntp.md 2.3, SECURITY>BBS-101 MUSS 1): Keywords and '[RUBRIC] ' only of a rubric of this form;
# a stored rubric of another form (old data) gives neither
RUBRIC_RE = re.compile(r'[A-Z0-9]{1,8}\Z')


def news_rubric(value) -> str:
    """ the rubric of a bulletin for Keywords / the subject prefix, '' if it is not of the form [A-Z0-9]{1,8} """
    text = value if isinstance(value, str) else ''
    return text if RUBRIC_RE.match(text) else ''


def news_subject(subject, rubric, prefix: bool) -> str:
    """ the subject of an NNTP article: '[RUBRIC] ' before it in a theme group (switch subject_rubric) """
    text = clean(subject, SUBJECT_MAX)
    rubric = news_rubric(rubric)
    return f'[{rubric}] {text}' if prefix and rubric else text
BOUNDARY_BYTES = 12                     # random part of the MIME boundary (24 hex digits)
ADDR_MAX = 120
PATH_MAX = 998
NAME_MAX = 100
UIDL_MAX = 70
FLOW_WIDTH = 79
LINE_HARD_MAX = 998
DOMAIN = 'popt.invalid'
ATTACH_DEFAULT = 'attachment.bin'
TOO_LARGE_NOTE = '[attachment too large, read it in the BBS]'
TEXT_CUT_NOTE = '[message too large, read the rest in the BBS]'
MIME_TYPES = {
    'txt': 'text/plain', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png', 'gif': 'image/gif',
    'pdf': 'application/pdf', 'zip': 'application/zip',
}
MIME_DEFAULT = 'application/octet-stream'
# columns of sql_db.db_bbs_pop3.POP3_COLS
C_MSGID, C_BID, C_FROM, C_FROM_BBS, C_TO, C_TO_BBS, C_SUBJECT, C_HEADER, C_MSG, C_TIME, C_RX_TIME = range(11)


# ---------------------------------------------------------------------- values
def _text(value) -> str:
    if value is None:
        return ''
    if isinstance(value, (bytes, bytearray)):
        return display_text(bytes(value))
    return str(value)


def clean(value, limit: int) -> str:
    """ a header value: TAB -> space, every other char < 0x20 and 0x7F gone, then cut to limit chars """
    text = _text(value).replace('\t', ' ')
    text = ''.join(ch for ch in text if ord(ch) >= 0x20 and ord(ch) != 0x7F)
    return text.strip()[:limit]


def addr_part(value, limit: int = ADDR_MAX) -> str:
    """ a part of a packet address: printable ASCII without blanks, <, >, @, quotes, comma, ';' and backslash """
    text = clean(value, limit)
    return ''.join(ch for ch in text if '!' <= ch <= '~' and ch not in '<>@",;\\()[]:')


def address(call, bbs) -> str:
    """ call@bbs, at most ADDR_MAX characters in all (the BBS part is cut) """
    call = addr_part(call, 12) or 'UNKNOWN'
    bbs = addr_part(bbs)[:max(0, ADDR_MAX - len(call) - 1)]
    return f'{call}@{bbs}' if bbs else call


def header_line(name: str, value: str) -> str:
    """ 'Name: value' folded by the mail library; non-ASCII as RFC 2047 encoded-words """
    try:
        value.encode('ascii')
        if len(name) + 2 + len(value) <= LINE_HARD_MAX:
            return f'{name}: {value}'
    except UnicodeEncodeError:
        pass    # not ASCII: RFC 2047 below
    encoded = Header(value, 'utf-8', header_name=name).encode(linesep=CRLF)
    return f'{name}: {encoded}'


def uidl(bid, msg_id) -> str:
    """ RFC 1939: 1-70 chars 0x21-0x7E; else 'M<MSGID>' """
    text = str(bid or '')
    if text and len(text) <= UIDL_MAX and all('!' <= ch <= '~' for ch in text):
        return text
    return f'M{int(msg_id)}'


def mail_date(value, fallback=None):
    """ BBS time 'YYYY-MM-DD HH:MM:SS' (local) -> aware datetime; None if not readable """
    for raw in (value, fallback):
        text = _text(raw).strip()
        if not text:
            continue
        try:
            return datetime.strptime(text[:19], SQL_TIME_FORMAT).astimezone()
        except ValueError:
            continue
    return None


def path_lines(header) -> list:
    """ the R: lines of the stored header (LF separated) """
    text = _text(header).replace('\r\n', '\n').replace('\r', '\n')
    return [line.strip() for line in text.split('\n') if line.strip().startswith('R:')]


def x_bbs_path(header) -> str:
    lines = path_lines(header)
    if not lines:
        return ''
    if len(lines) > 1:
        lines = [lines[0], lines[-1]]
    value = clean(' '.join(lines), PATH_MAX)
    return value.encode('utf-8')[:PATH_MAX].decode('utf-8', 'ignore')


def attach_name(name) -> str:
    from ax25.ax25_ft.ft_rx_guard import sanitize_filename
    try:
        safe = sanitize_filename(name)
    except Exception:     # noqa: BLE001 - a name from radio that breaks the check is no name
        safe = ''
    safe = clean(safe, NAME_MAX)
    return safe or ATTACH_DEFAULT


def mime_type(name: str) -> str:
    ext = os.path.splitext(str(name or ''))[1].lower().lstrip('.')
    return MIME_TYPES.get(ext, MIME_DEFAULT)


# ---------------------------------------------------------------------- body
def _flow_line(line: str) -> list:
    """ one hard line -> lines of at most FLOW_WIDTH chars, soft breaks with a trailing space (RFC 3676) """
    line = line.rstrip(' ')
    if line.startswith(' ') or line.startswith('From '):
        line = ' ' + line           # space-stuffing (RFC 3676 4.4)
    if len(line) <= FLOW_WIDTH:
        return [line]
    out = []
    while len(line) > FLOW_WIDTH:
        cut = line.rfind(' ', 1, FLOW_WIDTH)
        if cut <= 0:
            # one word longer than the width: not breakable soft, only cut hard at the RFC 5322 limit
            nxt = line.find(' ', FLOW_WIDTH)
            if nxt < 0 or nxt > LINE_HARD_MAX:
                if len(line) <= LINE_HARD_MAX:
                    break
                out.append(line[:LINE_HARD_MAX])
                line = line[LINE_HARD_MAX:]
                continue
            cut = nxt
        out.append(line[:cut + 1])  # keeps the space: soft break
        line = line[cut + 1:]
        if line.startswith(' ') or line.startswith('From '):
            line = ' ' + line
    out.append(line)
    return out


def flowed(text: str) -> str:
    """ text -> CRLF lines, format=flowed """
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    text = ''.join(ch for ch in text if ch in '\n\t' or ord(ch) >= 0x20 and ord(ch) != 0x7F)
    lines = []
    for line in text.split('\n'):
        lines.extend(_flow_line(line.replace('\t', '    ')))
    while lines and not lines[-1]:
        lines.pop()
    return CRLF.join(lines) + CRLF


def decode_body(raw) -> str:
    from gui.bbs_gui.bbs_MSGcenter_gui.msg_charset import decode_body as _decode
    try:
        return _decode(raw)
    except Exception:     # noqa: BLE001 - never an exception into the session (spec 5)
        return bytes(raw or b'').decode('latin-1') if isinstance(raw, (bytes, bytearray)) else str(raw or '')


def _b64_lines(data: bytes) -> str:
    text = base64.b64encode(data).decode('ascii')
    return CRLF.join(text[i:i + 76] for i in range(0, len(text), 76)) + CRLF


# ---------------------------------------------------------------------- message
def message_id(bid, msg_id, own_call: str) -> str:
    """ <BID@OWNCALL.popt.invalid> (POP3 and NNTP: the same bulletin keeps its ID, B19) """
    own = addr_part(own_call, 12) or 'POPT'
    return f'<{addr_part(clean(bid, 40), 40) or "M" + str(int(msg_id))}@{own}.{DOMAIN}>'


def from_value(call, bbs) -> str:
    return f'{addr_part(call, 12) or "UNKNOWN"} <{address(call, bbs)}>'


def news_dist(to_bbs) -> str:
    """ the distributor of a bulletin as a Distribution value ('ww'), '' if it is no plain word """
    word = addr_part(to_bbs, 12)
    return word.lower() if word.isalnum() and word.isascii() else ''


def header_value(name: str, value: str) -> str:
    """ the value of header_line(name, value) unfolded to one line (an overview field, RFC 3977 8.3) """
    line = header_line(name, value)[len(name) + 2:]
    return line.replace('\r\n', '').replace('\t', ' ').replace('\r', '').replace('\n', '')


def _envelope(row, own_call: str, own_bbs: str, news) -> tuple:
    """ (head, extra) header lines of a POP3 message, or with news={'group': ..} of an NNTP article """
    msg_id, bid = int(row[C_MSGID]), clean(row[C_BID], 40)
    sender = address(row[C_FROM], row[C_FROM_BBS])
    own = addr_part(own_call, 12) or 'POPT'
    when = mail_date(row[C_TIME], row[C_RX_TIME])
    if news:
        head = [f'Path: {own}!not-for-mail', header_line('Message-ID', message_id(bid, msg_id, own_call)),
                header_line('Newsgroups', addr_part(news.get('group', ''), 80) or 'bbs')]
    else:
        receiver = address(row[C_TO], row[C_TO_BBS] or own_bbs)
        from_bbs = addr_part(row[C_FROM_BBS]).split('.')[0] or addr_part(row[C_FROM], 12) or 'UNKNOWN'
        rx_when = mail_date(row[C_RX_TIME], row[C_TIME])
        head = [
            header_line('Return-Path', f'<{sender}>'),
            header_line('Received', f'from {from_bbs} by {own} (PoPT BBS)'
                                    + (f'; {format_datetime(rx_when)}' if rx_when else '')),
            header_line('Message-ID', message_id(bid, msg_id, own_call)),
        ]
    if when:
        head.append(header_line('Date', format_datetime(when)))
    head.append(header_line('From', from_value(row[C_FROM], row[C_FROM_BBS])))
    if not news:
        head.append(header_line('To', f'{addr_part(row[C_TO], 12) or "UNKNOWN"} <{receiver}>'))
    if news:
        head.append(header_line('Subject', news_subject(row[C_SUBJECT], row[C_TO], bool(news.get('prefix')))))
    else:
        head.append(header_line('Subject', clean(row[C_SUBJECT], SUBJECT_MAX)))
    dist = news_dist(row[C_TO_BBS]) if news else ''
    if dist:
        head.append(f'Distribution: {dist}')
    keywords = news_rubric(row[C_TO]) if news else ''
    if keywords:
        head.append(f'Keywords: {keywords}')       # RFC 5536 3.2.12, always (PRIO 163)
    head.append('MIME-Version: 1.0')
    extra = [header_line('X-BBS-BID', bid or f'M{msg_id}')]
    if news:
        extra.append(header_line('X-BBS-Rubric', addr_part(row[C_TO], 12)))
        if addr_part(row[C_TO_BBS], 40):
            extra.append(header_line('X-BBS-Dist', addr_part(row[C_TO_BBS], 40)))
    path = x_bbs_path(row[C_HEADER])
    if path:
        extra.append(header_line('X-BBS-Path', path))
    extra.append('X-BBS-Type: B' if news else 'X-BBS-Type: P')
    return head, extra


def render(row, own_call: str, own_bbs: str, attachments=(), max_size: int = 2 * 1024 * 1024,
           boundary_key: str = '', news=None) -> bytes:
    """ a POP3_COLS row -> the message, CRLF, at most max_size octets (attachments dropped first).
    boundary_key: the secret part of the MIME boundary (one per maildrop: the same message renders to the same
    octets within a session); empty = a new random one. A mail text cannot guess it (SECURITY-278 K4).
    news: {'group': 'bbs.amsat'} renders an NNTP article (bbs_nntp.md 2.3): Path, Newsgroups, Distribution,
    Lines instead of Return-Path, Received, To; everything else the same rules. """
    msg_id = int(row[C_MSGID])
    head, extra = _envelope(row, own_call, own_bbs, news)
    text = flowed(decode_body(row[C_MSG]))
    text_type = 'Content-Type: text/plain; charset=UTF-8; format=flowed'
    cte = 'Content-Transfer-Encoding: 8bit'

    def lines(body: str) -> list:
        return [f'Lines: {body.count(CRLF)}'] if news else []

    def plain(body: str) -> bytes:
        return (CRLF.join(head + [text_type, cte] + extra + lines(body)) + CRLF + CRLF + body).encode('utf-8')

    files = [(attach_name(n), bytes(d)) for n, d in attachments or () if d is not None]
    if files:
        key = str(boundary_key or '') or secrets.token_hex(BOUNDARY_BYTES)
        boundary = f'=_popt_{key}_{msg_id}'
        while boundary in text:             # never a line of the text itself
            boundary = f'=_popt_{secrets.token_hex(BOUNDARY_BYTES)}_{msg_id}'
        parts = [f'--{boundary}' + CRLF + text_type + CRLF + cte + CRLF + CRLF + text]
        for name, data in files:
            parts.append(f'--{boundary}' + CRLF
                         + f'Content-Type: {mime_type(name)}' + CRLF
                         + 'Content-Transfer-Encoding: base64' + CRLF
                         + f'Content-Disposition: attachment; {disposition_name(name)}' + CRLF + CRLF
                         + _b64_lines(data))
        body = CRLF.join(parts) + f'--{boundary}--' + CRLF
        msg = (CRLF.join(head + [f'Content-Type: multipart/mixed; boundary="{boundary}"'] + extra + lines(body))
               + CRLF + CRLF + body).encode('utf-8')
        if len(msg) <= max_size:
            return msg
        text = text + CRLF + TOO_LARGE_NOTE + CRLF
    msg = plain(text)
    if len(msg) <= max_size:
        return msg
    note = CRLF + TEXT_CUT_NOTE + CRLF
    room = max(0, max_size - len(plain(note)))
    cut = text.encode('utf-8')[:room].decode('utf-8', 'ignore')
    cut = cut[:cut.rfind(CRLF) + 2] if CRLF in cut else ''
    return plain(cut + note)


def disposition_name(name: str) -> str:
    """ filename="..." for ASCII, filename*=UTF-8''... (RFC 2231) else; the name is already sanitized """
    if name.isascii():
        return 'filename="' + name.replace('\\', '_').replace('"', '_') + '"'
    return "filename*=UTF-8''" + quote(name, safe='')


def top_lines(data: bytes, count: int) -> bytes:
    """ TOP n k: the header, the blank line and the first k lines of the body """
    head, sep, body = data.partition(b'\r\n\r\n')
    if not sep:
        return data
    kept = body.split(b'\r\n')[:max(0, int(count))]
    return head + sep + (b'\r\n'.join(kept) + b'\r\n' if kept and kept != [b''] else b'')


def dot_stuff(message: bytes) -> bytes:
    """ multi-line answer body: '.' at a line start doubled, ends with '.' CRLF """
    lines = message.split(b'\r\n')
    if lines and lines[-1] == b'':
        lines.pop()
    out = b'\r\n'.join(b'.' + line if line.startswith(b'.') else line for line in lines)
    return (out + b'\r\n' if lines else b'') + b'.\r\n'


# ---------------------------------------------------------------------- maildrop
class MaildropOff(Exception):
    """ the database is not available: -ERR [SYS/TEMP] """


class Maildrop:
    """ the snapshot of one session (RFC 1939: it does not change while the session runs) """

    EXCLUDE = ('DL', 'H')

    def __init__(self, db, call: str, own_call: str, own_bbs: str, max_msgs: int = 500,
                 max_size: int = 2 * 1024 * 1024, dele_mode: str = 'trash', attachments=None):
        self._db = db
        self.call = str(call or '').upper()
        self._own_call, self._own_bbs = own_call, own_bbs
        self._max_size = int(max_size)
        self.dele_mode = dele_mode if dele_mode in ('trash', 'read') else 'trash'
        self._attachments = attachments         # (bid) -> [(name, bytes)]
        self._boundary_key = secrets.token_hex(BOUNDARY_BYTES)
        without = None
        if self.dele_mode == 'read':
            from sql_db.db_bbs_pop3 import POP3_MARK
            without = POP3_MARK
        res = _db_call('list', db.bbs_pop3_list, self.call, self.EXCLUDE, without_mark=without,
                       limit=max_msgs) if db else None
        if res is None:
            raise MaildropOff('list')
        self.total, rows = res
        self.rows = list(rows)                  # [(MSGID, BID)] oldest first
        self._sizes = {}

    def __len__(self):
        return len(self.rows)

    def uidl(self, n: int) -> str:
        msg_id, bid = self.rows[n - 1]
        return uidl(bid, msg_id)

    def message(self, n: int):
        """ -> rendered bytes, None if the mail is no longer there; raises MaildropOff """
        msg_id, bid = self.rows[n - 1]
        row = _db_call('get', self._db.bbs_pop3_get, msg_id, self.call, self.EXCLUDE)
        if row is None:
            raise MaildropOff('get')
        if not row:
            return None
        files = body_files(row[C_MSG], self._max_size)
        if self._attachments is not None:
            try:
                have = {(name, len(data)) for name, data in files}
                files += [f for f in self._attachments(str(row[C_BID] or '')) or ()
                          if (f[0], len(f[1] or b'')) not in have]
            except Exception:     # noqa: BLE001 - without the file the text still goes
                pass
        data = render(row, self._own_call, self._own_bbs, files, self._max_size, boundary_key=self._boundary_key)
        self._sizes[n] = len(data)
        return data

    def size(self, n: int) -> int:
        """ octets of the rendering, computed once per session; a mail gone since the login counts 0 """
        if n not in self._sizes:
            data = self.message(n)
            self._sizes[n] = len(data) if data is not None else 0
        return self._sizes[n]

    def set_read(self, n: int) -> bool:
        return bool(_db_call('read', self._db.bbs_pop3_set_read, self.rows[n - 1][0]))

    def update(self, numbers) -> list:
        """ QUIT: the DELE marked messages; -> the BIDs changed. Raises MaildropOff (nothing changed). The trash
        goes through the BBS's own bbs_trash_apply (via 'POP3', the trash log), inside the one transaction. """
        rows = [self.rows[n - 1] for n in sorted(set(numbers))]
        changed = _db_call('update', self._db.bbs_pop3_update, rows, self.call, self.dele_mode,
                           trash_apply=self._db.bbs_trash_apply)
        if changed is None:
            raise MaildropOff('update')
        return changed


def _db_call(what: str, fnc, *args, **kwargs):
    """ a DB call of the maildrop: an exception (DB gone, DBOff of a rolled back UPDATE) is 'DB off' -> None """
    try:
        return fnc(*args, **kwargs)
    except Exception as ex:     # noqa: BLE001 - the session answers -ERR [SYS/TEMP], the server goes on
        log_throttled(logger, logging.WARNING, ('pop3_db', what, type(ex).__name__),
                      f'POP3: database not usable ({what}: {type(ex).__name__})')
        return None


def body_files(msg, max_size: int) -> list:
    """ [(name, bytes)] of the complete 7plus files in the text of one mail (what the BBS decodes, spec 2.3);
    an incomplete block stays text. Never raises. """
    raw = bytes(msg or b'') if not isinstance(msg, str) else msg.encode('latin-1', 'replace')
    if b'go_7+' not in raw:
        return []
    try:
        from fnc import sevenplus
        found = sevenplus.decode_mails([raw], max_size=max(1, int(max_size)))
    except Exception as ex:     # noqa: BLE001 - the text goes without the file
        log_throttled(logger, logging.WARNING, ('pop3_7plus', type(ex).__name__),
                      f'POP3: 7plus block not decoded ({type(ex).__name__})')
        return []
    return [(f.name, bytes(f.data)) for f in found if f.complete and f.verified and f.data is not None]

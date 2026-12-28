"""
The one acceptance of mails from a mail client (PRIO 102, doc/protokolle/bbs_smtp.md 3, 4, 6; later NNTP POST, 7):
addresses by an allow list, the raw limits of a message before the email parser, the text of a message, the rights
and the day limits of the call, and the store through BBS.submit_user_msg (the one write path of SP/SB and the
webmail). Tk-free, never raises to the session: a refusal is an Refused(code, text) or an answer tuple.

    sub = Submitter(get_bbs, get_user_db, cfg, counter=DayCounter())
    entry = sub.rcpt(call, 'MD2ABC@MD2BBS')         # -> Rcpt or raises Refused
    raw = RawLimits(max_size); raw.add(line) ...; raw.problem
    subject, text = parse_message(raw.data())       # raises Refused (NNTP POST: no attachment)
    subject, text, files = parse_message(raw.data(), files=True)    # SMTP: the attachments too (spec 5)
    att = sub.attach_plan(call, entries, files)     # None without files; raises Refused
    stored, failed = sub.store(call, [entry, ...], subject, text, att)

Never a bounce or a DSN (spec 1): every refusal is the answer of the session.
"""
import logging
import re
import threading
import time
from collections import namedtuple
from email import policy
from email.parser import BytesParser

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger

LOCAL_RE = re.compile(r'[A-Z0-9]{1,8}')                 # a call (PN: at most 6) or a rubric (bulletin)
LABEL_RE = re.compile(r'#?[A-Z0-9]{1,8}')
DOMAIN_MAX = 40                                         # bbs_submit.ADDRESS_MAX
ADDR_MAX = 64
LINE_MAX = 998                                          # RFC 5322 2.1.1, without CRLF
HEADERS_MAX = 100
HEADER_BYTES_MAX = 4096                                 # one header line with its folds
HEADERS_TOTAL_MAX = 64 * 1024                           # all heads together: the mail and every MIME part
PARTS_MAX = 20
BOUNDARIES_MAX = 5
DEPTH_MAX = 3
SUBJECT_MAX = 79
TEXT_MAX = 32768                                        # bbs_submit.WEB_MAX_BYTES
LOG_TEXT = 40
FALLBACK_ENC = 'cp437'
# R74: where the sysop opens the distributors for mail clients (the refusals name it, NNTP / SMTP answer)
DIST_PATH = 'Settings > BBS > General > Bulletin distributors for the web and mail clients'
_BOUNDARY_RE = re.compile(rb'boundary\s*=\s*(?:"([^"\r\n]{1,70})"|([0-9A-Za-z\'()+_,./:=?-]{1,70}))', re.I)

Rcpt = namedtuple('Rcpt', 'typ to at text')             # typ 'P'/'B', to and at for submit_user_msg, text for logs
# the attachments of one mail (spec 5): the packed file, its 7PLUS parts, the air time; per recipient the same parts
Attach = namedtuple('Attach', 'name size parts minutes')


class Refused(Exception):
    """ an SMTP answer of a refusal: code '550', status '5.7.1', text """

    def __init__(self, code: str, status: str, text: str, event: str = ''):
        super().__init__(f'{code} {status} {text}')
        self.code, self.status, self.text = code, status, text
        self.event = event              # 'relay' / 'right' / 'day_limit': reported as cmd_denied (SECURITY>BBS-66)

    @property
    def line(self) -> str:
        return f'{self.code} {self.status} {self.text}'


# ---------------------------------------------------------------------- addresses (spec 3, SECURITY>BBS-65 SOLL 1)
def parse_path(arg: str):
    """ '<local[@domain]>' -> (local, domain) upper case, or None for anything else (the allow list: no quotes,
        no '%', '!', source route, comment, blank, IP literal, 8 bit). '' for '<>' """
    if not isinstance(arg, str) or len(arg) > ADDR_MAX + 2 or not arg.isascii():
        return None
    if len(arg) < 2 or arg[0] != '<' or arg[-1] != '>' or arg.count('<') != 1 or arg.count('>') != 1:
        return None
    inner = arg[1:-1].upper()
    if inner == '':
        return '', ''
    local, sep, domain = inner.partition('@')
    if not LOCAL_RE.fullmatch(local):
        return None
    if not sep:
        return local, ''
    if not domain or len(domain) > DOMAIN_MAX or not all(LABEL_RE.fullmatch(lb) for lb in domain.split('.')):
        return None
    return local, domain


def classify(local: str, domain: str, bl_dists, known_bbs=(), own: str = '', themes=(), rubric=None,
             is_user=None) -> Rcpt:
    """ the rule of the BOX command S (bbs_submit.mail_type, R74): a call with a digit, SYSOP, or a call - also a
        CB call without a digit, a number - to a packet BBS -> PN; a rubric to a distributor of bl_dists ->
        bulletin. known_bbs: the own call and the forward partners (a CB BBS without a digit). A rubric (ALL,
        INFO, local_theme, one of the bulletin DB; rubric/is_user as BBS.is_rubric / is_user_call) to the own
        box (own, also with its H route) is a bulletin of the own box, like 'S ALL@<own box>' at the BOX - only
        while bulletins over SMTP are on (bl_dists not empty); another name to the own box needs the own box in
        bl_dists (SECURITY>BBS-86). Raises Refused """
    from bbs.bbs_submit import mail_type, is_packet_bbs
    text = safe_text(f'{local}@{domain}' if domain else local, LOG_TEXT)
    if len(local) <= 6 and mail_type(local, domain, bl_dists, known_bbs, themes, rubric, is_user) == 'P':
        if domain and not is_packet_bbs(domain.split('.')[0], known_bbs):
            raise Refused('550', '5.7.1', 'only packet addresses', event='relay')      # e.g. an Internet domain
        return Rcpt('P', local, domain, text)
    if not domain:
        raise Refused('550', '5.1.3', 'a bulletin needs @distributor')
    own = str(own or '').upper().split('-')[0]
    from bbs.bbs_submit import is_rubric_name
    # SECURITY>BBS-86: only a rubric goes to the own box - any other name would make a new rubric past the list
    if own and domain.split('.')[0].split('-')[0] == own and not domain.startswith('#') \
            and is_rubric_name(local, themes, rubric, is_user):
        if not bl_dists:
            raise Refused('550', '5.7.1', f'no distributor for bulletins, the sysop list is empty ({DIST_PATH})')
        return Rcpt('B', local, own, text)                  # the local distribution of the own box
    if '.' in domain or domain.startswith('#'):
        raise Refused('550', '5.7.1', 'only packet addresses', event='relay')              # RUBRIC@DIST, one label
    allowed = {str(d).upper() for d in (bl_dists or ())}
    if domain not in allowed:
        raise Refused('550', '5.7.1', f'distributor not allowed for bulletins ({DIST_PATH})')
    return Rcpt('B', local, domain, text)


# ---------------------------------------------------------------------- raw limits (spec 4, SOLL 2)
class RawLimits:
    """ the lines of DATA as they come (dot unstuffed, without CRLF): counted before any parser. problem is '' or
        'size' (552) or another word (554); data() only when there is no problem """

    def __init__(self, max_size: int):
        self.max_size = int(max_size)
        self.size = 0
        self.lines = []
        self.problem = ''
        self.in_header = True
        self.headers = 0
        self.header_bytes = 0
        self.head_total = 0
        self.boundaries = set()
        self.delims = 0

    def bad(self, word: str):
        if not self.problem:
            self.problem = word
            self.lines = []

    def add(self, line: bytes):
        self.size += len(line) + 2
        if self.problem:
            return
        if self.size > self.max_size:
            self.bad('size')
            return
        if len(line) > LINE_MAX:
            self.bad('long_line')
            return
        if line.startswith(b'--') and line.rstrip(b' \t')[2:] in self.boundaries:
            self.delims += 1
            if self.delims > PARTS_MAX:
                self.bad('parts')
                return
            # a part begins with its own head: the same limits per part (SECURITY>BBS-66 SOLL 2)
            self.in_header, self.headers, self.header_bytes = True, 0, 0
            self.lines.append(line)
            return
        if self.in_header:
            if not line:
                self.in_header = False
            elif line[:1] in (b' ', b'\t'):
                self.header_bytes += len(line) + 2
            else:
                self.headers += 1
                self.header_bytes = len(line) + 2
            self.head_total += len(line) + 2
            if self.headers > HEADERS_MAX:
                self.bad('headers')
                return
            if self.header_bytes > HEADER_BYTES_MAX or self.head_total > HEADERS_TOTAL_MAX:
                self.bad('header_long')
                return
            # a boundary is a parameter of Content-Type: searched in heads only (SECURITY>BBS-66 KANN 2)
            for m in _BOUNDARY_RE.finditer(line):
                self.boundaries.add(m.group(1) or m.group(2))
                if len(self.boundaries) > BOUNDARIES_MAX:
                    self.bad('parts')
                    return
        self.lines.append(line)

    def data(self) -> bytes:
        return b'\r\n'.join(self.lines) + b'\r\n'


# ---------------------------------------------------------------------- message (spec 4)
def _depth(part, level: int = 1) -> int:
    if not part.is_multipart():
        return level
    return max((_depth(p, level + 1) for p in part.iter_parts()), default=level)


def unflow(text: str, delsp: bool) -> str:
    """ RFC 3676: format=flowed lines joined again; quote depth kept, space stuffing removed """
    out, cur, cur_depth = [], None, 0
    for line in text.split('\n'):
        depth = len(line) - len(line.lstrip('>'))
        body = line[depth:]
        if body.startswith(' '):
            body = body[1:]                         # space stuffing (or the blank after the quote marks)
        soft = body.endswith(' ') and body != '-- '
        if delsp and soft:
            body = body[:-1]
        if cur is not None and depth == cur_depth:
            cur += body
        else:
            if cur is not None:
                out.append(('>' * cur_depth + ' ' if cur_depth else '') + cur)
            cur, cur_depth = body, depth
        if not soft:
            out.append(('>' * cur_depth + ' ' if cur_depth else '') + cur)
            cur = None
    if cur is not None:
        out.append(('>' * cur_depth + ' ' if cur_depth else '') + cur)
    return '\n'.join(out)


def _text_of(part) -> str:
    text = part.get_content()                       # decodes base64 / QP and the charset (LookupError on unknown)
    if not isinstance(text, str):
        raise Refused('554', '5.6.0', 'text part not readable')
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    if str(part.get_param('format', '', header='content-type')).lower() == 'flowed':
        text = unflow(text, str(part.get_param('delsp', '', header='content-type')).lower() == 'yes')
    return text


def parse_message(raw: bytes, files: bool = False) -> tuple:
    """ -> (subject, text) of a message whose raw limits passed; with files=True (SMTP, spec 5) (subject, text,
        [(name, bytes)]) with every part that is neither the text nor an alternative of it as a file. Raises
        Refused: plain text only, an attachment without files=True (NNTP POST); any error of the parser or of a
        decoding is 554 """
    try:
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        if _depth(msg) > DEPTH_MAX:
            raise Refused('554', '5.6.0', 'message nested too deep')
        subject = str(msg.get('subject', '') or '')
        got = []
        if not msg.is_multipart():
            ctype = msg.get_content_type()
            if ctype == 'text/html':
                raise Refused('554', '5.6.1', 'plain text only')
            if ctype != 'text/plain' or msg.get_content_disposition() == 'attachment':
                if not files:
                    raise Refused('554', '5.7.0', 'attachments not allowed')
                got.append(_file_of(msg, 1))
                text = ''
            else:
                text = _text_of(msg)
        else:
            text = _multipart_text(msg, got if files else None)
        return (subject, text, got) if files else (subject, text)
    except Refused:
        raise
    except Exception as ex:     # noqa: BLE001 - parser, decoding, charset (LookupError): 554, nothing stored
        log_throttled(logger, logging.INFO, ('smtp_parse', type(ex).__name__),
                      f'SMTP: message not readable ({type(ex).__name__}), refused')
        raise Refused('554', '5.6.0', 'message not readable') from None


def _multipart_text(msg, files=None) -> str:
    """ multipart/alternative: its text/plain; multipart/mixed: one text part (or alternative) first, the rest are
        files (files is None: refused) """
    ctype = msg.get_content_type()
    parts = list(msg.iter_parts())
    if ctype == 'multipart/alternative':
        plain = [p for p in parts if p.get_content_type() == 'text/plain']
        if not plain:
            raise Refused('554', '5.6.1', 'plain text only')
        return _text_of(plain[0])
    if ctype == 'multipart/mixed' and parts:
        first, rest = parts[0], parts[1:]
        text = None
        if first.get_content_type() == 'multipart/alternative':
            text = _multipart_text(first)
        elif first.get_content_type() == 'text/plain' and first.get_content_disposition() != 'attachment':
            text = _text_of(first)
        elif first.get_content_type() == 'text/html' and not rest:
            raise Refused('554', '5.6.1', 'plain text only')
        else:
            rest = parts                    # no text part: every part is a file
        if rest and files is None:
            raise Refused('554', '5.7.0', 'attachments not allowed')
        for part in rest:
            if part.is_multipart():         # a nested mail or a group of files: not taken apart (spec 5)
                raise Refused('554', '5.6.0', 'nested attachments not supported')
            files.append(_file_of(part, len(files) + 1))
        return text or ''
    raise Refused('554', '5.6.0', 'message type not supported')


def _file_of(part, number: int) -> tuple:
    """ (name, bytes) of an attachment part; the name is the client's, made plain by bbs_attach.pack (sevenplus
        safe_name, KANN 5); without one 'file<n>' """
    data = part.get_payload(decode=True)
    if not isinstance(data, (bytes, bytearray)):
        raise Refused('554', '5.6.0', 'attachment not readable')
    name = str(part.get_filename() or '').strip() or f'file{number}'
    return name, bytes(data)


# ---------------------------------------------------------------------- day limits (spec 6, SOLL 6)
class DayCounter:
    """ stored mails per call, type and local day; memory only (a restart is the sysop's). Shared by SMTP and POST """

    def __init__(self, clock=time.time):
        self._clock = clock
        self._lock = threading.Lock()
        self._day = ''
        self._n = {}

    def _today(self) -> str:
        day = time.strftime('%Y-%m-%d', time.localtime(self._clock()))
        if day != self._day:
            self._day, self._n = day, {}
        return day

    def used(self, call: str, typ: str) -> int:
        with self._lock:
            self._today()
            return self._n.get((call, typ), 0)

    def add(self, call: str, typ: str, n: int = 1):
        with self._lock:
            self._today()
            self._n[(call, typ)] = self._n.get((call, typ), 0) + int(n)


def limit_of(cfg: dict, typ: str) -> int:
    """ the day limit of a type, 0 = unlimited """
    try:
        return max(0, int(cfg.get('day_pn' if typ == 'P' else 'day_bl', 0) or 0))
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------- the BBS side
def _box_rights(get_user_db, call: str) -> list:
    """ the BOX commands of call as at a connect without login (SP / SB); [] if not readable (fail closed) """
    from types import SimpleNamespace
    from cfg.constant import CLI_TYP_BOX
    from UserDB.rights_manager import PRPRightsManager
    mgr = PRPRightsManager(SimpleNamespace(userDB=get_user_db()))
    return list(mgr.get_allowed_cli_commands(call, CLI_TYP_BOX, is_auth=False) or ())


class Submitter:
    """ the one acceptance of SMTP and NNTP POST (bbs_smtp.md 3, 6, 7): addresses, rights, day limits, the store
    through BBS.submit_user_msg. cfg: the SMTP part of bbs_mail_servers (its day limits count for POST too, N176),
    a dict read live or a callable returning it; src: the label in the log of the box ('SMTP' / 'NNTP') """

    def __init__(self, get_bbs, get_user_db, cfg, counter: DayCounter = None, rights=None, src: str = 'SMTP'):
        self._get_bbs = get_bbs
        self._get_user_db = get_user_db
        self.cfg = cfg
        self.src = src
        self.counter = counter if counter is not None else DayCounter()
        self._rights = rights if rights is not None else (lambda call: _box_rights(get_user_db, call))

    def limits(self) -> dict:
        cfg = self.cfg() if callable(self.cfg) else self.cfg
        return cfg if isinstance(cfg, dict) else {}

    def _bbs(self):
        bbs = self._get_bbs() if callable(self._get_bbs) else None
        if bbs is None:
            raise Refused('451', '4.3.0', 'mail box not available')
        return bbs

    def may(self, call: str, typ: str) -> bool:
        try:
            allowed = self._rights(call)
        except Exception as ex:     # noqa: BLE001 - fail closed
            log_throttled(logger, logging.ERROR, ('smtp_rights', type(ex).__name__),
                          f'{self.src}: rights not readable ({type(ex).__name__}), refused')
            return False
        return ('SP' if typ == 'P' else 'SB') in allowed

    def rcpt(self, call: str, arg: str, pending: dict) -> Rcpt:
        """ one RCPT TO of the logged-in call; pending: {typ: n} accepted in this mail so far. Raises Refused """
        path = parse_path(arg)
        if path is None or path == ('', ''):
            raise Refused('550', '5.7.1', 'only packet addresses', event='relay')
        bbs = self._bbs()
        cfg = bbs.get_pms_cfg() if callable(getattr(bbs, 'get_pms_cfg', None)) else {}
        cfg = cfg if isinstance(cfg, dict) else {}
        rubric, is_user = getattr(bbs, 'is_rubric', None), getattr(bbs, 'is_user_call', None)
        entry = classify(path[0], path[1], _dists(bbs), _known_bbs(bbs), own=str(cfg.get('user', '') or ''),
                         themes=cfg.get('local_theme') or [], rubric=rubric if callable(rubric) else None,
                         is_user=is_user if callable(is_user) else None)
        return self._admit(bbs, call, entry, pending)

    def bulletin(self, call: str, rubric: str, distribution: str = '') -> Rcpt:
        """ NNTP POST (bbs_smtp.md 7, bbs_nntp.md 10): the rubric of the one group, the distributor of the
            Distribution header if one is given, else the first of the list (_dists: web_bl_dist, then local_dist).
            The own box call is a distributor too (TW-R75-1): an SMTP 'ALL@<own box>' is a bulletin of the own box
            (classify, rule 3), a reply to it from a news client names that call. Raises Refused """
        bbs = self._bbs()
        dists = _dists(bbs)
        dist = str(distribution or '').strip().upper()
        if not dists:                       # R74: also for a given distributor - the list is what to fix
            raise Refused('550', '5.7.1', f'no distributor for bulletins, the sysop list is empty ({DIST_PATH})')
        if not dist:
            dist = dists[0]
        cfg = bbs.get_pms_cfg() if callable(getattr(bbs, 'get_pms_cfg', None)) else {}
        own = str((cfg if isinstance(cfg, dict) else {}).get('user', '') or '').upper().split('-')[0]
        if own and dist == own:
            dists = dists + [own]           # the local distribution of the own box, like SMTP rule 3
        if not LABEL_RE.fullmatch(dist) or dist.startswith('#') or dist not in dists:
            raise Refused('550', '5.7.1', f'distributor {safe_text(dist, 12)} not allowed for bulletins ({DIST_PATH})')
        rubric = str(rubric or '').upper()
        if not LOCAL_RE.fullmatch(rubric):
            raise Refused('550', '5.1.3', 'no rubric')
        # never classify(): a rubric that looks like a call (7PLUS) stays a bulletin of its group
        return self._admit(bbs, call, Rcpt('B', rubric, dist, safe_text(f'{rubric}@{dist}', LOG_TEXT)), {})

    def _admit(self, bbs, call: str, entry: Rcpt, pending: dict) -> Rcpt:
        if not self.may(call, entry.typ):
            raise Refused('550', '5.7.1', 'not allowed for this call', event='right')
        if entry.typ == 'P':
            addr = bbs.check_address('P', entry.to, entry.at)
            if not addr.get('ok'):
                raise Refused('550', '5.1.1', 'address refused by the box')
        limit = limit_of(self.limits(), entry.typ)
        if limit and self.counter.used(call, entry.typ) + pending.get(entry.typ, 0) >= limit:
            raise Refused('452', '4.5.3', 'day limit reached', event='day_limit')
        return entry

    def attach_plan(self, call: str, entries, files) -> 'Attach':
        """ spec 5: the attachments of one mail as the message center sends them (bbs_attach pack -> plan; ZIP for
            several files or when smaller; names made plain), checked for every recipient before anything is
            stored: the whole mail is refused, never stored without its files. None without files. Raises Refused """
        if not files:
            return None
        from bbs import bbs_attach as attach
        bbs = self._bbs()
        pms_cfg = (bbs.get_pms_cfg() if callable(getattr(bbs, 'get_pms_cfg', None)) else {}) or {}
        try:
            name, data = attach.pack(list(files), use_zip=True)
            parts = attach.plan(data, name)
        except attach.AttachError as ex:
            key = ex.args[0] if ex.args else attach.FAILED
            logger.info(f'{self.src}: attachment of {call} refused ({key})')
            if key in (attach.TOO_BIG, attach.TOO_MANY):
                raise Refused('552', '5.3.4', 'attachment too big') from None
            if key == attach.ENCRYPTED:
                raise Refused('554', '5.7.0', 'encrypted ZIP not allowed') from None
            raise Refused('554', '5.6.0', 'attachment empty or not readable') from None
        if any(e.typ == 'B' for e in entries):
            # the bulletin share of the box (bbs_forward 3.9): switch, size, parts, files per sender and day
            if attach.bl_limit(pms_cfg, 'attach_bl_day_max') <= 0:
                raise Refused('554', '5.7.0', 'attachments not allowed in bulletins', event='attach')
            try:
                attach.bl_check(pms_cfg, parts, len(data))
            except attach.AttachError:
                raise Refused('552', '5.3.4', 'attachment too big for a bulletin') from None
            n_bl = sum(1 for e in entries if e.typ == 'B')
            if attach.bl_day_count(bbs).used(call) + n_bl > attach.bl_limit(pms_cfg, 'attach_bl_day_max'):
                raise Refused('452', '4.5.3', 'day limit of bulletin files reached', event='day_limit')
        n_pn = sum(1 for e in entries if e.typ == 'P')
        if n_pn:
            # KB of PN files per sender and day (KOORDINATION>BBS-170): the file once per PN recipient
            try:
                attach.pn_check(bbs, pms_cfg, call, len(data) * n_pn)
            except attach.AttachError:
                raise Refused('452', '4.5.3', 'day limit of PN files reached', event='day_limit') from None
        minutes = attach.estimate([len(data)], use_zip=False)['minutes_1200']
        return Attach(name, len(data), parts, minutes)

    def store(self, call: str, entries, subject: str, text: str, att: 'Attach' = None) -> tuple:
        """ one BBS mail per recipient -> (stored, failed) counts; every stored one counts in the day limit. att:
            the 7PLUS parts go to the same recipient after its text mail (a mail of files only: the parts only) """
        bbs = self._bbs()
        enc = _encoding(self._get_user_db, call)
        body = text.encode(enc, 'replace')
        if len(subject) > SUBJECT_MAX:
            logger.info(f'{self.src}: subject of {call} cut to {SUBJECT_MAX} characters')
            subject = subject[:SUBJECT_MAX]
        stored = failed = 0
        for entry in entries:
            try:
                if att is not None and not text.strip():
                    res = {'ok': True}          # files only: no empty text mail, the parts carry the subject
                else:
                    res = bbs.submit_user_msg(call, entry.typ, entry.to, entry.at, subject, body,
                                              max_bytes=TEXT_MAX, src=self.src)
                if res.get('ok') and att is not None:
                    res = self._store_parts(bbs, call, entry, att)
            except Exception as ex:     # noqa: BLE001 - this recipient failed, the others go on
                log_throttled(logger, logging.ERROR, ('smtp_store', type(ex).__name__),
                              f'{self.src}: mail of {call} not stored ({type(ex).__name__})')
                res = {'ok': False}
            if res.get('ok'):
                stored += 1
                self.counter.add(call, entry.typ)
            else:
                failed += 1
                logger.info(f"{self.src}: mail of {call} to {entry.text} refused by the box "
                            f"({res.get('text_key', '')})")
        return stored, failed

    def _store_parts(self, bbs, call: str, entry: Rcpt, att: 'Attach') -> dict:
        from bbs import bbs_attach as attach
        res = bbs.submit_user_7plus(call, entry.typ, entry.to, entry.at, att.parts, src=self.src)
        if entry.typ == 'B' and res.get('mids'):
            attach.bl_day_count(bbs).add(call)      # a sending that put its parts on the air counts
        elif res.get('mids'):
            attach.pn_add(bbs, call, att.size)
        if not res.get('ok'):
            logger.warning(f"{self.src}: 7plus parts of {call} to {entry.text}: {len(res.get('mids') or ())} of "
                           f"{len(att.parts)} stored ({res.get('text_key', '')})")
        return {'ok': bool(res.get('ok')), 'text_key': res.get('text_key', '')}


def _known_bbs(bbs) -> list:
    """ the own call and the forward partners: packet BBS also without a digit (CB net, R74) """
    cfg = bbs.get_pms_cfg() if callable(getattr(bbs, 'get_pms_cfg', None)) else {}
    partners = bbs.get_fwd_partner_calls() if callable(getattr(bbs, 'get_fwd_partner_calls', None)) else []
    return [str(x).upper() for x in [(cfg or {}).get('user', '')] + list(partners or []) if x]


def _dists(bbs) -> list:
    """ the distributors of mail clients (SMTP, NNTP POST; KOORDINATION decision A, R75): web_bl_dist, then
        local_dist (they stay in the box), in capitals, in the sysop's order, each once """
    cfg = bbs.get_pms_cfg() if callable(getattr(bbs, 'get_pms_cfg', None)) else {}
    cfg = cfg if isinstance(cfg, dict) else {}
    out = []
    for x in list(cfg.get('web_bl_dist') or []) + list(cfg.get('local_dist') or []):
        x = str(x).strip().upper()
        if x and x not in out:
            out.append(x)
    return out


def article_heads(raw: bytes) -> tuple:
    """ NNTP POST: (newsgroups list, distribution) of an article that passed RawLimits; never raises """
    try:
        from email.parser import BytesHeaderParser
        from email import policy
        head = BytesHeaderParser(policy=policy.default).parsebytes(raw)
        groups = [g.strip() for g in str(head.get('Newsgroups', '') or '').split(',') if g.strip()]
        return groups, str(head.get('Distribution', '') or '').strip()
    except Exception:     # noqa: BLE001 - an unreadable head: no group, refused by the caller
        return [], ''


REFS_MAX = 10                       # message-ids of In-Reply-To / References looked at (the direct parent first)
KEYWORDS_MAX = 20                   # words of a Keywords header looked at (PRIO 163)


def article_keywords(raw: bytes) -> list:
    """ NNTP POST into a theme group (PRIO 163): the words of the Keywords header in capitals (split at commas
        and blanks), at most KEYWORDS_MAX; never raises """
    try:
        from email.parser import BytesHeaderParser
        from email import policy
        head = BytesHeaderParser(policy=policy.default).parsebytes(raw)
        words = re.split(r'[\s,]+', str(head.get('Keywords', '') or '')[:400])
    except Exception:     # noqa: BLE001 - an unreadable head: no keyword
        return []
    out = []
    for word in words:
        word = word.strip().upper()
        if word and word not in out:
            out.append(word)
    return out[:KEYWORDS_MAX]


def article_refs(raw: bytes) -> list:
    """ NNTP POST (R74): the message-ids an article answers - In-Reply-To, then References from the last (the
        direct parent) back - at most REFS_MAX, each '<...>'; never raises """
    try:
        from email.parser import BytesHeaderParser
        from email import policy
        head = BytesHeaderParser(policy=policy.default).parsebytes(raw)
        ids = re.findall(r'<[^<>\s]{1,250}>', str(head.get('In-Reply-To', '') or ''))
        ids += reversed(re.findall(r'<[^<>\s]{1,250}>', str(head.get('References', '') or '')))
    except Exception:     # noqa: BLE001 - an unreadable head: no reference, the sysop list decides
        return []
    out = []
    for mid in ids:
        if mid not in out:
            out.append(mid)
    return out[:REFS_MAX]


def _encoding(get_user_db, call: str) -> str:
    """ the radio charset of the call (UserDB Encoding, as the webmail), cp437 if none or unknown """
    import codecs
    try:
        user_db = get_user_db()
        entry = user_db.get_entry(call, add_new=False) if user_db is not None else None
        return codecs.lookup(str(getattr(entry, 'Encoding', '') or FALLBACK_ENC)).name
    except Exception:     # noqa: BLE001 - LookupError or no UserDB: the default of the box
        return FALLBACK_ENC

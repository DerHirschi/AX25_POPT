"""
NNTP reader state machine without sockets (RFC 3977, RFC 4643 AUTHINFO USER/PASS, RFC 4642 STARTTLS;
doc/protokolle/bbs_nntp.md 3, 4, 5, 6). Tk-free. Read only (N164) unless the switch allow_post is on (R70, N176,
bbs_nntp.md 10, bbs_smtp.md 7): then POST takes a bulletin through mail_submit, the one acceptance of SMTP -
this module itself never writes to the BBS.

The byte side is nntp_conn.NntpConn (pop3_conn.Pop3Conn with this module as PROTO); handle() runs in the worker
thread of the server, one command of a session at a time, in order.

    reply = session.handle(line)        # line: bytes without CRLF
    reply.data, reply.close, reply.delay, reply.starttls
"""
import logging
import re
import threading
import time
from datetime import datetime, timezone

from bbs.mail_server import mail_auth
from bbs.mail_server import newsfeed as nf
from bbs.mail_server.maildrop import MaildropOff, dot_stuff
from bbs.mail_server.mail_submit import (RawLimits, Refused, article_heads, article_keywords, article_refs,
                                        parse_message)
from bbs.mail_server.mail_net import is_local, norm_ip
from bbs.mail_server.mail_tls import tls_context
from bbs.mail_server.pop3_session import GARBAGE_KIND, MAX_ERRORS, MAX_LOGIN_FAILS, PASS_DELAY, USER_RE, Reply
from cfg.log_helpers import log_throttled, mask_host, safe_text
from cfg.logger_config import logger

AUTHORIZATION, TRANSACTION, CLOSED = 'auth', 'reader', 'closed'
RENDER_WINDOW = 60.0
NUMBER_MAX = 10                     # digits of an article number (MSGID)

GREETING = b'201 PoPT NNTP ready, posting not permitted\r\n'
GREETING_POST = b'200 PoPT NNTP ready, posting allowed\r\n'
POST_LINE_MAX = 1000                # bytes incl. CRLF of an article line (RFC 5322 2.1.1); commands keep 512
E_POST_TLS = '440 posting only with TLS or from this computer'
REFUSED_TEXT_MAX = 200             # the text of a refusal in '441 posting failed: ...' (a line stays < 512)
E_POST_RIGHT = '440 posting not permitted for this call'
E_LOGIN = '481 authentication failed'
E_AUTH_FIRST = '480 authentication required'
E_ENCRYPT = '483 encryption required'
E_SEQUENCE = '482 authentication commands issued out of sequence'
E_UNAVAILABLE = '502 command unavailable'
E_UNKNOWN = '500 unknown command'
E_SYNTAX = '501 syntax error'
E_TEMP = '403 archive not available, try again later'
E_BUDGET = '403 temporarily unavailable, try again later'
E_CALL = '400 too many sessions for this call'
E_NO_GROUP = '411 no such newsgroup'
E_NO_CURRENT_GROUP = '412 no newsgroup selected'
E_NO_CURRENT = '420 no current article selected'
E_NO_NEXT = '421 no next article in this group'
E_NO_PREV = '422 no previous article in this group'
E_NO_NUMBER = '423 no article with that number'
E_NO_RANGE = '423 no articles in that range'
E_NO_MSGID = '430 no article with that message-id'
E_NO_POST = '440 posting not permitted'
E_NOT_OVER = '503 header not in the overview'
E_INTERNAL = '403 internal error, session closed'
E_SHUTDOWN = b'400 server shutting down\r\n'
E_REVOKED = b'400 access revoked\r\n'
E_LONG = b'501 line too long\r\n'
E_BUSY = b'400 too many connections\r\n'
E_TIMEOUT = b'400 timeout, closing connection\r\n'
E_TOO_LONG = b'400 session too long\r\n'          # SESSION_MAX (bbs_nntp.md 5); idle stays E_TIMEOUT

# answers that are no error of the client and reset nothing (spec 4, 5, 6.3; 280 K3)
NOT_COUNTED = (b'403', b'440')
FEED_COMMANDS = ('IHAVE', 'TAKETHIS', 'CHECK')
BEFORE_LOGIN = ('CAPABILITIES', 'MODE', 'STARTTLS', 'AUTHINFO', 'DATE', 'HELP', 'QUIT')
READER = ('LIST', 'GROUP', 'LISTGROUP', 'NEXT', 'LAST', 'ARTICLE', 'HEAD', 'BODY', 'STAT', 'OVER', 'XOVER', 'HDR',
          'XHDR', 'NEWGROUPS', 'NEWNEWS', 'POST')
NO_REPORT = ('shutdown', 'banned', 'revoked', 'foreign', 'call_busy')     # ends that say nothing (BBS-138)
HDR_FIELDS = {'subject': 'subject', 'from': 'from', 'date': 'date', 'message-id': 'message-id',
              'references': 'references', ':bytes': ':bytes', ':lines': ':lines', 'xref': 'xref',
              'bytes': ':bytes', 'lines': ':lines'}
HELP_TEXT = ('ARTICLE BODY HEAD STAT [n|<message-id>]', 'AUTHINFO USER name / AUTHINFO PASS password',
             'CAPABILITIES', 'DATE', 'GROUP group', 'HDR field [range|<message-id>]',
             'LAST', 'LIST [ACTIVE|NEWSGROUPS [wildmat]|OVERVIEW.FMT|HEADERS]', 'LISTGROUP [group [range]]',
             'MODE READER', 'NEWGROUPS yyyymmdd hhmmss [GMT]', 'NEXT', 'OVER [range|<message-id>]', 'QUIT',
             'STARTTLS')
RANGE_RE = re.compile(r'^(\d{1,10})(-(\d{0,10}))?\Z')
DATE_RE = re.compile(r'^(\d{6}|\d{8})\Z')
TIME_RE = re.compile(r'^\d{6}\Z')


def _line(text: str) -> bytes:
    return text.encode('ascii', 'replace') + b'\r\n'


def _reply(data, close=False, delay=0.0, starttls=False) -> Reply:
    return Reply(data if isinstance(data, bytes) else _line(data), close, delay, starttls)


def _block(first: str, lines) -> bytes:
    """ a multi-line answer: the first line, the dot-stuffed lines, '.' """
    body = ''.join(f'{line}\r\n' for line in lines).encode('utf-8', 'replace')
    return _line(first) + dot_stuff(body)


class SessionCounts:
    """ the logged-in sessions per call (max_conn_call, spec 3.2, 280 S5); shared by an old and a new server """

    def __init__(self):
        self._lock = threading.Lock()
        self._owners = {}

    def take(self, call: str, owner, limit: int) -> bool:
        with self._lock:
            owners = self._owners.setdefault(call, set())
            if owner not in owners and len(owners) >= max(1, int(limit)):
                return False
            owners.add(owner)
            return True

    def give(self, call: str, owner):
        with self._lock:
            owners = self._owners.get(call)
            if owners is not None:
                owners.discard(owner)
                if not owners:
                    del self._owners[call]

    def count(self, call: str) -> int:
        with self._lock:
            return len(self._owners.get(call, ()))


class NntpContext:
    """ what the sessions of one NNTP server share: the security binding, the login check, the news feed with
    its group cache, the config (read live), the sessions per call, the TLS context and the open connections """

    def __init__(self, sec, auth, feed, cfg: dict, counts=None, clock=time.time, submitter=None):
        self.sec = sec                          # mail_security.MailSecurity('nntp')
        self.auth = auth                        # mail_auth.MailAuth
        self.feed = feed                        # newsfeed.Newsfeed
        self.cfg = cfg
        self.clock = clock
        self.counts = counts if counts is not None else SessionCounts()
        self.submitter = submitter              # mail_submit.Submitter for POST (R70), None = POST never
        self.ssl, self.tls_reason = tls_context(str(cfg.get('tls_cert', '') or ''), str(cfg.get('tls_key', '') or ''))
        self.conns = set()                      # nntp_conn.NntpConn objects still open

    @property
    def tls_ready(self) -> bool:
        return self.ssl is not None

    def revoke(self, call: str) -> int:
        """ access off / password changed (POP3 6.16): the sessions of this base call end at once """
        call = mail_auth.base_call(call)
        hit = [c for c in list(self.conns) if call and c.session.call == call]
        for conn in hit:
            conn.revoke()
        return len(hit)


def parse_range(text: str):
    """ 'n', 'n-', 'n-m' -> (low, high or None); None for a wrong form """
    m = RANGE_RE.match(text or '')
    if not m:
        return None
    low = int(m.group(1))
    if m.group(2) is None:
        return low, low
    return low, int(m.group(3)) if m.group(3) else None


def parse_newgroups_time(date: str, clock: str, gmt: bool):
    """ NEWGROUPS yyyymmdd hhmmss [GMT] (RFC 3977 7.3; yymmdd: the century closest to now) -> aware datetime """
    if not DATE_RE.match(date or '') or not TIME_RE.match(clock or ''):
        return None
    if len(date) == 6:
        year = int(date[:2])
        now = datetime.now().year
        century = now - now % 100
        year += century if century + year <= now + 50 else century - 100
        date = f'{year:04d}{date[2:]}'
    try:
        when = datetime.strptime(date + clock, '%Y%m%d%H%M%S')
    except ValueError:
        return None
    return when.replace(tzinfo=timezone.utc) if gmt else when.astimezone()


class NntpSession:
    def __init__(self, ctx: NntpContext, ip: str):
        self.ctx = ctx
        self.ip = str(ip)
        self.state = AUTHORIZATION
        self.tls_active = False
        self.user = ''                  # base call of AUTHINFO USER
        self.user_seen = False          # a valid AUTHINFO USER came (BBS-138)
        self.login_fails = 0
        self.errors = 0
        self.logged_in = False
        self.call = ''
        self.fingerprint = ''
        self.reported = False
        self.group = None               # newsfeed.Group
        self.current = 0                # current article number (0 = none)
        self._rendered = None           # (number, data): the last rendered article (HEAD then BODY)
        self._budget = []               # [(time, bytes)] rendered in the last RENDER_WINDOW
        self.post = None                # mail_submit.RawLimits while an article of POST is read

    # ------------------------------------------------------------------ rules
    @property
    def feed(self):
        return self.ctx.feed

    @property
    def plain_ok(self) -> bool:
        """ AUTHINFO allowed on this connection (POP3 6.11) """
        return self.tls_active or is_local(self.ip) or bool(self.ctx.cfg.get('allow_plain'))

    @property
    def post_on(self) -> bool:
        """ the switch allow_post and an acceptance: POST is offered at all """
        return bool(self.ctx.cfg.get('allow_post')) and self.ctx.submitter is not None

    @property
    def post_ok(self) -> bool:
        """ bbs_nntp.md 10.1: only after the login and only with TLS or from a local address - the text goes on
            air under the call; allow_plain does not open POST """
        return self.post_on and self.state == TRANSACTION and (self.tls_active or is_local(self.ip))

    @property
    def line_max(self) -> int:
        """ the line limit of the connection: an article line may have 998 bytes, a command 510 """
        return POST_LINE_MAX if self.post is not None else 512

    def greeting(self) -> bytes:
        return GREETING_POST if self.post_on else GREETING

    def capabilities(self) -> bytes:
        lines = ['VERSION 2', 'READER', 'OVER MSGID', 'HDR', 'LIST ACTIVE NEWSGROUPS OVERVIEW.FMT HEADERS']
        if self.state == AUTHORIZATION:
            if self.ctx.tls_ready and not self.tls_active:
                lines.append('STARTTLS')
            if self.plain_ok:
                lines.append('AUTHINFO USER')
        elif self.post_ok:
            lines.append('POST')
        lines.append('IMPLEMENTATION PoPT')
        return _block('101 Capability list:', lines)

    def long_line(self) -> Reply:
        if self.post is not None:
            self.post.bad('long_line')      # the article is refused at its end, nothing answered now
            return _reply(b'')
        return _reply(E_LONG)

    # ------------------------------------------------------------------ entry
    def handle(self, line: bytes) -> Reply:
        try:
            if self.post is not None:
                return self._post_line(bytes(line))
            reply = self._handle(bytes(line))
        except Exception as ex:     # noqa: BLE001 - ends only this session (spec 5)
            log_throttled(logger, logging.ERROR, ('nntp_session', type(ex).__name__),
                          f'NNTP: session error ({type(ex).__name__}), session closed')
            self.end()
            return _reply(E_INTERNAL, close=True)
        code = reply.data[:3]
        if code in NOT_COUNTED or reply.close:
            return reply
        # 280 K3: before the login a good answer (CAPABILITIES, MODE READER, DATE, HELP, STARTTLS, 381) neither
        # counts nor resets; only the login resets (BBS-137)
        if code[:1] in (b'4', b'5'):
            self.errors += 1
            if self.errors >= MAX_ERRORS:
                self.end()
                return reply._replace(close=True)
        elif self.state == TRANSACTION and code[:1] in (b'2', b'3'):
            self.errors = 0                 # before the login only the login resets it (BBS-137)
        return reply

    def _handle(self, line: bytes):
        try:
            text = line.decode('ascii')
        except UnicodeDecodeError:
            text = None
        word, _sep, rest = line.partition(b' ')
        try:
            cmd = word.decode('ascii').upper()
        except UnicodeDecodeError:
            return _reply(E_SYNTAX)
        if cmd == 'AUTHINFO':
            return self._authinfo(rest)
        if text is None:
            return _reply(E_SYNTAX)
        args = text.split()[1:]
        if cmd in FEED_COMMANDS or (cmd == 'MODE' and [a.upper() for a in args] == ['STREAM']):
            return _reply(E_UNKNOWN)        # a feed bot, no reader: counted (6.3)
        if cmd == 'QUIT':
            self.end('quit')
            return _reply('205 bye', close=True)
        if cmd == 'CAPABILITIES':
            return _reply(self.capabilities())
        if cmd == 'MODE':
            if [a.upper() for a in args] != ['READER']:
                return _reply(E_SYNTAX)
            return _reply('200 posting allowed' if self.post_on else '201 posting not permitted')
        if cmd == 'DATE':
            if args:
                return _reply(E_SYNTAX)
            now = datetime.fromtimestamp(self.ctx.clock(), timezone.utc)
            return _reply(f"111 {now.strftime('%Y%m%d%H%M%S')}")
        if cmd == 'HELP':
            return _reply(_block('100 help text follows', HELP_TEXT))
        if cmd == 'STARTTLS':
            return self._starttls(args)
        if cmd not in READER:
            return _reply(E_UNKNOWN)
        if self.state != TRANSACTION:
            return _reply(E_AUTH_FIRST)
        if cmd == 'POST':
            return self._post_start(args)
        handler = getattr(self, '_r_' + cmd.lower(), None)
        if handler is None:
            return _reply(E_UNKNOWN)
        try:
            return handler(args)
        except MaildropOff:
            return _reply(E_TEMP)           # DB off: no error of the client (spec 5)

    # ------------------------------------------------------------------ before the login
    def _starttls(self, args) -> Reply:
        if args:
            return _reply(E_SYNTAX)
        if self.state != AUTHORIZATION or self.tls_active or not self.ctx.tls_ready or self.user:
            return _reply(E_UNAVAILABLE)
        return _reply('382 continue with TLS negotiation', starttls=True)

    def tls_started(self):
        """ after the handshake: NOT AUTHENTICATED again from the start (RFC 4642) """
        self.tls_active = True
        self.user = ''
        self.post = None

    # ------------------------------------------------------------------ POST (R70, bbs_nntp.md 10)
    @property
    def _flag(self) -> str:
        """ LIST ACTIVE status: y while this session may post """
        return 'y' if self.post_ok else 'n'

    def _post_start(self, args) -> Reply:
        if args:
            return _reply(E_SYNTAX)
        if not self.post_on:
            return _reply(E_NO_POST)
        if not (self.tls_active or is_local(self.ip)):
            return _reply(E_POST_TLS)
        if not self.ctx.submitter.may(self.call, 'B'):
            self.ctx.sec.report(self.ip, 'cmd_denied', reason='right', call=self.call)
            return _reply(E_POST_RIGHT)
        self.post = RawLimits(int(self.ctx.cfg.get('max_size', 2 * 1024 * 1024)))
        return _reply('340 send article to be posted, end with <CR-LF>.<CR-LF>')

    def _post_line(self, line: bytes) -> Reply:
        """ one line of the article (the connection took the line end); '.' alone ends it """
        if line == b'.':
            return self._post_end()
        if b'\r' in line:
            self.post.bad('bare_cr')
        self.post.add(line[1:] if line.startswith(b'.') else line)
        return _reply(b'')

    def _post_end(self) -> Reply:
        raw, self.post = self.post, None
        if raw.problem:
            log_throttled(logger, logging.INFO, ('nntp_post_raw', raw.problem),
                          f'NNTP: article of {self.call} refused ({raw.problem})')
            return _reply('441 posting failed: article too big' if raw.problem == 'size'
                          else '441 posting failed: article not readable')
        data = raw.data()
        groups, dist = article_heads(data)
        grp = self.feed.group(groups[0]) if len(groups) == 1 else None
        if grp is None:
            # bbs_nntp.md 10.2: exactly one offered group, no crosspost, no new group
            self.ctx.sec.report(self.ip, 'cmd_denied', reason='group', call=self.call)
            return _reply('441 posting failed: exactly one offered newsgroup needed')
        rubric = grp.rubric
        if grp.theme:
            rubric, why = self._post_rubric(grp, data)
            if not rubric:
                logger.info(f'NNTP: POST of {self.call} to {grp.name} refused ({why})')
                return _reply(f'441 posting failed: {safe_text(why, REFUSED_TEXT_MAX)}')
        sub = self.ctx.submitter
        if not dist:
            dist = self._reply_dist(data)       # R74: a reply goes into the distributor of the article it answers
        try:
            entry = sub.bulletin(self.call, rubric, dist)
            subject, text = parse_message(data)
            if self.feed.assignment() is not None and self.feed.subject_rubric:
                subject = nf.strip_subject(subject, rubric)
            stored, _failed = sub.store(self.call, [entry], subject, text)
        except Refused as ref:
            logger.info(f'NNTP: POST of {self.call} to {grp.name} refused ({ref.status})')
            if ref.event:
                self.ctx.sec.report(self.ip, 'cmd_denied', reason=ref.event, call=self.call)
            return _reply(f'441 posting failed: {safe_text(ref.text, REFUSED_TEXT_MAX)}')
        self.ctx.sec.audit('post', call=self.call, ip=self.ip, group=grp.name, to=entry.text, size=raw.size,
                           stored=stored)
        if not stored:
            return _reply('441 posting failed: refused by the box')
        return _reply('240 article received')          # in the group once the box stored it (group cache 60 s)

    def _post_rubric(self, grp, data: bytes) -> tuple:
        """ PRIO 163 (bbs_nntp.md 10.2): the rubric of a POST into a theme group -> (rubric, '') or ('', why):
            1. the one word of Keywords that is a rubric of this group, 2. the rubric of the answered article if it
            is in this group, 3. the rubric of the theme if it has exactly ONE exact rubric (SECURITY>BBS-101 KANN:
            a bulletin in a wrong rubric goes to every partner). Never a hidden rubric (MUSS 2). """
        assign = self.feed.assignment()
        if assign is None or not assign.theme(grp.theme):
            return '', 'the themes of the box changed, select the group again'

        def mine(rubric) -> bool:
            return nf.rubric_ok(rubric) and not self.feed.hidden(rubric) and assign.theme_of(rubric) == grp.theme
        words = [w for w in article_keywords(data) if mine(w)]
        if len(words) == 1:
            return words[0], ''
        if len(words) > 1:
            return '', f"more than one rubric of {grp.name} in Keywords ({' '.join(words[:5])})"
        for mid in article_refs(data):
            bid = nf.parse_msgid(mid, self.feed.own_call)
            if not bid:
                continue
            try:
                rubric = self.feed.rubric_of(bid)
            except MaildropOff:
                break
            if rubric and mine(rubric):
                return rubric, ''
        exact = [r for r in assign.exact_rubrics(grp.theme) if mine(r)]
        if len(exact) == 1:
            return exact[0], ''
        shown = ' '.join(sorted(grp.rubric)[:8]) + (' ...' if len(grp.rubric) > 8 else '')
        return '', f'no rubric: name one in a Keywords header (Keywords: <RUBRIC>), here: {shown}'

    def _reply_dist(self, data: bytes) -> str:
        """ R74 (bbs_nntp.md 10.2): without a Distribution header the distributor of the first answered article
            of the own box (In-Reply-To, References from the last back), '' if none - then the sysop list """
        for mid in article_refs(data):
            bid = nf.parse_msgid(mid, self.feed.own_call)
            if bid:
                try:
                    dist = self.feed.dist_of(bid)
                except MaildropOff:
                    return ''
                if dist:
                    return dist
        return ''

    def _authinfo(self, rest: bytes) -> Reply:
        sub, _sep, value = rest.partition(b' ')
        try:
            sub = sub.decode('ascii').upper()
        except UnicodeDecodeError:
            return _reply(E_SYNTAX)
        if sub not in ('USER', 'PASS'):
            return _reply(E_SYNTAX)
        if self.state != AUTHORIZATION:
            return _reply(E_UNAVAILABLE)
        if not self.plain_ok:
            return _reply(E_ENCRYPT)
        if sub == 'USER':
            return self._user(value)
        return self._pass(value)

    def _user(self, value: bytes) -> Reply:
        try:
            text = value.decode('ascii').strip()
        except UnicodeDecodeError:
            text = ''
        if USER_RE.match(text):
            self.user = mail_auth.base_call(text)
            self.user_seen = True
        else:
            self.user = '?'
            if not self.reported:           # one report per connection
                self.reported = True
                self.ctx.sec.report(self.ip, GARBAGE_KIND, reason='bad_user')
        return _reply('381 password required')      # always: no user enumeration

    def _pass(self, value: bytes) -> Reply:
        if not self.user:
            return _reply(E_SEQUENCE)
        call, self.user = self.user, ''
        try:
            password = value.decode('utf-8')
        except UnicodeDecodeError:
            password = None
        return self._login(call, password)._replace(delay=PASS_DELAY)

    def _fail(self, call: str, reason: str, count=True) -> Reply:
        self.login_fails += 1
        logger.info(f"NNTP: login {call if call != '?' else '-'} from {mask_host(norm_ip(self.ip))} refused")
        if count:
            self.ctx.sec.login_fail(self.ip, call if call != '?' else '', reason, attempt=self.login_fails)
        if self.login_fails >= MAX_LOGIN_FAILS:
            self.end()
            return _reply(E_LOGIN, close=True)
        return _reply(E_LOGIN)

    def _login(self, call: str, password) -> Reply:
        sec = self.ctx.sec
        wait = sec.login_wait(self.ip, '' if call == '?' else call)
        if not isinstance(wait, float) or wait > 0:
            return self._fail(call, 'wait', count=False)
        if call == '?' or password is None:
            mail_auth.dummy_verify(password or '')
            return self._fail(call, mail_auth.R_UNKNOWN if call == '?' else mail_auth.R_PASSWORD)
        ok, reason = self.ctx.auth.check(call, password)
        if not ok:
            return self._fail(call, reason)
        sec.login_ok(self.ip, call)
        if not self.ctx.counts.take(call, self, int(self.ctx.cfg.get('max_conn_call', 3))):
            self.end('call_busy')           # the password was right: no login_fail, no scanner report
            return _reply(E_CALL, close=True)
        logger.info(f'NNTP: login {call} from {mask_host(norm_ip(self.ip))} ok')
        self.call, self.state, self.logged_in = call, TRANSACTION, True
        self.errors = 0
        self.fingerprint = self.ctx.auth.fingerprint(call)
        return _reply('281 authentication accepted')

    # ------------------------------------------------------------------ groups
    def _wild(self, args, index=1):
        """ the wildmat argument or '' (all); None for a wrong one """
        if len(args) <= index:
            return ''
        if len(args) > index + 1 or not nf.wildmat_ok(args[index]):
            return None
        return args[index]

    def _groups(self, pattern: str) -> list:
        groups = self.feed.groups()
        return [g for g in groups if nf.wildmat(pattern, g.name)] if pattern else groups

    def _r_list(self, args) -> Reply:
        what = args[0].upper() if args else 'ACTIVE'
        if what == 'ACTIVE':
            pattern = self._wild(args)
            if pattern is None:
                return _reply(E_SYNTAX)
            return _reply(_block('215 list of newsgroups follows',
                                 [f'{g.name} {g.high} {g.low} {self._flag}' for g in self._groups(pattern)]))
        if what == 'NEWSGROUPS':
            pattern = self._wild(args)
            if pattern is None:
                return _reply(E_SYNTAX)
            return _reply(_block('215 descriptions follow',
                                 [f'{g.name}\t{self.feed.description(g)}' for g in self._groups(pattern)]))
        if what == 'OVERVIEW.FMT' and len(args) == 1:
            return _reply(_block('215 order of fields in overview database', nf.OVERVIEW_FMT))
        if what == 'HEADERS' and len(args) <= 2:
            return _reply(_block('215 headers and metadata items supported',
                                 ['Subject', 'From', 'Date', 'Message-ID', 'References', 'Xref', ':bytes', ':lines']))
        return _reply(E_SYNTAX)

    def _r_newgroups(self, args) -> Reply:
        gmt = len(args) == 3 and args[2].upper() == 'GMT'
        since = parse_newgroups_time(args[0], args[1], gmt) if len(args) in (2, 3) and (len(args) == 2 or gmt) \
            else None
        if since is None:
            return _reply(E_SYNTAX)
        return _reply(_block('231 list of new newsgroups follows',
                             [f'{g.name} {g.high} {g.low} {self._flag}' for g in self.feed.newgroups(since)]))

    def _select(self, name: str):
        grp = self.feed.group(name)
        if grp is None:
            return None, None
        count, low, high = self.feed.stat(grp)
        self.group, self.current = grp, (low if count else 0)
        return grp, (count, low, high)

    def _r_group(self, args) -> Reply:
        if len(args) != 1:
            return _reply(E_SYNTAX)
        grp, stat = self._select(args[0])
        if grp is None:
            return _reply(E_NO_GROUP)
        return _reply(f'211 {stat[0]} {stat[1]} {stat[2]} {grp.name}')

    def _r_listgroup(self, args) -> Reply:
        if len(args) > 2:
            return _reply(E_SYNTAX)
        if args:
            grp, stat = self._select(args[0])
            if grp is None:
                return _reply(E_NO_GROUP)
        elif self.group is None:
            return self._no_group()
        else:
            grp, stat = self.group, self.feed.stat(self.group)
        low, high = 0, None
        if len(args) == 2:
            rng = parse_range(args[1])
            if rng is None:
                return _reply(E_SYNTAX)
            low, high = rng
        numbers = self.feed.numbers(grp, low, high, self._max_over())
        return _reply(_block(f'211 {stat[0]} {stat[1]} {stat[2]} {grp.name} list follows',
                             [str(n) for n in numbers]))

    def _r_next(self, args) -> Reply:
        return self._step(args, True)

    def _r_last(self, args) -> Reply:
        return self._step(args, False)

    def _step(self, args, forward: bool) -> Reply:
        if args:
            return _reply(E_SYNTAX)
        if self.group is None:
            return self._no_group()
        if not self.current:
            return _reply(E_NO_CURRENT)
        number = self.feed.step(self.group, self.current, forward)
        if not number:
            return _reply(E_NO_NEXT if forward else E_NO_PREV)
        found = self.feed.over(self.group, number, number, 1)
        if not found:
            return _reply(E_NO_NEXT if forward else E_NO_PREV)
        self.current = number
        return _reply(f"223 {number} {found[0][1]['message-id']} retrieved")

    # ------------------------------------------------------------------ articles
    def _max_over(self) -> int:
        return int(self.ctx.cfg.get('max_over', 1000))

    def _target(self, args):
        """ -> ('msgid', bid) | ('number', n) | ('current', n) or a Reply for an error """
        if len(args) > 1:
            return _reply(E_SYNTAX)
        if args and args[0].startswith('<'):
            bid = nf.parse_msgid(args[0], self.feed.own_call)
            if bid is None:
                return _reply(E_SYNTAX)
            return 'msgid', bid
        if self.group is None:
            return self._no_group()
        if args:
            if not args[0].isdigit() or len(args[0]) > NUMBER_MAX:
                return _reply(E_SYNTAX)
            return 'number', int(args[0])
        if not self.current:
            return _reply(E_NO_CURRENT)
        return 'current', self.current

    def _no_group(self) -> Reply:
        """ 412, or 403 while the DB is off (spec 5: every group/article command; the cached list is no read) """
        self.feed.groups()                  # raises MaildropOff -> 403
        return _reply(E_NO_CURRENT_GROUP)

    def _r_stat(self, args) -> Reply:
        target = self._target(args)
        if isinstance(target, Reply):
            return target
        kind, value = target
        if kind == 'msgid':
            found = self.feed.over_bid(value) if value else None
            if found is None:
                return _reply(E_NO_MSGID)
            return _reply(f"223 {self._shown(found[0], found[1]['xref'])} {found[1]['message-id']}")
        found = self.feed.over(self.group, value, value, 1)
        if not found:
            return _reply(E_NO_NUMBER)
        self.current = value
        return _reply(f"223 {value} {found[0][1]['message-id']}")

    def _shown(self, number: int, xref: str) -> int:
        """ RFC 3977 6.2.1: by message-id the number only if the article is in the current group """
        return number if self.group is not None and xref.endswith(f' {self.group.name}:{number}') else 0

    def _r_article(self, args) -> Reply:
        return self._article(args, '220', 'all')

    def _r_head(self, args) -> Reply:
        return self._article(args, '221', 'head')

    def _r_body(self, args) -> Reply:
        return self._article(args, '222', 'body')

    def _article(self, args, code: str, part: str) -> Reply:
        target = self._target(args)
        if isinstance(target, Reply):
            return target
        kind, value = target
        cached = self._rendered
        if kind != 'msgid' and cached is not None and cached[0] == value:
            number, name, data = cached
        else:
            if not self._budget_left():
                return _reply(E_BUDGET)
            if kind == 'msgid':
                found = self.feed.article_by_bid(value) if value else None
            else:
                found = self.feed.article(value, self.group)
            if found is None:
                return _reply(E_NO_MSGID if kind == 'msgid' else E_NO_NUMBER)
            number, name, data = found
            self._rendered = found
            self._budget.append((self.ctx.clock(), len(data)))
        if kind != 'msgid':
            self.current = number
        msgid = self._msgid_of(data)
        shown = number if kind != 'msgid' else self._shown(number, f' {name}:{number}')
        head, sep, body = data.partition(b'\r\n\r\n')
        if part == 'head':
            data = head + b'\r\n'
        elif part == 'body':
            data = body if sep else b''
        return _reply(_line(f'{code} {shown} {msgid}') + dot_stuff(data))

    @staticmethod
    def _msgid_of(data: bytes) -> str:
        for line in data.split(b'\r\n\r\n', 1)[0].split(b'\r\n'):
            if line[:12].lower() == b'message-id: ':
                return line[12:].decode('ascii', 'replace')
        return '<0@invalid>'

    def _budget_left(self) -> bool:
        now = self.ctx.clock()
        self._budget = [(t, n) for t, n in self._budget if now - t < RENDER_WINDOW]
        return sum(n for _t, n in self._budget) < int(self.ctx.cfg.get('render_budget', 32 * 1024 * 1024))

    # ------------------------------------------------------------------ overview
    def _overview(self, args):
        """ -> [(shown number, fields)] or a Reply """
        if len(args) > 1:
            return _reply(E_SYNTAX)
        if args and args[0].startswith('<'):
            bid = nf.parse_msgid(args[0], self.feed.own_call)
            if bid is None:
                return _reply(E_SYNTAX)
            found = self.feed.over_bid(bid) if bid else None
            if found is None:
                return _reply(E_NO_MSGID)
            return [(self._shown(found[0], found[1]['xref']), found[1])]
        if self.group is None:
            return self._no_group()
        if args:
            rng = parse_range(args[0])
            if rng is None:
                return _reply(E_SYNTAX)
            low, high = rng
        elif not self.current:
            return _reply(E_NO_CURRENT)
        else:
            low = high = self.current
        rows = self.feed.over(self.group, low, high, self._max_over())
        if not rows:
            return _reply(E_NO_RANGE if args else E_NO_CURRENT)
        return rows

    def _r_over(self, args) -> Reply:
        rows = self._overview(args)
        if isinstance(rows, Reply):
            return rows
        # RFC 3977 8.3.2: a field after the seven fixed ones ('Xref:full') carries its name
        lines = ['\t'.join([str(n)] + [f[key] for key in nf.OVER_FIELDS[:7]] + [f"Xref: {f['xref']}"])
                 for n, f in rows]
        return _reply(_block('224 overview information follows', lines))

    _r_xover = _r_over

    def _r_hdr(self, args) -> Reply:
        if not args or len(args) > 2:
            return _reply(E_SYNTAX)
        key = HDR_FIELDS.get(args[0].lower())
        if key is None:
            return _reply(E_NOT_OVER)       # never rendered for HDR (280 N2)
        rows = self._overview(args[1:])
        if isinstance(rows, Reply):
            return rows
        return _reply(_block('225 headers follow', [f'{n} {f[key]}' for n, f in rows]))

    def _r_xhdr(self, args) -> Reply:
        """ XHDR (RFC 2980 2.6, used by nntplib, slrn, tin): HDR with the answer code 221 of RFC 2980 """
        reply = self._r_hdr(args)
        if reply.data.startswith(b'225 '):
            return reply._replace(data=b'221' + reply.data[3:])
        return reply

    def _r_newnews(self, args) -> Reply:
        return _reply(E_UNAVAILABLE)

    # ------------------------------------------------------------------ end
    def end(self, reason: str = ''):
        """ the session is over (any way). Scanner reports by BBS-138, once per connection, never for an end by
        the server itself (NO_REPORT) or after a login """
        if self.state == CLOSED:
            return
        if self.call:
            self.ctx.counts.give(self.call, self)
        if not self.logged_in and not self.reported and reason not in NO_REPORT:
            self.reported = True
            if self.user_seen:
                self.ctx.sec.report(self.ip, GARBAGE_KIND, reason='no_pass')
            else:
                self.ctx.sec.report(self.ip, 'tcp_connect', reason='no_login')
        self.state = CLOSED
        self._rendered = None


Session = NntpSession      # the session class of this protocol (nntp_conn.NntpConn.PROTO)

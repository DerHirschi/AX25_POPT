"""
One FTP control connection (PRIO 145, ftp_ipoax25.md §3, §4, §6): the command state machine, no sockets.

    s = FtpSession(ctx, peer_ip)
    s.greeting() -> '220 ...'
    s.handle(line) -> [reply lines]; s.transfer is then a Transfer the server runs on the data connection,
                      and s.finish(ok, sent, error) gives the closing reply. s.delay: seconds the server waits
                      before it sends the replies (a refused login), s.closing: close after the replies.

ctx (the server, or a test double):
    cfg() -> ft_cfg            auth -> CodeAuth          budget -> ftp_limits.Budget
    view(call) -> FtpView      passive(session) -> (port, '') / (0, reason)   kernel_ip -> str
    audit(action, call, **detail)    login_failed(call, reason)    open_upload(session, name) -> (rx, reason)
    discard_upload(call, name) -> (ok, reason)

Before the login only USER, PASS, QUIT, NOOP, SYST, FEAT, OPTS, HELP. Anonymous (USER anonymous / ftp) only with
ft_cfg ftp_anon_enabled; its PASS text is ignored and never kept. No PORT / EPRT (RFC 2577): passive only.
"""
import time

from ax25.ax25_ft.ftp import ftp_auth, ftp_view
from ax25.ax25_ft.share_area import MAX_ENTRIES

ANON_USERS = ('anonymous', 'ftp')
LOGIN_DELAY_S = 1.0
LIST_MAX = MAX_ENTRIES          # the area cuts there already

FEATURES = ('EPSV', 'PASV', 'SIZE', 'MDTM', 'REST STREAM', 'MLSD', 'UTF8')
BEFORE_LOGIN = frozenset(('USER', 'PASS', 'QUIT', 'NOOP', 'SYST', 'FEAT', 'OPTS', 'HELP'))
REFUSED = frozenset(('PORT', 'EPRT', 'SITE', 'MKD', 'XMKD', 'RMD', 'XRMD', 'RNFR', 'RNTO', 'APPE', 'STOU', 'ACCT',
                     'SMNT', 'REIN', 'ALLO'))
NONCE_S = 120.0                 # a challenge is good this long
BUDGET_MIN = 1024               # a transfer starts only with at least this much budget left
GREETING = ('220 PoPT FTP: no encryption, everything is readable on radio; PRIVAT means only for your call, '
            'not confidential. Password field: one-time code. Server time {utc}.')
DELE_MAX = 20                   # F6: DELE per session
R_530 = '530 Login incorrect.'


class Transfer:
    """ what the server does on the data connection """

    def __init__(self, kind: str, **kw):
        self.kind = kind            # 'retr' | 'list' | 'stor'
        self.located = kw.get('located')
        self.offset = int(kw.get('offset', 0))
        self.size = int(kw.get('size', 0))
        self.limit = int(kw.get('limit', 0))     # bytes this transfer may move (the budget); 0 = the whole
        self.reserved = int(kw.get('reserved', 0))   # booked at the start, the rest goes back in finish()
        self.data = kw.get('data', b'')
        self.rx = kw.get('rx')
        self.name = kw.get('name', '')


_MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def _month_day_time(ts: float) -> str:
    """ the ls -l time in UTC with English month names: neither the zone nor the locale of the station goes out """
    t = time.gmtime(ts or 0)
    month = _MONTHS[t.tm_mon - 1]
    if abs(time.time() - (ts or 0)) > 180 * 86400:
        return f'{month} {t.tm_mday:02d}  {t.tm_year}'
    return f'{month} {t.tm_mday:02d} {t.tm_hour:02d}:{t.tm_min:02d}'


def list_line(e) -> str:
    mode = 'drwxr-xr-x' if e.is_dir else '-r--r--r--'
    return f'{mode} 1 popt popt {int(e.size or 0):>10} {_month_day_time(e.mtime)} {e.name}'


def mlsd_line(e) -> str:
    when = time.strftime('%Y%m%d%H%M%S', time.gmtime(e.mtime or 0))
    kind = 'dir' if e.is_dir else 'file'
    return f'type={kind};size={int(e.size or 0)};modify={when}; {e.name}'


def _list_arg(arg: str) -> str:
    """ LIST -la dir: the options of ls are not ours """
    words = [w for w in str(arg or '').split(' ') if w]
    while words and words[0].startswith('-'):
        words.pop(0)
    return ' '.join(words)


class FtpSession:
    def __init__(self, ctx, peer_ip: str):
        self.ctx = ctx
        self.peer_ip = str(peer_ip)
        self.user = ''              # name given with USER
        self.call = ''              # logged-in base call ('' and anonymous False: not logged in)
        self.anonymous = False
        self.view = None
        self.nonce, self.nonce_t = '', 0.0
        self.epsv_all = False
        self.deleted = 0
        self.rest = 0
        self.passive_port = 0
        self.data_conn = None           # GCV-116: the accepted data connection for rule 4 (ip_servers.DataConn)
        self.transfer = None
        self.delay = 0.0
        self.closing = False
        self.binary = True
        self.data_refused = False   # the server: a foreign data connection stopped the transfer

    # ------------------------------------------------------------- state
    @property
    def logged_in(self) -> bool:
        return bool(self.call) or self.anonymous

    @property
    def who(self) -> str:
        return 'anonymous' if self.anonymous else self.call

    def greeting(self) -> str:
        """ F7: the server time in UTC, so a user sees a wrong clock (codes need it) """
        return GREETING.format(utc=time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime()))

    # ------------------------------------------------------------- dispatch
    def handle(self, line: str) -> list:
        self.transfer, self.delay = None, 0.0
        text = str(line or '').rstrip('\r\n')
        cmd, _sp, arg = text.partition(' ')
        cmd = cmd.upper()
        if cmd not in ('REST', 'RETR', 'STOR'):
            self.rest = 0           # REST holds only for the next RETR / STOR (RFC 3659 5.)
        if not cmd:
            return ['500 Empty command.']
        if cmd in REFUSED:
            return ['502 Command not implemented.' if cmd not in ('PORT', 'EPRT')
                    else '502 Only passive mode (EPSV, PASV) over radio.']
        if not self.logged_in and cmd not in BEFORE_LOGIN:
            return ['530 Please log in with USER and PASS.']
        if self.logged_in:
            # a switch turned off during the session holds at once (the session may run for hours on radio)
            cfg = self.ctx.cfg()
            if not cfg.get('share_enabled') or (self.anonymous and not cfg.get('ftp_anon_enabled')):
                self.closing = True
                return ['421 File area switched off, closing.']
            self.view.set_cfg(cfg)
        fnc = getattr(self, '_c_' + cmd, None)
        if fnc is None:
            return ['502 Command not implemented.']
        return fnc(arg)

    # ------------------------------------------------------------- login
    def _c_USER(self, arg):
        if self.logged_in:
            return ['503 Already logged in.']
        self.user = arg.strip()
        if self.user.lower() in ANON_USERS:
            self.nonce = ''
            return ['331 Anonymous: any password.']
        # F2: the PoPT client answers the challenge, a foreign client reads over it and sends a code
        self.nonce, self.nonce_t = ftp_auth.new_nonce(), time.monotonic()
        if self.ctx.cfg().get('ftp_plain_enabled'):
            return ['331 One-time code, or the telnet password - which goes over radio in plain text. '
                    f'{ftp_auth.H1} {self.nonce}']
        return [f'331 Code from your authenticator app, NOT your password. {ftp_auth.H1} {self.nonce}']

    def _c_PASS(self, arg):
        if self.logged_in:
            return ['503 Already logged in.']
        if not self.user:
            return ['503 USER first.']
        cfg = self.ctx.cfg()
        user, self.user = self.user, ''
        if not cfg.get('share_enabled'):
            return self._refused(user, 'share_off')
        if user.lower() in ANON_USERS:
            if not cfg.get('ftp_anon_enabled'):
                return self._refused('anonymous', 'anon_off')
            self.anonymous = True       # the PASS text (often an e-mail address) is dropped here
            self.view = self.ctx.view('')
            self.ctx.audit('login', 'anonymous')
            return ['230 Anonymous: the file area, read only.']
        nonce, self.nonce = self.nonce, ''          # one PASS per challenge
        if arg.strip().startswith(ftp_auth.H1_PREFIX):
            if time.monotonic() - self.nonce_t > NONCE_S:
                nonce = ''
            method = 'h1'
            call, reason = self.ctx.auth.check_h1(user, nonce, arg, self.peer_ip,
                                                 getattr(self.ctx, 'local_ip', '') or '')
        elif not cfg.get('ftp_plain_enabled'):
            method = 'code'
            call, reason = self.ctx.auth.check(user, arg, self.peer_ip)
        elif ftp_auth.is_code_form(arg):
            # F1: six digits are a code first; a telnet password of six digits is still taken (counted once)
            method = 'code'
            call, reason = self.ctx.auth.check(user, arg, self.peer_ip)
            if not call and reason in (ftp_auth.R_CODE, ftp_auth.R_SECRET, ftp_auth.R_REUSE):
                method = 'plain'
                call, reason = self.ctx.auth.check_plain(user, arg, self.peer_ip, count_fail=False)
        else:
            method = 'plain'
            call, reason = self.ctx.auth.check_plain(user, arg, self.peer_ip)
        if not call:
            self.ctx.login_failed(user, reason)
            return self._refused(user, reason)
        self.call = call
        self.view = self.ctx.view(call)
        self.ctx.audit('login', call, method=method)       # F1: a plain password login stands out in the audit
        return [f'230 Logged in as {call}.']

    def _refused(self, user, reason):
        self.ctx.audit('login_refused', str(user)[:12], reason=reason)
        self.delay = LOGIN_DELAY_S
        return [R_530]

    # ------------------------------------------------------------- simple
    def _c_QUIT(self, _arg):
        self.closing = True
        return ['221 73.']

    def _c_NOOP(self, _arg):
        return ['200 OK.']

    def _c_SYST(self, _arg):
        return ['215 UNIX Type: L8']

    def _c_FEAT(self, _arg):
        return ['211-Features:'] + [' ' + f for f in FEATURES] + ['211 End']

    def _c_OPTS(self, arg):
        if arg.strip().upper() in ('UTF8 ON', 'UTF8'):
            return ['200 UTF8 on.']
        return ['501 Option not known.']

    def _c_HELP(self, _arg):
        if not self.logged_in:
            return ['214-Commands before the login: USER PASS QUIT NOOP SYST FEAT OPTS HELP',
                    '214 Password field: a one-time code from your authenticator app, never your password.']
        return ['214-Commands: USER PASS QUIT NOOP SYST FEAT OPTS PWD CWD CDUP TYPE MODE STRU EPSV PASV',
                '214-LIST NLST MLSD SIZE MDTM REST RETR STOR DELE ABOR STAT HELP',
                '214 Passive only. Password: one-time code.']

    def _c_TYPE(self, arg):
        kind = arg.strip().upper()
        if kind in ('I', 'L 8'):
            self.binary = True
            return ['200 Binary.']
        if kind in ('A', 'A N'):
            self.binary = False
            return ['200 ASCII (files are sent as they are).']
        return ['504 Type not supported.']

    def _c_MODE(self, arg):
        return ['200 Stream.'] if arg.strip().upper() == 'S' else ['504 Only stream mode.']

    def _c_STRU(self, arg):
        return ['200 File.'] if arg.strip().upper() == 'F' else ['504 Only file structure.']

    def _c_STAT(self, _arg):
        return ['211 PoPT FTP: ' + (f'logged in as {self.who}' if self.logged_in else 'not logged in')]

    def _c_ABOR(self, _arg):
        return ['226 Nothing to abort.']

    # ------------------------------------------------------------- tree
    def _c_PWD(self, _arg):
        return [f'257 "{self.view.pwd()}" is the current directory.']

    _c_XPWD = _c_PWD

    def _c_CWD(self, arg):
        self.view.refresh()
        if self.view.cwd(arg.strip() or '/'):
            if self.view.pwd().startswith('/' + ftp_view.share_private.PRIVATE_DIR):
                # F8 (PLAN-PROTOKOLL): private is not confidential - every byte on air can be read
                return ['250-Private means: not in the lists of others. Not confidential: radio is open.',
                        f'250 "{self.view.pwd()}".']
            return [f'250 "{self.view.pwd()}".']
        return ['550 No such directory.']

    _c_XCWD = _c_CWD

    def _c_CDUP(self, _arg):
        return self._c_CWD('..')

    _c_XCUP = _c_CDUP

    def _c_SIZE(self, arg):
        found = self.view.file(arg.strip())
        return [f'213 {found.entry.size}'] if found is not None else ['550 No such file.']

    def _c_MDTM(self, arg):
        found = self.view.file(arg.strip())
        if found is None:
            return ['550 No such file.']
        return ['213 ' + time.strftime('%Y%m%d%H%M%S', time.gmtime(found.entry.mtime or 0))]

    def _c_REST(self, arg):
        try:
            value = int(arg.strip())
        except ValueError:
            return ['501 REST needs a byte position.']
        if value < 0:
            return ['501 REST needs a byte position.']
        self.rest = value
        return [f'350 Restarting at {value}.']

    # ------------------------------------------------------------- data
    def _c_EPSV(self, arg):
        if arg.strip().upper() == 'ALL':
            self.epsv_all = True        # RFC 2428 4: from now on only EPSV
            return ['200 EPSV ALL.']
        if arg.strip() and arg.strip() != '1':
            return ['522 Only IPv4 (1).']
        port, reason = self.ctx.passive(self)
        if not port:
            return [f'425 No data port free ({reason}).']
        self.passive_port = port
        return [f'229 Entering Extended Passive Mode (|||{port}|)']

    def _c_PASV(self, _arg):
        if self.epsv_all:
            return ['503 EPSV ALL was sent: only EPSV.']
        port, reason = self.ctx.passive(self)
        if not port:
            return [f'425 No data port free ({reason}).']
        self.passive_port = port
        ip = str(getattr(self.ctx, 'local_ip', '') or self.ctx.kernel_ip).replace('.', ',')   # the address reached
        return [f'227 Entering Passive Mode ({ip},{port >> 8},{port & 255}).']

    def _need_passive(self):
        if not self.passive_port:
            return ['425 Use EPSV or PASV first.']
        return None

    def _listing(self, arg, form):
        refused = self._need_passive()
        if refused:
            return refused
        self.view.refresh()
        entries = self.view.listing(_list_arg(arg))
        if entries is None:
            return ['550 No such directory.']
        lines = [form(e) for e in entries[:LIST_MAX]]
        data = ''.join(line + '\r\n' for line in lines).encode('utf-8', 'replace')
        self.transfer = Transfer('list', data=data, size=len(data))
        return [f'150 Listing ({len(lines)}).']

    def _c_LIST(self, arg):
        return self._listing(arg, list_line)

    def _c_NLST(self, arg):
        return self._listing(arg, lambda e: e.name)

    def _c_MLSD(self, arg):
        return self._listing(arg, mlsd_line)

    def _c_RETR(self, arg):
        offset, self.rest = self.rest, 0
        refused = self._need_passive()
        if refused:
            return refused
        found = self.view.file(arg.strip())
        if found is None:
            return ['550 No such file.']
        cfg = self.ctx.cfg()
        size = int(found.entry.size or 0)
        max_kb = int(cfg.get('share_max_file_kb', 0) or 0)
        if max_kb and size > max_kb * 1024:
            return [f'552 File too large (limit {max_kb} KB).']
        if offset > size:
            return ['554 REST beyond the end of the file.']
        need = size - offset
        room = self.ctx.budget.room(cfg, self.call)
        if need and room < min(need, BUDGET_MIN):
            self.ctx.audit('budget', self.who, need=need, room=room)
            return [f'450 Budget for this hour used up ({room // 1024} KB left), try again later.']
        key = self.call or f'anon:{self.peer_ip}'
        if not self.ctx.budget.fetch_ok(cfg, key):
            return ['450 Limit of fetches per hour reached, try again later.']
        # PLAN-PROTOKOLL S3 / S4: the part that fits is booked now; a bigger file stops at the budget (426) and
        # goes on later with REST
        limit = min(need, room)
        self.ctx.budget.spend(self.call, limit)
        self.transfer = Transfer('retr', located=found, offset=offset, size=size, limit=limit, reserved=limit)
        if limit < need:
            return [f'150 {found.entry.name} ({need} bytes; {limit} this hour, then go on with REST).']
        return [f'150 {found.entry.name} ({need} bytes).']

    def _c_STOR(self, arg):
        offset, self.rest = self.rest, 0
        refused = self._need_passive()
        if refused:
            return refused
        if self.anonymous:
            return ['550 Anonymous cannot upload.']
        if offset:
            return ['504 Resume of uploads is not supported.']
        name = self.view.store_name(arg.strip())
        if not name:
            return ['553 Uploads only into /UPLOAD/.']
        cfg = self.ctx.cfg()
        room = self.ctx.budget.room_up(cfg, self.call)
        if room < BUDGET_MIN:
            self.ctx.audit('budget_up', self.who, room=room)
            return [f'450 Upload budget for this hour used up ({room // 1024} KB left), try again later.']
        rx, reason = self.ctx.open_upload(self, name)
        if rx is None:
            return [f'552 {reason}.']
        self.ctx.budget.spend_up(self.call, room)      # booked; finish() gives back what was not sent
        self.transfer = Transfer('stor', rx=rx, name=name, limit=room, reserved=room)
        return [f'150 Send the file (at most {room // 1024} KB this hour).']

    def _c_DELE(self, arg):
        if self.anonymous:
            return ['550 Anonymous cannot delete.']
        if not self.ctx.cfg().get('ftp_dele_enabled', True):
            return ['550 Deleting is switched off here.']
        if self.deleted >= DELE_MAX:
            self.ctx.audit('dele_brake', self.call)
            return [f'550 At most {DELE_MAX} deletes per session.']
        name = self.view.store_name(arg.strip())
        if not name:
            return ['550 Only own uploads in /UPLOAD/ can be deleted.']
        ok, reason = self.ctx.discard_upload(self.call, name)
        if not ok:
            return [f'550 {reason}.']
        self.deleted += 1
        self.ctx.audit('dele', self.call, name=name[:64])
        return ['250 Deleted.']

    # ------------------------------------------------------------- end of a transfer
    def finish(self, ok: bool, sent: int = 0, error: str = '') -> list:
        tr, self.transfer, self.passive_port = self.transfer, None, 0
        if tr is None:
            return []
        if tr.kind == 'retr':
            self.ctx.budget.refund(self.call, tr.reserved - sent)
        if tr.kind == 'stor':
            self.ctx.budget.refund_up(self.call, tr.reserved - sent)
        if tr.kind == 'retr' and sent:
            self.ctx.audit('retr', self.who, path=tr.located.path[:120], size=tr.size, sent=sent,
                           offset=tr.offset, ok=bool(ok))
        if tr.kind == 'stor' and ok:
            self.ctx.audit('stor', self.call, name=str(tr.rx.name)[:64], size=sent)
        if ok:
            if tr.kind == 'stor':
                return [f'226 Stored in /UPLOAD/ as {tr.rx.name} (waits for the sysop).']
            return ['226 Done.']
        if error == 'no_data':
            return ['425 No data connection.']
        if error == 'budget':
            return [f'426 Budget for this hour reached after {sent} bytes; go on later with REST {tr.offset + sent}.']
        if error == 'budget_up':
            return ['552 Upload budget for this hour reached; the upload is dropped.']
        if error == 'foreign':
            return ['425 A second data connection came: transfer stopped (reported).']
        if error == 'abort':
            return ['426 Aborted.', '226 Abort done.']
        if error in ('size', 'space', 'store'):
            return ['552 Upload stopped (limit or disk).']
        return ['426 Transfer broken.']

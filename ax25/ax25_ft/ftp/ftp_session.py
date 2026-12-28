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

from ax25.ax25_ft.share_area import MAX_ENTRIES

ANON_USERS = ('anonymous', 'ftp')
LOGIN_DELAY_S = 1.0
LIST_MAX = MAX_ENTRIES          # the area cuts there already

FEATURES = ('EPSV', 'PASV', 'SIZE', 'MDTM', 'REST STREAM', 'MLSD', 'UTF8')
BEFORE_LOGIN = frozenset(('USER', 'PASS', 'QUIT', 'NOOP', 'SYST', 'FEAT', 'OPTS', 'HELP'))
REFUSED = frozenset(('PORT', 'EPRT', 'SITE', 'MKD', 'XMKD', 'RMD', 'XRMD', 'RNFR', 'RNTO', 'APPE', 'STOU', 'ACCT',
                     'SMNT', 'REIN', 'ALLO'))
GREETING = '220 PoPT FTP over radio: no encryption, readable by anyone. Password field: one-time code.'
R_530 = '530 Login incorrect.'


class Transfer:
    """ what the server does on the data connection """

    def __init__(self, kind: str, **kw):
        self.kind = kind            # 'retr' | 'list' | 'stor'
        self.located = kw.get('located')
        self.offset = int(kw.get('offset', 0))
        self.size = int(kw.get('size', 0))
        self.data = kw.get('data', b'')
        self.rx = kw.get('rx')
        self.name = kw.get('name', '')


def _month_day_time(ts: float) -> str:
    t = time.localtime(ts or 0)
    if abs(time.time() - (ts or 0)) > 180 * 86400:
        return time.strftime('%b %d  %Y', t)
    return time.strftime('%b %d %H:%M', t)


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
        self.rest = 0
        self.passive_port = 0
        self.transfer = None
        self.delay = 0.0
        self.closing = False
        self.binary = True

    # ------------------------------------------------------------- state
    @property
    def logged_in(self) -> bool:
        return bool(self.call) or self.anonymous

    @property
    def who(self) -> str:
        return 'anonymous' if self.anonymous else self.call

    def greeting(self) -> str:
        return GREETING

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
            return ['331 Anonymous: any password.']
        return ['331 Code from your authenticator app, NOT your password.']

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
        call, reason = self.ctx.auth.check(user, arg)
        if not call:
            self.ctx.login_failed(user, reason)
            return self._refused(user, reason)
        self.call = call
        self.view = self.ctx.view(call)
        self.ctx.audit('login', call)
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
            return ['200 EPSV ALL.']
        if arg.strip() and arg.strip() != '1':
            return ['522 Only IPv4 (1).']
        port, reason = self.ctx.passive(self)
        if not port:
            return [f'425 No data port free ({reason}).']
        self.passive_port = port
        return [f'229 Entering Extended Passive Mode (|||{port}|)']

    def _c_PASV(self, _arg):
        port, reason = self.ctx.passive(self)
        if not port:
            return [f'425 No data port free ({reason}).']
        self.passive_port = port
        ip = str(self.ctx.kernel_ip).replace('.', ',')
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
        if need > room:
            self.ctx.audit('budget', self.who, need=need, room=room)
            return [f'452 Budget for this hour used up ({room // 1024} KB left).']
        key = self.call or f'anon:{self.peer_ip}'
        if not self.ctx.budget.fetch_ok(cfg, key):
            return ['452 Limit of fetches per hour reached, try again later.']
        self.transfer = Transfer('retr', located=found, offset=offset, size=size)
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
        rx, reason = self.ctx.open_upload(self, name)
        if rx is None:
            return [f'552 {reason}.']
        self.transfer = Transfer('stor', rx=rx, name=name)
        return ['150 Send the file.']

    def _c_DELE(self, arg):
        if self.anonymous:
            return ['550 Anonymous cannot delete.']
        name = self.view.store_name(arg.strip())
        if not name:
            return ['550 Only own uploads in /UPLOAD/ can be deleted.']
        ok, reason = self.ctx.discard_upload(self.call, name)
        if not ok:
            return [f'550 {reason}.']
        self.ctx.audit('dele', self.call, name=name[:64])
        return ['250 Deleted.']

    # ------------------------------------------------------------- end of a transfer
    def finish(self, ok: bool, sent: int = 0, error: str = '') -> list:
        tr, self.transfer, self.passive_port = self.transfer, None, 0
        if tr is None:
            return []
        if tr.kind == 'retr' and sent:
            self.ctx.budget.spend(self.call, sent)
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
        if error == 'abort':
            return ['426 Aborted.', '226 Abort done.']
        if error in ('size', 'space', 'store'):
            return ['552 Upload stopped (limit or disk).']
        return ['426 Transfer broken.']

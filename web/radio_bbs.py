"""
R71 PRIO 105 (doc/protokolle/SERVER_NETROM_IP.md §5a/§6, N186): BBS-Web over the NET/ROM IP - the slim view /lite
for radio stations, on a second listener at ip.kernel.ip (the host side of the TUN popt0).

    radio = RadioBbs(service, bbs_cfg)      # web/service.py, while the area bbs runs
    radio.start(); radio.stop()             # the helper core/routing/ip/ip_servers.SecondListener does the rest

Rules (SECURITY-454, user decisions N184/N186):
- The listener binds only on ip.kernel.ip (the helper's target), never 0.0.0.0, and only while the switch
  routing.ip.servers['web.bbs'] is on. Remote GUI and system web never come over the NET/ROM IP.
- Before any protocol byte: ip_servers.peer_allowed(sender) and the ConnGate (2 at once, 2 per sender - one
  sender can take both -, 6 per sender and minute), else the connection is closed and reported (not_whitelisted).
- Every security report of this listener carries via='netrom_ip' (through ip_servers.report); there is no protect
  list or private-net exception for a sender over radio (the engine decides by address, 7d7e3f039).
- Plain HTTP (no TLS on radio, N184): login with the warning "passwords go over radio in plain text", as telnet.
  No login with admin rights (ip_servers.role_allowed), refused after the password check like a wrong password.
- Only the slim pages (web/static/lite, a few KB) and the mailbox API; no registration, no password change, no
  converse, no APRS map over radio. Its own sessions and cookie: a radio session is never valid on the LAN listener.
- Timeouts for 1200 Bd: first byte 60 s, head 120 s, body 300 s, keep-alive 120 s, a reader may take 20 B/s.

Tk-free, standard library only (Python >= 3.8).
"""
import inspect
import logging
import os

from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import logger
from core.routing.ip import ip_servers
from web.api_bbs import BbsApi
from web.security_hook import WebSecurity
from web.server import AreaHTTPServer, WebListener, _norm_ip
from web.static_files import MAX_FILE, MIME, STATIC_ROOT, StaticFile, _COMPRESS, _NAME_RE

NAME = 'web.bbs'                    # the server's name in routing.ip.servers
LITE_DIR = 'lite'
COOKIE = 'popt_bbs_nr'
# KOORDINATION/SECURITY (after WEB-51 KANN 1): a browser opens a second connection (preconnect), so web.bbs alone
# takes 2 per sender; still 2 at once in all and 6 new per sender and minute. Telnet and mail keep 1 per sender.
MAX_PER_IP = 2
# the listener's own limits for radio (an area config value can only narrow them where it is smaller)
RADIO_CFG = dict(max_conn=ip_servers.RADIO_MAX_CONN, max_conn_ip=MAX_PER_IP, head_timeout=120.0,
                 body_timeout=300.0, keepalive=120.0, max_head=4096, max_body=16384)
FIRST_BYTE_S = 60.0
SEND_MIN_RATE = 20.0
NO_RADIO_ROUTES = (('POST', '/api/register'), ('POST', '/api/password'))


def radio_cfg(bbs_cfg: dict, addr: str, port: int) -> dict:
    """ the area config of the radio listener: bound to addr:port, plain (no TLS, no proxy), radio limits """
    cfg = dict(bbs_cfg or {})
    cfg.update(RADIO_CFG)
    cfg.update(enabled=True, host=str(addr), port=int(port), allow_plain=True, tls_cert='', tls_key='',
               behind_proxy=False, converse=False, aprs_map=False)
    try:
        cfg['idle_minutes'] = max(2, int(cfg.get('idle_minutes') or 0))     # §6.4: not under 120 s idle
    except (TypeError, ValueError):
        cfg['idle_minutes'] = 60
    return cfg


def load_lite(root: str = None) -> dict:
    """ the slim pages only (no web/static/common: its logo and style are too big for 1200 Bd), served under / and
    /lite/ """
    base = os.path.join(root or STATIC_ROOT, LITE_DIR)
    files = {}
    if os.path.isdir(base):
        for name in sorted(os.listdir(base)):
            ext = os.path.splitext(name)[1].lower()
            path = os.path.join(base, name)
            if ext not in MIME or not _NAME_RE.match(name) or not os.path.isfile(path) or os.path.islink(path) \
                    or os.path.getsize(path) > MAX_FILE:
                continue
            with open(path, 'rb') as f:
                files['/lite/' + name] = StaticFile(f.read(), MIME[ext], ext in _COMPRESS)
    index = files.get('/lite/index.html')
    if index is not None:
        for path in ('/', '/index.html', '/lite', '/lite/'):
            files[path] = index
    return files


# calls of the web stack with a sender in them: via='netrom_ip' goes with each where the security system takes it
# (SERVER_NETROM_IP.md §5a/§8). Today the engine takes it in report (ip_servers.report) and audit (a detail);
# accept / check_data / allow / allow_tx / count have no via yet (DEV-Security) - never forced on them, that
# would raise in the engine and refuse every sender. Once the engine takes it, it goes with them unchanged.
VIA_CALLS = ('accept', 'check_data', 'allow', 'allow_tx', 'count', 'audit')


def takes_via(fn) -> bool:
    """ the security call takes via= (a parameter of that name or **kwargs) """
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == 'via' or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


class RadioWebSecurity(WebSecurity):
    """ the web_bbs service, but every report through ip_servers.report (via='netrom_ip'), via on every other call
    with a sender where the security system takes it """

    def __init__(self, area: str = 'bbs', report=None, **kwargs):
        super().__init__(area, **kwargs)
        self._report = report or ip_servers.report

    def _call(self, name: str, *args, fail=None, **kwargs):
        if name == 'report':
            service, ip, kind = args[0], args[1], args[2]
            self._report(service, ip, kind, **kwargs)
            return None
        if name in VIA_CALLS and 'via' not in kwargs:
            sec = self._sec()
            if sec is not None and takes_via(getattr(sec, name, None)):
                kwargs['via'] = ip_servers.VIA
        return super()._call(name, *args, fail=fail, **kwargs)

    def register(self, local: tuple):
        """ the service web_bbs is the LAN listener's; the radio listener shows in ip_servers.state() """

    def unregister(self):
        """ see register """

    def refuse(self, ip: str):
        self._report(self.service, ip, 'not_whitelisted', port_id=self.port_id, detail=ip_servers.VIA, server=NAME)


class RadioHTTPServer(AreaHTTPServer):
    """ the web stack's server; a sender over radio passes peer_allowed and the ConnGate before anything """

    def _verify(self, request, client_address) -> bool:
        peer = _norm_ip(client_address[0])
        listener = self.listener
        if not ip_servers.peer_allowed(peer):
            listener.security.refuse(peer)
            return False
        if not listener.gate.enter(peer):
            log_throttled(logger, logging.INFO, ('web_radio_gate', peer),
                          f'Web bbs (NET/ROM IP): {mask_host(peer)} refused, connection limit for radio')
            return False
        try:
            ok = super()._verify(request, client_address)
        except BaseException:
            listener.gate.leave(peer)
            raise
        if not ok:
            listener.gate.leave(peer)
        return ok

    def shutdown_request(self, request):
        with self._conn_lock:
            state = self._conns.get(request)
        super().shutdown_request(request)
        if state is not None:
            self.listener.gate.leave(state.peer_ip)


class RadioListener(WebListener):
    server_class = RadioHTTPServer
    first_byte_timeout = FIRST_BYTE_S
    send_min_rate = SEND_MIN_RATE
    radio = True

    def __init__(self, bbs_cfg: dict, addr: str, port: int, security: WebSecurity = None, gate=None,
                 static_root: str = None):
        super().__init__('bbs', radio_cfg(bbs_cfg, addr, port), security=security or RadioWebSecurity(),
                         static_root='/nonexistent')
        self.static = load_lite(static_root)
        self.gate = gate or ip_servers.ConnGate(max_per_ip=MAX_PER_IP)
        self.cookie_name = COOKIE

    @property
    def pre_cookie_name(self) -> str:
        return COOKIE + '_pre'


class RadioBbsApi(BbsApi):
    """ the mailbox API without registration and password change; no sysop login over radio: the one rule of every
    server on the NET/ROM IP (ip_servers.radio_login_refused: CLI rights routing_sysop / all, GUI role admin /
    sysop, an own call of the station or the box; fail closed), and the web account's own role as well """

    def __init__(self, listener, accounts=None, facade=None, notify=None, cli_sysop=None, user_db=None, **kwargs):
        super().__init__(listener, accounts, facade, notify, **kwargs)
        self._cli_sysop = cli_sysop         # call -> bool (ip_servers.cli_sysop_check(core)); None: step left out
        self._user_db = user_db             # None: the station's user DB
        for key in NO_RADIO_ROUTES:
            listener.app.routes.pop(key, None)

    def _login_allowed(self, account, req) -> bool:
        call = getattr(account, 'call', '')
        if not ip_servers.role_allowed(getattr(account, 'role', '')):
            why = 'role'
        elif ip_servers.radio_login_refused(call, cli_sysop=self._cli_sysop, user_db=self._user_db):
            why = 'sysop'
        else:
            return True
        self.listener.security.audit('radio_login_refused', call, req.ip, why=why)
        logger.warning(f'Web bbs (NET/ROM IP): login of {call} refused - no sysop login over radio')
        return False


class RadioBbs:
    """ the second listener of the area bbs (one per WebService) """

    def __init__(self, service, bbs_cfg: dict):
        self._service = service
        self._cfg = dict(bbs_cfg or {})
        self.listener = None
        self.api = None
        self.second = ip_servers.SecondListener(NAME, self._open, self._close)

    def start(self) -> str:
        return self.second.start()

    def stop(self):
        self.second.stop(forget=True)

    def snapshot(self) -> dict:
        return self.second.snapshot()

    def _open(self, addr, port):
        """ the helper's open_fn (core tasker): bind quickly; OSError = the address is not there yet """
        service = self._service
        listener = RadioListener(self._cfg, addr, port)
        cli_sysop, user_db = service.sysop_checks_for_radio()
        api = RadioBbsApi(listener, service.accounts_for_radio(), service.facade_for_radio(),
                          service.notify_for_radio(), cli_sysop=cli_sysop, user_db=user_db)
        service.install_mail_for_radio(listener, api)
        problem = listener.start()
        if problem:
            if problem.startswith('bind'):
                raise OSError(problem)
            raise RuntimeError(problem)
        self.listener, self.api = listener, api
        return listener

    def _close(self, listener):
        if self.listener is listener:
            self.listener, self.api = None, None
        listener.stop()

"""
POP3 / NNTP / SMTP over the NET/ROM IP (PRIO 105, doc/protokolle/SERVER_NETROM_IP.md 5a, 6; bbs_pop3.md 9a): a
second instance of a running mail server on the host side of the TUN popt0 (routing['ip']['kernel']['ip']),
started and stopped by core.routing.ip.ip_servers.SecondListener (its retry every 10 s is the "popt0 is there"
hook). Switch and port: routing['ip']['servers'][name] (RoutingAdmin.ip_set_server), the mail server itself must
be on too.

What the radio instance does differently from the normal one (spec 6, N184/N186):
- binds only on kernel.ip (the SecondListener gives the address), never 0.0.0.0;
- before any protocol byte: ip_servers.peer_allowed (allowed_nets, else the own net) and a ConnGate (2 at once, 1
  per sender, 6 per sender and minute), else closed without a word (a sender out of the nets: ip_servers.refuse);
- no TLS: no STLS / STARTTLS in CAPA / CAPABILITIES / EHLO, allow_plain fixed on (passwords go over radio in plain
  text: the warning at the start, on the settings page and in the help); NNTP POST stays shut (it wants TLS or
  loopback, nntp_session);
- every security report carries via='netrom_ip' (ip_servers.VIA) and registers nothing (the normal instance holds
  the service's registration); the login brake of this module always counts here too, also with the security
  system on: its protect list does not hold for a sender over radio (5a, until the engine knows via);
- no login with admin or sysop rights (ip_servers.role_allowed): a station with the GUI role admin or the BBS's
  own call is refused after the password check with the answer of a wrong password;
- idle timeouts not under RADIO_IDLE_AUTH / RADIO_IDLE_TRANS, and the idle clock stands still while an answer is
  still on its way (the server's buffer or the host's TCP, ip_servers.unsent_bytes; 1200 Bd: minutes for 30 KB).

Tk-free (Python >= 3.8).
"""
from bbs.mail_server.mail_auth import R_PASSWORD, base_call
from bbs.mail_server.mail_net import norm_ip
from bbs.mail_server.mail_security import CALL_MAX, FAIL_LOCK, REFUSE, MailSecurity
from cfg.logger_config import logger

RADIO_IDLE_AUTH = 180       # seconds, at least (spec 6.4: not under 120 s)
RADIO_IDLE_TRANS = 900
RADIO_NAMES = {'pop3': 'POP3-NRIP', 'nntp': 'NNTP-NRIP', 'smtp': 'SMTP-NRIP'}


def _ip_servers():
    from core.routing.ip import ip_servers
    return ip_servers


def radio_cfg(cfg: dict, addr: str, port: int) -> dict:
    """ the settings of the radio instance from the mail server's own (spec 6) """
    ips = _ip_servers()
    out = dict(cfg or {})
    out.update(bind=str(addr), port=int(port), tls_cert='', tls_key='', allow_plain=True,
               max_conn=min(int(out.get('max_conn', ips.RADIO_MAX_CONN) or 1), ips.RADIO_MAX_CONN),
               max_conn_ip=min(int(out.get('max_conn_ip', ips.RADIO_MAX_PER_IP) or 1), ips.RADIO_MAX_PER_IP),
               idle_auth=max(int(out.get('idle_auth', 0) or 0), RADIO_IDLE_AUTH),
               idle_trans=max(int(out.get('idle_trans', 0) or 0), RADIO_IDLE_TRANS))
    return out


class RadioSecurity(MailSecurity):
    """ MailSecurity of a radio instance: via='netrom_ip' on every report, no registration, its own brake """

    def register(self, local: tuple):
        """ the normal instance holds the registration of the service (one per service and port_id) """

    def unregister(self):
        """ see register: stopping the radio instance leaves the normal one's registration alone """

    def report(self, ip, kind: str, **detail):
        detail.setdefault('via', _ip_servers().VIA)
        super().report(ip, kind, **detail)

    def login_wait(self, ip, call: str):
        wait = super().login_wait(ip, call)
        if wait is REFUSE or not self.external:
            return wait         # without the security system the brake of this module is the one there is
        call = str(call or '').upper()[:CALL_MAX]
        locked = self.ip_lock.is_locked(norm_ip(ip)) or (call and self.call_lock.is_locked(call))
        return max(float(wait or 0.0), FAIL_LOCK if locked else 0.0)

    def login_fail(self, ip, call: str, reason: str, attempt: int = 0):
        """ as MailSecurity, but the own brake locks also with the security system on (5a: no protect list) """
        ip, call = norm_ip(ip), str(call or '').upper()[:CALL_MAX]
        self.ip_lock.fail(ip, lock=True)
        if call:
            self.call_lock.fail(call, lock=True)
        self.report(ip, 'login_fail', call=call, attempt=int(attempt), reason=str(reason)[:16])


def radio_role(call: str, own_calls=(), get_user_db=None) -> str:
    """ the strongest role a mail login of call would carry over radio: 'admin' (GUI role admin, or not readable:
    fail closed), 'sysop' (the BBS's own call), else 'user' """
    call = base_call(call)
    if call and call in {base_call(own) for own in own_calls if own}:
        return 'sysop'
    try:
        from UserDB.rights_manager import gui_role_of
        user_db = get_user_db() if callable(get_user_db) else None
        role = gui_role_of(call, user_db) if user_db is not None else gui_role_of(call)
    except Exception as ex:     # noqa: BLE001 - not known: no login over radio
        logger.warning(f'Mail server over the NET/ROM IP: role of a login not readable ({type(ex).__name__})')
        return 'admin'
    return role or 'user'


class RadioAuth:
    """ MailAuth of a radio instance: a login with admin or sysop rights fails like a wrong password (5a) """

    def __init__(self, auth, role_of):
        self._auth = auth
        self._role_of = role_of

    def check(self, call: str, password) -> tuple:
        ok, reason = self._auth.check(call, password)
        if ok and not _ip_servers().role_allowed(self._role_of(call)):
            return False, R_PASSWORD
        return ok, reason

    def __getattr__(self, name):
        return getattr(self._auth, name)


class RadioMixin:
    """ before a mail server class (Pop3Server, NntpServer, SmtpServer): the gate before any protocol byte and the
    idle clock of a slow link """
    RADIO_SERVICE = ''

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.radio_gate = _ip_servers().ConnGate()

    def _admit(self, ip) -> bool:
        ips = _ip_servers()
        if not ips.peer_allowed(ip):
            ips.refuse(self.RADIO_SERVICE, ip, self.RADIO_SERVICE)
            return False
        if not self.radio_gate.enter(ip):
            self.counts['busy'] += 1        # the limits of a shared channel (5a): no security event
            return False
        return True

    def _left(self, ip):
        self.radio_gate.leave(ip)

    def _new_conn(self, client):
        super()._new_conn(client)
        conn = client.conn
        tick = conn.tick

        def radio_tick(now=None, conn=conn, client=client, tick=tick):
            if not client.closed and (client.outbuf or _ip_servers().unsent_bytes(client.sock) > 0):
                conn.last = conn._clock() if now is None else now      # the answer is not out yet
            return tick(now)
        conn.tick = radio_tick

    def start(self):
        ok, reason = super().start()
        if ok:
            logger.warning(f'{self.NAME}: listening on the NET/ROM IP, port {self.local[1]}: logins over radio in '
                           'plain text (no TLS there), no admin or sysop login')
        return ok, reason


_CLASSES = {}


def radio_class(server_cls, service: str):
    """ the radio variant of a server class (one per class) """
    key = (server_cls, service)
    if key not in _CLASSES:
        _CLASSES[key] = type(f'Radio{server_cls.__name__}', (RadioMixin, server_cls),
                             {'RADIO_SERVICE': service, 'NAME': RADIO_NAMES.get(service, server_cls.NAME)})
    return _CLASSES[key]


class RadioOpenFailed(OSError):
    """ the radio instance did not start (the port is taken ...): the SecondListener waits and tries again """

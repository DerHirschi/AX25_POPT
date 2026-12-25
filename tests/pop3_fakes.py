"""Fakes for the POP3 tests (KOORDINATION>BBS-126): maildrop DB, security wrapper, auth. Invented calls only."""
from bbs.mail_server.pop3_session import MaildropLocks, Pop3Context

FAKE_IP = '127.0.0.1'
NET_IP = '192.0.2.10'


def row(msg_id, bid, subject=b'Test', msg=b'Hallo\n', to_call='MD1XYZ', header=b'R:261225/0958 @:MD2BBS.#NRW.DEU.EU',
        sender='MD2ABC', sender_bbs='MD2BBS.#NRW.DEU.EU', time='2026-12-25 09:58:00'):
    return (msg_id, bid, sender, sender_bbs, to_call, 'MD1BOX.#NRW.DEU.EU', subject, header, msg, time,
            '2026-12-25 10:00:00')


class FakeDB:
    """ bbs_pop3_* of sql_db.db_bbs_pop3 on a dict; off=True: like a DB that went away """

    def __init__(self, rows=()):
        self.rows = {r[0]: list(r) for r in rows}
        self.flags = {r[0]: 'IN' for r in rows}
        self.new = {r[0]: 1 for r in rows}
        self.marks = {}
        self.off = False
        self.updates = []
        self.fail_update = False

    def bbs_pop3_list(self, call, exclude_flags=('DL', 'H'), without_mark=None, limit=500):
        if self.off:
            return None
        ids = sorted(m for m, r in self.rows.items() if r[4].split('-')[0] == call
                     and self.flags[m] not in exclude_flags and not (without_mark and without_mark in
                                                                     self.marks.get(m, ())))
        return len(ids), [(m, self.rows[m][1]) for m in ids[:limit]]

    def bbs_pop3_get(self, msg_id, call, exclude_flags=('DL', 'H')):
        if self.off:
            return None
        r = self.rows.get(msg_id)
        if r is None or self.flags[msg_id] in exclude_flags:
            return ()
        return tuple(r)

    def bbs_pop3_set_read(self, msg_id):
        if self.off:
            return False
        self.new[msg_id] = 0
        return True

    def bbs_trash_apply(self, *args, **kwargs):
        raise AssertionError('FakeDB.bbs_pop3_update trashes by itself')

    def bbs_pop3_update(self, rows, call, mode='trash', trash_apply=None):
        from sql_db.db_bbs_pop3 import DBOff
        if self.off or self.fail_update:
            raise DBOff('off')
        self.updates.append((list(rows), call, mode))
        changed = []
        for msg_id, bid in rows:
            if self.flags.get(msg_id) in ('DL', 'H'):
                continue
            if mode == 'trash':
                self.flags[msg_id] = 'DL'
            else:
                self.marks.setdefault(msg_id, set()).add('pop3_done')
            self.new[msg_id] = 0
            changed.append(bid)
        return changed


class FakeSec:
    """ the interface of mail_security.MailSecurity, recording """

    def __init__(self, wait=0.0):
        self.calls = []
        self.wait = wait
        self.external = True
        self.service = 'pop3'

    def report(self, ip, kind, **detail):
        self.calls.append(('report', ip, kind, detail))

    def login_wait(self, ip, call):
        self.calls.append(('login_wait', ip, call))
        return self.wait

    def login_fail(self, ip, call, reason, attempt=0):
        self.calls.append(('login_fail', ip, call, reason, attempt))

    def login_ok(self, ip, call):
        self.calls.append(('login_ok', ip, call))

    def audit(self, action, call='', ip='', **detail):
        self.calls.append(('audit', action, call, detail))

    def admit(self, ip):
        return True

    def check_first(self, ip, line):
        return True

    def allowed_rx(self, ip):
        return True

    def allowed_tx(self, ip):
        return True

    def whitelist_on(self):
        return False

    def rule_mode(self, rule):
        return 'ban'

    def count(self, ip, rx=0, tx=0):
        pass

    def register(self, local):
        self.calls.append(('register', tuple(local)))

    def unregister(self):
        self.calls.append(('unregister',))

    def register_check(self, name, fnc):
        self.calls.append(('register_check', name))

    def engine(self):
        return None

    def kinds(self, name):
        return [c for c in self.calls if c[0] == name]


class FakeAuth:
    """ mail_auth.MailAuth: users {call: (password, access)} """

    def __init__(self, users=None):
        self.users = dict(users or {'MD1XYZ': ('geheim-beispiel', True)})
        self.checked = []
        self.allowed = True

    def check(self, call, password):
        self.checked.append(call)
        if call not in self.users:
            return False, 'unknown'
        pw, access = self.users[call]
        if not access:
            return False, 'no_access'
        if password != pw:
            return False, 'password'
        return True, 'ok'

    def fingerprint(self, call):
        return 'fp-' + call

    def still_allowed(self, call, fingerprint):
        return self.allowed


def context(db=None, sec=None, auth=None, cfg=None, tls_ready=False, locks=None):
    """ tls_ready=True: STLS usable without files (a server-side SSLContext without a key is never used to
        wrap here: the session tests only ask for tls_ready) """
    from bbs.mail_server.maildrop import Maildrop
    db = db if db is not None else FakeDB([row(1, '4711_MD2BBS'), row(2, '4712_MD2BBS', msg=b'.\n..x\nende\n')])
    cfg = dict({'allow_plain': False, 'max_msgs': 500, 'max_size': 2 * 1024 * 1024, 'dele_mode': 'trash',
                'idle_auth': 60, 'idle_trans': 600, 'max_conn': 8, 'max_conn_ip': 3}, **(cfg or {}))

    def open_drop(call):
        return Maildrop(db, call, 'MD1BOX', 'MD1BOX.#NRW.DEU.EU', max_msgs=cfg['max_msgs'],
                        max_size=cfg['max_size'], dele_mode=cfg['dele_mode'])
    ctx = Pop3Context(sec or FakeSec(), auth or FakeAuth(), open_drop, cfg, locks=locks or MaildropLocks())
    if tls_ready:
        import ssl
        ctx.ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.db = db
    return ctx

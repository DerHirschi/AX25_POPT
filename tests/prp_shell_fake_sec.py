"""
Test helper for the PRP console (PRIO 104 K5): a stand-in of the security API that records audit entries and
notices, and can fail. use(test) patches prp.prp_shell.audit._security for the test and returns the fake.
"""
from types import SimpleNamespace
from unittest import mock


class FakeEngine:
    def __init__(self):
        self.errors = 0


class FakeSec:
    active = True

    def __init__(self):
        self._engine = FakeEngine()
        self.audits = []            # (action, call, ip, detail)
        self.notices = []           # (kind, kwargs)
        self.done = []
        self.fail_audit = False     # True: the engine counts an error (as engine.audit does on a failed write)
        self.healthy = True         # sec.audit_healthy() (SECURITY>PRP-68): False = disk full, writer dead ...
        self.admin = SimpleNamespace(notice_state=lambda ids, state, who='': self.done.extend(ids))

    def audit_healthy(self):
        return self.healthy

    def audit(self, service, action, call='', ip='', **detail):
        if self.fail_audit:
            self._engine.errors += 1
            return
        self.audits.append((action, call, ip, detail))

    def notice(self, area, kind, **kw):
        self.notices.append((kind, kw))
        return len(self.notices)

    def actions(self):
        return [a[0] for a in self.audits]

    def kinds(self):
        return [n[0] for n in self.notices]


def use(test) -> FakeSec:
    sec = FakeSec()
    p = mock.patch('prp.prp_shell.audit._security', return_value=sec)
    p.start()
    test.addCleanup(p.stop)
    return sec

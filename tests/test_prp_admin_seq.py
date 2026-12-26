"""
Admin-Seq auf der Serverseite. Fehlerbericht: Anfrage vor dem Login -> NACK ohne Seq-Fortschritt ->
nach erfolgreichem Login blieb jede Admin-Anfrage für immer liegen ('kein Login kommt zustande').
L2/L4 liefern in Reihenfolge: neue Seq sofort ausführen, alte/doppelte ignorieren.
"""
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401,E402  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom.l4_session import NetRomL4Session
from prp.prp_admin.prpAdmin_processor import PRPAdminProcessor
from tests import test_prp_netrom_l4 as T


PRP_GEHEIM_SHA256 = __import__('hashlib').sha256(b'geheim').hexdigest()     # N169 (prp_pw_sha256)


class _Root:
    def __init__(self, fail_on=()):
        self.done = []
        self._fail_on = fail_on

    def execute_sub_op(self, uid, sub_op_id, payload, request_seq=0):
        self.done.append(request_seq)
        if request_seq in self._fail_on:
            raise KeyError('Modulfehler')


def test_gap_is_skipped_not_waited_for():
    r = _Root()
    p = PRPAdminProcessor(r)
    p.process_request('U', 14, 0, b'')
    p.process_request('U', 14, 2, b'')        # Seq 1 vom Client verbraucht (Sendefehler)
    p.process_request('U', 14, 3, b'')
    assert r.done == [0, 2, 3]


def test_duplicate_and_old_ignored():
    r = _Root()
    p = PRPAdminProcessor(r)
    for s in (0, 1, 1, 0, 2):
        p.process_request('U', 14, s, b'')
    assert r.done == [0, 1, 2]


def test_rejected_seq_consumed_and_wraparound():
    r = _Root()
    p = PRPAdminProcessor(r)
    p.consume('U', 0)                          # NACK vor dem Login
    p.process_request('U', 14, 0, b'')        # Wiederholung der abgelehnten Seq: ignorieren
    p.process_request('U', 14, 1, b'')
    assert r.done == [1]
    p._seq_state['U']['expected_seq'] = 255
    p.process_request('U', 14, 255, b'')
    p.process_request('U', 14, 0, b'')
    assert r.done == [1, 255, 0]


def test_module_exception_does_not_block_following_requests():
    r = _Root(fail_on=(0,))
    p = PRPAdminProcessor(r)
    try:
        p.process_request('U', 14, 0, b'')
    except KeyError:
        pass
    p.process_request('U', 14, 1, b'')
    assert r.done == [0, 1]


def _pair_manual_login():
    eng = T._Engine()
    entry = lambda c, add_new=True: mock.MagicMock(Encoding='UTF-8', Language=0, blocked=False,  # noqa: E731
                                                   auth_password='geheim',
                                                       prp_pw_sha256=PRP_GEHEIM_SHA256, prp_auto_login=False)
    conn_manager = SimpleNamespace(l4_sessions={})
    user_db = SimpleNamespace(get_entry=entry)

    def core():
        # two stations = two PoPT instances (own core each; L1: login challenges are per instance)
        popt = mock.MagicMock()
        popt.connection_manager = conn_manager
        popt.userDB = user_db
        popt.get_routing_engine = lambda: eng
        popt.get_gui = lambda: None
        return popt
    with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', T._cli(s))):
        a = NetRomL4Session(core(), 'MD2BBS', 'MD2SAW')
        b = NetRomL4Session(core(), 'MD2SAW', 'MD2BBS')
    a.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
    b.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
    b._incoming_conn = True
    eng.peer[id(a.circuit)] = b
    eng.peer[id(b.circuit)] = a
    return a, b


def _run(a, b, n=20):
    for _ in range(n):
        a.cron()
        b.cron()


def test_request_before_login_then_login_works_end_to_end():
    a, b = _pair_manual_login()
    a.prp.manual_handshake()
    _run(a, b)
    assert not a.prp.get_rem_state_by_key('login_ok')
    got = []
    a.prp.prp_admin.send_admin_request_seq(14, b'{}', callback=lambda op, data: got.append(data), v2=True)
    _run(a, b)
    assert len(got) == 1                       # NACK (nicht angemeldet)
    a.prp.prp_auth.request_login('geheim')
    _run(a, b)
    assert a.prp.get_rem_state_by_key('login_ok')
    a.prp.prp_admin.send_admin_request_seq(15, b'{"ts":1}', callback=lambda op, data: got.append(data), v2=True)
    _run(a, b)
    assert len(got) == 2, 'Anfrage nach dem Login nicht beantwortet'


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())

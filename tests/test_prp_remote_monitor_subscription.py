"""
R34 (B-0345): remote monitor data only goes out while the other station has subscribed (gui_rem_mon,
taken over only with its right). When the subscription, the login it needed or the link ends, nothing more
is sent - also nothing that was already collected for a batch.
Real PRP pair over the NET/ROM test circuit (tests.test_prp_netrom_l4._pair): a = client, b = server.
"""
import datetime

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from tests.test_prp_netrom_l4 import _pair


def _conf(port=0, frm='MD3ABC', to='MD4ABC'):
    frame = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=[], axip_add=('', 0)))
    frame.ctl_byte.IcByte()
    frame.pid_byte.pac_types[0xF0]()
    frame.payload = b'Hallo'
    frame.encode_ax25frame()
    conf = frame.get_frame_conf()
    conf.update(tx=False, port=port, rx_time=datetime.datetime.now(), uid=f'{frm}:{to}')
    return conf


def _pump(a, b, n=20):
    for _ in range(n):
        a.cron()
        b.cron()


def _logged_in_pair():
    eng, a, b = _pair()
    a.prp.manual_handshake()
    _pump(a, b, 20)
    assert a.prp.get_rem_state_by_key('login_ok'), 'auto login failed'
    return eng, a, b


def _mon_frames(eng, since=0):
    """ PRP frames with OPT 0-19 (monitor) or the batch OPT sent so far """
    from prp.prp_const import PRP_FLAG, PRP_OPT_PRP_BATCH
    out = []
    for f in eng.sent[since:]:
        if len(f) > 2 and f.startswith(PRP_FLAG):      # PRP frame
            opt = f[2] & 0x3F
            if opt < 20 or opt == PRP_OPT_PRP_BATCH:
                out.append(f)
    return out


def _subscribe(a, b, **extra):
    a.prp.send_remote_state_update(dict(gui_rem_mon=True, rem_mon_port=0, **extra))
    _pump(a, b, 20)
    return b.prp.prp_state_manager.get_own('gui_rem_mon')


def _feed(b, n=3):
    for i in range(n):
        b.prp.remote_monitor_update(_conf(frm=f'MD3AB{i}'))


def test_frame_layout_assumption():
    """ _mon_frames relies on the PRP flag at the frame start; check it against a real monitor frame """
    eng, a, b = _logged_in_pair()
    assert _subscribe(a, b, batch_mode='off') is True
    n = len(eng.sent)
    _feed(b, 1)
    _pump(a, b, 10)
    assert len(_mon_frames(eng, n)) == 1


def test_no_subscription_nothing_sent_also_not_by_batch():
    """ batch auto/on collected frames without a subscription (cli_rem_mon alone) and sent them later """
    eng, a, b = _logged_in_pair()
    sm = b.prp.prp_state_manager
    sm.set_own('cli_rem_mon', True)              # CLI monitor is not built: no data stream for it
    sm.set_own('batch_mode', 'on')
    sm.set_own('batch_wait', 1)
    n = len(eng.sent)
    _feed(b, 5)
    b.prp.prp_remote_monitor._batch_timer = 0
    _pump(a, b, 20)
    assert _mon_frames(eng, n) == []


def test_unsubscribe_drops_collected_batch():
    eng, a, b = _logged_in_pair()
    assert _subscribe(a, b, batch_mode='on') is True
    _feed(b, 5)
    a.prp.send_remote_state_update(dict(gui_rem_mon=False))
    _pump(a, b, 10)
    assert b.prp.prp_state_manager.get_own('gui_rem_mon') is False
    n = len(eng.sent)
    b.prp.prp_remote_monitor._batch_timer = 0
    _feed(b, 2)
    _pump(a, b, 20)
    assert _mon_frames(eng, n) == []


def test_batch_not_sent_when_subscription_flag_was_cleared_directly():
    """ fail-closed: the batch sender checks the subscription itself, not only update() """
    eng, a, b = _logged_in_pair()
    assert _subscribe(a, b, batch_mode='on') is True
    _feed(b, 5)
    b.prp.prp_state_manager._own_states['gui_rem_mon'] = False
    n = len(eng.sent)
    b.prp.prp_remote_monitor._batch_timer = 0
    _pump(a, b, 20)
    assert _mon_frames(eng, n) == []


def test_logout_ends_a_subscription_that_needed_the_login():
    eng, a, b = _logged_in_pair()
    sm = b.prp.prp_state_manager
    rights = b.prp.prp_rights
    # the right comes with the login only (level 'with_login'), as in the default levels
    rights.is_function_allowed = lambda call, fnc: bool(sm.get_own('login_ok'))
    assert _subscribe(a, b, batch_mode='off') is True
    a.prp.cmd_logout()
    _pump(a, b, 20)
    assert sm.get_own('login_ok') is False
    assert sm.get_own('gui_rem_mon') is False
    n = len(eng.sent)
    _feed(b, 3)
    _pump(a, b, 20)
    assert _mon_frames(eng, n) == []


def test_logout_keeps_a_subscription_allowed_without_login():
    eng, a, b = _logged_in_pair()
    sm = b.prp.prp_state_manager
    b.prp.prp_rights.is_function_allowed = lambda call, fnc: True
    assert _subscribe(a, b, batch_mode='off') is True
    a.prp.cmd_logout()
    _pump(a, b, 20)
    assert sm.get_own('login_ok') is False and sm.get_own('gui_rem_mon') is True
    n = len(eng.sent)
    _feed(b, 1)
    _pump(a, b, 10)
    assert len(_mon_frames(eng, n)) == 1


def test_link_end_clears_collected_frames():
    eng, a, b = _logged_in_pair()
    assert _subscribe(a, b, batch_mode='on') is True
    _feed(b, 5)
    mon = b.prp.prp_remote_monitor
    assert not mon._batch_buffer.is_empty
    b.prp.close()
    assert mon._batch_buffer.is_empty
    n = len(eng.sent)
    _feed(b, 2)
    mon._batch_timer = 0
    mon.task()
    assert _mon_frames(eng, n) == []


def test_rights_check_error_ends_subscription_fail_closed():
    """ B-0318: an error in the rights check at logout never keeps the stream running """
    eng, a, b = _logged_in_pair()
    sm = b.prp.prp_state_manager

    def boom(call, fnc):
        if not sm.get_own('login_ok'):
            raise RuntimeError('rights db')
        return True
    b.prp.prp_rights.is_function_allowed = boom
    assert _subscribe(a, b, batch_mode='off') is True
    a.prp.cmd_logout()
    _pump(a, b, 20)
    assert sm.get_own('gui_rem_mon') is False


def test_logout_still_completes_when_ending_subscriptions_fails():
    """ B-0318: drop_unallowed itself fails -> logout goes through, every subscription is switched off """
    eng, a, b = _logged_in_pair()
    sm = b.prp.prp_state_manager
    b.prp.prp_rights.is_function_allowed = lambda call, fnc: True
    assert _subscribe(a, b, batch_mode='on') is True

    def broken():
        raise RuntimeError('broken')
    sm.drop_unallowed = broken
    a.prp.cmd_logout()
    _pump(a, b, 20)
    assert sm.get_own('login_ok') is False
    assert sm.get_own('gui_rem_mon') is False
    n = len(eng.sent)
    _feed(b, 3)
    b.prp.prp_remote_monitor._batch_timer = 0
    _pump(a, b, 20)
    assert _mon_frames(eng, n) == []


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())

"""
Golden test of the AX.25 L2 state machine (ax25/ax25_l3/ax25_L3_StateTab.py, states S0-S16).

Every state gets every received frame type (P/F and C bit in all combinations) and every timer
event, against a recording fake connection, in two connection variants. What the state does
(calls on the connection, n2, buffers, next state) is compared with the stored snapshot
tests/ax25_l3_state_tab_golden.json, which was taken from ai-dev 2.127.24 (the state machine
that runs in the field).

A behaviour change shows up as a list of the changed entries. An intended change regenerates
the snapshot (POPT_UPDATE_GOLDEN=1) in the same commit and names the changed entries and the
finding id (DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md) in the commit message.
"""
import json
import logging
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l3 import ax25_L3_StateTab as state_tab

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ax25_l3_state_tab_golden.json')
NOW = 1000.0
PARM_N2 = 5
RX_FLAGS = ['I', 'RR', 'RNR', 'REJ', 'SREJ', 'SABM', 'SABME', 'DISC', 'DM', 'UA', 'FRMR', 'UI', 'TEST', 'XID']
# variant: (unACK frames pending, own TX buffer empty, process_I_frame() result)
VARIANTS = {'a': (True, True, True), 'b': (False, False, False)}
# timer events: (t1, t2, t3, n2 at start)
TIMERS = {
    'idle':     (NOW + 10, NOW + 10, NOW + 10, 0),
    't1':       (NOW - 1, NOW + 10, NOW + 10, 0),
    't1_t2':    (NOW - 1, NOW - 1, NOW + 10, 0),
    't1_n2':    (NOW - 1, NOW - 1, NOW + 10, 3),
    't1_n2max': (NOW - 1, NOW - 1, NOW + 10, PARM_N2),
    't3':       (NOW + 10, NOW + 10, NOW - 1, 0),
    't1_t3':    (NOW - 1, NOW - 1, NOW - 1, 1),
    'n2_fail':  (NOW + 10, NOW + 10, NOW + 10, PARM_N2 + 1),
}
WATCHED = ('n2', 'tx_buf_2send', 'tx_buf_unACK', 'l2_end_reason')


class RecordingConn:
    """ Fake AX25Conn: records every method call; plain attributes are kept as values """

    def __init__(self, state_id, variant, t1=NOW + 10, t2=NOW + 10, t3=NOW + 10, n2=0):
        unack, tx_empty, i_ok = VARIANTS[variant]
        self.calls = []
        self.reads = set()          # attribute names served by __getattr__ (methods or not)
        self.n2 = n2
        self.parm_N2 = PARM_N2
        self.t1, self.t2, self.t3 = t1, t2, t3
        self.tx_buf_2send = [b'x']
        self.tx_buf_unACK = {0: 'frame'} if unack else {}
        self.is_tx_buff_empty = tx_empty
        self.l2_end_reason = ''
        self.rx_frame_count = 0     # like AX25Conn (FT-F2): frames of the peer; R42 c1 notes it at a recovery
        self.to_call_str = 'MD1ABC'
        self.app_bind = None        # like AX25Conn without an app binding (TNC2 emulator)
        self._own_link_reset = False    # like AX25Conn: no own link reset after FRMR running (21.12.)
        self._digi_rx = False           # like AX25Conn: not the caller's link of a digi (TESTBBS>AX25-13)
        self.is_RNR = state_id in (8, 10, 11, 13, 14, 16)     # own busy: the states 'self not ready'
        self._i_ok = i_ok
        self.state = state_id
        self.exec = state_tab.AX25L3_STATE_TAB[state_id][0](self)
        self._start = {attr: repr(getattr(self, attr)) for attr in WATCHED}

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        self.reads.add(name)

        def record(*args, **kwargs):
            self.calls.append([name] + [repr(a) for a in args] + [f'{k}={v!r}' for k, v in sorted(kwargs.items())])
        return record

    def change_l3_state(self, state_id):
        self.calls.append(['change_l3_state', state_id])
        self.state = state_id
        self.exec = state_tab.AX25L3_STATE_TAB[state_id][0](self)

    def process_I_frame(self):
        self.calls.append(['process_I_frame'])
        return self._i_ok

    def t1_hold(self):
        """ like AX25Conn without a frame waiting at the TNC (TX confirmation rule 6, R42): T1 is not held """
        return False

    def xid_setup_answer_due(self):
        """ B5 throttle (SOLL 1): due, so that the snapshot shows the answer itself """
        self.calls.append(['xid_setup_answer_due'])
        return True

    def result(self, exc: str) -> str:
        """ One compact line: calls in order ('->N' = state change), then changed values """
        parts = []
        for call in self.calls:
            if call[0] == 'change_l3_state':
                parts.append(f'->{call[1]}')
            elif len(call) > 1:
                parts.append(f'{call[0]}({",".join(call[1:])})')
            else:
                parts.append(call[0])
        for attr, start in self._start.items():
            if repr(getattr(self, attr)) != start:
                parts.append(f'{attr}={getattr(self, attr)!r}')
        unused = sorted(self.reads - {c[0] for c in self.calls})
        if unused:
            parts.append(f'read_not_called={",".join(unused)}')      # an attribute used as a value
        if exc:
            parts.append(exc)
        return ' '.join(parts) or '-'


def _frame(flag, pf, cmd):
    return SimpleNamespace(ctl_byte=SimpleNamespace(flag=flag, pf=pf, cmd=cmd))


def _run(fnc):
    try:
        fnc()
    except Exception as e:  # noqa: an exception is part of the behaviour
        return f'EXC {type(e).__name__}: {e}'
    return ''


def build_snapshot() -> dict:
    snap = {}
    fake_time = SimpleNamespace(time=lambda: NOW)
    logger = logging.getLogger('PoPT')
    old_level = logger.level
    logger.setLevel(logging.CRITICAL)          # unknown frames log one WARNING each
    try:
        with mock.patch.object(state_tab, 'time', fake_time):
            for state_id in sorted(state_tab.AX25L3_STATE_TAB):
                for variant in VARIANTS:
                    for flag in RX_FLAGS:
                        for pf in (False, True):
                            for cmd in (False, True):
                                conn = RecordingConn(state_id, variant)
                                exc = _run(lambda: conn.exec.state_rx_handle(_frame(flag, pf, cmd)))
                                key = f'S{state_id:02d} {variant} rx {flag} pf={int(pf)} cmd={int(cmd)}'
                                snap[key] = conn.result(exc)
                    for name, (t1, t2, t3, n2) in TIMERS.items():
                        conn = RecordingConn(state_id, variant, t1, t2, t3, n2)
                        exc = _run(conn.exec.cron)
                        snap[f'S{state_id:02d} {variant} cron {name}'] = conn.result(exc)
                        conn = RecordingConn(state_id, variant, t1, t2, t3, n2)
                        exc = _run(conn.exec.tx)
                        snap[f'S{state_id:02d} {variant} tx {name}'] = conn.result(exc)
    finally:
        logger.setLevel(old_level)
    return snap


def write_snapshot(snap: dict):
    with open(GOLDEN, 'w', encoding='utf-8') as f:
        f.write('{\n')
        keys = sorted(snap)
        for i, key in enumerate(keys):
            f.write(f'{json.dumps(key)}: {json.dumps(snap[key])}{"," if i < len(keys) - 1 else ""}\n')
        f.write('}\n')


class TestStateTabGolden(unittest.TestCase):
    def test_table_complete(self):
        self.assertEqual(sorted(state_tab.AX25L3_STATE_TAB), list(range(17)))

    def test_against_snapshot(self):
        snap = build_snapshot()
        if os.environ.get('POPT_UPDATE_GOLDEN') == '1':
            write_snapshot(snap)
        with open(GOLDEN, encoding='utf-8') as f:
            golden = json.load(f)
        self.assertEqual(sorted(golden), sorted(snap), 'event set changed')
        changed = [key for key in sorted(snap) if snap[key] != golden[key]]
        if changed:
            lines = [f'{key}\n  was: {golden[key]}\n  now: {snap[key]}' for key in changed[:20]]
            self.fail(f'{len(changed)} state machine entries changed:\n' + '\n'.join(lines))

    def test_snapshot_pins_known_findings(self):
        """ Spot checks, so that a regenerated snapshot cannot hide these silently """
        snap = build_snapshot()
        # R41b (AX.25 2.2): unexpected UA in the data phase ignored (AX-D3); SABM collision answered with UA (AX-S1);
        # an RR stops T1 only with nothing open (AX-D2); REJ repeats from N(R) (AX-S4); the busy peer is polled
        # (AX-S2); N2 polls end in a link reset that keeps the data
        for st in ('06', '07', '08', '12', '16'):
            self.assertEqual(snap[f'S{st} a rx UA pf=1 cmd=0'], '-')
        # AX83-3 (CORE-343): a SABM that crosses our SABME is answered with UA, the link modulo 8 (set_modulo first)
        self.assertRegex(snap['S02 a rx SABM pf=1 cmd=1'],
                         r'^(set_modulo\(8\) )?send_UA\(True\) .*accept_connection ->5')
        # AX83-2 (CORE-343, decided): S16 (REJ sent, both busy) polls on T1 with RNR P and goes to S13, not RR / S11
        self.assertEqual(snap['S16 a cron t1'], 'send_RNR(cmd_bit=True,pf_bit=True) set_T1 ->13 n2=1')
        self.assertNotIn('set_T1(stop=True)', snap['S05 a rx RR pf=0 cmd=0'])
        self.assertEqual(snap['S05 a rx REJ pf=0 cmd=0'], 'delUNACK resend_unACK_buf')
        self.assertEqual(snap['S09 a cron t1'], 'send_RR(cmd_bit=True,pf_bit=True) set_T1 ->12 n2=1')
        self.assertTrue(snap['S07 a cron n2_fail'].startswith('link_reset_own('), snap['S07 a cron n2_fail'])
        # L4: TEST is unknown to the table: no reaction at all (one WARNING)
        self.assertEqual(snap['S05 a rx TEST pf=1 cmd=1'], '-')
        # P4c: SREJ on a link repeats the one frame N(R) (P/F = 1 also acknowledges), before the link: ignored
        self.assertEqual(snap['S05 a rx SREJ pf=1 cmd=0'], 'resend_SREJ(True)')
        self.assertEqual(snap['S02 a rx SREJ pf=1 cmd=0'], '-')
        # P4a: XID on an established link goes to handle_XID (a command is answered), before the link: ignored
        self.assertEqual(snap['S05 a rx XID pf=1 cmd=1'], 'handle_XID(True,True)')
        self.assertEqual(snap['S02 a rx XID pf=1 cmd=1'], '-')
        # KOORDINATION>AX25-50: our XID goes BEFORE the SABME (S2 T1 asks xid_first_t1 first), an XID response in S2
        # is the answer to it, DM/FRMR in S2 may refuse it ('XID not supported'); no XID after the UA any more
        self.assertTrue(snap['S02 a cron t1'].startswith('xid_first_t1 send_connect'), snap['S02 a cron t1'])
        self.assertTrue(snap['S02 a rx XID pf=1 cmd=0'].startswith('xid_first_answer'), snap['S02 a rx XID pf=1 cmd=0'])
        self.assertTrue(snap['S02 a rx DM pf=1 cmd=0'].startswith('xid_first_refused('), snap['S02 a rx DM pf=1 cmd=0'])
        self.assertIn('set_modulo_from_ua xid_setup_apply', snap['S02 a rx UA pf=1 cmd=0'])
        # B5 (3 h TNN corpus, R40): a free link answers an XID command (handle_XID_setup; DM if it refuses), a
        # response is ignored. Before: '-' (no answer)
        self.assertIn('handle_XID_setup(True)', snap['S01 a rx XID pf=1 cmd=1'])
        self.assertEqual(snap['S01 a rx XID pf=1 cmd=0'], '-')
        # L4 / PLAN_PROTOKOLL P1 -> P3c: SABME in a free state is taken like SABM, the link runs modulo 128
        # (eax_mode not 'off'; 'off' answers DM, tests/test_ax25_sabme_dm.py); before P1: no answer at all
        self.assertTrue(snap['S01 a rx SABME pf=1 cmd=1'].startswith('eax_mode set_modulo(128) insert_new_connection'),
                        snap['S01 a rx SABME pf=1 cmd=1'])
        self.assertIn('send_UA(True) ->5', snap['S01 a rx SABME pf=1 cmd=1'])
        # R41: T1 expiry with frames outstanding polls (AX.25 2.2 timer recovery) instead of sending them again;
        # T3 expired in the same tick sends no second poll (before: two RR P, also in S6/S14-S16)
        self.assertEqual(snap['S05 a cron t1_n2'], 'send_RR(cmd_bit=True,pf_bit=True) set_T1 ->7 n2=4')
        for key in ('S05 a cron t1_t3', 'S06 a cron t1_t3', 'S08 a cron t1_t3', 'S15 a cron t1_t3'):
            self.assertEqual(snap[key].count('pf_bit=True'), 1, key)
        # P3c: UA in S2 sets the modulus from what we sent (SABME 128, SABM 8)
        self.assertTrue(snap['S02 a rx UA pf=1 cmd=0'].startswith('set_modulo_from_ua'), snap['S02 a rx UA pf=1 cmd=0'])
        # P3d: connect requests and link resets go through send_connect (SABME or SABM by eax_mode); DM and FRMR in
        # S2 ask eax_fall_back first (here it declines: DM still ends the attempt as 'busy', FRMR does nothing)
        self.assertEqual(snap['S02 a cron t1'], 'xid_first_t1 send_connect set_T1 n2=1')     # AX25-50: XID asked first
        # (AX25-50: xid_first_refused before; the fake has no XID of ours open)
        self.assertTrue(snap['S02 a rx DM pf=1 cmd=0'].startswith("xid_first_refused('DM') eax_fall_back('DM') "
                                                                  "send_sys_Msg_to_gui"))
        self.assertIn("l2_end_reason='busy'", snap['S02 a rx DM pf=1 cmd=0'])
        self.assertEqual(snap['S02 a rx FRMR pf=1 cmd=0'], "xid_first_refused('FRMR') eax_fall_back('FRMR')")
        # S1 answers SABM with UA and goes to S5
        self.assertIn('send_UA(True) ->5', snap['S01 a rx SABM pf=1 cmd=1'])
        # S5: DISC command is answered with UA, the link ends (state 1)
        self.assertTrue(snap['S05 a rx DISC pf=1 cmd=1'].startswith('send_UA(True) ->1'), snap['S05 a rx DISC pf=1 cmd=1'])
        # live report 21.12. (TNN 1.79, EAX): FRMR on an established link resets it with SABM(E) (S2), the session
        # stays; before: DISC (S4), the session was gone
        for st in range(5, 17):
            self.assertEqual(snap[f'S{st:02d} a rx FRMR pf=0 cmd=0'], 'frmr_reset_loop link_reset_own ->2')    # 22.12.: loop guard asked first


if __name__ == '__main__':
    unittest.main()

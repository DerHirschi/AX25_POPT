"""
PoPT - AX25 L3 State Tab
"""

import logging
import time
from ax25.ax25_l2.ax25dec_enc import describe_frmr
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

###########################################################################
###########################################################################
###########################################################################
# GCV-102 (Jagd R83 J83-4): a DISC of the peer again within this time after the DISC we answered with UA is its copy
# (AXIP, AX-DUPE: the datagram twice): no DM to it - the peer connects again at once after our UA, the DM came after
# its new SABM and refused it. A repeat after its T1 (our UA lost) comes later and gets DM as before.
DISC_COPY_S = 2.0


class DefaultStat(object):
    stat_index = 0  # ENDE Verbindung wird gelöscht...

    def __init__(self, ax25_conn):
        self._ax25conn = ax25_conn
        self._since = time.time()       # entered this state (DM cause log, KOORDINATION>AX25-89)
        self._rx_flag = ''
        # Incoming Frame
        self._pf     = False
        self._cmd    = False
        # CTL TAB
        self._ctl_tab = {
            'SABME':    self._rx_SABME,
            'SABM':     self._rx_SABM,
            'DISC':     self._rx_DISC,
            'UA':       self._rx_UA,
            'DM':       self._rx_DM,
            'RR':       self._rx_RR,
            'RNR':      self._rx_RNR,
            'REJ':      self._rx_REJ,
            'I':        self._rx_I,
            'FRMR':     self._rx_FRMR,
            'UI':       self._rx_UI,
            'XID':      self._rx_XID,
            'SREJ':     self._rx_SREJ,
        }

    def _change_state(self, zustand_id=1):
        self._left = True       # this state object is no longer the active one (see S6._state_cron)
        self._ax25conn.change_l3_state(zustand_id)

    def state_rx_handle(self, ax25_frame):
        if ax25_frame.ctl_byte.flag not in self._ctl_tab:
            logger.warning(f"Unknown CLT-Byte:{ax25_frame.ctl_byte.flag}")
            return
        self._pf    = ax25_frame.ctl_byte.pf
        self._cmd   = ax25_frame.ctl_byte.cmd
        self._rx_flag = ax25_frame.ctl_byte.flag
        if getattr(self._ax25conn, 'app_bind', None) is not None:
            self._app_event(ax25_frame)
        diag = self._ax25conn.__dict__.get('diag')      # D3b; __dict__: stand-ins of tests record every getattr
        if diag is None:
            self._ctl_tab[ax25_frame.ctl_byte.flag]()
            return
        self._diag_rx(diag, ax25_frame)

    def _diag_rx(self, diag, ax25_frame):
        """ D3b station debug: REJ/SREJ received; a resend while this frame is handled is marked with its type """
        conn = self._ax25conn
        flag = ax25_frame.ctl_byte.flag
        if flag in ('REJ', 'SREJ'):
            diag.event('rej_rx' if flag == 'REJ' else 'srej_rx', nr=int(ax25_frame.ctl_byte.nr), pf=bool(self._pf),
                       vs=int(getattr(conn, 'vs', 0)), vr=int(getattr(conn, 'vr', 0)))
        conn._diag_why = flag.lower()
        try:
            self._ctl_tab[flag]()
        finally:
            conn._diag_why = ''

    def _rx_XID(self):
        """ XID (AX.25 2.2 4.3.3.7, PLAN_PROTOKOLL P4): parameter negotiation on an established link; a command
            is always answered (P-5). Before the link is up: ignored (DEBUG), as before P4 (then: WARNING).
            Modulo 128 only (R22a): handle_XID ignores it on a modulo-8 link. """
        if self.stat_index >= 5:
            self._ax25conn.handle_XID(self._cmd, self._pf)
        else:
            logger.debug(f"XID in state {self.stat_index} ignored")

    def _rx_SREJ(self):
        """ SREJ (AX.25 2.2 4.3.2.4, PLAN_PROTOKOLL P4c): the peer asks for the one frame N(R). PoPT offers no
            SREJ in XID, so a correct station does not send it; if one does, the frame goes again (P-5/X7c: "SREJ
            without negotiation like REJ", which in PoPT also repeats one frame). Before: WARNING, no reaction. """
        if self.stat_index >= 5:
            self._ax25conn.resend_SREJ(self._pf)        # modulo 128 only, n2 reset there (R22a)
        else:
            logger.debug(f"SREJ in state {self.stat_index} ignored")

    def _app_event(self, ax25_frame):
        """ Remote link reset (SABM while connected, or SABME if EAX.25 takes it) and FRMR for an app binding
        (TNC2 emulator). A SABME that eax_mode 'off' ignores is no reset (DEV-TNC, KOORDINATION>TNC-9). """
        emit = getattr(self._ax25conn, '_emit_event', None)
        if emit is None:
            return
        flag = ax25_frame.ctl_byte.flag
        if self.stat_index >= 5 and (flag == 'SABM' or (flag == 'SABME' and self._eax_accepted())):
            emit('reset', {'dir': 'fm'})
        elif flag == 'FRMR' and self.stat_index >= 2:
            # the whole information field: 3 octets (modulo 8) or 5 (EAX.25, modulo 128); before always the
            # last 3, wrong for EAX (TNC>AX25-22). Frames without frmr_raw (stand-ins): the last 3 as before
            raw = getattr(ax25_frame, 'frmr_raw', None) or bytes(getattr(ax25_frame, 'data_bytes', b''))[-3:]
            info = {'dir': 'fm', 'frmr': bytes(raw)}
            frmr = getattr(ax25_frame, 'frmr_info', None)
            if isinstance(frmr, dict):
                info['frmr_text'] = describe_frmr(frmr)
            emit('frmr', info)

    def _eax_accepted(self) -> bool:
        """ EAX.25 (PLAN_PROTOKOLL P3c): SABME is taken unless the port says eax_mode 'off' """
        mode = getattr(self._ax25conn, 'eax_mode', None)
        return mode is not None and mode() != 'off'

    def _rx_SABME(self):
        """ EAX.25: like SABM, but the link runs modulo 128. eax_mode 'off': ignored as before """
        if not self._eax_accepted():
            return
        if self.stat_index >= 5 or (self.stat_index == 2
                                    and getattr(self._ax25conn, '_own_link_reset', False) is True):
            self._ax25conn._own_link_reset = False
            self._link_reset(128)
            return
        self._ax25conn.set_modulo(128)
        self._rx_SABM()

    def _link_reset(self, modulo: int):
        """ SABM (modulo 8) / SABME (128) in a connected state (S5-S16): the peer resets the link (AX.25 2.2,
            Linux). One UA, counters 0, unacknowledged data again, peer busy and REJ cleared: S5, or S8 while we
            are busy ourselves (RNR after the UA). See AX25Conn.link_reset_by_peer.
            R53: after PEER_RESET_BUNDLES_MAX bundles of SABM without progress DISC instead (peer_reset_loop). """
        if self.stat_index >= 5 and self._ax25conn.__dict__.get('_sabm_repeat'):
            # a copy or repeat of the peer's last SABM (AX25Conn._sabm_is_repeat): UA, the link stays as it is
            conn = self._ax25conn
            logger.debug(f"Conn {conn.uid}: SABM again shortly after the last one, UA without a second reset")
            taken = getattr(conn, '_sabm_repeat_taken', None)
            if taken is not None:
                taken(modulo)                   # a real reset of the peer? its next frame tells (R53-REP-1)
            waiting = [f for f in conn.tx_buf_ctl if f.ctl_byte.flag == 'UA']
            if waiting:                         # one UA however often the SABM comes (TNN repeats, TESTBBS N1)
                return
            conn.send_UA(self._pf)
            if conn.is_RNR and conn.__dict__.get('_sabm_pending') is None:
                # R53-REP-7: not while undecided - after a real reset the RNR's old N(R) is an N(R) error for
                # the peer, it resets again (busy 30 s: 295 resets). The RNR follows the decision (reset:
                # link_reset_by_peer; copy: the next frame in state 8)
                ua = conn.tx_buf_ctl[-1]
                conn.send_RNR()                 # replaces the buffer: the UA goes first
                conn.tx_buf_ctl.insert(0, ua)
            return
        loop = getattr(self._ax25conn, 'peer_reset_loop', None)
        if self.stat_index >= 5 and loop is not None and loop() is True:
            conn = self._ax25conn
            conn.tx_buf_ctl = []            # no I frame or S frame of the old round before the DISC
            conn.tx_buf_2send = [f for f in conn.tx_buf_2send if f.ctl_byte.flag not in ('I', 'RR', 'RNR', 'REJ')]
            self._ax25conn.send_DISC()
            self._ax25conn.set_T1()
            self._change_state(4)
            return
        self._ax25conn.link_reset_by_peer(modulo, self._pf)
        new_state = 8 if self._ax25conn.is_RNR else 5
        if new_state != self.stat_index:
            self._change_state(new_state)

    def _rx_SABM(self):
        self._cleanup()

    def _rx_UI(self):
        pass

    def _rx_DISC(self):
        """UA, wenn der DISC-Block ohne Poll empfangen wurde."""
        if self._cmd or not self._pf:
            self._ax25conn.send_UA(self._pf)
            self._ax25conn._peer_disc_at = time.time()      # GCV-102: S1 answers a copy of it with nothing
        self.S1_end_connection()

    def _rx_UA(self):
        """ UA in the data phase (S6..S16; S5 and the set-up states have their own): ignored, as Linux does
            (ax25_std_in.c state 3/4). A deviation: AX.25 2.0 (2.4.6) and the 2.2 SDL (DL-ERROR C, then establish
            data link) set the link up again. R41b (AX-D3, decision DEV-Koordination): copies of a UA are real on
            AXIP; before, PoPT set the link up again (SABM, S2) and the next copy went through S2 _accept, which
            cleared the user's send buffer. """
        if self.stat_index >= 5:
            logger.info(f"Conn {self._ax25conn.__dict__.get('uid', '?')}: unexpected UA in state {self.stat_index} "
                        f"ignored")

    def _rx_DM(self):
        """ DM while connected (S5..S16): the peer has no link any more. AX.25 2.2 SDL (Connected and Timer
            Recovery, "DM": error E, disconnected): no DISC of our own - the peer answered it with one more DM.
            Before: DISC, then the end (TNN capture 22.12.: a peer ends its links with DM every few minutes). """
        if self.stat_index:
            self.S1_end_connection()


    def _rx_RR(self):
        pass

    def _rx_RNR(self):
        pass

    def _rx_REJ(self):
        pass

    def _rx_I(self):
        if self.stat_index:
            # self._ax25conn.set_T1(stop=True)
            self._prozess_I_frame()

    def _rx_FRMR(self):
        if self.stat_index >= 5:
            # connected (S5-S16): link reset, not DISC (AX.25 2.0 / 2.2 SDL; TNN in its frame reject state takes
            # SABM(E) and keeps the session). Before: DISC, the session was gone (live report 21.12.)
            loop = getattr(self._ax25conn, 'frmr_reset_loop', None)
            if loop is None or loop() is not True:
                self._ax25conn.link_reset_own()
                self._change_state(2)
                return
            # FRMR after every reset (live TEST03 22.12.): DISC as below, no endless resets
        if self.stat_index:
            self._ax25conn.send_DISC()
            self._ax25conn.set_T1()
            self._change_state(4)

    def tx(self):
        pass

    def _send_to_link(self, inp: b''):
        self._ax25conn.send_to_link(inp)

    def _state_cron(self):
        pass

    def cron(self):
        """Global Cron"""
        # TODO Move up
        ###########
        # TODO Connection Timeout
        # if self.stat_index:
        if self._ax25conn.n2 > self._ax25conn.parm_N2:
            diag = self._ax25conn.__dict__.get('diag')      # D3b; __dict__: see state_rx_handle
            if diag is not None:
                diag.event('n2_fail', n2=int(self._ax25conn.n2), parm_n2=int(self._ax25conn.parm_N2),
                           state=self.stat_index)
            self._n2_fail()
        else:
            t1 = self._ax25conn.t1
            if time.time() > t1 and t1 and self._t1_held():
                pass                                # TX confirmation rule 6: the T1 anchor is still at the TNC
            elif time.time() > t1 and t1 and self._dama_rest():
                pass                                # AX83-6: DAMA slave, the master polls - T1 rests
            elif time.time() > t1:
                diag = self._ax25conn.__dict__.get('diag')
                firing = self._ax25conn.__dict__
                firing['_t1_firing'] = bool(t1)     # P99 (2): a poll now is one because T1 ran out (link_timing)
                try:
                    if diag is None:
                        self._t1_fail()
                    else:
                        self._diag_t1(diag, t1)
                finally:
                    firing['_t1_firing'] = False
            if time.time() > self._ax25conn.t3 and not getattr(self, '_left', False):
                # R41: not when T1 just changed the state (its poll already went out; before, a T1 poll and a
                # T3 poll went out in the same tick). The new state sees T3 at its next cron
                self._t3_fail()
        self._state_cron()  # State Cronex
        """
        if self.stat_index == 0:
            self.cleanup()
        """

    def _dama_rest(self) -> bool:
        """ AX83-6 (KOORDINATION>CORE-343): a DAMA slave with an active master may not send unasked - a T1 expiry
            while it waits for the poll is none (no poll of ours, no RC). Before: T1 ran out on an idle send
            buffer (only held frames pushed T1 on), _t1_fail polled and counted N2 while the master was quiet. When
            the master is lost (lost_s), T1 counts again at once. Looked up on the class: test doubles have none """
        conn = self._ax25conn
        slave_now = getattr(type(conn), '_dama_slave_now', None)
        return bool(callable(slave_now) and slave_now(conn) is True)

    def _t1_held(self) -> bool:
        hold = getattr(self._ax25conn, 't1_hold', None)     # light test doubles have none
        return bool(callable(hold) and hold() is True)

    def _diag_t1(self, diag, t1):
        """ D3b: T1 ran out (t1 0 = stopped: _t1_fail is called every tick then, no event) """
        conn = self._ax25conn
        conn._diag_why = 't1'
        try:
            self._t1_fail()
        finally:
            conn._diag_why = ''
        if t1:
            diag.event('t1_exp', n2=int(conn.n2), unack=len(getattr(conn, 'tx_buf_unACK', None) or ()),
                       state=self.stat_index)

    def _cleanup(self):
        # print('STATE 0 Cleanup')
        self._ax25conn.conn_cleanup()

    def S1_end_connection(self, reconn=True):
        self._change_state(1)
        self._ax25conn.end_connection(reconn)

    def S0_end_connection(self):
        self._change_state(0)
        self._cleanup()

    def _t1_fail(self):
        pass
        # self.cleanup()

    def _t3_fail(self):
        self._cleanup()

    def _n2_fail(self):
        self._cleanup()

    def _reject(self):
        self._log_dm()
        self._ax25conn.send_DM()
        self.S1_end_connection()

    def _log_dm(self):
        """ KOORDINATION>AX25-89 (Telnet soak: rare DM on the SABM of a new login): why a frame of the peer got DM -
            the state of the link, how long it is in it, its DISC count and a pending 2a decision. INFO, throttled
            per link and state """
        conn = self._ax25conn
        uid = str(conn.__dict__.get('uid', '?'))       # __dict__: the golden stand-in records every getattr
        log_throttled(logger, logging.INFO, ('l2_dm', uid, self.stat_index, self._rx_flag),
                      f"Conn {uid}: DM to {self._rx_flag or '?'}{'+' if self._pf else ''} in state "
                      f"{self.stat_index} ({type(self).__name__}) for {time.time() - self._since:.1f} s, "
                      f"N2 {conn.__dict__.get('n2', '?')}, 2a pending {conn.__dict__.get('_sabm_pending') is not None}")

    def _prozess_I_frame(self):
        return self._ax25conn.process_I_frame()

    def _delUNACK(self):
        return self._ax25conn.delUNACK()

    def _ack_stop_t1(self):
        """ R41b (AX-D2, AX.25 2.2 'check I frame acknowledged'): an RR stops T1 only when nothing is left
            unacknowledged; with frames still open T1 keeps running (delUNACK restarts it on progress). Before,
            every RR stopped it, the next cron took the stopped T1 as run out and sent all open frames again at
            once (a partial or late RR: repeat after 67 ms, TestBBS capture 22.12.) """
        if not self._ax25conn.tx_buf_unACK:
            self._ax25conn.set_T1(stop=True)

    def _final(self) -> bool:
        """ a response with F = 1: the answer to our poll (timer recovery) """
        return bool(self._pf) and not self._cmd

    def _n2_reset(self):
        """ N2 polls without a final in the data phase: link reset (AX.25 2.0 2.4.6, 2.2 'establish data link').
            R41b (AX-D3): as the reset after FRMR (link_reset_own): unacknowledged frames go out again as new ones
            after the UA, the user's data stays, no new session. Before: SABM, S2, and the UA went through
            S2 _accept, which cleared the send buffer. """
        conn = self._ax25conn
        start = conn.__dict__.get('_recovery_rx')
        if start is not None and getattr(conn, 'rx_frame_count', None) == start:
            # R42 c1 (decision DEV-Plan-Protokoll AX25-28, a PoPT deviation from 2.2 'establish data link'): not one
            # frame of the peer since the recovery began - it is gone, a second N2 round with SABM only doubles the
            # time. Give up as up to R41 (DISC). A peer that answered without F (AX-D3) gets the reset below
            conn.handle_link_lost()
            self.S1_end_connection(reconn=False)
            return
        conn.link_reset_own(why=f'no final after {int(conn.n2)} polls from')
        self._change_state(2)

    def _busy_poll(self, final_state: int, rnr: bool):
        """ R41b (AX-S2, AX.25 2.0 2.4.4.7 / 2.2 peer busy): the peer said RNR. T1 runs while it is busy (started
            here if it was stopped); on expiry it is polled (RR/RNR P), RC + 1, S12/S13. Before: nothing until
            T3 - a lost RR of the peer held the link for minutes. """
        conn = self._ax25conn
        if not conn.t1:
            conn.set_T1()
            return
        if rnr:
            conn.send_RNR(pf_bit=True, cmd_bit=True)
        else:
            conn.send_RR(pf_bit=True, cmd_bit=True)
        self._recovery_begins()
        conn.n2 += 1
        conn.set_T1()
        self._change_state(final_state)

    def _t1_recovery(self, final_state: int) -> bool:
        """ AX.25 2.2, T1 expiry in the information transfer state with frames outstanding: transmit enquiry
            (RR, or RNR while we are busy ourselves, command with P = 1), RC + 1, T1 again, timer recovery
            (S7 / S11). The response with F = 1 tells by its N(R) what arrived; only the rest goes out again
            (S7/S11 -> S5/S8 with T1 stopped: the next cron repeats from N(R)). Before (up to R40): at the first
            T1 expiry all unacknowledged I frames went out again, then four times one, a poll only after that
            (live capture 22.12.: peers that acknowledge late or only on a poll answered each copy with REJ).
            T1 stopped (0, after an acknowledgement or a final) is no expiry: False, the caller repeats as before. """
        conn = self._ax25conn
        if not conn.t1 or not conn.tx_buf_unACK:
            return False
        if conn.is_RNR:
            conn.send_RNR(pf_bit=True, cmd_bit=True)
        else:
            conn.send_RR(pf_bit=True, cmd_bit=True)
        self._recovery_begins()
        conn.n2 += 1
        conn.set_T1()
        self._change_state(final_state)
        return True

    def _recovery_begins(self):
        """ R42 c1: the first poll of a timer recovery (RC 0 -> 1) notes the peer's frame count; _n2_reset tells by it
            whether the peer sent anything since """
        conn = self._ax25conn
        if not conn.n2:
            conn._recovery_rx = getattr(conn, 'rx_frame_count', None)

class S1Frei(DefaultStat):  # INIT RX
    """
    I mit |I ohne |RR mit |RR ohne|REJ mit|REJ ohne|RNR mit | RNR ohne| SABM    | DISC
    DM            | DM    |       | DM    |        | DM     |         | UA,S5 3)| DM 4)
    """
    stat_index = 1  # FREI

    def _rx_SABME(self):
        """ EAX.25 (P3c): accepted (UA, link modulo 128) unless the port has eax_mode 'off'.
        Off: AX.25 2.2 4.3.3.2 - a TNC that cannot accept SABME answers DM. Before: no answer, the caller (Dire Wolf, Linux, TNN) repeated SABME
        until N2/its own fallback. With DM it falls back to SABM at once (PLAN_PROTOKOLL P1).
        Caveat: the strict 2.2 SDL treats DM in "Awaiting v2.2 Connection" as a refusal; Dire Wolf
        (ax25_link.c) and Linux (ax25_std_in.c) deliberately fall back to SABM on DM with F=1 instead.
        A spec-strict peer would give up rather than fall back; FRMR would be the 2.0-typical answer.
        DM always goes out with F=1 (DMcByte), also on SABME with P=0 (2.2: F=P); old behaviour of
        every DM, harmless, and exactly what the fallback of both peers keys on. """
        if not self._eax_accepted():
            self._reject()
            return
        self._ax25conn.set_modulo(128)
        self._rx_SABM()

    def _rx_XID(self):
        """ XID command before the link (AX.25 2.2 4.3.3.7: a command is answered; KOORDINATION B5 of the 3 h TNN
            corpus: two 2.2 stations asked every 5 s for 3 h, TNN never answered, they never connected).
            Answered with our values (XID response, F = P). eax_mode 'off' (no 2.2 on this port) or a field that
            does not parse: DM, the peer falls back to SABM (as on SABME with 'off'). A response: ignored.
            One answer per station in parm_eax_xid_answer_s (default 60 s; PLAN-PROTOKOLL>AX25-16 SOLL 1): within
            it the XID stays unanswered as before B5. """
        if not self._cmd:
            logger.debug("XID response in state 1 ignored")
            return
        if not self._ax25conn.xid_setup_answer_due():
            return
        if not self._eax_accepted() or not self._ax25conn.handle_XID_setup(self._pf):
            self._reject()

    def _rx_SABM(self):
        if getattr(self._ax25conn, '_digi_rx', False) is not True:
            # the caller's link of a digi: channel and announcement when the digi joins it (accept_digi_rx)
            self._ax25conn.insert_new_connection()
            self._ax25conn.accept_connection()
        self._ax25conn.send_UA(self._pf)
        self._change_state(5)
        if hasattr(self._ax25conn, 'xid_setup_apply'):
            self._ax25conn.xid_setup_apply()    # values of an XID before the link (B5), modulo 128 only
        self._ax25conn.n2 = 0
        self._ax25conn.set_T1(stop=True)
        self._ax25conn.set_T2(stop=True)
        self._ax25conn.set_T3()
        self._ax25conn.start_cli()  # C-text and so on; held back on auto routing ports (U-6)

        # Handle Incoming Connection

    def _rx_DISC(self):
        conn = self._ax25conn
        at = getattr(conn, '__dict__', {}).get('_peer_disc_at')
        if at is not None and 0 <= time.time() - at < DISC_COPY_S:
            # GCV-102: the copy of the DISC we answered with UA just now - one copy, no DM, no second end
            conn._peer_disc_at = None
            logger.debug(f"Conn {getattr(conn, 'uid', '')}: copy of the DISC after our UA, no DM")
            return
        self._reject()
        """
        self.ax25conn.send_DM()
        self._change_state(4)
        """

    def _rx_UA(self):
        self._change_state(0)
        self._ax25conn.set_T1(stop=True)

    def _rx_DM(self):
        self._change_state(0)
        self._ax25conn.set_T1(stop=True)

    def _rx_RR(self):
        if self._pf:
            self._reject()
        """
        self._change_state(0)
        self._ax25conn.set_T1(stop=True)
        """

    def _rx_RNR(self):
        if self._pf:
            self._reject()
        """
        self._change_state(0)
        self._ax25conn.set_T1(stop=True)
        """

    def _rx_REJ(self):
        if self._pf:
            self._reject()
        """
        self._change_state(0)
        self._ax25conn.set_T1(stop=True)
        """

    def _rx_I(self):
        if self._pf:
            self._reject()
        """
        self._change_state(0)
        self._ax25conn.set_T1(stop=True)
        """

    def _rx_FRMR(self):
        self._change_state(4)

    def _t1_fail(self):
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        """
        if self.ax25conn.is_link_remote:
            parm_n2 = self.ax25conn.parm_N2
        else:
            parm_n2 = 3
        """
        parm_n2 = 3
        if self._ax25conn.n2 > parm_n2:
            # print("S1 t1 FAIL > N2")
            self._change_state(0)

    def _t3_fail(self):
        # print("S1 t3 FAIL")
        self._change_state(0)

class S2Aufbau(DefaultStat):  # INIT TX
    stat_index = 2  # AUFBAU Verbindung Aufbau

    def tx(self):
        """ NOT USED... CLEANUP !!!"""
        pass

    def _own_reset(self) -> bool:
        return getattr(self._ax25conn, '_own_link_reset', False) is True

    def _rx_SABM(self):
        if self._own_reset():
            # both sides reset at once: take the peer's (UA), the session stays
            self._ax25conn._own_link_reset = False
            self._link_reset(8)
            return
        # R41b (AX-S1, AX.25 2.0 2.4.3.5.2): both called at once - answer the peer's SABM with UA and take the link
        # (the peer's UA to ours then comes in S5 and is ignored). Before: the link was taken without a UA, the
        # peer kept calling until its T1
        if getattr(self._ax25conn, '_eax_sent', False):
            # AX83-3 (KOORDINATION>CORE-343): we called with SABME, the peer with SABM at once - modulo 8, the
            # smaller one both can do. The peer leaves our SABME unanswered (_rx_SABME below), our link runs
            # on its SABM. Before: we took the link modulo 8 by chance, the peer modulo 128 - nothing passed
            self._ax25conn.set_modulo(8)
        self._ax25conn.send_UA(self._pf)
        self._accept()

    def _rx_SABME(self):
        if not self._eax_accepted() or self._own_reset():
            super()._rx_SABME()
            return
        if not getattr(self._ax25conn, '_eax_sent', False):
            # AX83-3: we called with SABM, the peer with SABME at once - no UA to it (that would make the peer
            # modulo 128 while it takes our SABM modulo 8): it answers our SABM with UA (_rx_SABM above) and the
            # link is modulo 8 on both sides
            logger.debug(f"Conn {getattr(self._ax25conn, 'uid', '')}: SABME while our SABM is open: "
                         f"not answered, modulo 8")
            return
        # both called with SABME at once: UA, modulo 128 on both sides (R41b as for SABM / SABM)
        self._ax25conn.set_modulo(128)
        self._ax25conn.send_UA(self._pf)
        self._accept()

    def _rx_DISC(self):
        if self._own_reset():
            self._ax25conn._own_link_reset = False
            self._ax25conn.send_UA(self._pf)
            self.S1_end_connection()
            return
        self._reject()

    def _rx_UA(self):
        if self._own_reset():
            # UA to our link reset after FRMR: no new session (no accept, C text, XID), data goes on
            self._ax25conn.own_link_reset_done()
            self._ax25conn.set_T1(stop=True)    # R41c (L12): as below, the kept data goes at once
            self._change_state(8 if self._ax25conn.is_RNR else 5)
            return
        self._ax25conn.set_modulo_from_ua()     # UA answers our SABME (128) or SABM (8)
        if hasattr(self._ax25conn, 'xid_setup_apply'):
            self._ax25conn.xid_setup_apply()    # values of our XID before the connect (AX25-50), modulo 128 only
        self._accept()
        # R41c (L12, AX.25 2.2 SDL 'awaiting connection': UA -> stop T1, start T3): the first data goes right after
        # the UA. Before only a routing link (U-6a) stopped T1; on every other link S5 tx() waited for T1 of the
        # SABM (Dire Wolf measurement: 15 s idle after the UA via a digi at 1200 Bd)
        self._ax25conn.set_T1(stop=True)

    def _rx_DM(self):
        if self._own_reset():
            self._ax25conn._own_link_reset = False
            self.S1_end_connection()            # the peer has no link any more
            return
        if self._xid_refused('DM'):
            return
        if self._eax_fall_back('DM'):
            return
        self._reject()

    def _rx_FRMR(self):
        if self._own_reset():
            return                              # its frame reject state: our SABM(E) goes again with T1
        if self._xid_refused('FRMR'):
            return
        self._eax_fall_back('FRMR')

    def _rx_I(self):
        pass

    def _rx_XID(self):
        """ answer to our XID before the connect (KOORDINATION>AX25-50): its values are kept, now SABME (SABM if
            the peer offers modulo 8 only). Anything else (a command, no XID of ours open): ignored as before """
        if not self._cmd:
            answer = getattr(self._ax25conn, 'xid_first_answer', None)
            if answer is not None and answer() is True:
                self._connect_now()
                return
        logger.debug("XID in state 2 ignored")

    def _xid_refused(self, flag: str) -> bool:
        """ DM/FRMR to our XID before the connect: 'XID not supported', no error - connect without at once """
        refused = getattr(self._ax25conn, 'xid_first_refused', None)
        if refused is None or refused(flag) is not True:
            return False
        self._connect_now()
        return True

    def _connect_now(self):
        self._ax25conn.send_connect()
        self._ax25conn.set_T1()

    def _eax_fall_back(self, reason: str) -> bool:
        """ P3d: our SABME was refused - call again at once with SABM (eax_mode 'try') """
        if not self._ax25conn.eax_fall_back(reason):
            return False
        self._ax25conn.send_connect()
        self._ax25conn.set_T1()
        return True

    def _accept(self):
        # print("S2 - ACCEPT")
        self._ax25conn.tx_buf_2send = []  # Clean Send Buffer.
        self._ax25conn.clear_tx_buff()    # Clean Send Buffer.
        self._ax25conn.n2 = 0
        self._ax25conn.accept_connection()
        self._change_state(5)
        # GCV-53: text given during the setup (held by send_data, not in the buffer cleared above) goes now
        release = getattr(self._ax25conn, 'release_setup_held', None)
        if callable(release):
            release()

    def _reject(self):
        self._ax25conn.l2_end_reason = 'busy'       # DM on our SABM (TNN L2MBUSYF)
        self._ax25conn.send_sys_Msg_to_gui(f'*** Busy from {self._ax25conn.to_call_str}')
        self._ax25conn.send_to_link(f'*** Busy from {self._ax25conn.to_call_str}'.encode('ASCII', 'ignore'))
        self.S1_end_connection(reconn=False)

    def _state_cron(self):
        pass

    def _t1_fail(self):
        if not self._own_reset() and getattr(self._ax25conn, 'xid_first_t1', None) and \
                self._ax25conn.xid_first_t1() is True:
            self._ax25conn.set_T1()             # our XID before the connect (AX25-50); n2 counts the connect
            return
        if self._ax25conn.n2 < self._ax25conn.parm_N2:
            self._ax25conn.send_connect()
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()

    def _t3_fail(self):
        pass

    def _n2_fail(self):
        self._ax25conn.handle_N2_fail()
        self.S1_end_connection(reconn=False)

class S3sendFRMR(DefaultStat):
    stat_index = 3  # Blockrückruf

    def _rx_UA(self):
        pass

    def _rx_DM(self):
        pass

    def _rx_RR(self):
        pass

    def _rx_RNR(self):
        pass

    def _rx_REJ(self):
        pass

    def _rx_I(self):
        pass

    def _t1_fail(self):
        pass
        # Send FRMR

    def _t3_fail(self):
        pass
        # Send FRMR

    def _n2_fail(self):
        # self.ax25conn.send_SABM()
        self.S1_end_connection()

class S4Abbau(DefaultStat):
    stat_index = 4  # ABBAU

    def tx(self):
        self._ax25conn.n2 = 0
        self._ax25conn.clear_tx_buff()
        self._ax25conn.tx_buf_2send = []
        self._ax25conn.tx_buf_unACK = {}
        self._ax25conn.send_DISC()
        self._ax25conn.set_T1()

    def _rx_UA(self):
        self.end_conn()

    def _rx_DM(self):
        self.end_conn()

    def _rx_SABM(self):
        self._reject()

    def _rx_RR(self):
        pass
        """
        if self._pf:
            self.reject()
        """

    def _rx_REJ(self):
        pass
        """
        if self._pf:
            self.reject()
        """

    def _rx_I(self):
        pass
        """
        if self._pf:
            self.reject()
        """

    def _rx_RNR(self):
        pass
        """
        if self._pf:
            self.reject()
         """

    def end_conn(self):
        self.S1_end_connection()
        self._ax25conn.n2 = 100

    def _state_cron(self):
        pass

    def _t1_fail(self):
        # self._change_state(2)
        self._ax25conn.send_DISC()
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()

    def _t3_fail(self):
        pass

    def _n2_fail(self):
        self.S1_end_connection()

class S5Ready(DefaultStat):
    """
    I mit |I ohne |RR mit |RR ohne|REJ mit|REJ ohne|RNR mit | RNR ohne| SABM    | DISC
    RR    | I/RR 1)| RR   | I/- 2)| RR    | I      | RR,S9  | S9      | UA      | UA,S1
    """
    stat_index = 5  # BEREIT

    def _rx_SABM(self):
        self._link_reset(8)     # link reset by the peer (TESTBBS N1)

    def _rx_UA(self):
        pass

    def _rx_RR(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        self._ack_stop_t1()
        self._ax25conn.set_T2(stop=True)
        if self._cmd:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)

    def _rx_REJ(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        if self._pf:
            self._ax25conn.set_T1(stop=True)
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        else:
            # R41b (AX-S4, AX.25 2.0 2.4.4.6 / 2.2): REJ -> every open frame from N(R) again (go back N);
            # before only the first one, the rest waited for T1
            self._ax25conn.resend_unACK_buf()

    def axip_copy_dropped(self):
        """ R43 AX25-52: the AXIP port dropped a frame that looked like a late copy of a frame we took. It may have
        been real new data with the same bytes (modulo 8, zero blocks in a one-way flow): answer as for a frame out of
        sequence (REJ, S6), so the peer repeats from V(R) at once instead of after T1 (PP AX25-58) """
        self._ax25conn.send_REJ(pf_bit=False, cmd_bit=False)
        self._ax25conn.set_T1()
        self._change_state(6)

    def _rx_I(self):
        if not self._prozess_I_frame():
            self._ax25conn.send_REJ(pf_bit=self._pf, cmd_bit=False)
            self._ax25conn.set_T1()
            self._change_state(6)  # go into REJ_state
        else:
            #if self._pf:
            #    self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
            #elif self._ax25conn.is_tx_buff_empty():
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)

    def _rx_RNR(self):
        self._delUNACK()
        if self._pf:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        self._change_state(9)

    def tx(self):
        if time.time() < self._ax25conn.t1:
            return
        self._ax25conn.build_I_fm_raw_buf()

    def _state_cron(self):
        pass

    def _t1_fail(self):
        # TODO Move up
        if time.time() < self._ax25conn.t2:
            return
        if self._t1_recovery(7):      # R41: T1 ran out with frames outstanding: poll, S7 (AX.25 2.2)
            return
        if self._ax25conn.n2:
            # Nach 5 Versuchen
            if self._ax25conn.n2 > 4:
                # BULLSHIT ?
                self._ax25conn.send_RR(pf_bit=True, cmd_bit=True)
                self._ax25conn.set_T1()
                self._change_state(7)  # S7 Warten auf Final
                # self.rtt_timer.set_rtt_single_timer()
            else:
                if self._ax25conn.tx_buf_unACK:
                    #if self._ax25conn.n2 > 1:
                    #    self._ax25conn.resend_unACK_buf(1)
                    #else:
                    #    self._ax25conn.resend_unACK_buf()
                    self._ax25conn.resend_unACK_buf(1)
                    self._ax25conn.n2 += 1
                else:
                    # n2 left over from an earlier retry, nothing unacknowledged: new data may go
                    # (before: nothing happened until the peer sent RR/poll; live test 2026-12-20)
                    self._ax25conn.n2 = 0
                    if not (self._ax25conn.t3 and time.time() > self._ax25conn.t3):
                        # T3 also ran out: _t3_fail polls in this same cron; data goes after the final
                        self._ax25conn.build_I_fm_raw_buf()
        else:
            if self._ax25conn.tx_buf_unACK:
                self._ax25conn.resend_unACK_buf()
                self._ax25conn.n2 += 1
                return
            # if not self._ax25conn.tx_buf_unACK:
            self._ax25conn.build_I_fm_raw_buf()

    def _t3_fail(self):
        self._ax25conn.send_RR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(7)  # S7 Warten auf Final
        # self.rtt_timer.set_rtt_single_timer()

class S6sendREJ(DefaultStat):
    """
    REJ sent: we wait for the rejected I frame of the peer. Our own I frames still go out
    (TNN l2tx.c itxok()/sdoi() send in L2SRS; AX.25 2.2 "reject exception" only concerns receiving).
    Before, new data waited for T1 + poll + final (live test 2026-12-20: L3RTT echo 9-13 s late).
    """
    stat_index = 6  # REJ ausgesandt

    def tx(self):
        if time.time() < self._ax25conn.t2:
            return
        self._ax25conn.build_I_fm_raw_buf()

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        if self._prozess_I_frame():
            if self._pf:
                self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
            elif self._ax25conn.is_tx_buff_empty:
                self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
            self._change_state(5)
        elif self._pf:
            # still not the rejected frame, but a poll: tell the peer V(R) (AX.25 2.2 REJ exception: I with P
            # -> RR F). Before: no answer, the peer polled again until its T1/N2 (TESTBBS N1)
            conn = self._ax25conn
            if not any(f.ctl_byte.flag == 'REJ' for f in conn.__dict__.get('tx_buf_ctl') or ()):  # __dict__: doubles
                conn.REJ_is_set = False
            # AX83-4 (KOORDINATION>CORE-343): our REJ still waits for T2 (every I frame of the burst restarts it):
            # send_RR turns it into REJ F. Before, REJ_is_set was cleared first and the RR F replaced the REJ - on
            # a long modulo-128 burst the peer never heard of the gap, only RR F N(R) again and again
            conn.send_RR(pf_bit=True, cmd_bit=False)

    def _rx_REJ(self):

        self._ax25conn.n2 = 0
        self._delUNACK()
        if self._pf:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        else:
            # R41b (AX-S4, AX.25 2.0 2.4.4.6 / 2.2): REJ -> every open frame from N(R) again (go back N);
            # before only the first one, the rest waited for T1
            self._ax25conn.resend_unACK_buf()

    def _rx_RR(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        # if self._pf or self._cmd:
        if self._cmd:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
            self._ax25conn.set_T1()
            self._ax25conn.set_T2(stop=True)

    def _rx_RNR(self):
        self._delUNACK()
        if self._pf:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        self._change_state(15)

    def _state_cron(self):
        # new data while waiting for the rejected frame (build_I_fm_raw_buf: only with nothing unacknowledged).
        # Not after _t1_fail/_t3_fail of this cron sent a poll (S7): no I frames while a poll is open (TNN sdoi)
        if not getattr(self, '_left', False):
            self.tx()

    def _t1_fail(self):
        # S6 now sends I frames. When the peer acks all of them, delUNACK stops T1 and T2 (t1 = t2 = 0);
        # "T1 stopped" is no timeout here: restart it as the REJ recovery timer (as on entry via
        # S5._rx_I) instead of polling at once into the peer's running transmission (half-duplex radio)
        if not self._ax25conn.t1:
            self._ax25conn.set_T1()
            return
        if time.time() < self._ax25conn.t2:
            return
        self._ax25conn.send_RR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(7)  # S7 Warten auf Final

    def _t3_fail(self):
        self._ax25conn.send_RR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(7)  # S7 Warten auf Final

    def _n2_fail(self):
        self._n2_reset()

class S7WaitForFinal(DefaultStat):
    stat_index = 7  # Warten auf Final

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        if self._prozess_I_frame():
            # self._change_state(5)
            if self._pf:
                self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
            elif self._ax25conn.is_tx_buff_empty:
                self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=True)
        elif self._pf:
            # a repeated or out-of-sequence I frame with P is a poll as well: RR F with our V(R) (as S6).
            # Before: no answer (B3 replay: TNN repeated its I frame with P until N2)
            self._ax25conn.send_RR(pf_bit=True, cmd_bit=False)

    def _poll_of_peer(self) -> bool:
        """ A command with P = 1 is the peer's poll, not the final we wait for: answer it with F = 1 (AX.25 2.0
            2.4.4.x / 2.2 SDL timer recovery: 'enquiry response') and keep waiting for our final. Only a response
            with F = 1 ends the wait. Before, every RR/REJ/RNR with the P/F bit counted as our final: the peer's
            poll went unanswered (KOORDINATION B3, replay of the live corpus: TNN polled again until its N2). """
        if not (self._pf and self._cmd):
            return False
        self._ax25conn.send_RR(pf_bit=True, cmd_bit=False)
        return True

    def _rx_REJ(self):
        if self._final():
            self._ax25conn.n2 = 0
        self._delUNACK()
        if self._poll_of_peer():
            return
        #self._ax25conn.set_T1(stop=True)
        # Maybe all ? or Automode ?
        # self.ax25conn.set_T1()    ?????????
        # self._ax25conn.set_T1()
        if self._pf:
            #self._ax25conn.resend_unACK_buf(1)
            self._ax25conn.set_T1(stop=True)
            self._change_state(5)
        else:
            self._ax25conn.send_RR(pf_bit=True, cmd_bit=True)
            self._ax25conn.set_T1()

    def _rx_RR(self):
        # R41b: RC (n2) = 0 only with the final to our poll (AX.25 2.2 timer recovery, TNN 2.4.4.9). Before every
        # RR reset it: a peer sending RR without F held the link polling for ever (Plan-Protokoll 70)
        if self._final():
            self._ax25conn.n2 = 0
        self._delUNACK()
        if self._poll_of_peer():
            return
        if self._pf:
            # self.rtt_timer.rtt_single_rx()
            self._ax25conn.set_T1(stop=True)
            self._ax25conn.set_T2(stop=True)
            self._change_state(5)

    def _rx_RNR(self):
        self._delUNACK()
        if self._poll_of_peer():
            self._change_state(12)          # the peer is busy, our poll is still open
            return
        if self._pf:
            # self.rtt_timer.rtt_single_rx()
            self._ax25conn.set_T1(stop=True)
            self._ax25conn.set_T2(stop=True)
            self._change_state(9)
        else:
            self._change_state(12)

    def _state_cron(self):
        pass

    def _t1_fail(self):
        """ T1 ran out again while our poll is open (n2 >= 1): RR P again (2.2 'transmit enquiry'). R42: the I frame
            with P as the second enquiry (AX25-26 b, 3205ba62) is withdrawn - in the radio model it doubled the I
            repetitions without TX confirmation (digi/busy 379 -> 891, REJ 99 -> 245, throughput -11 %) and cost
            more than it saved with it (179 against 114); the frame mostly still waited at the TNC or the peer
            had it (DEV-AX25 measurement 22.12.). """
        conn = self._ax25conn
        conn.send_RR(pf_bit=True, cmd_bit=True)
        conn.n2 += 1
        conn.set_T1()

    def _t3_fail(self):
        pass

    def _n2_fail(self):
        self._n2_reset()

class S8SelfNotReady(DefaultStat):
    stat_index = 8  # nicht bereit

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        self._prozess_I_frame()
        self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)

    def _rx_RR(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        # if self._pf or self._cmd:
        if self._cmd:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
            self._ax25conn.set_T2(stop=True)
            self._ack_stop_t1()

    def _rx_REJ(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        #self._ax25conn.set_T2(stop=True)
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
        else:
            self._ax25conn.resend_unACK_buf()     # R41b AX-S4: go back N

    def _rx_RNR(self):
        self._delUNACK()
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
        self._change_state(10)

    def _state_cron(self):
        pass

    def _t1_fail(self):
        if time.time() > self._ax25conn.t2:
            if self._t1_recovery(11):     # R41: poll with RNR (we are busy), S11 (AX.25 2.2 timer recovery)
                return
            # Nach 5 Versuchen
            if self._ax25conn.n2:
                if self._ax25conn.n2 > 4:
                    # BULLSHIT ?
                    self._ax25conn.send_RNR(pf_bit=True, cmd_bit=True)
                    self._ax25conn.set_T1()
                    self._change_state(11)  # S7 Warten auf Final
                    # self.rtt_timer.set_rtt_single_timer()
                else:
                    if self._ax25conn.tx_buf_unACK:
                        self._ax25conn.resend_unACK_buf(1)
                        self._ax25conn.n2 += 1
            else:
                if self._ax25conn.tx_buf_unACK:
                    self._ax25conn.resend_unACK_buf()
                    self._ax25conn.n2 += 1
                    return
                #if not self._ax25conn.tx_buf_unACK:
                self._ax25conn.build_I_fm_raw_buf()
                # self._ax25conn.set_T1()

    def _t3_fail(self):
        self._ax25conn.send_RNR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(11)  # S7 Warten auf Final
        # self.rtt_timer.set_rtt_single_timer()

    def _n2_fail(self):
        pass

class S9DestNotReady(DefaultStat):
    stat_index = 9  # Gegenstelle nicht bereit

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        if self._prozess_I_frame():
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        else:
            self._ax25conn.send_REJ(pf_bit=self._pf, cmd_bit=False)
            self._change_state(15)

    def _rx_RR(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        # if self._pf or self._cmd:
        if self._cmd:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        self._ack_stop_t1()
        self._change_state(5)

    def _rx_REJ(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        # self._ax25conn.set_T2(stop=True)
        if self._pf:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        self._change_state(5)

    def _rx_RNR(self):
        # self._change_state(10)
        self._delUNACK()
        if self._pf:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)

    def _t1_fail(self):
        self._busy_poll(12, rnr=False)

    def _t3_fail(self):
        self._ax25conn.send_RR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(12)  # S7 Warten auf Final

    def _n2_fail(self):
        self._n2_reset()

class S10BothNotReady(DefaultStat):
    stat_index = 10  # Beide Seiten nicht bereit

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        self._prozess_I_frame()
        self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)

    def _rx_RR(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        # if self._pf or self._cmd:
        if self._cmd:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
            self._ack_stop_t1()

        self._change_state(8)

    def _rx_REJ(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        #self._ax25conn.set_T2(stop=True)
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
        self._change_state(8)

    def _rx_RNR(self):
        # self._change_state(10)
        self._delUNACK()
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)

    def _t1_fail(self):
        self._busy_poll(13, rnr=True)

    def _t3_fail(self):
        self._ax25conn.send_RNR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(13)  # S7 Warten auf Final

    def _n2_fail(self):
        self._n2_reset()

class S11SelfNotReadyFinal(DefaultStat):
    stat_index = 11  # Selber nicht bereit und auf Final warten

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        self._prozess_I_frame()
        self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)

    # R41b (Plan-Protokoll SOLL 1): only a response with F = 1 is our final; a command with P is the peer's poll
    # (RNR F as we are busy, our poll stays open), as S7/S12. Before every RR/REJ with the P/F bit ended the wait,
    # and an RR command without P got RNR F = 1
    def _rx_RR(self):
        self._delUNACK()
        if self._final():
            self._ax25conn.n2 = 0
            self._ax25conn.set_T1(stop=True)
            self._change_state(8)
        elif self._pf:
            self._ax25conn.send_RNR(pf_bit=True, cmd_bit=False)

    def _rx_REJ(self):
        self._delUNACK()
        if self._final():
            self._ax25conn.n2 = 0
            self._ax25conn.set_T1(stop=True)    # S8 repeats from N(R) with the stopped T1 (as S7 -> S5)
            self._change_state(8)
            return
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=True, cmd_bit=False)
        self._ax25conn.resend_unACK_buf()       # R41b AX-S4: go back N

    def _rx_RNR(self):
        self._delUNACK()
        if self._final():
            self._ax25conn.n2 = 0               # alive, busy: S10 polls again after T1
            self._ax25conn.set_T1()
            self._change_state(10)
            return
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=True, cmd_bit=False)
        self._change_state(13)

    def _state_cron(self):
        pass

    def _t1_fail(self):
        self._ax25conn.send_RNR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()

    def _t3_fail(self):
        pass

    def _n2_fail(self):
        self._n2_reset()

class S12DestNotReadyFinal(DefaultStat):
    stat_index = 12  # Gegenstelle nicht bereit und auf Final warten

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        self._prozess_I_frame()
        self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)

    def _rx_RR(self):
        """ the peer is ready again. R41b: the final to our poll -> S5 with T1 stopped (repeat from N(R) / new
            data); anything else -> S7, our poll is still open; a poll of the peer gets RR F. Before: an RR
            command went to S5 (T1 stopped, open frames again at once), the final to S7 (waiting for a final
            that had come) """
        conn = self._ax25conn
        self._delUNACK()
        if self._final():
            conn.n2 = 0
            conn.set_T1(stop=True)
            conn.set_T2(stop=True)
            self._change_state(5)
            return
        if self._pf:
            conn.send_RR(pf_bit=True, cmd_bit=False)
        self._change_state(7)

    def _rx_REJ(self):
        if self._final():
            self._ax25conn.n2 = 0
        self._delUNACK()
        #self._ax25conn.set_T2(stop=True)
        #self._ax25conn.resend_unACK_buf(1)
        #self._ax25conn.set_T1()
        if self._pf:
            self._change_state(5)
            # self.ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        else:
            self._change_state(7)

    def _rx_RNR(self):
        """ R41b: the final RNR - the peer is alive but still busy: RC 0, S9 polls again after T1. A poll of the
            peer gets RR F, ours stays open. Before: every RNR with the P/F bit counted as the final, RC stayed and
            S9 never polled """
        self._delUNACK()
        if self._final():
            self._ax25conn.n2 = 0
            self._ax25conn.set_T1()
            self._change_state(9)
        elif self._pf:
            self._ax25conn.send_RR(pf_bit=True, cmd_bit=False)

    def _t1_fail(self):
        self._ax25conn.send_RR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()

    def _t3_fail(self):
        pass

    def _n2_fail(self):
        self._n2_reset()

class S13BothNotReadyFinal(DefaultStat):
    stat_index = 13  # Beide Seiten nicht bereit und auf Final warten

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        self._prozess_I_frame()
        self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)

    # R41b (Plan-Protokoll SOLL 1): only the final ends the wait; a poll of the peer gets RNR F and our poll stays
    # open; RR/REJ without the final: the peer is ready again -> S11. Before a poll of the peer counted as our final
    def _rx_RR(self):
        self._delUNACK()
        if self._final():
            self._ax25conn.n2 = 0
            self._ax25conn.set_T1(stop=True)
            self._change_state(8)
            return
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=True, cmd_bit=False)
        self._change_state(11)

    def _rx_REJ(self):
        self._delUNACK()
        if self._final():
            self._ax25conn.n2 = 0
            self._ax25conn.set_T1(stop=True)
            self._change_state(8)
            return
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=True, cmd_bit=False)
        self._ax25conn.resend_unACK_buf()       # R41b AX-S4: go back N
        self._change_state(11)

    def _rx_RNR(self):
        self._delUNACK()
        if self._final():
            # R41b: the final RNR - both still busy, RC 0, S10 polls again after T1 (before: taken as a poll)
            self._ax25conn.n2 = 0
            self._ax25conn.set_T1()
            self._change_state(10)
        elif self._pf:
            self._ax25conn.send_RNR(pf_bit=True, cmd_bit=False)

    def _t1_fail(self):
        self._ax25conn.send_RNR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()

    def _t3_fail(self):
        pass

    def _n2_fail(self):
        self._n2_reset()

class S14sendREJselfNotReady(DefaultStat):  # TODO  /  / Testing
    stat_index = 14  # REJ ausgesandt u. Selbst nicht bereit

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        self._prozess_I_frame()
        self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)

    def _rx_RR(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        # if self._pf or self._cmd:
        if self._cmd:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
            self._ack_stop_t1()

    def _rx_REJ(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        #self._ax25conn.set_T2(stop=True)
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
        else:
            self._ax25conn.resend_unACK_buf()     # R41b AX-S4: go back N

    def _rx_RNR(self):
        self._delUNACK()
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
        self._change_state(16)

    def _t1_fail(self):
        if not self._ax25conn.t1:
            # AX83-1 (KOORDINATION>CORE-343): T1 stopped (nothing outstanding) is no timeout - restart it as the
            # REJ recovery timer, as S6 does. Before: the cron saw t1 = 0 as expired and polled at once, the REJ
            # state went to S11 / S12
            self._ax25conn.set_T1()
            return
        self._ax25conn.send_RNR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(11)  # S7 Warten auf Final

    def _t3_fail(self):
        self._ax25conn.send_RNR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(11)  # S7 Warten auf Final

    def _n2_fail(self):
        pass

class S15sendREJdestNotReady(DefaultStat):  # TODO  /  / Testing
    stat_index = 15  # REJ ausgesandt u. Gegenstelle nicht bereit

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        self._prozess_I_frame()
        self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        self._change_state(9)

    def _rx_RR(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        # if self._pf or self._cmd:
        if self._cmd:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
            self._ack_stop_t1()

        self._change_state(6)

    def _rx_REJ(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        #self._ax25conn.set_T2(stop=True)
        if self._pf:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)
        else:
            self._ax25conn.resend_unACK_buf()     # R41b AX-S4: go back N

        self._change_state(6)

    def _rx_RNR(self):
        self._delUNACK()
        if self._pf:
            self._ax25conn.send_RR(pf_bit=self._pf, cmd_bit=False)

    def _t1_fail(self):
        if not self._ax25conn.t1:
            # AX83-1 (KOORDINATION>CORE-343): T1 stopped (nothing outstanding) is no timeout - restart it as the
            # REJ recovery timer, as S6 does. Before: the cron saw t1 = 0 as expired and polled at once, the REJ
            # state went to S11 / S12
            self._ax25conn.set_T1()
            return
        self._ax25conn.send_RR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(12)  # S7 Warten auf Final

    def _t3_fail(self):
        self._ax25conn.send_RR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(12)  # S7 Warten auf Final

    def _n2_fail(self):
        pass

class S16sendREJbothNotReady(DefaultStat):  # TODO  / / Testing
    stat_index = 16  # REJ ausgesandt u. beide Seiten nicht bereit

    def _rx_SABM(self):
        self._link_reset(8)

    def _rx_I(self):
        self._prozess_I_frame()
        self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)

    def _rx_RR(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        # if self._pf or self._cmd:
        if self._cmd:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
            self._ack_stop_t1()

        self._change_state(14)

    def _rx_REJ(self):
        self._ax25conn.n2 = 0
        self._delUNACK()
        #self._ax25conn.set_T2(stop=True)
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)
        else:
            self._ax25conn.resend_unACK_buf()     # R41b AX-S4: go back N

        self._change_state(14)

    def _rx_RNR(self):
        self._delUNACK()
        if self._pf:
            self._ax25conn.send_RNR(pf_bit=self._pf, cmd_bit=False)

    def _t1_fail(self):
        # AX83-2 (KOORDINATION>CORE-343, decided): we are busy and so is the peer - poll with RNR P (as S10), timer
        # recovery both busy S13. Before: RR P (told the peer we were ready again) and S11 (peer busy forgotten)
        self._busy_poll(13, rnr=True)

    def _t3_fail(self):
        self._ax25conn.send_RNR(pf_bit=True, cmd_bit=True)
        self._ax25conn.n2 += 1
        self._ax25conn.set_T1()
        self._change_state(13)  # both busy, waiting for the final (AX83-2, as S10)

    def _n2_fail(self):
        pass

AX25L3_STATE_TAB = {
            0:  (DefaultStat, 'ENDE'),
            1:  (S1Frei, 'FREI'),
            2:  (S2Aufbau, 'AUFBAU'),
            3:  (S3sendFRMR, 'FRMR'),
            4:  (S4Abbau, 'ABBAU'),
            5:  (S5Ready, 'BEREIT'),
            6:  (S6sendREJ, 'REJ'),
            7:  (S7WaitForFinal, 'FINAL'),
            8:  (S8SelfNotReady, 'RNR'),
            9:  (S9DestNotReady, 'DEST-RNR'),
            10: (S10BothNotReady, 'BOTH-RNR'),
            11: (S11SelfNotReadyFinal, 'RNR-F'),
            12: (S12DestNotReadyFinal, 'DEST-RNR-F'),
            13: (S13BothNotReadyFinal,  'BOTH-RNR-F'),
            14: (S14sendREJselfNotReady, 'RNR-REJ'),
            15: (S15sendREJdestNotReady, 'DEST-RNR-REJ'),
            16: (S16sendREJbothNotReady, 'BOTH-RNR-REJ'),
        }
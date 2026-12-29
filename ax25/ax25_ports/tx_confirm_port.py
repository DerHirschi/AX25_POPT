"""
TX confirmation, port part (R41, stage 1 'ptt'; spec doc/protokolle/TX_BESTAETIGUNG.md §3/§4/§5a).

A KISS port linked to a managed Dire Wolf (parm_ext_instance) that writes its PTT lines ('-d o',
core.ext_process.tx_confirm.has_tx_lines) tells the tracker every frame it writes: a new frame_id per write
(a repeated frame gets a new one). The port keeps frame_id -> link. The port thread hands the tracker's
results to the link:

    conn.on_frame_transmitted(frame_id, t_end, source)

    source 'ptt':  t_end = end of the transmission, time.time() base (the AX.25 timers use time.time();
                   the tracker measures time.monotonic(), converted once here)
    source 'none': t_end None - no confirmation (time limit, no clean match, tracker off, port restart):
                   the link keeps today's behaviour (T1 from handing over)

A link without on_frame_transmitted (before DEV-AX25 built it) gets nothing, without an error. The frame_id is
set as frame.tx_frame_id before the write, so the link can tell which of its frames it was: an id means exactly
one call will come for it ('ptt' or 'none'); None means none will come (today's behaviour for that frame).

R79 S2: parm_tx_confirm == 'gpio' takes the end of the transmission from the radio's PTT line on a GPIO input
(poptGPIO/ptt_confirm.py, edge_service.edge_ptt_changes): no managed Dire Wolf needed, also another TNC. Not when the
port's managed Dire Wolf keys the PTT through GPIO itself (it drives that pin; its '-d o' lines are the source then).
A PTT input the core refused, gave up or dropped (flood): no confirmation ('off', today's behaviour).

Only when parm_tx_confirm == 'ptt' (new KISS ports from R42; old configs without the key: 'off'), half duplex
(parm_kiss_F_Duplex off) and the instance writes the PTT lines. Only the frames of the port's own KISS channel
(a multi channel slave writes through its master: no confirmation for it in stage 1). Never blocks, never sends
anything extra. No Tk (Python >= 3.8).
"""
import itertools
import time
from typing import Optional

from cfg.logger_config import logger

TX_CONFIRM_OFF = 'off'
TX_CONFIRM_PTT = 'ptt'
TX_CONFIRM_GPIO = 'gpio'        # R79 S2
TX_CONFIRM_MAX_MAP = 512        # frame_id -> link entries kept at most (the tracker holds 256 at most)
TX_FEC_TTL_S = 30.0             # R82: the FEC transmit of the port's Dire Wolf is read again after this


class TxConfirmPortMixin:
    """ for KissTCP / KISSSerial. _txc_start() after a successful init(), _txc_note() per written frame,
        _txc_deliver() once per port loop round (port thread), _txc_stop() when the port closes """
    _txc = None             # TxConfirm of this port, None = no confirmation
    _txc_detach = None
    _txc_ids = None
    _txc_map = None
    _txc_fec = None         # R82: (FEC transmit, monotonic time it was read) of tx_fec()

    # ------------------------------------------------------------------ FEC air time (R82)
    def tx_fec(self):
        """ Dire Wolf's FEC transmit for the port's air time (core/ext_process/fec_airtime.port_fec: FX25_16/32/64,
            OFF, UNKNOWN, None). Read at most every TX_FEC_TTL_S (the own conf from the file, gen and the extra
            arguments from the config); in between the kept value, so the link's air time costs no I/O. A read that
            fails gives None (no correction, as before R82) for the same TTL; never an exception to the caller.
            The first call after the TTL reads in the caller's thread (the link's): one small file at most every
            TX_FEC_TTL_S, read_conf_plain refuses links, FIFOs and anything over CONF_MAX_BYTES (DEV-Core KANN 1) """
        now = time.monotonic()
        got = self._txc_fec
        if got is not None and now - got[1] < TX_FEC_TTL_S:
            return got[0]
        value = None
        try:
            from cfg.popt_config import POPT_CFG
            from core.ext_process import dw_version, fec_airtime
            from core.ext_process.ext_ui_port import read_conf_plain
            value = fec_airtime.port_fec(getattr(self, '_port_cfg', None) or {},
                                         POPT_CFG.get_ext_process_cfg() or [],
                                         lambda path: read_conf_plain(path)[0], dw_version.of)
        except Exception as ex:     # noqa: BLE001  config being saved, a broken entry: no correction this TTL
            logger.debug(f"Port {getattr(self, 'port_id', '?')}: FEC transmit not read: {ex!r}")
            value = None
        self._txc_fec = (value, now)
        return value

    # ------------------------------------------------------------------ set up
    def _txc_wanted(self) -> str:
        """ '' if the port should confirm, else why not (DEBUG) """
        cfg = getattr(self, '_port_cfg', None) or {}
        mode = str(cfg.get('parm_tx_confirm', TX_CONFIRM_OFF) or TX_CONFIRM_OFF).strip().lower()
        if mode not in (TX_CONFIRM_PTT, TX_CONFIRM_GPIO):
            return f"parm_tx_confirm={mode}"
        if mode == TX_CONFIRM_PTT and not cfg.get('parm_ext_instance', ''):
            return 'no managed instance'
        if cfg.get('parm_kiss_F_Duplex', 0):
            return 'full duplex'
        if self.is_multi_ch_slave():
            return 'multi channel slave'
        return ''

    def _txc_start(self):
        """ port thread, init() done: a restart starts the tracker again; the frames written before it get
            'none' (their bytes may never have reached Dire Wolf) """
        if self._txc is not None:
            self._txc.reset()
            self._txc_flush_none()
            return
        why = self._txc_wanted()
        if why:
            logger.debug(f"Port {self.port_id}: no TX confirmation ({why})")
            return
        mode = str(self._port_cfg.get('parm_tx_confirm', '') or '').strip().lower()
        if mode == TX_CONFIRM_GPIO:
            self._txc_start_gpio()
            return
        name = self._port_cfg.get('parm_ext_instance', '')
        try:
            from core.ext_process.tx_confirm import TxConfirm, attach, has_tx_lines
            get = getattr(self._popt_handler, 'get_ext_process', None)
            manager = get() if callable(get) else None
            inst = manager.get_instance(name) if manager is not None else None
            if inst is None:
                logger.info(f"Port {self.port_id}: no TX confirmation (instance '{name}' not found)")
                return
            if not has_tx_lines(getattr(inst.spec, 'argv', None)):
                # DEBUG (R42): 'ptt' is the default, every Dire Wolf started without -d o would log this
                logger.debug(f"Port {self.port_id}: no TX confirmation (instance '{name}' writes no PTT lines, "
                            f"switch tx_confirm of the instance on)")
                return
            tracker = TxConfirm(channel=int(self._port_cfg.get('parm_kiss_channel', 0) or 0),
                                name=f"port {self.port_id}")
            self._txc_ids = itertools.count(1)
            self._txc_map = {}
            self._txc_detach = attach(manager, name, tracker)
            self._txc = tracker
            self._txc_lock_source(tracker)
        except Exception as ex:
            logger.warning(f"Port {self.port_id}: TX confirmation not started: {ex!r}")
            self._txc = None
            return
        logger.info(f"Port {self.port_id}: TX confirmation on (PTT lines of instance '{name}')")

    def _txc_lock_source(self, tracker):
        """ P182 A: Dire Wolf's PTT / DCD lines of this port are a source of the TX lock between ports
            (tx_lock.note: nothing without a rule) """
        from core.ext_process import tx_lock
        port_id = self.port_id

        def heard(kind, on, t):
            lock = tx_lock.ACTIVE
            if lock is None:
                return
            if kind == 'gone':
                lock.gone(port_id)          # the instance stopped: nothing locks through this port
            else:
                lock.note(port_id, 'tx' if kind == 'ptt' else 'rx', on, t)
        tracker.on_sig = heard

    def _txc_start_gpio(self):
        """ R79 S2: the tracker reads the port's PTT input (edge_service); refused or no input: no confirmation """
        try:
            from poptGPIO.edge_service import edge_ptt_changes, ptt_source
            from poptGPIO.ptt_confirm import GpioTxConfirm
            if ptt_source(self._port_cfg) != TX_CONFIRM_GPIO:
                logger.info(f"Port {self.port_id}: no TX confirmation (PTT GPIO input not used, see the setup check)")
                return
            if self._txc_dw_keys_gpio():
                logger.warning(f"Port {self.port_id}: no TX confirmation from the PTT GPIO input: the managed Dire "
                               f"Wolf keys the PTT through GPIO itself (use 'PTT of Dire Wolf')")
                return
            port_id = self.port_id
            tracker = GpioTxConfirm(lambda since: edge_ptt_changes(port_id, since),
                                    channel=int(self._port_cfg.get('parm_kiss_channel', 0) or 0),
                                    name=f"port {self.port_id}")
            self._txc_ids = itertools.count(1)
            self._txc_map = {}
            self._txc_detach = None
            self._txc = tracker
        except Exception as ex:
            logger.warning(f"Port {self.port_id}: TX confirmation not started: {ex!r}")
            self._txc = None
            return
        logger.info(f"Port {self.port_id}: TX confirmation on (PTT GPIO input)")

    def _txc_dw_keys_gpio(self) -> bool:
        """ does the port's managed Dire Wolf key the PTT through GPIO (conf written by PoPT: gen ptt_type)? """
        name = self._port_cfg.get('parm_ext_instance', '')
        if not name:
            return False
        from cfg.popt_config import POPT_CFG
        from poptGPIO.edge_service import dw_keys_ptt_gpio
        return dw_keys_ptt_gpio(name, POPT_CFG.get_ext_process_cfg() or [])

    def _txc_stop(self):
        """ port closes: detach from the instance's log; the waiting frames get 'none' """
        detach, self._txc_detach = self._txc_detach, None
        if detach is not None:
            try:
                detach()
            except Exception as ex:
                logger.debug(f"Port {self.port_id}: TX confirmation detach: {ex!r}")
        if self._txc is not None:
            self._txc_flush_none()
            self._txc = None

    def close_device(self):
        self._txc_stop()
        super().close_device()

    # ------------------------------------------------------------------ frames
    def _txc_note(self, frame, tnc_channel) -> None:
        """ port thread, right before the frame's bytes are written: give it a frame_id and tell the tracker.
            Frames of another KISS channel (multi channel slaves through this master) are not confirmed """
        tracker = self._txc
        if tracker is None:
            return
        try:
            setattr(frame, 'tx_frame_id', None)     # a repeated frame object: no id of its last write
            if int(tnc_channel) != tracker.channel:
                return
            conn = getattr(frame, 'tx_conn', None)
            if conn is not None and len(self._txc_map) >= TX_CONFIRM_MAX_MAP:
                return
            frame_id = next(self._txc_ids)
            modulo = 128 if int(getattr(conn, 'modulo', 8) or 8) == 128 else 8
            raw = bytes(getattr(frame, 'data_bytes', b'') or b'')
            if not tracker.expect(frame_id, raw, self._txc_airtime(frame), modulo):
                return
            setattr(frame, 'tx_frame_id', frame_id)
            if conn is not None:
                self._txc_map[frame_id] = conn
        except Exception as ex:
            logger.debug(f"Port {self.port_id}: TX confirmation note: {ex!r}")

    def _txc_airtime(self, frame) -> float:
        airtime = getattr(self, '_group_airtime', None)
        try:
            return float(airtime(frame)) if callable(airtime) else 0.0
        except Exception:
            return 0.0      # no estimate: the tracker's base time limit still applies

    # ------------------------------------------------------------------ results
    def is_frame_pending(self, frame_id) -> Optional[bool]:
        """ R41 §7a (spec section 4a and section 5 rule 6, PLAN-PROTOKOLL>TNC-3): does this frame still wait
            at the TNC? Asked by the link when T1 runs out, for its T1 anchor (pull). Port thread, stored state
            only, nothing is sent. The answer is the tracker's is_waiting() (DEV-Direwolf):
            True:  written, no '[kL]' line yet - still at the TNC
            False: on the air, end not yet confirmed
            None:  not known - confirmed, 'none', never expected, tracker off, no tracker, no id, error
            Only True holds T1; False and None mean today's behaviour.
            P182 A: a frame the TX lock between ports holds back (not written yet): True while held, False once
            dropped (ax25Port.txlock_pending) """
        held = getattr(self, 'txlock_pending', None)
        held = held(frame_id) if callable(held) else None
        if held is not None:
            return held
        tracker = self._txc
        if tracker is None or frame_id is None:
            return None
        is_waiting = getattr(tracker, 'is_waiting', None)
        if not callable(is_waiting):
            return None
        try:
            return is_waiting(frame_id)
        except Exception as ex:
            logger.debug(f"Port {self.port_id}: TX confirmation is_frame_pending: {ex!r}")
            return None

    def channel_busy_s(self) -> Optional[float]:
        """ spec section 5c (P99 B, rule 7): seconds the channel has been busy with another station's carrier.
            Asked by the link when T1 runs out and its anchor is already on the air (pull). Port thread, stored
            state only, nothing is sent. The port setting parm_dcd_source picks the source
            (poptGPIO.edge_service.dcd_source, missing or unknown: 'dw_lines'):
            'dw_lines': the tracker's channel_busy() (Dire Wolf's 'DCD n = 1' lines, DEV-Direwolf)
            'gpio':     edge_service.edge_busy_s(port id) (DCD / squelch line on a GPIO input; no tracker needed)
            'off':      None
            float: busy for that long
            None:  free or not known - source off, tracker off, no tracker, no method, stuck line, error
            None means today's behaviour """
        try:
            from poptGPIO.edge_service import dcd_source, edge_busy_s     # late: poptGPIO only when asked
            source = dcd_source(getattr(self, '_port_cfg', None))
            if source == 'off':
                return None
            if source == 'gpio':
                busy = edge_busy_s(self.port_id)
            else:
                tracker = self._txc
                channel_busy = getattr(tracker, 'channel_busy', None) if tracker is not None else None
                if not callable(channel_busy):
                    return None
                busy = channel_busy()
            if busy is None or isinstance(busy, bool):
                return None
            return float(busy)
        except Exception as ex:
            logger.debug(f"Port {self.port_id}: channel_busy_s: {ex!r}")
            return None

    def dcd_known(self) -> bool:
        """ P99 (2): does channel_busy_s() have a source at all (DCD source not 'off', GPIO or a tracker that
            tells the carrier)? False: None from channel_busy_s says nothing about the channel. Never raises """
        try:
            from poptGPIO.edge_service import dcd_source
            source = dcd_source(getattr(self, '_port_cfg', None))
            if source == 'off':
                return False
            if source == 'gpio':
                return True
            tracker = self._txc
            return tracker is not None and callable(getattr(tracker, 'channel_busy', None))
        except Exception as ex:     # noqa: BLE001  read only: no source known
            logger.debug(f"Port {self.port_id}: dcd_known: {ex!r}")
            return False

    def link_timing_stats(self) -> list:
        """ P99 (2) (DEV-Direwolf, timing advice): per link of this port one dict of ax25.ax25_l3.link_timing.stats -
            call, answers_s (last 50 answer times from the end of our transmission, 'ptt' only), i_sent, repeats,
            polls_t1, rr_in_busy (only with a DCD source), maxframe, paclen. Read only, no timer changes; a link
            that cannot be read is left out """
        from ax25.ax25_l3 import link_timing
        out = []
        for conn in list(dict(getattr(self, 'connections', None) or {}).values()):
            try:
                out.append(link_timing.stats(conn))
            except Exception as ex:     # noqa: BLE001  a half built link: left out (read only)
                logger.debug(f"Port {self.port_id}: link_timing_stats: {ex!r}")
        return out

    def _txc_deliver(self):
        """ port thread (port loop round): the tracker's results to the links """
        tracker = self._txc
        if tracker is None:
            return
        try:
            confirms = tracker.pop_confirms()
        except Exception as ex:
            logger.warning(f"Port {self.port_id}: TX confirmation: {ex!r}")
            return
        if not confirms:
            return
        offset = time.time() - time.monotonic()
        for item in confirms:
            conn = self._txc_map.pop(item.frame_id, None)
            if conn is None:
                continue            # UI, digi, RX echo: no link waits for it
            t_end = None if item.t_end is None else item.t_end + offset
            self._txc_call(conn, item.frame_id, t_end, item.source)

    def _txc_flush_none(self):
        """ every link frame still waiting gets 'none' (restart, close): no link waits for ever """
        mapped, self._txc_map = self._txc_map or {}, {}
        for frame_id, conn in mapped.items():
            self._txc_call(conn, frame_id, None, 'none')

    def _txc_call(self, conn, frame_id, t_end, source):
        handler = getattr(conn, 'on_frame_transmitted', None)
        if not callable(handler):
            return
        try:
            handler(frame_id, t_end, source)
        except Exception as ex:
            logger.error(f"Port {self.port_id}: on_frame_transmitted failed: {ex!r}", exc_info=True)

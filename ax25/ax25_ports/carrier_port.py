"""
Carrier protection, port part (R83 N3, DEV-Direwolf; spec doc/protokolle/TX_SPERRE_DAUERTRAEGER.md part 2,
guard: carrier_guard.CarrierGuard). For KISSSerial / KissTCP (ax25Port_KISS) and SixPackSerial (ax25Port_6PACK):

    _cg_start()     after a successful init() (also after a device restart: the guard and its state stay)
    _cg_round()     once per port loop round, port thread (next to _txc_deliver)
    _cg_hold(frame) in _tx_device before anything is written: True = dropped (trip, pause, locked)
    _cg_stop()      the port closes

Sources of the PTT (nothing new is made, read only):
    'dw'     the 'PTT n = 0/1' lines of the port's managed Dire Wolf ('-d o'), also when the TX confirmation is off
    'gpio'   the PTT input of the port (parm_tx_confirm 'gpio', poptGPIO.edge_service.edge_ptt_changes)
    '6pack'  the TX counter of the 6PACK link (tx_pending/tx_since; TX_STUCK_S follows parm_carrier_max_s)
    ''       none: no protection, a WARNING at the start (the state says it)

Stage 2 (the device lets go): PoPT's own Dire Wolf instance is restarted (terminate, kill after CHECK_S - in a short
worker thread: the KISS port loses its connection meanwhile and reconnects with DeviceReopen); a foreign instance is
never stopped; 6PACK: silence on the line, then a resync; a KISS TNC without Dire Wolf of PoPT cannot (ERROR).
Never sends anything, switches no output of real hardware (a PTT output of PoPT would register in
carrier_guard.PTT_OUTPUTS - there is none in R83). No Tk.
"""
import threading
import time

from ax25.ax25_ports import carrier_guard as cg
from ax25.ax25_ports import port_events
from cfg.logger_config import logger

SRC_DW = 'dw'
SRC_GPIO = 'gpio'
SRC_6PACK = '6pack'
GONE_STATES = ('stopped', 'exited', 'crashed', 'given_up', 'failed')    # the process is gone: it holds no PTT


def audit(port_id, action: str, **detail):
    """ one line of the security audit (also seen remotely); never raises """
    try:
        from core.security import get_security
        get_security().audit('port', 'carrier_' + action, port_id=int(port_id), **detail)
    except Exception as ex:     # noqa: BLE001  the port thread must not die on its audit line
        logger.debug(f"Port {port_id}: carrier audit: {ex!r}")


class CarrierPortMixin:
    _cg = None                  # CarrierGuard of this port, None before the first init
    _cg_src = ''
    _cg_detach = None
    _cg_gpio_since = 0
    _cg_worker = None           # the thread of a running Dire Wolf restart (stage 2)
    _cg_said = None             # (max_s, source) last logged: a device restart does not repeat the line

    # ------------------------------------------------------------------ set up
    def _cg_cfg(self) -> dict:
        return getattr(self, '_port_cfg', None) or {}

    def _cg_source(self) -> str:
        """ which source tells this port's PTT (KISS; 6PACK overrides it) """
        cfg = self._cg_cfg()
        try:
            from poptGPIO.edge_service import dw_keys_ptt_gpio, ptt_source
            if ptt_source(cfg) == SRC_GPIO:
                from cfg.popt_config import POPT_CFG
                name = cfg.get('parm_ext_instance', '')
                if not (name and dw_keys_ptt_gpio(name, POPT_CFG.get_ext_process_cfg() or [])):
                    return SRC_GPIO
        except Exception as ex:     # noqa: BLE001  no GPIO module or config: try Dire Wolf
            logger.debug(f"Port {self.port_id}: carrier protection, GPIO source: {ex!r}")
        inst = self._cg_instance()
        if inst is not None:
            from core.ext_process.tx_confirm import has_tx_lines
            if has_tx_lines(getattr(getattr(inst, 'spec', None), 'argv', None)):
                return SRC_DW
        return ''

    def _cg_manager(self):
        get = getattr(getattr(self, '_popt_handler', None), 'get_ext_process', None)
        return get() if callable(get) else None

    def _cg_instance(self):
        name = self._cg_cfg().get('parm_ext_instance', '')
        if not name:
            return None
        manager = self._cg_manager()
        return manager.get_instance(name) if manager is not None else None

    def _cg_start(self):
        """ port thread, init() done. A device restart keeps the guard (a pause or a lock outlives it) and only
            attaches the source again """
        try:
            max_s = cg.carrier_max_s(self._cg_cfg())
            self._cg_unhook()
            src = self._cg_source() if max_s else ''
            if self._cg is None:
                self._cg = cg.CarrierGuard(max_s, time.monotonic, has_source=bool(src))
            else:
                self._cg.set_max(max_s)
                self._cg.has_source = bool(src)
            self._cg_src = src
            self._cg.source = src
            cg.register(self.port_id, self._cg)
            if src == SRC_DW:
                self._cg_hook_dw()
            said, self._cg_said = self._cg_said, (max_s, src)
            if said == self._cg_said:
                pass                # device restart, nothing changed: said already (DIREWOLF-75)
            elif not max_s:
                logger.debug(f"Port {self.port_id}: carrier protection off (parm_carrier_max_s 0)")
            elif not src:
                # DIREWOLF-75: a warning only where PoPT could watch the PTT and does not (its own Dire Wolf
                # without '-d o'); a KISS port to a foreign TNC/Dire Wolf or a replay has no source by its form:
                # INFO, the state dialog shows it
                inst = self._cg_instance()
                log = logger.warning if inst is not None and inst.is_own() else logger.info
                log(f"Port {self.port_id}: carrier protection: no PTT source (Dire Wolf of PoPT with "
                    f"'-d o', PTT GPIO input or 6PACK) - a hanging transmitter is not stopped")
            else:
                logger.info(f"Port {self.port_id}: carrier protection on: {max_s} s ({src})")
        except Exception as ex:     # noqa: BLE001  the port works without it; the log says so
            logger.warning(f"Port {self.port_id}: carrier protection not started: {ex!r}")

    def _cg_hook_dw(self):
        """ the Dire Wolf instance's PTT lines of this port's channel; its process gone = PTT off """
        from core.ext_process.tx_confirm import parse_line
        manager = self._cg_manager()
        name = self._cg_cfg().get('parm_ext_instance', '')
        channel = int(self._cg_cfg().get('parm_kiss_channel', 0) or 0)
        guard = self._cg

        def listener(inst_name, line):
            if inst_name != name:
                return
            parsed = parse_line(line)       # anchored: a decoded packet's text is no PTT line
            if parsed is not None and parsed[0] == 'ptt' and parsed[1] == channel:
                guard.ptt(parsed[2], time.monotonic())

        def on_state(inst_name, state):
            if inst_name == name and state in GONE_STATES:
                guard.ptt(False, time.monotonic())
        manager.add_log_listener(listener)
        add_state = getattr(manager, 'add_state_listener', None)
        if callable(add_state):
            add_state(on_state)

        def detach():
            manager.remove_log_listener(listener)
            remove_state = getattr(manager, 'remove_state_listener', None)
            if callable(remove_state):
                remove_state(on_state)
        self._cg_detach = detach

    def _cg_unhook(self):
        detach, self._cg_detach = self._cg_detach, None
        if detach is not None:
            try:
                detach()
            except Exception as ex:     # noqa: BLE001  the manager is gone (shutdown): nothing to detach
                logger.debug(f"Port {self.port_id}: carrier protection detach: {ex!r}")

    def _cg_stop(self):
        self._cg_unhook()
        if self._cg is not None:
            cg.register(self.port_id, None)

    def close_device(self):
        self._cg_stop()
        super().close_device()

    # ------------------------------------------------------------------ the round
    def _cg_poll_source(self, guard):
        """ sources that are read (not pushed): the GPIO PTT input; 6PACK overrides it """
        if self._cg_src != SRC_GPIO:
            return
        from poptGPIO.edge_service import edge_ptt_changes
        got = edge_ptt_changes(self.port_id, self._cg_gpio_since)
        if not got:
            return
        changes, edges = got[0], got[1]
        for on, t in changes or ():
            guard.ptt(bool(on), float(t))
        self._cg_gpio_since = int(edges)

    def _cg_round(self):
        guard = self._cg
        if guard is None:
            return
        try:
            self._cg_poll_source(guard)
            for action, detail in guard.round():
                getattr(self, '_cg_on_' + action)(guard, detail)
        except Exception as ex:     # noqa: BLE001  the port loop goes on; the guard's state stays readable
            logger.error(f"Port {self.port_id}: carrier protection: {ex!r}", exc_info=True)

    def _cg_hold(self, frame) -> bool:
        """ _tx_device: True = this frame is dropped (no TX confirmation will come for it: the link keeps T1) """
        guard = self._cg
        if guard is None or guard.may_send():
            return False
        setattr(frame, 'tx_frame_id', None)
        guard.dropped += 1
        return True

    # ------------------------------------------------------------------ stages
    def _cg_on_trip(self, guard, detail):
        held, n = detail['held_s'], detail['n']
        logger.warning(f"Port {self.port_id}: carrier for {held} s (limit {guard.max_s} s, {self._cg_src}): PoPT "
                       f"stops sending for {int(cg.PAUSE_S)} s (stage 1, trip {n} in {int(cg.TRIPS_WINDOW_S)} s)")
        guard.dropped = 0
        self._cg_drop_waiting()
        release = cg.ptt_output_of(self.port_id)
        if release is not None:
            try:
                release()
                logger.warning(f"Port {self.port_id}: carrier protection: PTT output of PoPT released")
            except Exception as ex:     # noqa: BLE001  stage 2 still follows; the log says it
                logger.error(f"Port {self.port_id}: carrier protection: PTT output not released: {ex!r}")
        port_events.record(self.port_id, port_events.CARRIER_TRIP, f"{held} s > {guard.max_s} s ({self._cg_src})")
        audit(self.port_id, 'trip', held_s=held, max_s=guard.max_s, source=self._cg_src, n=n)

    def _cg_drop_waiting(self):
        """ stage 1: frames already handed over that wait for their confirmation get 'none' (KISS); 6PACK
            overrides it (its own queue) """
        flush = getattr(self, '_txc_flush_none', None)
        if callable(flush) and getattr(self, '_txc', None) is not None:
            flush()

    def _cg_on_stage2(self, guard, _detail):
        self._cg_device_release()

    def _cg_device_release(self):
        """ KISS: only PoPT's own Dire Wolf can be made to let go - by a restart of that instance """
        inst = self._cg_instance() if self._cg_src == SRC_DW else None
        if inst is None or not inst.is_own():
            why = 'KISS has no abort' if inst is None else 'foreign Dire Wolf instance, PoPT never stops it'
            logger.error(f"Port {self.port_id}: PoPT cannot end the carrier of this port ({why})")
            audit(self.port_id, 'cannot', source=self._cg_src)
            return
        name = inst.name
        others = self._cg_ports_of(name)
        logger.warning(f"Port {self.port_id}: carrier protection stage 2: restart of Dire Wolf '{name}'"
                       + (f" (also ports {', '.join(map(str, others))})" if others else ''))
        manager = self._cg_manager()
        worker = threading.Thread(target=self._cg_restart, args=(manager, name), daemon=True,
                                  name=f"carrier-restart-{self.port_id}")
        self._cg_worker = worker
        worker.start()

    def _cg_restart(self, manager, name):
        """ worker thread: terminate, kill after CHECK_S / 2 (manager), start again """
        try:
            manager.restart(name, timeout=cg.CHECK_S / 2)     # kill after half: the check sees its end
        except Exception as ex:     # noqa: BLE001  the supervisor may still bring it back; ERROR for the sysop
            logger.error(f"Port {self.port_id}: carrier protection: restart of Dire Wolf '{name}' failed: {ex!r}")

    def _cg_ports_of(self, name) -> list:
        """ the other ports on the same Dire Wolf instance (a restart hits them too) """
        try:
            from cfg.popt_config import POPT_CFG
            cfgs = POPT_CFG.get_port_CFGs() or {}
            return sorted(int(pid) for pid, c in cfgs.items()
                          if int(pid) != int(self.port_id) and (c or {}).get('parm_ext_instance', '') == name)
        except Exception as ex:     # noqa: BLE001  only for the log line
            logger.debug(f"Port {self.port_id}: carrier protection, ports of '{name}': {ex!r}")
            return []

    def _cg_on_released(self, guard, detail):
        stage = detail.get('stage', 1)
        logger.warning(f"Port {self.port_id}: carrier ended after stage {stage}; {guard.dropped} frame(s) dropped, "
                       f"sending again in {guard.state()['pause_s']} s")
        port_events.record(self.port_id, port_events.CARRIER_END, f"stage {stage}")
        audit(self.port_id, 'released', stage=stage, dropped=guard.dropped)

    def _cg_on_failed(self, guard, _detail):
        logger.error(f"Port {self.port_id}: carrier protection: no PTT off within {cg.CHECK_S:g} s after stage 2 - "
                     f"check the transmitter")
        port_events.record(self.port_id, port_events.CARRIER_FAILED, self._cg_src)
        audit(self.port_id, 'failed', source=self._cg_src, dropped=guard.dropped)

    def _cg_on_locked(self, guard, detail):
        logger.error(f"Port {self.port_id}: {detail['n']} carrier trips in {int(cg.TRIPS_WINDOW_S)} s: sending locked "
                     f"until the sysop releases it (ext.carrier_release)")
        port_events.record(self.port_id, port_events.CARRIER_LOCKED, f"{detail['n']} trips")
        audit(self.port_id, 'locked', n=detail['n'])

    def carrier_state(self) -> dict:
        """ the guard's state (facade ext.carrier); {} before the first init """
        guard = self._cg
        return {} if guard is None else guard.state()

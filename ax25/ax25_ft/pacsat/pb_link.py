"""
PACSAT: the link of the request planner (stage 2) and the server (stage 3) to the real ports of PoPT.

Read-only on the ports except send(), and fail-closed everywhere: when anything is unknown or raises, the answer
is "do not send" (channel busy, connected traffic waiting, frame refused).

send() needs a port that puts a raw PID (0xBB/0xBD) into a UI frame. Older ax25Port.send_UI_frame sent every PID
outside pac_types as F0 (text); DEV-AX25 changed that together with connected_waiting() (B-0566, 1c6af9d3d). So a
port that has connected_waiting() sends raw PIDs; one without it (or a port class that says so with
UI_RAW_PID = True) gets nothing, and the planner/server counts the frame as refused.
"""
import logging
import random
import weakref

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

PACLEN_FALLBACK = 128
# AX.25 command frame, no poll bit (spec 3.5 / 3.6, [PB-29]): TNN sends its broadcasts as commands, the requests in
# the TNN capture are commands; send_UI_frame's default (False, False) sent them as responses (TestBBS R70)
CMD_POLL = (True, False)


def raw_pid_ok(port) -> bool:
    """ the port sends a PID outside pac_types as given (B-0566) """
    return bool(getattr(port, 'UI_RAW_PID', False)) or callable(getattr(port, 'connected_waiting', None))


def security_report(call: str, port_id, detail: str):
    """ a request flood of one call to the security system: kind 'flood' (spec 3.6.12), service 'pacsat' """
    from core.security import get_security
    try:
        port = int(port_id)
    except (TypeError, ValueError):
        port = -1
    # the source call of a UI frame is not proven: a hint for the sysop, never a reason for a call ban (Security)
    get_security().report('pacsat', '', 'flood', port_id=port, call=str(call), detail=str(detail),
                          call_unproven=True)


class PortLink:
    def __init__(self, handler, rng=None):
        self._handler = weakref.ref(handler) if handler is not None else (lambda: None)
        self.rng = rng or random.SystemRandom()

    def _port(self, port_id):
        handler = self._handler()
        ports = getattr(getattr(handler, 'port_manager', None), 'ax25_ports', None) or {}
        for key in (port_id, str(port_id)):
            if key in ports:
                return ports[key]
        try:
            return ports.get(int(port_id))
        except (TypeError, ValueError):
            return None

    def quiet(self, port_id) -> float:
        try:
            port = self._port(port_id)
            return 0.0 if port is None else float(port.quiet_for())
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('pacsat_quiet', str(port_id)),
                          f'PACSAT: quiet time of port {port_id} unknown ({ex!r}), channel counts as busy')
            return 0.0

    def connected(self, port_id) -> bool:
        """ True while a connected frame of the port waits to be sent (3.5.4, 3.6.3) """
        try:
            port = self._port(port_id)
            if port is None:
                return True
            waiting = getattr(port, 'connected_waiting', None)
            if callable(waiting):
                return bool(waiting())
            for conn in list(getattr(port, 'connections', {}).values()):
                if getattr(conn, 'tx_buf_2send', None) or getattr(conn, 'tx_buf_rawData', None):
                    return True
            return False
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('pacsat_conn', str(port_id)),
                          f'PACSAT: connected traffic of port {port_id} unknown ({ex!r}), counts as waiting')
            return True

    def paclen_of(self, port_id) -> int:
        try:
            port = self._port(port_id)
            value = int(port._port_cfg.get('parm_PacLen', PACLEN_FALLBACK))
            return value if value > 0 else PACLEN_FALLBACK
        except Exception:  # noqa: BLE001 - unknown port or broken config: the smallest common PACLEN
            return PACLEN_FALLBACK

    def baud(self, port_id) -> int:
        """ the port's baud rate, 0 = unknown (a port without one never broadcasts, 3.6.4) """
        try:
            port = self._port(port_id)
            return max(0, int(port._port_cfg.get('parm_baud', 0) or 0))
        except Exception:  # noqa: BLE001 - unknown means no broadcast
            return 0

    def maxframe(self, port_id) -> int:
        try:
            port = self._port(port_id)
            return max(1, int(port._port_cfg.get('parm_MaxFrame', 2) or 2))
        except Exception:  # noqa: BLE001 - one frame per burst is the safe side
            return 1

    @staticmethod
    def own_call(port_id) -> str:
        from cfg.popt_config import POPT_CFG
        try:
            calls = POPT_CFG.get_stationCalls_fm_port(int(port_id))
        except (TypeError, ValueError):
            return ''
        return str(calls[0]) if calls else ''

    def send(self, dest: str, pid: int, info: bytes, port_id, digis=()) -> bool:
        try:
            port = self._port(port_id)
            if port is None or not raw_pid_ok(port):
                log_throttled(logger, logging.WARNING, ('pacsat_tx_pid', str(port_id)),
                              f'PACSAT: port {port_id} cannot send PID 0x{pid:02X} yet, nothing sent')
                return False
            own = self.own_call(port_id)
            if not own:
                return False
            from fnc.ax25_fnc import validate_ax25Call
            calls = [str(dest)] + [str(d) for d in digis or ()]
            if not all(validate_ax25Call(c.upper()) for c in calls):
                # a destination from a heard frame or pb_req_dest: never a space or a broken call into add_str
                log_throttled(logger, logging.WARNING, ('pacsat_tx_call', str(port_id)),
                              f'PACSAT: port {port_id}: invalid call in {calls!r}, nothing sent')
                return False
            add = ' '.join(calls)
            return bool(port.send_UI_frame(own_call=own, add_str=add, text=bytes(info), pid=pid, cmd_poll=CMD_POLL))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('pacsat_tx', str(port_id)),
                          f'PACSAT: UI frame to {dest} on port {port_id} not sent: {ex!r}')
            return False

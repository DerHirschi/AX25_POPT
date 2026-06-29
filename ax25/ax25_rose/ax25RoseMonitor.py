from __future__ import annotations
from ax25.ax25_util.ax25MonitorPlugin import MonitorPlugin
from ax25.ax25_rose.ax25RoseFrame import decode_rose_frame


class RoseMonitorPlugin(MonitorPlugin):
    pid = 0x01
    name = "ROSE"

    @classmethod
    def probe(cls, frame_bytes: bytes, ax25_frame_conf: dict = None) -> bool:
        if not ax25_frame_conf:
            return False
        pid_hex = ax25_frame_conf.get('pid_hex', '')
        try:
            return int(pid_hex, 16) == cls.pid
        except (ValueError, TypeError):
            return False

    @classmethod
    def decode(cls, ax25_frame_conf: dict) -> str:
        payload = ax25_frame_conf.get('payload', b'')
        if isinstance(payload, str):
            payload = payload.encode('latin-1')
        cfg = decode_rose_frame(payload)
        if not cfg or 'packet_type' not in cfg:
            return ''
        pt = cfg['packet_type']
        lci = cfg.get('lci', 0)
        call_from = ax25_frame_conf.get('from_call_str', '?')
        call_to = ax25_frame_conf.get('to_call_str', '?')
        if pt == 'CALL_REQ':
            called = cfg.get('called_addr', '')
            return f"ROSE CALL_REQ {call_from}\u2192{call_to} lci={lci} called={called}\n"
        elif pt == 'CALL_ACC':
            return f"ROSE CALL_ACC {call_from}\u2192{call_to} lci={lci}\n"
        elif pt == 'DATA':
            ps = cfg.get('ps', 0)
            pr = cfg.get('pr', 0)
            data = cfg.get('payload', b'')
            return f"ROSE DATA {call_from}\u2192{call_to} lci={lci} ps={ps} pr={pr} len={len(data)}\n"
        elif pt == 'CLEAR_REQ':
            cause = cfg.get('cause', 0)
            diag = cfg.get('diagnostic', 0)
            return f"ROSE CLEAR_REQ {call_from}\u2192{call_to} lci={lci} cause={cause} diag={diag}\n"
        elif pt == 'CLEAR_CONF':
            return f"ROSE CLEAR_CONF {call_from}\u2192{call_to} lci={lci}\n"
        elif pt == 'RR':
            pr = cfg.get('pr', 0)
            return f"ROSE RR {call_from}\u2192{call_to} pr={pr}\n"
        elif pt == 'RNR':
            pr = cfg.get('pr', 0)
            return f"ROSE RNR {call_from}\u2192{call_to} pr={pr}\n"
        return f"ROSE ? {call_from}\u2192{call_to} lci={lci}\n"
from ax25.ax25_util.ax25MonitorPlugin import register_plugin
register_plugin(RoseMonitorPlugin)

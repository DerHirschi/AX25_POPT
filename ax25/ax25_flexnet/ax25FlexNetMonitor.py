from __future__ import annotations
from ax25.ax25_util.ax25MonitorPlugin import MonitorPlugin
from ax25.ax25_flexnet.ax25FlexNetFrame import decode_flexnet_frame


class FlexNetMonitorPlugin(MonitorPlugin):
    pid = 0xCE
    name = "FlexNet"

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
        cfg = decode_flexnet_frame(payload)
        if not cfg or 'control' not in cfg:
            return ''
        src = cfg.get('src_call', '?')
        dst = cfg.get('dest_call', '?')
        port = ax25_frame_conf.get('port', '?')
        ctrl = cfg.get('control', 0)
        ctrl_name = cfg.get('control_name', f'0x{ctrl:02x}')
        forwarded = ' [forwarded]' if cfg.get('forwarded', False) else ''
        return f"FLEXNET {src}\u2192{dst} port={port} {ctrl_name}{forwarded}\n"
from ax25.ax25_util.ax25MonitorPlugin import register_plugin
register_plugin(FlexNetMonitorPlugin)

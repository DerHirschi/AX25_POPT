from __future__ import annotations
from ax25.ax25_util.ax25MonitorPlugin import MonitorPlugin


class InpMonitorPlugin(MonitorPlugin):
    pid = 0xCF
    name = "INP"

    @classmethod
    def probe(cls, frame_bytes: bytes, ax25_frame_conf: dict = None) -> bool:
        if not ax25_frame_conf:
            return False
        pid_hex = ax25_frame_conf.get('pid_hex', '')
        try:
            if int(pid_hex, 16) != cls.pid:
                return False
        except (ValueError, TypeError):
            return False
        netrom_cfg = ax25_frame_conf.get('netrom_cfg', {})
        if not netrom_cfg:
            return False
        return (netrom_cfg.get('protocol') == 'INP' or
                netrom_cfg.get('call_to') == 'L3RTT' or
                netrom_cfg.get('is_rif', False) or
                'rif_data' in netrom_cfg or
                'inp_routes' in netrom_cfg)

    @classmethod
    def decode(cls, ax25_frame_conf: dict) -> str:
        netrom_cfg = ax25_frame_conf.get('netrom_cfg', {})
        if not netrom_cfg:
            return ''
        src = netrom_cfg.get('src_call', netrom_cfg.get('call_from',
                               ax25_frame_conf.get('from_call_str', '?')))
        dst = netrom_cfg.get('dst_call', netrom_cfg.get('call_to',
                               ax25_frame_conf.get('to_call_str', '?')))

        inp_routes = netrom_cfg.get('inp_routes', netrom_cfg.get('rif_data', []))
        if not inp_routes:
            return ''

        out_parts = []
        for route in inp_routes:
            if isinstance(route, dict):
                call = route.get('callsign', route.get('dest', '?'))
                hops = route.get('hop_count', route.get('hops', 0))
                trip = route.get('trip_time', 0)
                alias = route.get('alias', '')
                via = route.get('via', '')
                metric = route.get('metric', 0)
                part = f"{call}"
                if alias:
                    part += f" [{alias}]"
                part += f" hops={hops} trip_time={trip}"
                if via:
                    part += f" via={via}"
                if metric:
                    part += f" metric={metric}"
                out_parts.append(part)
            elif isinstance(route, (list, tuple)) and len(route) >= 2:
                call = route[0]
                hop_c = route[1]
                marker = route[2] if len(route) > 2 else ''
                alias = route[3] if len(route) > 3 else ''
                part = f"{call}({hop_c}){'*' if marker else ''}"
                if alias:
                    part += f" [{alias}]"
                out_parts.append(part)

        if not out_parts:
            return ''

        out = f"INP_ROUTE {src}\u2192{dst}\n  "
        out += '\n  '.join(out_parts)
        out += '\n'
        return out
from ax25.ax25_util.ax25MonitorPlugin import register_plugin
register_plugin(InpMonitorPlugin)

from cli.cli_modulBase import CliModulBase
from cfg.popt_config import POPT_CFG
from core.routing.models import norm_call


class CliCmdNetRom(CliModulBase):
    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)

    def _save_cfg(self):
        POPT_CFG.save_MAIN_CFG_to_file()

    def _router(self):
        engine = getattr(self._popt_handler, 'get_routing_engine', lambda: None)()
        return getattr(engine, 'netrom', None) if engine else None

    def _links(self):
        cfg = POPT_CFG.get_CFG_by_key('routing') or {}
        return list((((cfg.get('netrom') or {}).get('neighbors')) or []))

    def _set_links(self, links):
        cfg = POPT_CFG.get_CFG_by_key('routing') or {}
        netrom = dict(cfg.get('netrom') or {})
        netrom['neighbors'] = list(links)
        cfg['netrom'] = netrom
        POPT_CFG.set_CFG_by_key('routing', cfg)
        self._save_cfg()
        router = self._router()
        if router and hasattr(router, 'sync_neighbor_links'):
            router.sync_neighbor_links()

    def cmd_netrom(self):
        if not self._parameter:
            return self._list_links()
        sub = self._parameter[0].decode(self._get_encoding()[0], 'ignore').upper()
        if sub in ('LINKS', 'LINK', 'L'):
            return self._list_links()
        if sub in ('ADD', 'SET'):
            return self._add_or_set()
        if sub in ('DEL', 'DELETE', 'RM'):
            return self._del_link()
        if sub in ('CONNECT', 'CONN', 'C'):
            return self._connect_link()
        if sub in ('NODES', 'ROUTES'):
            return self._list_routes()
        return self._usage()

    def _usage(self):
        return ('\r # NETROM LINKS\r'
                ' # NETROM ADD <CALL> <PORT> [AX25|L4] [AUTO|MANUAL] [VIA <DIGI..>]\r'
                ' # NETROM DEL <CALL>\r'
                ' # NETROM CONNECT <CALL>\r'
                ' # NETROM NODES\r')

    def _list_links(self):
        links = self._links()
        if not links:
            return '\rNo NetRom neighbor links configured.\r'
        out = '\rNetRom Neighbor Links:\r'
        out += 'CALL       PORT VIA            MODE  AUTO EN Q\r'
        for e in links:
            via = ','.join(e.get('via', []) or []) or '-'
            out += f"{str(e.get('call','')):<10} {int(e.get('port_id',-1)):>4} {via:<14} {str(e.get('connect_mode','ax25')):<5} {str(bool(e.get('auto_connect',True))):<4} {str(bool(e.get('enabled',True))):<1} {int(e.get('quality',0))}\r"
        return out

    def _parse_via(self, params):
        vias = []
        if 'VIA' in params:
            i = params.index('VIA') + 1
            while i < len(params):
                vias.append(norm_call(params[i]))
                i += 1
        return [v for v in vias if v]

    def _add_or_set(self):
        # NETROM ADD <CALL> <PORT> [AX25|L4] [AUTO|MANUAL] [VIA ...]
        if len(self._parameter) < 3:
            return self._usage()
        call = norm_call(self._parameter[1].decode(self._get_encoding()[0], 'ignore'))
        if not call:
            return '\rInvalid call.\r'
        try:
            port_id = int(self._parameter[2].decode(self._get_encoding()[0], 'ignore'))
        except Exception:
            return '\rInvalid port.\r'
        params = [x.decode(self._get_encoding()[0], 'ignore').upper() for x in self._parameter[3:]]
        mode = 'netrom_l4' if ('L4' in params or 'NETROM_L4' in params) else 'ax25'
        auto = not ('MANUAL' in params or 'NOAUTO' in params)
        via = self._parse_via(params)
        links = self._links()
        found = False
        for e in links:
            if norm_call(e.get('call', '')) == call:
                e.update(dict(call=call, port_id=port_id, connect_mode=mode, auto_connect=auto, enabled=True, via=via))
                found = True
                break
        if not found:
            links.append(dict(call=call, alias='', port_id=port_id, via=via, quality=255, obsolescence=6,
                              enabled=True, auto_connect=auto, connect_mode=mode))
        self._set_links(links)
        return f'\rNetRom neighbor {call} saved.\r'

    def _del_link(self):
        if len(self._parameter) < 2:
            return self._usage()
        call = norm_call(self._parameter[1].decode(self._get_encoding()[0], 'ignore'))
        links = [e for e in self._links() if norm_call(e.get('call', '')) != call]
        self._set_links(links)
        return f'\rNetRom neighbor {call} removed.\r'

    def _connect_link(self):
        if len(self._parameter) < 2:
            return self._usage()
        call = norm_call(self._parameter[1].decode(self._get_encoding()[0], 'ignore'))
        router = self._router()
        if not router:
            return '\rNetRom router unavailable.\r'
        entry = router.get_neighbor_link(call)
        if not entry:
            return f'\rNo neighbor link configured for {call}.\r'
        res = router.connect_neighbor_link(entry)
        if res:
            return f'\rNetRom neighbor connect started: {call}\r'
        return f'\rNetRom neighbor connect failed: {call}\r'

    def _list_routes(self):
        router = self._router()
        if not router:
            return '\rNetRom router unavailable.\r'
        routes = router.routing_table.get_routes(protocol='netrom')
        if not routes:
            return '\rNo NetRom routes.\r'
        out = '\rNetRom Routes:\r'
        for r in routes[:60]:
            out += f"{r.destination:<10} via {r.next_hop:<10} p={r.port_id} q={r.quality} src={r.source}\r"
        return out

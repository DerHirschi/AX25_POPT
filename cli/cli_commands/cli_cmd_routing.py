from cli.cli_modulBase import CliModulBase


class CliCmdRouting(CliModulBase):
    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)

    def _engine(self):
        return getattr(self._popt_handler, '_routing_engine', None)

    def cmd_nodes(self):
        engine = self._engine()
        if not engine:
            return "\rRouting Engine not active\r"
        routes = engine.get_all_routes(proto='NET/ROM')
        if not routes:
            return "\rNo NET/ROM nodes\r"
        ret = "\r--- Nodes (NET/ROM) ---\r"
        ret += "Call-----Alias-Qual-Metric-Neighbour--Port-Age-\r"
        for r in sorted(routes, key=lambda x: x.get('quality', 0), reverse=True)[:30]:
            ret += f"{r.get('dest', ''):7} "
            ret += f"{r.get('alias', ''):5} "
            ret += f"{r.get('quality', 0):3}  "
            ret += f"{r.get('metric', 0):3}    "
            ret += f"{r.get('via', ''):7}  "
            ret += f"{r.get('port', 0):2}   "
            ret += f"{int(r.get('age_seconds', 0)):3}\r"
        return ret + "\r"

    def cmd_local_links(self):
        engine = self._engine()
        if not engine:
            return "\rRouting Engine not active\r"
        links = engine.filter.get_local_links()
        if not links:
            return "\rNo local links\r"
        ret = "\r--- Local Links ---\r"
        ret += "Call-----Via-----Port-Qual-Bcast-Auto-Secret\r"
        for l in links:
            ret += f"{l.get('callsign', ''):7} "
            ret += f"{l.get('via', ''):7} "
            ret += f"{l.get('port', 0):2}   "
            ret += f"{l.get('quality', 0):3}  "
            ret += f"{'Y' if l.get('broadcast') else 'N'}     "
            ret += f"{'Y' if l.get('autolink') else 'N'}      "
            ret += f"{'Y' if l.get('secret') else 'N'}\r"
        return ret + "\r"

    def cmd_circuits(self):
        engine = self._engine()
        if not engine:
            return "\rRouting Engine not active\r"
        ct = getattr(engine, '_circuit_table', None)
        if not ct:
            return "\rNo circuit table\r"
        circs = ct.get_all_circuits()
        if not circs:
            return "\rNo active circuits\r"
        ret = "\r--- Circuits ---\r"
        for c in circs:
            ret += f"  {c.get('src_call', ''):7} -> {c.get('dest_call', ''):7}  "
            ret += f"state={c.get('state', '')}  port={c.get('port', 0)}\r"
        return ret + "\r"

    def cmd_heard(self):
        engine = self._engine()
        if not engine:
            return "\rRouting Engine not active\r"
        routes = engine.get_all_routes()
        heard = [r for r in routes if r.get('source') in ('heard', 'dyn')]
        if not heard:
            return "\rNo heard stations\r"
        ret = "\r--- Heard Stations ---\r"
        for r in sorted(heard, key=lambda x: x.get('age_seconds', 999))[:20]:
            ret += f"  {r.get('dest', ''):7} via {r.get('via', ''):7}  "
            ret += f"proto={r.get('protocol', ''):8}  "
            ret += f"{int(r.get('age_seconds', 0))}s ago\r"
        return ret + "\r"

    def cmd_routing_status(self):
        engine = self._engine()
        if not engine:
            return "\rRouting Engine not active\r"
        try:
            s = engine.get_status()
        except Exception:
            return "\rRouting Engine status error\r"
        ret = "\r--- Routing Status ---\r"
        ret += f"  Running: {s.get('running', False)}\r"
        for pname, pdata in s.get('protocols', {}).items():
            ret += f"  {pname}: enabled={pdata.get('enabled', False)}"
            if 'nodes' in pdata:
                ret += f" nodes={pdata['nodes']}"
            ret += "\r"
        ret += "\r"
        filters = s.get('filter', {})
        ret += f"  Blacklist: {len(filters.get('blacklist', []))} entries\r"
        ret += f"  Autolinks: {len(filters.get('local_links', []))}\r"
        stats = s.get('stats', {})
        ret += f"  Frames RX: {stats.get('frames_rx', 0)}\r"
        return ret + "\r"

    def cmd_info(self):
        engine = self._engine()
        if not engine:
            return "\rRouting Engine not active\r"
        all_routes = engine.get_all_routes()
        by_proto = {}
        for r in all_routes:
            p = r.get('protocol', 'UNKNOWN')
            by_proto.setdefault(p, 0)
            by_proto[p] += 1
        ret = "\r--- Routing Summary ---\r"
        for p, n in sorted(by_proto.items()):
            ret += f"  {p:10s} {n} routes\r"
        return ret + "\r"

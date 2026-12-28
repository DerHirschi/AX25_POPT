"""
P159 (KOORDINATION>WEB-48/49): CLI command MAP - the station as one ASCII picture (TNN: MAP.TXT, here built).

    MAP                     overview: head, ports - station - link partners, FWD partners, public accesses
    MAP PORTS|LINKS|FWD|ACCESS   one part in full
    MAP SCHEMA              sysop only: the system schema, compact (task B, cli_map_schema; F4)

Everybody who may use MAP sees the same (guests too, like INFO/PORT); the sysop (SYS) also sees hidden link
partners, the accesses that are not public and the fail time of forward partners. Data only from snapshots and
config copies (no lock wait, no DB query); the filters and the text live in cli_map_data / cli_map_render.
At most one MAP per connection in cli_map_data.BRAKE_S seconds (F2).
"""
import time

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from cli import cli_map_data as md
from cli import cli_map_render as mr
from cli import cli_map_schema as ms
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase

RADIO_TYPES = ('KISSSER', 'KISSTCP', '6PACK', 'AX25KERNEL', 'AGWPE-TCP', 'MESHTASTIC', 'MESHCORE')


class CliCmdMap(CliModulBase):
    CLI_CMDS = (
        CliCmd('MAP', 3, 'cmd_map', short='Station map: ports, links, FWD partners, accesses', area='info',
               deny=('MCAST', 'BOX'), subs=mr.SUBS),   # BOX: M stays MR there (FBB), FWDINFO
    )

    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)
        self._brake = md.MapBrake()

    # ---- helpers ---------------------------------------------------------
    def _is_sysop(self) -> bool:
        try:
            return self._cliMain.is_sysop_login is True
        except Exception:   # noqa: BLE001 - fail closed: no sysop view
            return False

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        out = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            el = str(el).replace('\r', '').strip()
            if el:
                out.append(el)
        return out

    def _try(self, what: str, fnc, default=None):
        try:
            return fnc()
        except Exception as ex:     # noqa: BLE001 - one broken source shows 'no data', MAP goes on
            logger.warning(self._logTag + 'MAP {}: {}'.format(what, type(ex).__name__))
            return default

    # ---- sources ---------------------------------------------------------
    def _engine(self):
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        engine = get_engine() if callable(get_engine) else None
        if engine is None or not getattr(engine, 'enabled', False) or not getattr(engine, 'node_call', ''):
            return None
        return engine

    def _ports(self) -> list:
        out = []
        ports = self._popt_handler.port_manager.ax25_ports
        for port_id in sorted(ports):
            port = ports[port_id]
            primary = getattr(port, 'dualPort_primaryPort', None)
            if primary not in (port, None):
                continue                                    # dual port secondary: shown as its primary
            typ = str(getattr(port, 'port_typ', '') or '')
            out.append(dict(id=port_id, name=str(getattr(port, 'portname', '') or ''), typ=typ,
                            kind='radio' if typ in RADIO_TYPES else 'ip',
                            up=bool(getattr(port, 'device_is_running', False))))
        return out

    def _links(self, engine, sysop: bool):
        if engine is None:
            return None
        engine.want_snapshot('peers')
        snap = engine.latest_snapshot()
        if not isinstance(snap, dict) or 'peers' not in snap:
            return None                                     # the worker publishes within a second
        return md.peer_rows(snap.get('peers'), sysop)

    def _fwd(self, sysop: bool):
        get_bbs = getattr(self._popt_handler, 'get_bbs', None)
        bbs = get_bbs() if callable(get_bbs) else None
        if bbs is None:
            return None
        calls = bbs.get_fwd_partner_calls()
        info = self._try('fwd info', bbs.fwd_partner_info, {})
        fwd_cfgs = POPT_CFG.get_BBS_cfg().get('fwd_bbs_cfg', {})
        user_db = self._user_db

        def lookup(call):
            return user_db.get_locator(call), user_db.get_qth(call)

        return md.fwd_rows(calls, fwd_cfgs, POPT_CFG.get_guiCFG_locator(), lookup, info, sysop)

    def _access(self, sysop: bool) -> list:
        port_cfgs = self._try('port cfg', POPT_CFG.get_port_CFGs, {})
        web_cfg = self._try('web cfg', POPT_CFG.get_web_cfg, {})
        ft_cfg = self._try('ft cfg', POPT_CFG.get_ft_cfg, {})
        mail_cfg = self._try('mail cfg', POPT_CFG.get_CFG_mail_srv, {})
        aprs_cfg = self._try('aprs srv cfg', POPT_CFG.get_CFG_aprs_srv, {})
        ip_servers = self._try('ip servers', lambda: POPT_CFG.get_routing_cfg().get('ip', {}).get('servers', {}), {})
        get_info = getattr(POPT_CFG, 'get_station_info_cfg', None)       # P159 step 3; missing: nothing public
        station_info = self._try('station info', get_info, None) if callable(get_info) else None
        rows = md.accesses(port_cfgs, web_cfg, ft_cfg, mail_cfg, aprs_cfg, ip_servers)
        return md.access_rows(rows, station_info, sysop)

    def _station(self) -> dict:
        stat_cfg = POPT_CFG.get_stat_CFG_fm_call(self._my_call_str) or {}
        sysop = str(stat_cfg.get('stat_parm_Name', '') or '')
        return dict(cli=str(stat_cfg.get('stat_parm_cli', '') or ''), sysop=sysop)

    def collect(self, sysop: bool) -> dict:
        from cfg.constant import VER
        engine = self._try('routing', self._engine)
        start = self._try('uptime', self._popt_handler.get_stat_timer)
        uptime = self._try('uptime', lambda: time.time() - start.timestamp()) if start is not None else None
        data = dict(call=self._my_call_str, alias=getattr(engine, 'alias', '') if engine else '',
                    loc=self._try('locator', POPT_CFG.get_guiCFG_locator, ''),
                    qth=self._try('qth', POPT_CFG.get_guiCFG_qth, ''),
                    version='PoPT {}'.format(VER), uptime_s=uptime, clock=time.strftime('%d.%m.%y %H:%M'),
                    router=engine is not None,
                    units=self._try('units', POPT_CFG.get_unit_cfg, None))
        data.update(self._try('station', self._station, {}))
        data['ports'] = self._try('ports', self._ports)
        data['links'] = self._try('links', lambda: self._links(engine, sysop))
        data['fwd'] = self._try('fwd', lambda: self._fwd(sysop))
        data['access'] = self._try('access', lambda: self._access(sysop), [])
        return data

    def _schema(self) -> str:
        lines = self._try('schema', lambda: ms.schema_lines(self._popt_handler, self._my_call_str,
                                                             time.strftime('%d.%m.%y %H:%M')))
        if not lines:
            return '\r # MAP SCHEMA: no data\r'
        return '\r' + ''.join(line + '\r' for line in lines)

    # ---- command ---------------------------------------------------------
    def cmd_map(self):
        args = self._args()
        sub = mr.resolve_sub(args[0] if args else '')
        if sub is None:
            return '\r # MAP [PORTS|LINKS|FWD|ACCESS] - HELP MAP\r'
        sysop = self._is_sysop()
        if sub == 'SCHEMA' and not sysop:
            return '\r # Sysop login (SYS) required\r'
        if not self._brake.allow():
            return '\r # MAP: please wait {} s\r'.format(self._brake.wait_s())
        if sub == 'SCHEMA':
            return self._schema()
        data = self.collect(sysop)
        now = time.time()
        lines = mr.overview(data, sysop, now) if not sub else mr.part(sub, data, sysop, now)
        return '\r' + ''.join(line + '\r' for line in lines)

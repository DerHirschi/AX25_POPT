"""
PRIO 17 P1b: config source of a settings tab (Tk-free).

The local settings tabs read the station config and the running ports. With a source the same tab also runs
in the PRP admin window against a snapshot of the other station (GET_CONFIG): then nothing is read from or
written to the local POPT_CFG, there is no running port, no local program and no local multicast server.

  LocalCfgSource(win)                 POPT_CFG + the running ports of this PoPT (the local settings window); the
                                      running ports come from the core's settings.port_live over win's client
                                      (R56, gui/settings/core_link.py), never from the core handler
  RemoteCfgSource(port_cfgs, ...)     snapshot of the other station (PRP admin, read only here)

Areas beyond the ports read their section with section(key) (digi_cfg, beacon_tasks, ...). Writing never
goes through a source: a remote tab gives its changes (remote_changes), the PRP admin editor sends them.
"""
import copy

from cfg.constant import MULTI_CH_TNC_DEV
from gui.settings import core_link


def _port_id(key):
    try:
        return int(key)
    except (TypeError, ValueError):
        return None


class _Transport:
    def __init__(self, name, problem):
        self._name, self.problem = name, problem

    def device_name(self):
        return self._name


class _Text:
    def __init__(self, text):
        self._text = text

    def text(self):
        return self._text


def entry_matches(entry: dict, match: str = '', kinds=None, port_id=None) -> bool:
    """ the filter of the Telnet access log (ax25/ax25_ports/telnet/access_log.entry_matches, kept equal by
    tests/test_settings_ui_port.py): here so the settings page imports nothing of the core """
    if kinds and entry.get('k') not in kinds:
        return False
    if port_id is not None and entry.get('p') != port_id:
        return False
    if match:
        match = str(match).upper()
        call = str(entry.get('c') or '').upper()
        ip = str(entry.get('ip') or '')
        if not (call == match or call.split('-')[0] == match or ip == match or ip.startswith(match)):
            return False
    return True


class _AccessLog:
    """ the newest entries of the Telnet access log as the port gave them; recent() like TelnetAccessLog.recent """
    def __init__(self, entries):
        self._entries = [dict(e) for e in entries if isinstance(e, dict)]

    def recent(self, n: int = 20, match: str = '', kinds=None, port_id=None) -> list:
        hits = [e for e in self._entries if entry_matches(e, match, kinds, port_id)]
        return hits[-max(0, int(n)):] if n else hits


class _Server:
    def __init__(self, access_log):
        self.access_log = access_log


class LivePort:
    """ Read-only picture of a running port from the core's settings.port_live row: the attributes the port page's
    models read (device_is_running, device_state, device_status(), transport, tnc_info, tnc_protocol, mesh_status(),
    get_telnet_sessions() and server.access_log.recent() of a Telnet port)
    - plain values, nothing of the core. """

    def __init__(self, row: dict):
        self.port_id = row.get('port_id')
        self.device_is_running = bool(row.get('running'))
        self.device_state = str(row.get('device_state') or '')
        self._retries = int(row.get('retries') or 0)
        self.transport = _Transport(row.get('device_name') or '', row.get('device_problem') or '') \
            if row.get('device') else None
        self.tnc_info = _Text(row['probe']) if row.get('probe') else None
        missing = row.get('agw_missing')
        self.tnc_protocol = _Text('')
        self.tnc_protocol.port_missing = tuple(missing) if missing else None
        mesh = row.get('mesh')
        if isinstance(mesh, dict):
            self.mesh_status = lambda: dict(mesh)
        telnet = row.get('telnet')
        if isinstance(telnet, dict):
            sessions = [dict(s) for s in telnet.get('sessions') or ()]
            self.get_telnet_sessions = lambda: [dict(s) for s in sessions]
            if telnet.get('log') is not None:
                self.server = _Server(_AccessLog(telnet['log']))

    def device_status(self) -> dict:
        return {'state': self.device_state, 'retries': self._retries}


class _OwnCopies:
    """ the reading methods of a config mirror, every result a deep copy of its own (never the shared one) """

    def __init__(self, mirror):
        self._mirror = mirror

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        read = getattr(self._mirror, name)
        return lambda *args, **kwargs: copy.deepcopy(read(*args, **kwargs))


class LocalCfgSource:
    remote = False

    def __init__(self, win=None):
        self._win = win             # settings window or tab window: its main window's client asks the core
        self._live = None           # the last settings.port_live row (Multi-CH masters, dual primary, MCast port)
        self._no_answer = set()     # GCV-11: port ids the core gave no answer for (state unknown, not 'not set up')

    def _cfg(self):
        """ PRIO 172: in a remote GUI the core's config (the main window's mirror holds its copy; each read a copy
        of its own - a tab may change what it got), locally POPT_CFG as before """
        from cfg.popt_config import POPT_CFG
        if self._win is not None:
            from gui.settings.cfg_write import mirror_of
            mirror = mirror_of(self._win)
            if getattr(mirror, 'remote', False) is True:
                return _OwnCopies(mirror)
        return POPT_CFG

    def language(self) -> int:
        return self._cfg().get_guiCFG_language()

    def port_cfgs(self) -> dict:
        return self._cfg().get_port_CFGs()

    def port_cfg(self, port_id) -> dict:
        return self._cfg().get_port_CFG_fm_id(port_id)

    def stat_cfgs(self) -> dict:
        return self._cfg().get_stat_CFGs()

    def ext_cfgs(self) -> list:
        """ the managed programs ('ext_process', normalized): the Dire Wolf instances of the ports """
        return self._cfg().get_ext_process_cfg()

    def section(self, key):
        """ a copy of a config section (None: unknown) """
        return copy.deepcopy(self._cfg().get_CFG_by_key(key))

    def _row(self, port_nr):
        """ settings.port_live of port_nr, read now; None without a core (or a port id that is none) """
        try:
            port_id = int(port_nr)
        except (TypeError, ValueError):
            return None
        if port_id < 0:
            port_id = 0                 # a new port: only the parts about the other ports matter
        row = core_link.query(self._win, 'settings.port_live', port_id=port_id)
        if isinstance(row, dict):
            self._live = row
            self._no_answer.discard(port_id)
            return row
        if core_link.owner_of(self._win) is not None:
            self._no_answer.add(port_id)        # a core was asked, no answer (remote GUI under load: x10)
        return None

    def state_unknown(self, port_nr) -> bool:
        """ GCV-11: the core was asked for port_nr and gave no answer - its state is unknown, not 'not set up' """
        try:
            return int(port_nr) in self._no_answer
        except (TypeError, ValueError):
            return False

    def ask_port_later(self, port_nr, done) -> bool:
        """ GCV-11: settings.port_live of port_nr without waiting; done(LivePort or None) in a later collector
        round (Tk thread) once the core answered. False when it cannot be asked so (no client / no async way) """
        try:
            port_id = int(port_nr)
        except (TypeError, ValueError):
            return False

        def answered(ok, _error, row):
            if not ok or not isinstance(row, dict):
                return                          # still no answer: the state stays unknown, asked again later
            self._live = row
            self._no_answer.discard(port_id)
            done(LivePort(row) if row.get('exists') else None)
        return bool(core_link.query_async(self._win, 'settings.port_live', answered, port_id=max(port_id, 0)))

    def _last(self) -> dict:
        return self._live if self._live is not None else (self._row(0) or {})

    def port_obj(self, port_nr):
        """ the running port as the core sees it now (LivePort), None if it does not run or there is no core """
        row = self._row(port_nr)
        return LivePort(row) if row and row.get('exists') else None

    def multi_ch_master_ids(self) -> list:
        return list(self._last().get('masters') or [])

    def dual_primary_of(self, port_nr):
        """ port id of the dual port primary when port_nr is the secondary, else None """
        row = self._live if self._live is not None and self._live.get('port_id') == port_nr else None
        row = row if row is not None else (self._row(port_nr) or {})
        return row.get('dual_primary')

    def mcast_port_id(self):
        """ the port the MCast server runs on, None without one """
        return self._last().get('mcast_port')


class RemoteCfgSource:
    """ Snapshot of the other station. port_cfgs: {port id (int or str): cfg}; copies are kept and handed out,
    the tab can never change the snapshot. """
    remote = True

    def __init__(self, port_cfgs: dict = None, stat_cfgs: dict = None, language: int = 0, sections: dict = None):
        self._ports = {}
        for key, cfg in (port_cfgs or {}).items():
            pid = _port_id(key)
            if pid is not None and isinstance(cfg, dict):
                self._ports[pid] = copy.deepcopy(cfg)
        self._stats = copy.deepcopy(stat_cfgs) if isinstance(stat_cfgs, dict) else {}
        self._lang = language
        self._sections = copy.deepcopy(sections) if isinstance(sections, dict) else {}

    def language(self) -> int:
        return self._lang

    def port_cfgs(self) -> dict:
        return copy.deepcopy(self._ports)

    def port_cfg(self, port_id) -> dict:
        return copy.deepcopy(self._ports.get(_port_id(port_id), {}))

    def stat_cfgs(self) -> dict:
        return copy.deepcopy(self._stats)

    def ext_cfgs(self) -> list:
        """ none: the paths of Dire Wolf are set only locally, never remotely """
        return []

    def section(self, key):
        return copy.deepcopy(self._sections.get(key))

    port_manager = None

    def port_obj(self, _port_nr):
        return None

    def multi_ch_master_ids(self) -> list:
        """ from the configs: multi channel TNC ports that are no slave """
        return sorted(pid for pid, cfg in self._ports.items()
                      if cfg.get('parm_PortTyp') in MULTI_CH_TNC_DEV
                      and cfg.get('parm_kiss_multi_master', -1) in (-1, None))

    def dual_primary_of(self, _port_nr):
        return None

    @staticmethod
    def mcast_port_id():
        return None

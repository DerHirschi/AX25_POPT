"""
PRIO 17 P1b: config source of a settings tab (Tk-free).

The local settings tabs read the station config and the running ports. With a source the same tab also runs
in the PRP admin window against a snapshot of the other station (GET_CONFIG): then nothing is read from or
written to the local POPT_CFG, there is no running port, no local program and no local multicast server.

  LocalCfgSource(popt_handler)        POPT_CFG + port manager of this PoPT (the local settings window)
  RemoteCfgSource(port_cfgs, ...)     snapshot of the other station (PRP admin, read only here)

Areas beyond the ports read their section with section(key) (digi_cfg, beacon_tasks, ...). Writing never
goes through a source: a remote tab gives its changes (remote_changes), the PRP admin editor sends them.
"""
import copy

from cfg.constant import MULTI_CH_TNC_DEV


def _port_id(key):
    try:
        return int(key)
    except (TypeError, ValueError):
        return None


class LocalCfgSource:
    remote = False

    def __init__(self, popt_handler=None):
        self._handler = popt_handler

    @staticmethod
    def _cfg():
        from cfg.popt_config import POPT_CFG
        return POPT_CFG

    def language(self) -> int:
        return self._cfg().get_guiCFG_language()

    def port_cfgs(self) -> dict:
        return self._cfg().get_port_CFGs()

    def port_cfg(self, port_id) -> dict:
        return self._cfg().get_port_CFG_fm_id(port_id)

    def stat_cfgs(self) -> dict:
        return self._cfg().get_stat_CFGs()

    def section(self, key):
        """ a copy of a config section (None: unknown) """
        return copy.deepcopy(self._cfg().get_CFG_by_key(key))

    @property
    def port_manager(self):
        return getattr(self._handler, 'port_manager', None)

    def port_obj(self, port_nr):
        manager = self.port_manager
        return manager.get_all_ports_f_cfg().get(port_nr) if manager is not None else None

    def multi_ch_master_ids(self) -> list:
        manager = self.port_manager
        return list(manager.get_multi_ch_master_ports().keys()) if manager is not None else []

    def dual_primary_of(self, port_nr):
        """ port id of the dual port primary when port_nr is the secondary, else None """
        manager = self.port_manager
        prim = manager.get_dualPort_primary_PH(port_nr) if manager is not None else None
        if prim and prim.port_id != port_nr:
            return prim.port_id
        return None

    def mcast_port(self):
        return self._handler.get_mcast_server().get_mcast_port()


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

    def mcast_port(self):
        return None

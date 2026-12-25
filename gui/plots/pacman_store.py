"""
The live connect paths of the side frame tab (Pacman, gui/plots/guiLiveConnPath.py) per channel, held by the GUI
(KOORDINATION>GUI-183, R57).

Until R57 the paths lived in the core's MH list (get/set/reset_pacman_ch_data, ax25Statistics) and the core's
autosave wrote them to the config area gui_pacman. They are the GUI's own state: the window keeps them here, reads
gui_pacman once at the start (the data the core stored before is taken over that way, nothing gets lost) and
writes it back with its save_all (to_config, ui_access.gui_cfg_set). DEV-Core no longer writes gui_pacman
(CORE-104).

The netplan of the core (mh.netplan, the enhanced path plot of the MH window) was fed by set_pacman_ch_data as a
side effect; it is fed by netplan_paths() + command mh.netplan_add now (DEV-Statistik, STATISTIK>GUI-31): after a
live path event that changed the channel the hops of its path table not sent for the port of the event yet (the
core merges them per node, review P1/P4), at most NETPLAN_NODES_MAX nodes per command and NETPLAN_HOPS_MAX hops
per node. Changes that wait for the command are merged per node (union of the hop lists, newest last): no edge
gets lost (beyond NETPLAN_HOPS_MAX hops of one node the oldest ones).

One channel: (paths, last_hop, seed) - paths {node: [next hop, ...]} as the window draws them, last_hop the node
the connection is at ('HOME' at the start), seed of the spring layout. Tk-free, Python >= 3.8.
"""
import random

from cfg.logger_config import logger

HOME = 'HOME'
NETPLAN_HOPS_MAX = 32       # mh.netplan_add takes at most 32 hops per node (ax25/ax25_util/mh_ui_port.py)
NETPLAN_NODES_MAX = 64      # ... and at most 64 nodes per call
NETPLAN_NAME_MAX = 16       # ... and names of 1..16 printable ASCII characters without a space (_netplan_name)
SEED_MAX = 10000
# Pacman review P5 (R58): the paths of a channel grew without a limit (kept in gui_pacman). Beyond these the oldest
# nodes / hops go; HOME stays.
CHANNEL_NODES_MAX = 200
NODE_HOPS_MAX = 64


def _seed() -> int:
    return random.randint(1, SEED_MAX)


def _paths(value) -> dict:
    """ {node: [hop, ...]} with str names, within CHANNEL_NODES_MAX / NODE_HOPS_MAX (the newest); anything else of
    a stored record is dropped """
    if not isinstance(value, dict):
        return {}
    paths = {str(node): [str(h) for h in hops if h][-NODE_HOPS_MAX:] for node, hops in value.items()
             if node and isinstance(hops, (list, tuple))}
    if len(paths) > CHANNEL_NODES_MAX:
        drop = [node for node in paths if node != HOME][:len(paths) - CHANNEL_NODES_MAX]
        for node in drop:
            del paths[node]
    return paths


class PacmanStore:
    def __init__(self, stored=None):
        self._ch = {}
        self._seeds = {}            # seed of a channel without paths (drawn, not stored - review P5)
        self._load(stored)

    def _load(self, stored):
        """ the area gui_pacman as the core's MH list loaded it (_load_path_data): last_hop back to HOME """
        if not isinstance(stored, dict):
            return
        for ch_id, record in stored.items():
            try:
                paths, _last_hop, seed = record
                self._ch[int(ch_id)] = (_paths(paths), HOME, int(seed))
            except (TypeError, ValueError) as ex:
                logger.warning(f"Pacman: stored paths of channel {ch_id!r} skipped: {ex!r}")

    def get(self, ch_id: int) -> tuple:
        """ (paths copy, last_hop, seed); a new channel gets its seed once (the layout must not jump), but no entry
        until it has paths (review P5: every channel ever drawn was stored) """
        ch_id = int(ch_id)
        if ch_id not in self._ch:
            if ch_id not in self._seeds:
                self._seeds[ch_id] = _seed()
            return {}, HOME, self._seeds[ch_id]
        paths, last_hop, seed = self._ch[ch_id]
        return {k: list(v) for k, v in paths.items()}, last_hop, seed

    def set(self, ch_id: int, paths: dict, last_hop: str, seed: int):
        self._ch[int(ch_id)] = (_paths(paths), str(last_hop), int(seed))

    def step(self, ch_id: int, node: str) -> bool:
        """ the connection of the channel went on to node: the edge last_hop -> node is learnt and node is the new
        last hop. In place, without the copies of get/set (review P6: get + set per digi of every event). False
        if node is the last hop already (nothing changed). """
        ch_id, node = int(ch_id), str(node)
        if ch_id in self._ch:
            paths, last_hop, seed = self._ch[ch_id]
        else:
            paths, last_hop, seed = {}, HOME, self._seeds.pop(ch_id, None) or _seed()
        if node == last_hop:
            return False
        hops = paths.get(last_hop)
        if hops is None:
            hops = paths[last_hop] = []
            if len(paths) > CHANNEL_NODES_MAX:
                del paths[next(n for n in paths if n != HOME)]      # the oldest other node
        if node not in hops:
            hops.append(node)
            del hops[:-NODE_HOPS_MAX]
        self._ch[ch_id] = (paths, node, seed)
        return True

    def reset(self, ch_id: int):
        """ button 'delete': the channel starts again at HOME with a new layout """
        self._ch.pop(int(ch_id), None)
        self._seeds[int(ch_id)] = _seed()

    def new_seed(self, ch_id: int):
        paths, last_hop, _seed_old = self.get(ch_id)
        self.set(ch_id, paths, last_hop, _seed())

    def to_config(self) -> dict:
        """ the area gui_pacman: {ch_id: (paths, last_hop, seed)}, as the core wrote it; channels without paths
        are left out """
        return {ch_id: ({k: list(v) for k, v in paths.items()}, last_hop, seed)
                for ch_id, (paths, last_hop, seed) in self._ch.items() if paths}


def netplan_name_ok(value) -> bool:
    """ the rule of mh.netplan_add for a node or hop name (core: ax25/ax25_util/mh_ui_port._netplan_name; the
    contract test compares both). Review P3: the GUI sends no name the core would drop. """
    if not isinstance(value, str):
        return False
    name = value.strip()
    return 0 < len(name) <= NETPLAN_NAME_MAX and name.isprintable() and name.isascii() and ' ' not in name


def netplan_paths(node: str, hops) -> dict:
    """ the paths argument of mh.netplan_add for one changed node: its newest NETPLAN_HOPS_MAX hops with a valid
    name; {} if the node name is not valid or no hop is (the drawing keeps them, the netplan does not take them) """
    if not netplan_name_ok(node):
        return {}
    good = [h for h in hops if netplan_name_ok(h)][-NETPLAN_HOPS_MAX:]
    return {node: good} if good else {}

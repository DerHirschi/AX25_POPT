import time
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime

from ax25aprs.aprs_dec import get_aprs_software
from cfg.constant import APRS_MAX_OBJ_TAB
from ax25aprs.aprs_runtime import aprs_store, node_max, purge_runtime, start_retention
from cfg.logger_config import logger

APRS_MAX_IGATE_TAB = 2000       # IGate status table: stations (CORE>APRS-4 check of all APRS tables)
# E3 (PRIO 73 R4, planung/ROUTEN_AUDIT/PLAN.md §3): heard paths per station, like E1 of the MH
NODE_PATHS_MAX = 8              # paths per station; the one heard longest ago falls out
PATH_IS = 'IS'                  # key of a station heard over the APRS-IS ('' = direct on RF)


def path_key(port_id, path) -> str:
    """ E3 key of a heard path: the digis that repeated it up to the last '*', aliases excluded
        ('D1,D2'; '' = direct), 'IS' for the APRS-IS """
    from ax25aprs.aprs_constant import APRS_INET_PORT_ID
    from ax25aprs.aprs_mon_stats import _used_digis
    if str(port_id) == APRS_INET_PORT_ID:
        return PATH_IS
    return ','.join(call.upper() for call in _used_digis(path))


def epoch_of(rx_time) -> float:
    if isinstance(rx_time, datetime):
        return rx_time.timestamp()
    if isinstance(rx_time, (int, float)) and not isinstance(rx_time, bool) and rx_time > 0:
        return float(rx_time)
    return time.time()


def count_path(ent: dict, key: str, port_id, stamp: float, limit: int = NODE_PATHS_MAX):
    """ Under the store lock: paths {key: [first, last, n, port]} of a node entry, at most limit """
    paths = ent.get('paths')
    if not isinstance(paths, dict):
        paths = ent['paths'] = {}
    rec = paths.get(key)
    if isinstance(rec, list) and len(rec) >= 3:
        rec[1] = max(rec[1], stamp)
        rec[2] += 1
        rec[3:] = [port_id]
    else:
        paths[key] = [stamp, stamp, 1, port_id]
    while len(paths) > limit:
        del paths[min(paths, key=lambda k: paths[k][1])]


class APRSnodeTab:
    def __init__(self, aprs_main, port_handler):
        logger.info("APRS-NodeTab: Init")
        self._aprs_main    = aprs_main
        self._port_handler = port_handler

        # Node and IGate tables live in data/aprs_runtime.popt (Autosave V2 S2): access only under
        # the store's lock, the autosave pickles them under the same lock in the writer thread.
        self._store = aprs_store()
        with self._store.locked() as data:
            for key in ('aprs_node_tab', 'aprs_IGate_tab'):
                if not isinstance(data.get(key), OrderedDict):
                    data[key] = OrderedDict(data.get(key) or {})
            self._node_tab   = data['aprs_node_tab']
            self._igates_tab = data['aprs_IGate_tab']  # I-Gates Status Frames
        self._node_max = 0
        self.set_limits()
        start_retention()
        purge_runtime()
        """
        _igates_tab = {
        'CALLSIGN': {
            'last': {...},        # letzter Zustand
            'history': [ {...}, ... ],  # Verlauf (chronologisch)
            'software': 'DireWolf ...',
            }
        }
        """
        self._object_tab = OrderedDict()  # Reported Objects

    def set_limits(self, max_nodes=None):
        """ (re)read aprs_node_max (or take max_nodes from the settings tab) and trim at once """
        self._node_max = node_max() if max_nodes is None else int(max_nodes)
        with self._store.locked():
            if self._trim(self._node_tab, self._node_max) | self._trim(self._igates_tab, APRS_MAX_IGATE_TAB):
                self._store.mark_changed()

    @staticmethod
    def _own_calls() -> set:
        try:
            from cfg.popt_config import POPT_CFG
            return {str(c).upper() for c in POPT_CFG.get_stat_CFG_keys()}
        except Exception:   # noqa: BLE001 - only protects own entries; without it nothing is kept back
            return set()

    def _trim(self, tab, limit: int) -> bool:
        """ Under the store lock. Newest first: drops from the end (longest unheard), own calls stay. """
        if len(tab) <= limit:
            return False
        own = {c.split('-')[0] for c in self._own_calls()}
        keep = []
        while len(tab) + len(keep) > limit and tab:
            key, ent = tab.popitem(last=True)
            if str(key).upper().split('-')[0] in own and len(keep) < 16 * max(1, len(own)):
                keep.append((key, ent))
        for key, ent in reversed(keep):
            tab[key] = ent
        return True

    # =======================
    def aprs_node_tab_save(self):
        """ The tables are in the runtime store already; only the retention runs before the save
        (and the running time is noted for the pause credit after the next start) """
        purge_runtime(save_run=True)

    # =======================
    def node_tab_process_rx(self, aprs_pack: dict):
        #print(aprs_pack)
        #print(aprs_pack.keys())
        a_from      = aprs_pack.get('from', '')
        a_to        = aprs_pack.get('to', '')
        path        = aprs_pack.get('path', '')
        via         = aprs_pack.get('via', '')
        m_capable   = aprs_pack.get('messagecapable', False)
        is_object   = True if aprs_pack.get('format', '') == 'object' else False
        port        = aprs_pack.get('port_id', '')
        rx_time     = aprs_pack.get('rx_time', '')
        locator     = aprs_pack.get('locator', '')
        distance    = aprs_pack.get('distance', -1)
        pos         = (aprs_pack.get('latitude', 0.0), aprs_pack.get('longitude', 0.0))
        symbol      = (aprs_pack.get('symbol_table', ''), aprs_pack.get('symbol', ''))
        #print(a_to)
        # Determine the unique node ID: for objects, use 'name'; otherwise, use 'from'
        """
        if is_object:
            node_id = aprs_pack.get('name', '')
        else:
            node_id = a_from
        """
        # Get Software fm Tab
        software = get_aprs_software(a_to)
        aprs_pack['software'] = software

        # I-Gate Tab
        if aprs_pack.get('format', '') == 'igate':
            self._process_igate_status(aprs_pack)

        node_id = a_from
        if not node_id:
            return
        with self._store.locked():
            node_ent, aprs_object = self._update_node(node_id, aprs_pack, is_object, locator, distance, pos,
                                                      symbol, m_capable, rx_time, port, path, via, software)
            self._store.mark_changed()
        # S1 U7: copies, the event leaves the store lock (before: the live entries went to the window queue)
        self._ui_publish('aprs_tab', tab='node', node=dict(node_ent) if node_ent else node_ent,
                         obj=dict(aprs_object) if aprs_object else aprs_object)

    def _update_node(self, node_id, aprs_pack, is_object, locator, distance, pos, symbol, m_capable, rx_time,
                     port, path, via, software):
        """ Under the store lock. Returns copies of the node entry and the object entry ({}). """
        a_from  = node_id
        old_ent = self._node_tab.get(node_id, {})
        ent = {
            'node_id': node_id,
            'rx_time': rx_time,
            'port_id': port,
            'path':    path[:],  # Copy list to avoid reference issues
            'via':     via,
            'software':software,
        }
        if not is_object:
            ent.update(
                {
                    'locator': locator if locator else old_ent.get('locator', ''),
                    'distance': distance if distance != -1 else old_ent.get('distance', -1),
                    'position': pos if pos != (0.0 ,0.0) else old_ent.get('position', (0.0 ,0.0)),
                    'symbol': symbol if symbol != ('', '') else old_ent.get('symbol', ('', '')),
                    'message_capable': m_capable,
                }
            )

        if 'comment' in aprs_pack:
            ent['comment'] = aprs_pack['comment']
        if 'course' in aprs_pack:
            ent['course'] = aprs_pack['course']
        if 'speed' in aprs_pack:
            ent['speed'] = aprs_pack['speed']
        if 'altitude' in aprs_pack:
            ent['altitude'] = aprs_pack['altitude']
        if 'weather' in aprs_pack:
            ent['weather'] = aprs_pack['weather']  # If it's a WX station
        if is_object and 'alive' in aprs_pack:
            ent['alive'] = bool(aprs_pack['alive'])  # killed objects stay off the web map (PRIO 66)
        # Add more fields as needed, e.g., 'status', 'telemetry', etc.

        if node_id in self._node_tab:
            self._node_tab[node_id].update(ent)
        else:
            self._node_tab[node_id] = ent
            if len(self._node_tab) > self._node_max:
                self._node_tab.move_to_end(node_id, last=False)
                self._trim(self._node_tab, self._node_max)
        aprs_object = {}
        if is_object:
            ent = deepcopy(ent)
            object_id = aprs_pack.get('object_name', '')
            ent['reporter'] = a_from
            ent.update(
                {
                    'node_id': object_id,
                    'locator': locator if locator else old_ent.get('locator', ''),
                    'distance': distance if distance != -1 else old_ent.get('distance', -1),
                    'position': pos if pos != (0.0, 0.0) else old_ent.get('position', (0.0, 0.0)),
                    'symbol': symbol if symbol != ('', '') else old_ent.get('symbol', ('', '')),
                    'reporter': a_from,
                })
            if object_id in self._object_tab:
                self._object_tab[object_id].update(ent)
            else:
                self._object_tab[object_id] = ent
            self._object_tab.move_to_end(object_id, last=False)
            while len(self._object_tab) > APRS_MAX_OBJ_TAB:
                self._object_tab.popitem(last=True)

            aprs_object = deepcopy(self._object_tab[object_id])

        try:
            count_path(self._node_tab[node_id], path_key(port, path), port, epoch_of(rx_time))
        except Exception as ex:     # noqa: BLE001 - the route audit must never break the receive path
            logger.debug(f'APRS-NodeTab: path not counted: {ex!r}')
        self._node_tab.move_to_end(node_id, last=False)
        return deepcopy(self._node_tab[node_id]), aprs_object

    # == IGate Tab =====================
    def _process_igate_status(self, aprs_pack: dict):
        a_from = aprs_pack.get('from', '')
        raw = aprs_pack.get('raw', '') or aprs_pack.get('comment', '')
        if not raw or '<IGATE,' not in raw:
            return

        # Beispiel:
        # <IGATE,MSG_CNT=103,PKT_CNT=6,...>
        try:
            igate_str = raw.split('<IGATE,', 1)[1]
            parts = igate_str.split(',')

            data = {}
            for part in parts:
                if '=' in part:
                    k, v = part.split('=', 1)
                    try:
                        data[k.strip()] = int(v.strip())
                    except ValueError:
                        data[k.strip()] = v.strip()
                else:
                    data[part.strip()] = True  # z.B. "IGATE"

        except Exception as e:
            logger.error(f"IGate parse error: {e}")
            return

        # Software bestimmen
        software = aprs_pack.get('software', '')
        rx_time  = aprs_pack.get('rx_time', '')

        entry = {
            'rx_time': rx_time,
            'data': data
        }

        with self._store.locked():
            if a_from not in self._igates_tab:
                self._igates_tab[a_from] = {
                    'software': software,
                    'last': entry,
                    'history': [entry]
                }
            else:
                ig = self._igates_tab[a_from]

                ig['software'] = software  # ggf. updaten
                ig['last']     = entry
                ig['history'].append(entry)

                # Optional: History begrenzen
                if len(ig['history']) > 100:
                    ig['history'].pop(0)

            # Optional: nach vorne sortieren (wie node_tab)
            self._igates_tab.move_to_end(a_from, last=False)
            self._trim(self._igates_tab, APRS_MAX_IGATE_TAB)
            self._store.mark_changed()

        self._ui_publish('aprs_tab', tab='igate', call=a_from)

    # =======================
    def get_node_tab(self):
        """ Snapshot (shallow copy, newest first) for displays; never the live table. The entries' 'paths' (E3)
            change in place: read them through node_paths() """
        with self._store.locked():
            return OrderedDict(self._node_tab)

    def node_paths(self) -> dict:
        """ E3: {node_id: {'port_id', 'rx_time' (epoch), 'paths': {key: [first, last, n, port]}}} copied under
            the lock (the route audit provider reads it in the statistics hub thread) """
        out = {}
        with self._store.locked():
            for node_id, ent in self._node_tab.items():
                paths = ent.get('paths')
                if not isinstance(paths, dict) or not paths:
                    continue
                copy = {k: list(v) for k, v in paths.items()}
                out[node_id] = {'port_id': ent.get('port_id', ''), 'paths': copy,
                                'rx_time': max(v[1] for v in copy.values())}
        return out

    def get_node(self, node_id: str) -> dict:
        """ Copy of one node entry ({} if unknown) """
        with self._store.locked():
            return dict(self._node_tab.get(node_id, {}))

    def get_symbol_fm_node_tab(self, node_id: str):
        with self._store.locked():
            return self._node_tab.get(node_id, {}).get('symbol', ('', ''))

    """
    def get_pos_fm_node_tab(self, node_id: str):
        return self._node_tab.get(node_id, {}).get('position', (0, 0))
    """

    def get_position(self, node_id: str):
        """ PRIO 32 M5: (lat, lon) of a station from the node table, None without position """
        with self._store.locked():
            pos = self._node_tab.get(str(node_id or '').upper(), {}).get('position')
        if not pos or tuple(pos) == (0.0, 0.0):
            return None
        return float(pos[0]), float(pos[1])

    def map_rows(self):
        """ PRIO 66: shallow copies of the node and object entries for aprs_map (copied under the store lock,
        the objects are written under the same lock in _update_node) """
        with self._store.locked():
            return ([dict(ent) for ent in self._node_tab.values()],
                    [dict(ent) for ent in self._object_tab.values()])

    def get_obj_tab(self):
        return self._object_tab

    def get_igate_tab(self):
        """ Snapshot (shallow copy) for displays """
        with self._store.locked():
            return OrderedDict(self._igates_tab)

    def _ui_publish(self, kind: str, **fields):
        """ S1 U7: UI event instead of a window call (core/ui_port) """
        ev = getattr(self._port_handler, 'ui_events', None)
        if ev is not None:
            ev.publish(kind, **fields)
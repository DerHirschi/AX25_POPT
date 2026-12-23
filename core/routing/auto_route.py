"""
Autorouting: links to unknown neighbours are added at runtime (TNN PORT L4AUTO, netrom_popt_deviations.md 3.5),
with two PoPT filters (user wish 2026-12-18):

  - max_km:  only stations at most this far away (0 = no limit), when the distance is known
             (own locator from the station settings, locator of the station from the UserDB);
  - unknown: stations whose distance is unknown are added (True) or refused (False).

TNN modes per port (routing['auto']['ports']):
    0 off, 1 THENET -> N-, 2 INP -> I, 3 FlexNet -> F, 4 all -> N (type is detected) / F.
Global switch routing['auto']['enabled'] (PoPT, GUI-103): off counts like mode 0 on every port, the
port modes stay stored for the next switch-on.
Triggers (like TNN: a frame of an unknown station with the protocol id of the mode):
    - I-frame with PID 0xCF / 0xCE on an incoming L2 connection to the node call
      (ax25Connection -> engine.claim_auto_link(), port thread);
    - NODES UI broadcast (engine worker).
PoPT never sets up a permanent L2 link to an auto link (live network rule: no
uncontrolled traffic): the neighbour connects us, N- links are connected on demand as usual.

Auto links are not stored in the config (TNN: no entry in TNN179.TNB). They survive a config
reload while their port mode still allows them, and are removed after idle_min minutes
without L2 link. A configured link of the same call/port always wins.

Thread model: decide() only reads (port thread or worker); everything else runs in the
routing worker under db.lock.
"""
import time
from collections import OrderedDict

from cfg.logger_config import logger
from core.routing.config import getNew_auto_cfg, normalize_auto_cfg
from core.routing.constants import INP, THENET, NETROM, FLEXNET
from core.routing.debug_log import get as get_debug_log
from core.routing.routing_db import Peer
from ax25.ax25_netrom.codec import norm_call

DLOG = get_debug_log('link')

PID_NETROM, PID_FLEXNET = 0xCF, 0xCE
# mode -> link type for NET/ROM frames (TNN: NET/ROM or TheNet frames)
NETROM_TYPE = {1: THENET, 2: INP, 4: NETROM}
FLEX_MODES = (3, 4)
MAX_REFUSED = 100
RECHECK_MAX_AGE = 600       # s: a refused incoming link is decided again after a config change
INFO = 'AutoRoute'


def _default_locate(call: str):
    """(own_locator, station_locator) or ('', '') - UserDB and station settings of PoPT."""
    try:
        from cfg.popt_config import POPT_CFG
        from UserDB.UserDBmain import USER_DB
        return POPT_CFG.get_guiCFG_locator(), USER_DB.get_locator(call)
    except Exception:
        return '', ''


def distance_km(own_loc: str, loc: str):
    """km between two locators, None when one of them is missing or invalid."""
    if not own_loc or not loc:
        return None
    try:
        from fnc.loc_fnc import locator_distance
        return float(locator_distance(own_loc, loc))
    except Exception:
        return None


class AutoRoute:
    def __init__(self, engine):
        self.e = engine
        self.cfg = getNew_auto_cfg()
        self.locate = _default_locate              # tests replace it
        self.peers: dict[tuple, Peer] = {}         # (call, port_id) -> auto peer
        self.refused: OrderedDict[tuple, dict] = OrderedDict()   # (call, port_id) -> last refusal
        self.waiting: dict[tuple, dict] = {}       # (call, port_id) -> refused open connection + frame
        self.added = 0

    # ------------------------------------------------------------------ config
    def configure(self, cfg: dict):
        self.cfg = normalize_auto_cfg(cfg)

    def mode(self, port_id: int) -> int:
        return int(self.cfg['ports'].get(int(port_id), 0))

    @property
    def on(self) -> bool:
        """Global switch (routing['auto']['enabled']); a plain read, any thread."""
        return bool(self.cfg.get('enabled', True))

    def link_type(self, port_id: int, pid: int):
        """Link type the port mode gives a frame with this PID, None = not allowed.
        Virtual ports (Telnet, no radio) never get autorouting, whatever their mode says."""
        if not self.on or int(port_id) in getattr(self.e, 'virtual_ports', ()):
            return None
        mode = self.mode(port_id)
        if pid == PID_FLEXNET:
            return FLEXNET if mode in FLEX_MODES else None
        if pid == PID_NETROM:
            return NETROM_TYPE.get(mode)
        return None

    # ------------------------------------------------------------------ decision
    def decide(self, call: str, port_id: int, pid: int) -> tuple:
        """(typ, reason, km): typ None = refused. Only reads (port thread or worker)."""
        call = norm_call(call)
        typ = self.link_type(port_id, pid)
        if typ is None:
            return None, ('mode' if self.on else 'off'), None
        if not call or self.e.is_own_call(call):
            return None, 'own', None
        if (call, int(port_id)) in self.peers:
            return typ, 'known', None
        if any(p.call == call and p.port_id == int(port_id) for p in self.e.db.peers):
            return None, 'configured', None      # configured (maybe disabled) link wins
        if len(self.peers) >= self.cfg['max_links']:
            return None, 'max_links', None
        own_loc, loc = self.locate(call)
        km = distance_km(own_loc, loc)
        if km is None:
            if not self.cfg['unknown']:
                return None, 'unknown_distance', None
        elif self.cfg['max_km'] and km > self.cfg['max_km']:
            return None, 'too_far', km
        return typ, '', km

    def refuse(self, call: str, port_id: int, reason: str, km, source: str, conn=None, pid: int = 0,
               data: bytes = b''):
        """Remember the last refusal per station (GUI/CLI, logs). An incoming connection (conn)
        is kept with its last NET/ROM frame: recheck() decides again after a config change."""
        key = (norm_call(call), int(port_id))
        entry = self.refused.pop(key, None) or dict(call=key[0], port_id=key[1], count=0, first=time.time())
        changed = entry.get('reason') != reason
        entry.update(reason=reason, km=km, source=source, last=time.time())
        entry['count'] += 1
        self.refused[key] = entry
        while len(self.refused) > MAX_REFUSED:
            self.refused.popitem(last=False)
        if conn is not None:
            self.waiting[key] = dict(conn=conn, pid=pid, data=bytes(data), time=time.time())
            # every dropped frame, for the analysis (frames of refused links never reach the CLI)
            DLOG.debug('autoroute %s port %s: dropped pid %02X len %d (%s): %s', key[0], key[1], pid,
                       len(data), reason, bytes(data[:32]).hex())
        if changed:
            dist = f' ({km:.0f} km)' if km is not None else ''
            DLOG.info('autoroute %s port %s refused: %s%s', key[0], key[1], reason, dist)
            logger.info(f'Routing: autoroute {key[0]} port {key[1]} refused: {reason}{dist}')

    def recheck(self) -> list:
        """After configure(): (conn, pid, data, typ, km) of refused incoming links that are still
        connected and are allowed now. Old or closed ones are forgotten."""
        now = time.time()
        result = []
        for key, item in list(self.waiting.items()):
            conn = item['conn']
            alive = getattr(conn, 'l3_state_id', 0) >= 5 and getattr(conn, 'l3_link', None) is None
            if not alive or now - item['time'] > RECHECK_MAX_AGE:
                del self.waiting[key]
                continue
            typ, reason, km = self.decide(key[0], key[1], item['pid'])
            if typ is None:
                continue
            del self.waiting[key]
            self.refused.pop(key, None)
            DLOG.info('autoroute %s port %s: accepted after config change', key[0], key[1])
            result.append((conn, item['pid'], item['data'], typ, km))
        return result

    # ------------------------------------------------------------------ add / keep / remove (worker)
    def add(self, call: str, port_id: int, typ: int, km, source: str) -> Peer:
        key = (norm_call(call), int(port_id))
        peer = self.peers.get(key)
        if peer is not None:
            return peer
        peer = Peer(dict(call=key[0], port_id=key[1], typ=typ, enabled=True, info=INFO, constatus=True))
        peer.auto = True                 # LinkManager.needs_l2_link(): never a permanent link from us
        peer.auto_km = km
        peer.auto_source = source
        peer.auto_since = time.time()
        peer.auto_down_since = time.time()
        self.apply_locks(peer)
        self.peers[key] = peer
        self.refused.pop(key, None)
        self.waiting.pop(key, None)
        self.added += 1
        self.e.db.set_peers(list(self.e.db.peers) + [peer])
        self.e.refresh_claim_map()
        dist = f', {km:.0f} km' if km is not None else ', distance unknown'
        locks = ''.join(f', {name} lock' for name, on in (('export', peer.lock_export_all),
                                                           ('transit', peer.lock_transit_all)) if on)
        self.e.db.log_change('link', f'{peer.call} port {peer.port_id}: autoroute ({peer.soll_code}, '
                                     f'{source}{dist}{locks})')
        logger.info(f'Routing: autoroute link {peer.call} port {peer.port_id} added ({source}{dist})')
        return peer

    def apply_locks(self, peer: Peer):
        """Auto cfg lock_export / lock_transit: lock against all other links (also applied to
        existing auto links when the setting changes)."""
        peer.lock_export_all = bool(self.cfg.get('lock_export'))
        peer.lock_transit_all = bool(self.cfg.get('lock_transit'))

    def merge(self, peers: list) -> list:
        """load_config(): keep auto links the port mode still allows and no configured link replaces.
        Global switch off: no port mode allows any, all auto links are removed (like port mode 0)."""
        configured = {(p.call, p.port_id) for p in peers}
        keep = []
        for key, peer in list(self.peers.items()):
            allowed = self.link_type(peer.port_id, PID_FLEXNET if peer.soll_typ == FLEXNET else PID_NETROM)
            if key in configured or allowed is None:
                del self.peers[key]
                if peer.conn is not None and key not in configured:
                    self.e.links.disconnect(peer, 'auto link no longer allowed (port mode)')
                continue
            self.apply_locks(peer)
            keep.append(peer)
        return list(peers) + keep

    def tick(self, now: float):
        """Worker, every second: remove auto links that were down for idle_min minutes."""
        limit = self.cfg['idle_min'] * 60
        removed = []
        for key, peer in list(self.peers.items()):
            if peer.is_up or peer.conn is not None or peer.link_state == 'connecting':
                peer.auto_down_since = now
                continue
            if peer.obscnt > 0:          # N- broadcasts keep it alive (THENETMOD obscnt)
                peer.auto_down_since = now
                continue
            if now - peer.auto_down_since >= limit:
                removed.append(key)
        if not removed:
            return
        gone = set()
        for key in removed:
            peer = self.peers.pop(key)
            gone.add(id(peer))
            self.e.db.log_change('link', f'{peer.call} port {peer.port_id}: autoroute removed '
                                         f'(no link for {self.cfg["idle_min"]} min)')
        self.e.db.set_peers([p for p in self.e.db.peers if id(p) not in gone])
        self.e.refresh_claim_map()

    # ------------------------------------------------------------------ snapshot
    def snapshot(self) -> dict:
        return dict(
            cfg=dict(self.cfg, ports=dict(self.cfg['ports'])), added=self.added,
            links=[dict(call=p.call, port_id=p.port_id, typ=p.type_code, km=p.auto_km, source=p.auto_source,
                        since=p.auto_since, link_state=p.link_state, num_routes=p.num_routes,
                        lock_export=p.lock_export_all, lock_transit=p.lock_transit_all)
                   for p in self.peers.values()],
            refused=[dict(v) for v in self.refused.values()],
        )

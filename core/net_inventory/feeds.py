"""Network inventory: the suppliers MH, own connections (CON) and BBS forward (PRIO 63, owner DEV-UserDB).

DEV-UserDB/berichte/DATENMODELL_NETZINVENTAR.md section 4. Pull suppliers: each take() reads what the running
PoPT already keeps, through public getters only, and gives batches of what changed since the last take - never
per frame, never under a lock of the supplier, no change in MH, connection or BBS code:

  MhFeed    MH list (handler.get_mh().MH_db): stations whose last heard time moved.
            sights how='heard' (direct) or 'via' (only over digis), frames/bytes = difference of the MH counters
            since the last take; the digis of the last path how='digi'.
            links 'digi' (station -> first digi -> ... -> last digi, the path the frame took) and 'heard'
            (directly heard station -> own node call, on that port).
  ConnFeed  connection history (handler.get_mh().get_conn_hist_seq): connection ends (disco) of own connections.
            sights how='in'/'out', typ BBS for a forward session; links 'conn' (own call -> other station).
            Digipeated links through PoPT are not own connections and are left out.
  BbsFeed   BBS partner states (handler.get_bbs().get_partner_states): a partner whose last good forward moved.
            sights typ BBS, how='fwd', software from the SID (as the forward wrote it into the User-DB);
            links 'bbs_fwd' (own BBS call -> partner, no port).
            R: lines (R46, read only, every DB_EVERY_S): the BBS paths the forward stored (database fwdPaths)
            give the BBS on them (how 'rline') and links 'bbs_route' (logical, not on maps); a locator in
            fwdNodes goes to that BBS. The BBS writes fwdNodes.locator empty today: until it fills it, no
            locator comes from there.

A feed starts at its creation: older entries were delivered by the run before (or are history), only entries
newer than the feed's start time come along. Batches stay below batch_max_items.
Tk-free; any thread.
"""
from datetime import datetime

from cfg.logger_config import logger
from core.net_inventory import catalog as cat

BATCH_ITEMS = 1000          # sights + links per batch (catalog batch_max_items 5000 drops a bigger one whole)
MH_SRC, CON_SRC, BBS_SRC = 'MH', 'CON', 'BBS'
FWD_TYP = 'Task: FWD'       # cfg.constant.CLI_TYP_TASK_FWD: the connection was a forward session
DB_EVERY_S = 600            # R: line tables (fwdPaths, fwdNodes) read at most this often: whole tables
DIGI_TYP = 'DIGI'           # cfg.constant.CLI_TYP_DIGI: a link digipeated through PoPT (not an own connection)


def _epoch(value):
    """ datetime (local, naive) or number -> epoch seconds; None if neither """
    if isinstance(value, datetime):
        try:
            return value.timestamp()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _stamp(value):
    """ lastUpdate of the BBS tables ('%Y-%m-%d %H:%M:%S' local, cfg.constant.SQL_TIME_FORMAT) -> epoch """
    if isinstance(value, datetime):
        return _epoch(value)
    try:
        return datetime.strptime(str(value), '%Y-%m-%d %H:%M:%S').timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _base(call) -> str:
    return str(call or '').strip().upper().split('-', 1)[0]


def batches(src: str, now: float, sights: list, links: list) -> list:
    """ [batch] with at most BATCH_ITEMS entries each; [] when there is nothing """
    out = []
    items = [('s', s) for s in sights] + [('l', l) for l in links]
    for start in range(0, len(items), BATCH_ITEMS):
        part = items[start:start + BATCH_ITEMS]
        out.append(dict(time=now, src=src, sights=[e for k, e in part if k == 's'],
                        links=[e for k, e in part if k == 'l']))
    return out


class _Feed:
    src = ''

    def __init__(self, handler, clock=None):
        import time
        self._handler = handler
        self._clock = clock or time.time
        self.since = self._clock()      # entries before this were there before the feed

    def _get(self, name):
        fn = getattr(self._handler, name, None)
        try:
            return fn() if callable(fn) else None
        except Exception as ex:         # the part is not there (yet): nothing this time
            logger.debug(f"NetInventory {self.src}: {name}() not available: {ex!r}")
            return None

    def own_calls(self) -> tuple:
        return ()


class MhFeed(_Feed):
    src = MH_SRC

    def __init__(self, handler, own_node=None, clock=None):
        """ own_node: () -> own node call (b of the 'heard' links); None or '' leaves those links out """
        _Feed.__init__(self, handler, clock)
        self._own_node = own_node
        self._seen = {}                 # (port_id, call) -> (last heard epoch, frames, bytes)

    def _entries(self):
        mh = self._get('get_mh')
        db = getattr(mh, 'MH_db', None) if mh is not None else None
        if not isinstance(db, dict):
            return []
        out = []
        for port_id, port_db in db.items():
            for _ in range(3):          # the MH tasker may add a station while we copy
                try:
                    out += [(port_id, call, ent) for call, ent in list(port_db.items())]
                    break
                except RuntimeError:
                    continue
        return out

    def take(self) -> list:
        now = self._clock()
        node = ''
        if self._own_node is not None:
            try:
                node = str(self._own_node() or '').upper()
            except Exception:   # no own node call: the heard links are left out
                node = ''
        sights, links = [], []
        for port_id, call, ent in self._entries():
            ts = _epoch(getattr(ent, 'last_seen', None))
            if ts is None or not isinstance(port_id, int):
                continue
            frames, nbytes = getattr(ent, 'pac_n', 0) or 0, getattr(ent, 'byte_n', 0) or 0
            key = (port_id, call)
            prev = self._seen.get(key)
            self._seen[key] = (ts, frames, nbytes)
            if prev is not None and ts <= prev[0]:
                continue
            if prev is None and ts < self.since:
                continue                # heard before the feed started: history
            sight = dict(call=call, ts=ts, port=port_id)
            route = [str(d) for d in (getattr(ent, 'route', None) or []) if d]
            sight['how'] = 'via' if route else 'heard'
            if prev is not None and frames >= prev[1] and nbytes >= prev[2]:
                sight['frames'], sight['bytes'] = frames - prev[1], nbytes - prev[2]
            sights.append(sight)
            hops = [call] + route
            for a, b in zip(hops, hops[1:]):
                links.append(dict(a=a, b=b, kind='digi', ts=ts, port=port_id))
            for digi in route:
                sights.append(dict(call=digi, ts=ts, port=port_id, how='digi'))
            if not route and node and _base(call) != _base(node):    # an own SSID is no heard station
                links.append(dict(a=call, b=node, kind='heard', ts=ts, port=port_id))
        return batches(self.src, now, sights, links)


class ConnFeed(_Feed):
    src = CON_SRC

    def __init__(self, handler, clock=None):
        _Feed.__init__(self, handler, clock)
        self._gen = None
        self._seq = 0

    def take(self) -> list:
        now = self._clock()
        mh = self._get('get_mh')
        getter = getattr(mh, 'get_conn_hist_seq', None) if mh is not None else None
        if not callable(getter):
            return []
        try:
            gen, nxt, entries = getter(self._seq if self._gen is not None else 0)
        except Exception as ex:
            logger.debug(f"NetInventory CON: connection history not readable: {ex!r}")
            return []
        if self._gen is not None and gen != self._gen:     # history reset: read it again from the start
            try:
                gen, nxt, entries = getter(0)
            except Exception:   # history unreadable right now: next take
                return []
        self._gen, self._seq = gen, nxt
        sights, links = [], []
        for ent in entries or []:
            if not isinstance(ent, dict) or not ent.get('disco'):
                continue
            typ = str(ent.get('typ', '') or '')
            if typ.startswith(DIGI_TYP):
                continue
            ts = _epoch(ent.get('time'))
            if ts is None or ts < self.since:
                continue
            call, own = ent.get('from_call'), ent.get('own_call')
            port = ent.get('port_id', cat.NO_PORT)
            sight = dict(call=call, ts=ts, port=port, how='in' if ent.get('conn_incoming') else 'out')
            if typ == FWD_TYP:
                sight['typ'] = 'BBS'
            sights.append(sight)
            if own:
                links.append(dict(a=own, b=call, kind='conn', ts=ts, port=port))
        return batches(self.src, now, sights, links)


class BbsFeed(_Feed):
    src = BBS_SRC

    def __init__(self, handler, clock=None):
        _Feed.__init__(self, handler, clock)
        self._last_ok = {}              # partner -> epoch of the last good forward delivered
        self._paths = {}                # fwdPaths path -> lastUpdate delivered
        self._nodes = {}                # fwdNodes node -> lastUpdate delivered
        self._db_next = 0.0             # next read of the R: line tables

    def _own(self, bbs) -> str:
        try:
            return _base((bbs.get_pms_cfg() or {}).get('user', ''))
        except Exception:   # BBS config not readable: no own call, no links
            return ''

    def own_calls(self) -> tuple:
        bbs = self._get('get_bbs')
        own = self._own(bbs) if bbs is not None else ''
        return (own,) if own and own != 'NOCALL' else ()

    def _software(self, call) -> str:
        udb = self._get('get_userDB')
        try:
            ent = udb.get_entry(call, add_new=False) if udb is not None else None
            return str(getattr(ent, 'Software', '') or '').strip()[:cat.SOFTWARE_MAX] if ent else ''
        except Exception:   # no User-DB entry readable: no software
            return ''

    def take(self) -> list:
        now = self._clock()
        sights, links = self._partners()
        if now >= self._db_next:
            self._db_next = now + DB_EVERY_S
            more = self._routes()
            sights += more[0]
            links += more[1]
        return batches(self.src, now, sights, links)

    def _partners(self) -> tuple:
        """ partners whose last good forward moved: sights 'fwd', links bbs_fwd """
        bbs = self._get('get_bbs')
        states = getattr(bbs, 'get_partner_states', None) if bbs is not None else None
        if not callable(states):
            return [], []
        try:
            parts = states() or {}
        except Exception as ex:
            logger.debug(f"NetInventory BBS: partner states not readable: {ex!r}")
            return [], []
        own = self._own(bbs)
        own = '' if own == 'NOCALL' else own
        sights, links = [], []
        for call, state in parts.items():
            ts = _epoch((state or {}).get('last_ok'))
            if ts is None or ts < self.since or ts <= self._last_ok.get(call, 0):
                continue
            self._last_ok[call] = ts
            sight = dict(call=call, ts=ts, port=cat.NO_PORT, typ='BBS', how='fwd')
            software = self._software(call)
            if software:
                sight['software'] = software
            sights.append(sight)
            if own:
                links.append(dict(a=own, b=call, kind='bbs_fwd', ts=ts, port=cat.NO_PORT))
        return sights, links

    def _rows(self, db, name) -> list:
        fn = getattr(db, name, None)
        if not callable(fn):
            return []
        try:
            return list(fn() or [])
        except Exception as ex:
            logger.debug(f"NetInventory BBS: {name}() not readable: {ex!r}")
            return []

    def _routes(self) -> tuple:
        """ R: lines as the BBS stored them (read only): fwdPaths rows whose lastUpdate moved give the BBS of the
            path (how 'rline') and links bbs_route hop -> next hop in the stored order; fwdNodes rows with a
            locator give it to that BBS. Both tables belong to DEV-BBS/DEV-DB, nothing is written there. """
        db = self._get('get_database')
        if db is None:
            return [], []
        sights, links = {}, []
        for row in self._rows(db, 'bbs_get_fwdPaths'):
            try:
                path, stamp = str(row[0] or ''), _stamp(row[10])
            except (IndexError, TypeError):
                continue
            if stamp is None or stamp < self.since or stamp <= self._paths.get(path, 0):
                continue
            self._paths[path] = stamp
            hops = [h.strip().upper() for h in path.split('>') if h.strip()]
            for a, b in zip(hops, hops[1:]):
                if a != b:
                    links.append(dict(a=a, b=b, kind='bbs_route', ts=stamp, port=cat.NO_PORT))
            for hop in hops:
                if stamp > sights.get(hop, {}).get('ts', 0):
                    sights[hop] = dict(call=hop, ts=stamp, port=cat.NO_PORT, typ='BBS', how='rline')
        for row in self._rows(db, 'fwd_node_get'):
            try:
                node, loc, stamp = str(row[0] or '').strip().upper(), str(row[8] or '').strip(), _stamp(row[9])
            except (IndexError, TypeError):
                continue
            if not node or not loc or stamp is None or stamp < self.since or stamp <= self._nodes.get(node, 0):
                continue
            self._nodes[node] = stamp
            sight = sights.setdefault(node, dict(call=node, ts=stamp, port=cat.NO_PORT, typ='BBS', how='rline'))
            sight['loc'] = loc          # the inventory checks the locator (validate._locator)
        return list(sights.values()), links


def register_feeds(inventory, handler, own_node=None) -> list:
    """ MH, CON and BBS as suppliers of inventory; [src registered]. Each has its own switch (src_mh, src_conn,
        src_bbs); a switched-off source is not even read. """
    done = []
    for feed in (MhFeed(handler, own_node), ConnFeed(handler), BbsFeed(handler)):
        if not inventory._enabled(feed.src):
            continue
        if inventory.register_source(feed.src, feed.take, feed.own_calls):
            done.append(feed.src)
    return done

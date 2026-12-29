"""
Reach proof of NET/ROM neighbours (decision P181 (N21/27, PRP-122/123); doc/protokolle/ROUTING_GEGENRICHTUNG.md).

A neighbour over N- (THENET) UI broadcasts and an autorouting neighbour count only once they proved that they hear
US - hearing their broadcast alone is not enough (over-reach: tropo, sporadic E, HF). The proof itself lives in
the shared block ax25/reach_proof.py (also the DAMA slave's rule); this module decides per link what follows from
it (routing['reach'], core/routing/config.py):

    off      as before
    observe  state shown and logged, no effect
    soft     the link is used here only when no proven way exists (its ways count HORIZON - 1) and nothing
             learned over it is reported to other neighbours
    strict   quality 0 (getquality, like a disturbed link): find_best takes another way, the reports withdraw it

Checked: configured links of type N- (THENET) and every autorouting link, not internal, not on a port with
ports[port_id] False, not in exempt. Measured links (INP, TNN, FlexNet, L+) prove the other direction by their
round trip anyway and are never checked here.

Proofs come from the NODES broadcast (netrom_l3: an entry 'destination = us, best neighbour = us'), from L2 frames
of the neighbour to us over its path (port thread, engine.heard_peer -> rx_l2) and from an incoming L2 link of an
autorouting neighbour (claim_auto_link). The optional probe opens the on-demand link of an unproven N- link at most
once per lost_min (its UA is the proof; the link ends with the L4 timeout as every on-demand link).
Worker thread, db.lock held for update(); rx_l2 in the port thread only touches the thread-safe ReachProof.
"""
import logging
import time

from ax25.reach_proof import ReachProof, is_proof_frame, path_ok
from core.routing.config import normalize_reach_cfg
from core.routing.constants import THENET

R_OK = ''
R_AXIP_C = 'axip: reachable only after its own transmission'
PROBE_ANSWER_S = 120        # s: a UA this soon after our probe is its answer

logger = logging.getLogger('PoPT')


class RoutingReach:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.cfg = normalize_reach_cfg({})
        self.proofs = ReachProof(lost_s=self.cfg['lost_min'] * 60, clock=clock)
        self.index = {}             # port thread: (call, port_id) -> peers checked (rx_l2)
        self._probed = {}           # (call, port_id) -> time of the last probe
        self._probe_wait = {}       # (call, port_id) -> time of a probe whose UA is still open (kind 'probe')

    def configure(self, cfg):
        self.cfg = normalize_reach_cfg(cfg)
        self.proofs.lost_s = self.cfg['lost_min'] * 60

    # ---- which links -------------------------------------------------------------------------------------------
    def mode_of(self, peer) -> str:
        """ the mode that applies to this link ('off' when it is not checked) """
        if getattr(peer, 'internal', False):
            return 'off'
        if self.cfg['ports'].get(int(getattr(peer, 'port_id', -1)), True) is False:
            return 'off'
        if str(getattr(peer, 'call', '')).upper() in self.cfg['exempt']:
            return 'off'
        if getattr(peer, 'auto', False):
            return self.cfg['auto_mode']
        if getattr(peer, 'typ', None) == THENET:
            return self.cfg['mode']
        return 'off'

    def auto_mode_for(self, call: str, port_id: int) -> str:
        """ autorouting decides before a link exists: the mode a new auto link would get """
        if self.cfg['ports'].get(int(port_id), True) is False or str(call).upper() in self.cfg['exempt']:
            return 'off'
        return self.cfg['auto_mode']

    # ---- proofs ------------------------------------------------------------------------------------------------
    def nodes_named_us(self, call: str, port_id: int):
        """ worker: its NODES broadcast names us with us as its best neighbour """
        self.proofs.proof(call, port_id, 'nodes')

    def l2_link(self, call: str, port_id: int):
        """ an L2 link of the station to us carries its frames (claim_auto_link: I frame after our UA) """
        self.proofs.proof(call, port_id, 'l2')

    def rx_l2(self, port_ids, conf: dict, is_own) -> bool:
        """ port thread, every received frame: an answer of a checked link to one of our calls over its path """
        index = self.index
        if not index:
            return False
        call = str(conf.get('from_call_str', '')).upper()
        if not any((call, port_id) in index for port_id in port_ids):
            return False
        if not is_proof_frame(conf.get('ctl_flag', ''), is_own(conf.get('to_call_str', ''))):
            return False
        hit = False
        for port_id in port_ids:
            for peer in index.get((call, port_id), ()):
                if path_ok(getattr(peer, 'digis', ()), conf.get('via_calls_str_c_bit')):
                    kind = 'l2'
                    if str(conf.get('ctl_flag')) == 'UA' and self._probe_wait.pop((call, port_id), None):
                        kind = 'probe'      # the UA to our probe; a later UA (a link set up for traffic) is 'l2'
                    self.proofs.proof(call, port_id, kind)
                    hit = True
        return hit

    # ---- the state of the links ----------------------------------------------------------------------------------
    def _state(self, peer, now, axip_lost=None) -> tuple:
        """ (mode, ok, reason) of one link; PRIO 44 finding C of the AXIP port (answers only right after its own
        transmission) takes a proof away: its answers come through only while its NAT window is open """
        mode = self.mode_of(peer)
        if mode == 'off':
            return mode, True, R_OK
        ok, reason = self.proofs.state(peer.call, peer.port_id, now)
        if ok and axip_lost is not None and axip_lost(peer):
            ok, reason = False, R_AXIP_C
        return mode, ok, reason

    @staticmethod
    def _set(peer, mode, ok, reason) -> tuple:
        old = (getattr(peer, 'reach_block', False), getattr(peer, 'reach_soft', False))
        peer.reach_mode, peer.reach_ok, peer.reach_reason = mode, ok, reason
        peer.reach_block = mode == 'strict' and not ok
        peer.reach_soft = mode == 'soft' and not ok
        return old

    def prime(self, peers):
        """ new links (load_config, a new auto link) get their state at once, without a log line: before, a
        checked link counted as proven until the first 10 s round (Testnetz PRP-127, fail-closed B-0318) """
        now = self._clock()
        for peer in peers:
            self._set(peer, *self._state(peer, now))

    def update(self, peers, log_change, connect=None, axip_lost=None) -> list:
        """ worker (db.lock held), every 10 s: state of every checked link; returns the links whose effect changed.
        axip_lost(peer) -> bool: finding C of its AXIP address (engine._axip_lost) """
        now = self._clock()
        changed, index = [], {}
        for key, since in list(self._probe_wait.items()):
            if now - since > PROBE_ANSWER_S:
                self._probe_wait.pop(key, None)
        for peer in peers:
            mode, ok, reason = self._state(peer, now, axip_lost)
            key = (str(peer.call).upper(), int(peer.port_id))
            if mode != 'off':
                index.setdefault(key, []).append(peer)
            logged = getattr(peer, 'reach_logged', None)
            old = self._set(peer, mode, ok, reason)
            if old != (peer.reach_block, peer.reach_soft):
                changed.append(peer)
            if logged != (mode, ok, reason):
                peer.reach_logged = (mode, ok, reason)
                if logged is not None or not ok:
                    self._log(peer, mode, ok, reason, log_change)
            if not ok and mode != 'off' and self.cfg['probe'] and connect is not None and not peer.auto:
                self._probe(peer, key, now, connect)
        self.index = {key: tuple(value) for key, value in index.items()}
        return changed

    def _probe(self, peer, key, now, connect):
        last = self._probed.get(key)
        if last is not None and now - last < self.cfg['lost_min'] * 60:
            return
        if getattr(peer, 'conn', None) is not None or not getattr(peer, 'enabled', True):
            return
        self._probed[key] = now
        self._probe_wait[key] = now
        connect(peer)

    @staticmethod
    def _log(peer, mode, ok, reason, log_change):
        where = f'{peer.call} port {peer.port_id}'
        if ok:
            text = f'{where}: hears us (reach proof), counts again' if mode != 'off' else ''
        else:
            effect = {'observe': 'no effect (observe)', 'soft': 'used only without another way, not reported on',
                      'strict': 'counts as unreachable'}.get(mode, '')
            text = f'{where}: {reason} - {effect}'
        if text:
            logger.info(f'Routing: link {text}')
            log_change('link', text)

    def snapshot(self) -> dict:
        """ read only: the settings and the proof of every station (diagnosis) """
        return dict(cfg=dict(self.cfg, ports=dict(self.cfg['ports']), exempt=list(self.cfg['exempt'])),
                    stations=self.proofs.snapshot())

"""
PRIO 76, spec appendix C.5/C.6: sending PRP objects over UI. Tk-free; runs in the hub thread (the hub calls
send()/on_gaps()/tick() under its lock).

ANN -> (early GAPS?) -> rounds: wanted pieces in index order into the burst planner (lowest class), the last
with FLAGS bit 0 -> when it left: QRY -> GAPS -> next round with the gaps (directed) or the union of the gaps
heard (broadcast, within the resend budget) -> DONE. Every OCTL is signed on release (directed, C.3.1).
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from fnc.lzhuf import LZHUF_Comp
from prp.prp_ui import obj_frame as of
from prp.prp_ui.obj_cfg import BC_PER_PORT

ANN_TRIES = 3
FEED      = 14                  # pieces of one port waiting in the planner at most (topped up each tick)
QRY_TRIES = 3
RECEIVERS_MAX = 64              # broadcast: receivers whose last GAPS the sender remembers
COMP_GAIN = 0.9                 # compress only when it saves at least 10 %

S_ANN, S_ROUND, S_QRY, S_END = 'ann', 'round', 'qry', 'end'
STALE_RESENDS = 2       # broadcast: old gaps of a silent receiver go out again at most this often (C.5 point 5)


class TxObj:
    __slots__ = ('own', 'peer', 'port_id', 'vias', 'ann', 'data', 'blist', 'state', 'round', 'tries', 'due',
                 'wanted', 'gaps', 'resent', 'on_done', 'outs', 'result', 'heard_gaps', 'pending', 'ctl', 'wait', 'receivers', 'heard_rx', 'prounds',
                 'rx_round', 'sent_in')

    @property
    def broadcast(self) -> bool:
        return self.peer == of.BC_CALL

    @property
    def oid(self) -> bytes:
        return self.ann.hash[:8]


def prepare(data: bytes, psize: int, name='', kind=of.KIND_FILE, mtime=0):
    """ -> (Ann, transferred bytes, BLIST) (C.5 point 1, C.6) """
    data = bytes(data)
    comp = of.COMP_NONE
    body = data
    if len(data) >= 64:
        packed = bytes(LZHUF_Comp().encode(data))
        if len(packed) <= len(data) * COMP_GAIN:
            body, comp = packed, of.COMP_LZHUF
    hash_ = of.sha256(body)
    blist = of.make_blist(body, psize)
    nb = len(blist) // of.BL_ENTRY
    l_pieces = of.n_list_pieces(nb, psize)
    name = str(name or '').encode('utf-8')[:of.NAME_MAX].decode('utf-8', 'ignore')
    ann = of.Ann(len(body), psize, len(data), comp, hash_, of.sha256(blist), l_pieces,
                 blist if l_pieces == 0 else None, int(mtime or 0), kind, name)
    return ann, body, blist


class ObjSender:
    def __init__(self, ctx):
        self._ctx = ctx
        self._tx = []                   # TxObj

    def busy(self, port_id, peer) -> bool:
        return any(t.port_id == port_id and t.peer == peer for t in self._tx)

    def snapshot(self) -> list:
        return [{'hash': t.ann.hash.hex(), 'name': t.ann.name, 'to': t.peer, 'size': t.ann.orig,
                 'round': t.round, 'state': t.state} for t in self._tx]

    def send(self, own, peer, port_id, data, name='', kind=of.KIND_FILE, mtime=0, vias=(), on_done=None) -> bool:
        """ start one object; False at once when not allowed now (size, one per port and destination, broadcast
        limit, same OID4 running, no key for a directed peer) """
        ctx = self._ctx
        cfg = ctx.cfg()
        if not data or len(data) > cfg['ui_obj_max'] or self.busy(port_id, peer):
            return False
        if peer == of.BC_CALL and sum(1 for t in self._tx if t.port_id == port_id and t.broadcast) >= BC_PER_PORT:
            return False
        if peer != of.BC_CALL and not ctx.has_key(own, peer):
            return False
        psize = cfg['ui_obj_psize']
        try:
            ann, body, blist = prepare(data, psize, name, kind, mtime)
        except (ValueError, MemoryError) as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_obj_prep', type(ex).__name__),
                          f"PRP-UI objects: object not prepared ({type(ex).__name__})")
            return False
        try:
            # S1 (KOORDINATION>PRP-34): an ANN that cannot be encoded (L > 255, ...) must fail here, before the
            # object is entered - a TxObj without ANN kept busy() true for good and broke tick()
            of.ann_fields(ann)
        except ValueError as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_obj_ann', str(ex)),
                          f"PRP-UI objects: object of {len(data)} bytes not sent, ANN not possible ({ex})")
            return False
        if any(t.ann.hash[:4] == ann.hash[:4] for t in self._tx):
            return False
        t = TxObj()
        t.own, t.peer, t.port_id, t.vias = own, peer, port_id, tuple(vias)
        t.ann, t.data, t.blist = ann, body, blist
        t.round, t.tries, t.resent, t.on_done, t.result = 0, 0, 0, on_done, None
        t.wanted = set(range(ann.l + ann.n))
        t.pending = []
        t.ctl, t.wait = None, 0.0
        t.receivers = {}                # broadcast: call -> wanted indexes of its last GAPS (empty: complete,
                                        # None: only heard in round 0, its wants went out in round 1)
        t.heard_rx = set()              # broadcast: receivers heard in this round
        t.rx_round = {}                 # broadcast: call -> ROUND of its last GAPS
        t.sent_in = {}                  # index -> rounds the piece went out in (PRP-C4)
        t.prounds = 0                   # rounds with pieces (rounds_max); QRY-only rounds do not count
        t.gaps = {}
        t.heard_gaps = False
        t.outs = []
        self._tx.append(t)
        self._send_ann(t)
        return True

    # ------------------------------------------------------------------ frames
    def _octl(self, t, typ, fields):
        return self._ctx.put_octl(t.port_id, t.own, t.peer, t.vias, typ, t.oid, fields, signed=not t.broadcast)

    def _wait_after(self, t, token, wait):
        """ the answer time counts from when the frame left the planner, not from queueing (TESTWACHE>PRP-4:
        in mode passive a frame may wait 30 s for a quiet channel) """
        t.ctl, t.wait, t.due = token, wait, None

    def _send_ann(self, t):
        t.state = S_ANN
        t.tries += 1
        self._wait_after(t, self._octl(t, of.T_ANN, of.ann_fields(t.ann)), self._ctx.ann_wait(t))

    def _piece(self, t, index, last):
        ann = t.ann
        if index < ann.l:
            data = t.blist[index * ann.psize:(index + 1) * ann.psize]
        else:
            i = index - ann.l
            data = t.data[i * ann.psize:(i + 1) * ann.psize]
        return of.encode_piece(of.Piece(ann.hash[:4], index, t.round & 0xFF, of.FLAG_LAST if last else 0, data))

    def _start_round(self, t):
        ctx = self._ctx
        if t.prounds >= ctx.cfg()['ui_obj_rounds_max'] or t.round >= 255:
            self._end(t, of.DONE_GIVEN_UP, 'rounds used up')
            return
        t.prounds += 1
        t.round += 1
        if t.round > 1:
            self._octl(t, of.T_ANN, of.ann_fields(t.ann))      # C.5 point 7: late listeners can join
        wanted = sorted(t.wanted)
        if t.round > 1 and t.broadcast:
            budget = int(ctx.cfg()['ui_obj_bc_resend'] * (t.ann.l + t.ann.n)) - t.resent
            if len(wanted) > budget:
                log_throttled(logger, logging.INFO, ('prp_ui_obj_budget', t.oid.hex()),
                              f"PRP-UI objects: {t.oid[:4].hex()} resend budget used up, given up")
                self._end(t, of.DONE_GIVEN_UP, 'resend budget')
                return
            t.resent += len(wanted)
        t.state = S_ROUND
        t.outs = []
        t.pending = wanted
        t.wanted = set()
        t.gaps = {}
        t.heard_gaps = False
        t.heard_rx = set()
        self._feed(t)

    def _feed(self, t):
        """ top up the planner with the next pieces of the round (index order, the last one flagged) """
        ctx = self._ctx
        t.outs = [o for o in t.outs if not ctx.left(o)]
        while t.pending and ctx.low_waiting(t.port_id) < FEED:
            index = t.pending.pop(0)
            out = ctx.put_piece(t.port_id, t.own, t.peer, t.vias, self._piece(t, index, not t.pending))
            if out is None:
                t.pending.insert(0, index)
                return
            t.outs.append(out)
            t.sent_in.setdefault(index, []).append(t.round)

    def _send_qry(self, t):
        t.state = S_QRY
        t.tries += 1
        self._wait_after(t, self._octl(t, of.T_QRY, bytes((t.round & 0xFF,))), self._ctx.gap_wait(t.broadcast))

    def _end(self, t, result, why=''):
        t.state = S_END
        t.result = result
        try:
            self._octl(t, of.T_DONE, bytes((result,)))
        except (ValueError, KeyError) as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_obj_done', type(ex).__name__),
                          f"PRP-UI objects: DONE not sent ({type(ex).__name__})")
        if t in self._tx:
            self._tx.remove(t)
        if why:
            log_throttled(logger, logging.INFO, ('prp_ui_obj_end', t.oid.hex()),
                          f"PRP-UI objects: {t.oid[:4].hex()} to {t.peer} ended: {why}")
        if t.on_done is not None:
            try:
                t.on_done(result == of.DONE_OK, result)
            except Exception as ex:
                log_throttled(logger, logging.WARNING, ('prp_ui_obj_on_done', type(ex).__name__),
                              f"PRP-UI objects: done handler error ({type(ex).__name__})")

    # ------------------------------------------------------------------ GAPS
    def on_gaps(self, sender, oid, gaps, directed):
        """ sender: the call that sent GAPS; directed: signed by the pair (checked by the hub). Only GAPS for
        the round asked for count (round 0 = answer to the ANN; C.9). """
        for t in list(self._tx):
            if t.oid != oid or t.state == S_END:
                continue
            if not t.broadcast and directed and sender == t.peer and gaps.have == of.HAVE_ALL:
                self._end(t, of.DONE_OK)    # signed and fresh: complete is complete, whatever round it names
                continue
            if t.broadcast and not directed and gaps.round == 0 and t.state != S_ANN and sender not in t.receivers:
                # C.5 point 5 (PRP-C4 b, spec bc918fbb): the answer of a late receiver to a later ANN. Remembered as
                # 'heard only in round 0' (no DONE ok while it is open), its gaps go into the next round
                if len(t.receivers) < RECEIVERS_MAX:
                    t.receivers[sender] = frozenset() if gaps.have == of.HAVE_ALL else None
                    t.rx_round[sender] = 0
                    if gaps.have != of.HAVE_ALL:
                        limit = t.ann.l + t.ann.n
                        t.wanted |= {i for i in gaps.indexes() if i < limit}
                continue
            if t.state == S_ROUND or gaps.round != (0 if t.state == S_ANN else t.round):
                continue
            limit = t.ann.l + t.ann.n
            idx = {i for i in gaps.indexes() if i < limit}
            if t.broadcast:
                if not directed:
                    t.heard_gaps = True
                    if len(t.receivers) < RECEIVERS_MAX or sender in t.receivers:
                        t.receivers[sender] = frozenset() if gaps.have == of.HAVE_ALL else \
                            (None if gaps.round == 0 else frozenset(idx))
                        t.rx_round[sender] = gaps.round
                        t.heard_rx.add(sender)
                    if gaps.have != of.HAVE_ALL:
                        t.wanted |= idx
                continue
            if not directed or sender != t.peer:
                continue
            if gaps.have == of.HAVE_ALL:
                self._end(t, of.DONE_OK)
            elif idx:
                t.wanted = idx
                t.tries = 0
                self._start_round(t)

    def on_stop(self, sender, oid):
        """ signed DONE/CANCEL of the receiver: the transfer ends """
        for t in list(self._tx):
            if t.oid == oid and t.peer == sender and not t.broadcast:
                if t in self._tx:
                    self._tx.remove(t)
                if t.on_done is not None:
                    try:
                        t.on_done(False, of.DONE_REFUSED)
                    except Exception as ex:
                        log_throttled(logger, logging.WARNING, ('prp_ui_obj_on_done', type(ex).__name__),
                                      f"PRP-UI objects: done handler error ({type(ex).__name__})")

    # ------------------------------------------------------------------ timers
    def tick(self):
        now = self._ctx.clock()
        for t in list(self._tx):
            if t.state == S_ROUND:
                self._feed(t)
                if not t.pending and not t.outs:
                    t.tries = 0
                    self._send_qry(t)
                continue
            if t.due is None:
                if t.ctl is None or self._ctx.left(t.ctl):
                    t.due = now + t.wait
                continue
            if now < t.due:
                continue
            if t.state == S_ANN:
                if t.broadcast:
                    if t.heard_gaps and not t.wanted:
                        self._end(t, of.DONE_OK)
                    else:
                        if not t.heard_gaps:
                            t.wanted = set(range(t.ann.l + t.ann.n))
                        self._start_round(t)
                elif t.tries >= ANN_TRIES:
                    self._end(t, of.DONE_GIVEN_UP, 'no answer to ANN')
                else:
                    self._send_ann(t)
            elif t.state == S_QRY:
                if t.broadcast:
                    # a receiver not heard in this round keeps the pieces of its last GAPS: its answer may have
                    # collided (hidden stations) or been lost (TESTWACHE>PRP-6, C.5 point 6)
                    # PRP-C4: at most STALE_RESENDS times since that GAPS. With NAK suppression (C.7.5) a receiver
                    # that got the pieces is silent on purpose; resending its old gaps for ever ran to rounds_max
                    # and ended 'given up' although every receiver was complete (TESTWACHE>PRP-7).
                    # Before 'DONE ok' with such gaps left out, one QRY without pieces: a receiver still missing them
                    # answers (nothing covers its gaps), a complete one stays silent.
                    capped = False
                    for call, want in t.receivers.items():
                        if call not in t.heard_rx and want:
                            asked = t.rx_round.get(call, 0)
                            still = {i for i in want
                                     if sum(1 for r in t.sent_in.get(i, ()) if r > asked) < STALE_RESENDS}
                            t.wanted |= still
                            capped = capped or len(still) < len(want)
                    if t.wanted:
                        self._start_round(t)
                    elif capped and t.tries < 2 and t.round < 255:
                        t.round += 1            # the check: QRY only, does not count against rounds_max
                        self._send_qry(t)
                    elif all(want is not None for want in t.receivers.values()):
                        self._end(t, of.DONE_OK)
                    elif t.tries < QRY_TRIES and t.round < 255:
                        # a receiver heard only in round 0 has not answered a QRY: ask again as the next round
                        # (a receiver answers once per round, C.9), without pieces
                        t.round += 1
                        self._send_qry(t)
                    else:
                        self._end(t, of.DONE_GIVEN_UP, 'receivers silent')
                elif t.tries >= QRY_TRIES:
                    self._end(t, of.DONE_GIVEN_UP, 'no answer to QRY')
                else:
                    self._send_qry(t)

"""
PRIO 76, spec appendix C.7-C.10: receiving PRP objects over UI (also passive collection). Tk-free; runs in the
hub thread only (the hub calls on_ann/on_piece/on_octl/tick under its lock).

Kinds of open object:
  directed  - ANN to an own call, signed by the pair: answers GAPS (signed), blocks count as checked;
  broadcast - ANN to PRPDAT from a call of ui_obj_bc_from: blocks count; GAPS only when wanted (ui_obj_bc_auto),
              with NAK suppression;
  listener  - heard, not addressed (others' directed transfers with ui_obj_passive; broadcasts not wanted):
              never sends; blocks of a directed transfer of others stay 'kept' (not trusted) until a trusted ANN
              of the same HASH and BLHASH checks them (C.10).
Pieces are only candidates (at most 2 per index) until their block matches the BLIST (C.8). Every error drops
the frame or the object, never "accepted" (B-0318).
"""
import itertools
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from fnc.lzhuf import LZHUF_Comp, LzhufError, LzhufTimeout, MAX_S_PRP
from prp.prp_ui import obj_frame as of
from prp.prp_ui.ui_sig import base_call
from prp.prp_ui.obj_cfg import OPEN_PER_SENDER, OPEN_MAX_TOTAL, OPEN_BUF_MAX, BC_NAK_SPREAD_S, BEACONS_MAX

ALL_REPEATS = 2                 # broadcast: a complete receiver answers a QRY with HAVE=2 at most this often
EARLY_KEYS = 4                  # broadcast pieces held before their ANN: objects (sender, OID4) ...
EARLY_PIECES = 256              # ... and pieces per object (memory only, checked once the ANN came)

CANDIDATES_MAX = 2
COMBOS_MAX     = 8
HASH_FAIL_MAX  = 8              # failed blocks of one sender in HASH_FAIL_S -> security notice
HASH_FAIL_S    = 600.0


class RxObj:
    __slots__ = ('sender', 'own', 'port_id', 'vias', 'ann', 'entry', 'kind', 'cand', 'list_cand', 'gaps_sent',
                 'heard', 'beacons', 'nak', 'last_flag_round', 'last_flag_at', 'round', 'gaps_at', 'all_sent', 'round_cap',
                 'buf')

    def __init__(self, sender, own, port_id, vias, ann, entry, kind, now):
        self.sender, self.own, self.port_id, self.vias = sender, own, port_id, tuple(vias)
        self.ann, self.entry, self.kind = ann, entry, kind      # kind: 'directed' / 'broadcast' / 'listener'
        self.cand = {}                  # data index -> [bytes, ...] (not yet in a checked or kept block)
        self.list_cand = {}             # list index -> [bytes, ...]
        self.buf = 0                    # bytes in cand + list_cand (SECURITY>PRP-49 NIT: O(1) instead of a sum)
        self.gaps_sent = set()          # rounds answered
        self.heard = now
        self.beacons = 0
        self.nak = None                 # (due, round) of a broadcast GAPS waiting for NAK suppression
        self.last_flag_round = None
        self.last_flag_at = None
        self.round = 0
        self.gaps_at = None             # when the last GAPS was queued (broadcast rate limit)
        self.all_sent = 0               # broadcast: GAPS HAVE=2 sent (at most ALL_REPEATS)
        self.round_cap = 1              # broadcast: pieces move the round at most this far (last QRY + 1, ANN)

    @property
    def trusted(self) -> bool:
        return self.kind in ('directed', 'broadcast') or bool(self.entry.blist_trusted)


class ObjReceiver:
    def __init__(self, ctx):
        """ ctx: the hub's object context (clock, rng, cfg(), store, sig, put_octl(), handover(), notice()) """
        self._ctx = ctx
        self._open = {}                 # (sender, hash) -> RxObj
        self._fails = {}                # sender base -> [times of failed blocks]
        self._early = {}                # (sender, oid4) -> (first heard, {index: piece}): ANN not heard yet

    # ------------------------------------------------------------------ helpers
    def _log(self, key, msg, level=logging.INFO):
        log_throttled(logger, level, ('prp_ui_obj_rx', key), f"PRP-UI objects: {msg}")

    def open_objects(self):
        return list(self._open.values())

    def _find_piece_obj(self, sender, oid4):
        best = None
        for (s, h), o in self._open.items():
            if s == sender and h[:4] == oid4 and (best is None or o.heard > best.heard):
                best = o
        return best

    def _hold_early(self, sender, piece):
        """ a broadcast piece from the allow list whose ANN was not heard (lost): hold it in memory until the
        ANN comes (the ANN goes out again before every round, C.5 point 7). Nothing is checked or stored before. """
        if base_call(sender) not in self._ctx.cfg()['ui_obj_bc_from']:
            return
        key = (sender, piece.oid4)
        held = self._early.get(key)
        if held is None:
            if len(self._early) >= EARLY_KEYS:
                oldest = min(self._early, key=lambda k: self._early[k][0])
                self._early.pop(oldest, None)
            held = self._early[key] = (self._ctx.clock(), {})
        if piece.index in held[1] or len(held[1]) < EARLY_PIECES:
            held[1][piece.index] = piece

    def _room_for_open(self, kind) -> bool:
        """ SECURITY>PRP-48 (2): at most OPEN_MAX_TOTAL open objects over all senders. A signed (directed) ANN
        may take the place of the longest quiet object that is not directed; every other ANN is refused when
        full (fail-closed: forged broadcasts never push out an own transfer) """
        if len(self._open) < OPEN_MAX_TOTAL:
            return True
        if kind != 'directed':
            return False
        others = [(o.heard, key) for key, o in self._open.items() if o.kind != 'directed']
        if not others:
            return False
        _heard, key = min(others)
        o = self._open.pop(key)
        self._log(('open_evict', o.sender), f"object {o.ann.hash[:4].hex()} from {o.sender} closed: "
                                            f"room for a signed transfer", logging.WARNING)
        return True

    def _buf_bytes(self) -> int:
        """ bytes held as candidate pieces over all open objects (RAM, SECURITY>PRP-48 (2)) """
        return sum(o.buf for o in self._open.values())     # at most OPEN_MAX_TOTAL steps

    def _closed_if_dropped(self, o) -> bool:
        """ the store dropped its entry (room for another object): the receive ends here, nothing is
        written for it any more (SECURITY>PRP-48 (1)). A done object handed over (store.handed drops its blocks
        too) stays: it still answers QRY with HAVE=2 """
        if not getattr(o.entry, 'dropped', False) or o.entry.done:
            return False
        self._open.pop((o.sender, o.ann.hash), None)
        self._log(('dropped', o.sender), f"object {o.ann.hash[:4].hex()} from {o.sender} closed: removed from "
                                         f"the piece store", logging.WARNING)
        return True

    def _missing(self, o) -> set:
        """ indexes to ask for: list pieces while the BLIST is not trusted, data pieces of blocks not checked.
        Pieces held as candidates of this transfer are not asked for again (their block is checked once it is
        whole); they still never count as present (HAVE, store; C.7 point 2). Kept blocks are gaps. """
        e = o.entry
        ann = o.ann
        out = set()
        if ann.l and not e.blist_trusted:
            out.update(i for i in range(ann.l) if i not in o.list_cand)
        for b in range(e.nb):
            if b in e.checked:
                continue
            first = b * of.BLOCK_PIECES
            out.update(ann.l + i for i in range(first, min(first + of.BLOCK_PIECES, ann.n)) if i not in o.cand)
        return out

    def _have(self, o) -> int:
        if o.entry.complete:
            return of.HAVE_ALL
        return of.HAVE_SOME if o.entry.checked else of.HAVE_NONE

    # ------------------------------------------------------------------ ANN
    def on_ann(self, port_id, sender, to, vias, octl, kind):
        """ kind: 'directed' (tag already checked by the hub), 'broadcast' (sender in the allow list),
        'listener' (heard, not for us). """
        ctx = self._ctx
        cfg = ctx.cfg()
        ann = octl.value
        if octl.oid != ann.hash[:8]:
            self._log('oid', f"ANN from {sender}: OID does not match HASH, dropped")
            return
        if ann.size > cfg['ui_obj_max'] or ann.orig > cfg['ui_obj_max']:
            self._log('size', f"ANN from {sender}: object too large ({ann.size}/{ann.orig} B), dropped")
            return
        key = (sender, ann.hash)
        o = self._open.get(key)
        if o is not None and self._closed_if_dropped(o):
            o = None                    # its store entry is gone: start again like a new object
        if o is None and kind == 'directed' and ctx.store.was_handed(ann.hash):
            # T7: this object was received and handed over before: complete, nothing to send (TESTWACHE>PRP-5)
            ctx.put_octl(port_id, to, sender, tuple(reversed(tuple(vias))), of.T_GAPS, ann.hash[:8],
                         of.gaps_fields(of.Gaps(0, of.HAVE_ALL, [])), signed=True, from_rx=True)
            return
        if o is None:
            if sum(1 for s, _h in self._open if s == sender) >= OPEN_PER_SENDER:
                self._log('open_max', f"ANN from {sender}: too many open objects, dropped")
                return
            if not self._room_for_open(kind):
                self._log('open_total', f"ANN from {sender}: {OPEN_MAX_TOTAL} objects open, dropped")
                return
            trust = {'directed': 'signed', 'broadcast': 'bc'}.get(kind, '')
            try:
                entry = ctx.store.open(ann, sender, trust)
            except (OSError, ValueError) as ex:
                self._log('store', f"ANN from {sender}: piece store error ({type(ex).__name__}), dropped",
                          logging.WARNING)
                return
            if entry is None:
                self._log('full', f"ANN from {sender}: piece store full, refused")
                return
            o = RxObj(sender, to, port_id, vias, ann, entry, kind, ctx.clock())
            if kind == 'broadcast' and cfg['ui_obj_bc_auto']:
                o.kind = 'broadcast_wanted'
            self._open[key] = o
            early = self._early.pop((sender, ann.hash[:4]), None)
            if early is not None and kind != 'listener':
                # the ANN was lost, its pieces were not: they count now, checked against this ANN (TESTWACHE>PRP-6)
                for piece in sorted(early[1].values(), key=lambda pc: (pc.round, pc.index)):
                    self.on_piece(sender, piece)
                if o.entry.done:
                    return
        else:
            upgrade = kind == 'directed' and o.kind != 'directed' or kind == 'broadcast' and o.kind == 'listener'
            if upgrade:
                # T6: a passively heard object now comes signed (or from the allow list). The trusted ANN replaces
                # the heard one in every value (PLAN-PROTOKOLL>PRP-10 MUSS 1: a forged heard ANN must not lock it)
                trust_entry = ctx.store.open(ann, sender, 'signed' if kind == 'directed' else 'bc')
                if trust_entry is None:
                    return
                if (o.ann.blhash, o.ann.size, o.ann.psize, o.ann.l) != (ann.blhash, ann.size, ann.psize, ann.l):
                    o.cand.clear()
                    o.list_cand.clear()
                    o.buf = 0
                o.ann, o.entry, o.own, o.port_id, o.vias = ann, trust_entry, to, port_id, tuple(vias)
                o.kind = 'directed' if kind == 'directed' else \
                    'broadcast_wanted' if cfg['ui_obj_bc_auto'] else 'broadcast'
                o.gaps_sent, o.round, o.nak, o.beacons, o.round_cap = set(), 0, None, 0, 1
                o.last_flag_round = o.last_flag_at = None
                self._check_blocks(o)
            elif o.kind != 'directed':
                o.round_cap = max(o.round_cap, o.round + 1)     # the ANN goes out before every round (C.5 point 7)
            o.heard = ctx.clock()
        if o.entry.complete and not o.entry.done:
            self._complete(o)
        if o.kind == 'directed':
            self._send_gaps(o, 0, force=True)
        elif o.kind == 'broadcast_wanted':
            self._plan_nak(o, 0)

    # ------------------------------------------------------------------ PIECE
    def on_piece(self, sender, piece):
        o = self._find_piece_obj(sender, piece.oid4)
        if o is None:
            self._hold_early(sender, piece)
            return
        if self._closed_if_dropped(o):
            return
        ann, e = o.ann, o.entry
        now = self._ctx.clock()
        o.heard = now
        if piece.index >= ann.l + ann.n:
            self._log('index', f"piece from {sender}: index {piece.index} outside the object, dropped")
            return
        if piece.last or o.kind != 'directed' and piece.round >= o.round:
            # broadcast: any piece of the current round counts, the flagged last one may be lost; with the QRY
            # lost too the GAPS follow on their own (TESTWACHE>PRP-6, hidden stations with noise)
            o.last_flag_round, o.last_flag_at = piece.round, now
        if o.kind != 'directed' and o.round < piece.round <= min(o.round + 1, o.round_cap):
            # broadcast: GAPS name the round we are in (TESTWACHE>PRP-6 a), at most up to the last QRY + 1 or the
            # round of the last ANN: forged pieces cannot push the round away (PLAN-PROTOKOLL>PRP-12 KANN).
            # Directed objects take the round from the signed QRY only (pieces are not signed)
            o.round = piece.round
        if piece.index < ann.l:
            if e.blist_trusted or (e.blist is not None and not o.trusted):
                return
            want = min(ann.psize, ann.nb * of.BL_ENTRY - piece.index * ann.psize)
            if len(piece.data) != want:
                self._log('len', f"list piece from {sender}: wrong length, dropped")
                return
            if not self._buf_room(sender, len(piece.data)):
                return
            o.buf += self._add(o.list_cand, piece.index, piece.data)
            self._check_blist(o)
            return
        i = piece.index - ann.l
        b = i // of.BLOCK_PIECES
        if b in e.checked or (b in e.kept and not o.trusted):
            return
        want = min(ann.psize, ann.size - i * ann.psize)
        if len(piece.data) != want:
            self._log('len', f"piece from {sender}: wrong length, dropped")
            return
        if not self._buf_room(sender, len(piece.data)):
            return
        o.buf += self._add(o.cand, i, piece.data)
        self._check_block(o, b)

    def _buf_room(self, sender, size) -> bool:
        if self._buf_bytes() + size <= OPEN_BUF_MAX:
            return True
        self._log('buf_max', f"piece from {sender}: {OPEN_BUF_MAX // 1024} KiB of pieces held, dropped",
                  logging.WARNING)
        return False

    @staticmethod
    def _add(cand, index, data) -> int:
        """ -> bytes added (for RxObj.buf) """
        lst = cand.setdefault(index, [])
        if data not in lst:
            if len(lst) >= CANDIDATES_MAX + 1:
                return 0                # already too many: the block will be dropped on its check
            lst.append(bytes(data))
            return len(data)
        return 0

    @staticmethod
    def _taken(lists) -> int:
        return sum(len(x) for lst in lists if lst for x in lst)

    def _combos(self, cand, indexes):
        lists = [cand[i] for i in indexes]
        total = 1
        for lst in lists:
            total *= len(lst)
        if total > COMBOS_MAX or any(len(lst) > CANDIDATES_MAX for lst in lists):
            return None
        return itertools.product(*lists)

    def _check_blist(self, o):
        ann = o.ann
        if any(i not in o.list_cand for i in range(ann.l)):
            return
        combos = self._combos(o.list_cand, range(ann.l))
        ok = False
        if combos is not None:
            for combo in combos:
                blist = b''.join(combo)
                if of.sha256(blist) == ann.blhash:
                    try:
                        ok = self._ctx.store.set_blist(o.entry, blist, o.kind != 'listener')
                    except OSError as ex:
                        self._drop(o, f"store error ({type(ex).__name__})")
                        return
                    break
        o.buf -= self._taken(o.list_cand.values())
        o.list_cand.clear()
        if not ok:
            self._failed(o, 'BLIST')
            return
        self._check_blocks(o)

    def _check_blocks(self, o):
        for b in range(o.entry.nb):
            if (o.sender, o.ann.hash) not in self._open:
                return
            self._check_block(o, b)

    def _check_block(self, o, b):
        ann, e = o.ann, o.entry
        if e.blist is None or b in e.checked:
            return
        first = b * of.BLOCK_PIECES
        indexes = range(first, min(first + of.BLOCK_PIECES, ann.n))
        if any(i not in o.cand for i in indexes):
            return
        combos = self._combos(o.cand, indexes)
        want = e.blist[b * of.BL_ENTRY:(b + 1) * of.BL_ENTRY]
        data = None
        if combos is not None:
            for combo in combos:
                joined = b''.join(combo)
                if of.block_hash(joined) == want:
                    data = joined
                    break
        o.buf -= self._taken(o.cand.pop(i, None) for i in indexes)
        if data is None:
            self._failed(o, f'block {b}')
            return
        try:
            self._ctx.store.write_block(e, b, data, checked=e.blist_trusted)
        except (OSError, ValueError, MemoryError) as ex:
            self._drop(o, f"store error ({type(ex).__name__})")
            return
        if e.complete and not e.done:
            self._complete(o)

    def _failed(self, o, what):
        """ C.8: a forged piece costs its block only; counted per sender, notice above HASH_FAIL_MAX """
        now = self._ctx.clock()
        base = o.sender.split('-')[0]
        fails = [t for t in self._fails.get(base, []) if now - t < HASH_FAIL_S]
        fails.append(now)
        self._fails[base] = fails
        self._log(('hash', base), f"{what} of {o.ann.hash[:4].hex()} from {o.sender} failed the check, "
                                  f"requested again", logging.WARNING)
        if len(fails) > HASH_FAIL_MAX:
            self._ctx.notice('prp_ui_obj_hash', o.sender,
                             f'{len(fails)} failed blocks of objects from {o.sender} in 10 min')

    # ------------------------------------------------------------------ complete
    def _complete(self, o):
        ctx = self._ctx
        e, ann = o.entry, o.ann
        try:
            data = ctx.store.read_object(e)
        except OSError as ex:
            self._drop(o, f"not readable ({type(ex).__name__})", store_too=True)
            return
        if of.sha256(data) != ann.hash:
            ctx.notice('prp_ui_obj_hash', o.sender, f'object from {o.sender} does not match its HASH')
            self._drop(o, 'HASH mismatch', store_too=True)
            return
        if ann.comp == of.COMP_LZHUF:
            try:
                out = bytes(LZHUF_Comp().decode(data, max_out=min(ann.orig, ctx.cfg()['ui_obj_max']),
                                                max_s=MAX_S_PRP))
            except LzhufTimeout:
                self._drop(o, 'decompression too slow', store_too=True)
                ctx.notice('prp_ui_obj_bomb', o.sender, f'object from {o.sender}: decompression too slow')
                return
            except LzhufError:
                out = None
            if out is None or len(out) != ann.orig:
                ctx.notice('prp_ui_obj_bomb', o.sender, f'object from {o.sender}: decompressed size wrong')
                self._drop(o, 'decompression failed (bomb?)', store_too=True)
                return
            data = out
        elif ann.orig != ann.size:
            self._drop(o, 'ORIG without compression', store_too=True)
            return
        ctx.store.mark_done(e)
        verified = o.kind == 'directed' or e.trust == 'signed'
        if o.kind != 'listener' or e.blist_trusted:
            if ctx.handover(o.sender, ann, data, verified):
                try:
                    ctx.store.handed(e)
                except OSError as ex:       # handed over: the file exists; only the HAVE=2 memory is lost
                    self._log('handed', f"hand-over list not written ({type(ex).__name__})", logging.WARNING)
                    ctx.store.drop(e)
        if o.kind == 'directed':
            self._send_gaps(o, o.round, force=True)

    def _drop(self, o, why, store_too=False):
        self._log(('drop', o.sender), f"object {o.ann.hash[:4].hex()} from {o.sender} dropped: {why}",
                  logging.WARNING)
        self._open.pop((o.sender, o.ann.hash), None)
        if store_too:
            self._ctx.store.drop(o.entry)

    # ------------------------------------------------------------------ control
    def on_qry(self, sender, oid, rnd, directed):
        for o in self._objs(sender, oid):
            # only a QRY of the object's own kind counts: an unsigned QRY never moves a directed object's round
            # (PLAN-PROTOKOLL>PRP-10 SOLL 1)
            if directed != (o.kind == 'directed') or o.kind == 'listener':
                continue
            now = self._ctx.clock()
            o.heard = now
            if o.kind == 'directed':
                if rnd not in (o.round, o.round + 1):
                    continue            # C.9: only the current round or the next one (signed QRY)
                o.round = rnd
                self._send_gaps(o, rnd)
            elif o.kind == 'broadcast_wanted':
                # C.9: the current round or the next one; at most one GAPS per round and one per half gap time
                if o.entry.complete and o.all_sent >= ALL_REPEATS:
                    continue            # said twice: the sender knows (keeps the channel free for the others)
                # C.9 (PRP-C4 b, spec bc918fbb): a receiver that has not sent a GAPS with ROUND > 0 yet (joined late,
                # heard a later ANN) takes the ROUND of the next QRY it hears, also a later one; then again only the
                # current round or the next. A forged far QRY moves only this receiver's first step.
                late = not any(r > 0 for r in o.gaps_sent) and rnd > o.round
                if not late and rnd not in (o.round, o.round + 1) or o.gaps_at is not None and \
                        now - o.gaps_at < self._ctx.gap_wait(True) / 2:
                    continue
                o.round = rnd
                o.round_cap = max(o.round_cap, rnd + 1)
                self._plan_nak(o, rnd)

    def on_gaps_heard(self, sender, oid, gaps):
        """ GAPS of another receiver of a broadcast (NAK suppression, C.7 point 5) """
        for (s, h), o in self._open.items():
            if h[:8] != oid or o.nak is None or o.nak[1] != gaps.round:
                continue
            if self._missing(o) <= gaps.indexes():
                o.nak = None

    def on_done(self, sender, oid, directed):
        """ DONE/CANCEL: closes the open object only; checked blocks stay (C.9) """
        for o in self._objs(sender, oid):
            if o.kind == 'directed' and not directed:
                continue                # an unsigned DONE never closes a directed transfer
            self._open.pop((o.sender, o.ann.hash), None)

    def _objs(self, sender, oid):
        return [o for (s, h), o in list(self._open.items()) if s == sender and h[:8] == oid]

    def _plan_nak(self, o, rnd):
        if rnd in o.gaps_sent or o.nak is not None and o.nak[1] == rnd:
            return                      # sent, or already waiting: the random delay is drawn once
        # the spread starts after the quiet time: every receiver waits for it anyway, and receivers that do not
        # hear each other would all leave at its end (TESTWACHE>PRP-6, hidden stations)
        o.nak = (self._ctx.clock() + self._ctx.quiet_s() + self._ctx.rng() * BC_NAK_SPREAD_S, rnd)

    def _send_gaps(self, o, rnd, force=False):
        if rnd in o.gaps_sent and not force:
            return
        o.gaps_sent.add(rnd)
        o.gaps_at = self._ctx.clock()
        missing = self._missing(o)
        gaps = of.Gaps(rnd, self._have(o), of.ranges_of(missing) if missing else [])
        if gaps.have == of.HAVE_ALL:
            gaps.ranges = []
            o.all_sent += 1
        directed = o.kind == 'directed'
        # broadcast: our own call as source (PRPDAT is a destination only, TESTWACHE>PRP-6 b)
        own = o.own if directed else self._ctx.port_call(o.port_id)
        if not own:
            self._log('no_call', f"port {o.port_id}: no own call for a broadcast GAPS, not sent", logging.WARNING)
            return
        self._ctx.put_octl(o.port_id, own, o.sender if directed else of.BC_CALL, tuple(reversed(o.vias)),
                           of.T_GAPS, o.ann.hash[:8], of.gaps_fields(gaps), signed=directed, from_rx=True)

    # ------------------------------------------------------------------ timers
    def tick(self):
        ctx = self._ctx
        now = ctx.clock()
        cfg = ctx.cfg()
        for key, (first, _pieces) in list(self._early.items()):
            if now - first >= cfg['ui_obj_idle_s']:
                self._early.pop(key, None)      # no ANN came: forgotten
        for key, o in list(self._open.items()):
            if self._closed_if_dropped(o):
                continue
            if now - o.heard >= cfg['ui_obj_idle_s']:
                self._open.pop(key, None)       # closed; checked blocks stay in the store
                continue
            if o.nak is not None and now >= o.nak[0]:
                rnd = o.nak[1]
                o.nak = None
                self._send_gaps(o, rnd)
            if o.kind not in ('directed', 'broadcast_wanted') or o.entry.complete:
                continue
            if o.last_flag_at is not None and o.last_flag_round not in o.gaps_sent and \
                    now - o.last_flag_at >= ctx.gap_wait(o.kind != 'directed') / 2:
                # QRY lost: answer within the sender's window (half of it; with the NAK spread and the quiet
                # time the GAPS still reach the sender before it moves on, TESTWACHE>PRP-6)
                if o.kind == 'directed':
                    self._send_gaps(o, o.last_flag_round)
                else:
                    self._plan_nak(o, o.last_flag_round)
                continue
            if now - o.heard >= cfg['ui_obj_gap_beacon_s'] and o.beacons < BEACONS_MAX:
                o.beacons += 1
                o.heard = now
                self._send_gaps(o, o.round, force=True)

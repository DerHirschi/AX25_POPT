"""UDS1 sync machine (S3b, doc/protokolle/userdb_sync.md 3.1, 3.2, 4, 5; plan PLAN_UDS1_S3): transport neutral.

The transport (PRP OPT 29, DEV-PRP) only hands raw messages in and takes raw messages out:

    hub.set_link(partner, send, own_call)   a sysop link with OPT 29 is up: send(bytes) -> bool, own_call = the
                                             call we use on that link (header <from>); send=None: link gone
    hub.on_payload(partner, payload, sysop_ok)   one UDS1 message from the partner (sysop_ok: PRP sysop login and
                                             right userdb_sync); never raises
    hub.link_down(partner)                   the link broke: nothing of a running answer is applied
    hub.tick()                               timeouts (requested / receiving: 120 s without a part); also run
                                             by fetch / offer / link_state, so no own timer is needed

What the sysop does (facade udbsync.*, UserDB/userdb_sync_ui_port.py):

    hub.fetch(partner, full=False)   REQ since=<cursor> (0 with full); answers with m=1 are fetched on at once and
                                     collected into ONE review; the cursor moves only when that review is applied
    hub.offer(partner)               DATA unasked: our changes since the partner's cursor as we keep it for it
    hub.reviews() / review(id) / apply(id, selected) / discard(id)

Receiving side rules: only registered, enabled partners whose key is there if one is expected (keys.SyncPartners
.accepts) get an answer or may offer; everybody else gets NAK not-partner. With a key the signature is mandatory.
An offer never touches the cursor. At most REVIEWS_PER_PARTNER open reviews per partner (the oldest goes). Tk-free.
"""
import hashlib
import itertools
import threading
import time
from typing import Callable, Dict, List, Optional

from cfg.logger_config import logger
from UserDB.sync import merge, uds1

TIMEOUT_S = 120.0               # requested / receiving without a part (section 4)
REVIEWS_PER_PARTNER = 2
REVIEWS_MAX = 20
REVIEW_RECORDS_MAX = 5000       # records collected into one review over m=1 follow-ups
FOLLOW_UPS_MAX = 20             # m=1 answers fetched on per fetch
FULL_EVERY_S = 3600.0           # a full sync (since=0) per partner at most once an hour (5.1)
SERVE_FULL_EVERY_S = 3600.0     # the same as deliverer
NAK_UNSIGNED_WHYS = ('not-partner', 'header')   # taken unsigned during a running fetch only (N1, SECURITY>USERDB-37)
REJECT_AUDIT_S = 60.0           # sync_reject audit lines per (partner, why)
DICT_NAK_S = 600                # NAK dictionary at most once a link and 10 min (SECURITY>USERDB-40 B1)
REJECT_KEYS_MAX = 1000
SEEN_MAX = 4096                 # replay guard: REQ / offers remembered (session-wide)
FRESH_S = 86400                 # REQ and offers: |base-ts - now| at most this (replay, SECURITY>USERDB-27 KANN 1)
IDLE, REQUESTED, RECEIVING = 'idle', 'requested', 'receiving'

# error keys of fetch() / offer() / apply() (facade JobFailed)
E_NOT_PARTNER = 'uds_not_partner'
E_NO_LINK = 'uds_no_link'
E_BUSY = 'uds_busy'
E_RATE = 'uds_rate'
E_NO_REVIEW = 'uds_no_review'
E_SEND = 'uds_send'
E_OWN_UNKNOWN = 'uds_own_unknown'
E_CURSOR_UNSAVED = 'uds_cursor_unsaved'     # applied, but the cursor file not written: no failure
E_OFFER_UNSAVED = 'uds_offer_unsaved'       # offer sent, but its mark not written: the next one sends it again


class OwnCallsUnknown(Exception):
    """ the own calls could not be read completely: fail closed, nothing of a partner is shown or applied
        (rule 0, SECURITY>USERDB-32) """


class Review:
    def __init__(self, rid: int, partner: str, kind: str, items: list, cursor_to: Optional[int], full: bool,
                 skipped: int, now: float):
        self.id, self.partner, self.kind = rid, partner, kind
        self.items, self.cursor_to, self.full = items, cursor_to, full
        self.skipped, self.ts = skipped, now

    def info(self) -> dict:
        return {'id': self.id, 'partner': self.partner, 'kind': self.kind, 'n': len(self.items),
                'summary': merge.summary(self.items), 'skipped': self.skipped, 'ts': int(self.ts)}


class _Link:
    def __init__(self):
        self.send: Optional[Callable[[bytes], bool]] = None
        self.own_call = ''
        self.state = IDLE
        self.since = 0                  # since of the REQ we wait for
        self.full = False
        self.first_since = 0
        self.collector = uds1.PartCollector()
        self.offer_collector = uds1.PartCollector()
        self.collected: List[uds1.Message] = []
        self.collected_to = 0           # the r= of the last complete answer in collected (F5)
        self.partner = ''
        self.follow_ups = 0
        self.last_part = 0.0
        self.last_full = -1e18
        self.prev_full = -1e18          # last_full before a full fetch started: back when it fails (Nachtest B1)
        self.last_served_full = -1e18
        self.peer_full = 0.0            # the partner said with NAK rate w= when its next full answer goes (R66 H1)
        self.dict_nak = None            # when this link instance last sent NAK dictionary (one a DICT_NAK_S, B1)
        self.z3 = False                 # the partner knows z=3 (PRP handshake, spec 2.4); off after NAK dictionary
        self.z3_full_prev = None        # (last_served_full before, monotonic when) of our last full z=3 answer (Z1)
        self.last_error = ''
        self.login_there = None         # R83-2 D3: our PRP login at the partner (None = not told, no PRP link)


class SyncHub:
    def __init__(self, db, partners, state, own_calls: Callable[[], List[str]] = lambda: [],
                 clock: Callable[[], float] = time.time, audit: Optional[Callable] = None):
        self.db, self.partners, self.state = db, partners, state
        self._own_calls, self._clock = own_calls, clock
        # throttles that must not open on a clock jump: monotonic, unless a test drives the clock
        self._mono = time.monotonic if clock is time.time else clock
        self._audit_fn = audit
        self._lock = threading.RLock()
        self._links: Dict[str, _Link] = {}
        self._reviews: Dict[int, Review] = {}
        self._ids = itertools.count(1)
        self._reject_seen: Dict[tuple, tuple] = {}      # (partner, why) -> (time of the last audit line, count since)
        self._seen: Dict[tuple, float] = {}             # (partner, message hash) -> when (replay guard)
        self._z3_unbrake: Dict[str, float] = {}         # partner -> when (monotonic) a NAK dictionary undid the brake
        # PRIO 122 S3a: () -> {call: 'YYMMDD'} of the own infrastructure observation (UserDB.sync.infra.g_source);
        # None (not wired) or a failure: no G goes out
        self.g_source: Optional[Callable[[], dict]] = None

    # ------------------------------------------------------------------ helpers
    def _audit(self, action: str, partner: str, **detail):
        fn = self._audit_fn
        if fn is None:
            try:
                from core.security import get_security
                fn = get_security().audit
            except Exception:                   # no security core (tests, tools): no audit line
                return
        try:
            fn('userdb', f'sync_{action}', call=partner, by='uds1', **detail)
        except Exception as ex:
            logger.warning(f"User-DB sync: audit failed {type(ex).__name__}")

    def _link(self, partner: str) -> _Link:
        link = self._links.get(partner)
        if link is None:
            link = self._links[partner] = _Link()
            link.partner = partner
            last = self.state.last_full(partner)        # the brake outlives a restart (R65 hunt F2)
            if last:
                link.last_full = link.prev_full = float(last)
            served = self.state.served_full(partner)    # and the deliverer's one (R66 H1)
            if served:
                link.last_served_full = float(served)
        return link

    def _norm(self, partner) -> str:
        """ the partner as the hub keeps it (link, cursor, reviews, audit): R83-1 B8 (KOORDINATION>CORE-353, rule as
            B1) - a call on the link with SSID whose partner is registered without SSID is that partner (MD2AAA-2 to
            the partner MD2AAA uses its key, rank, on/off and cursor); a partner set with its SSID comes first """
        text = str(partner or '').strip().upper()
        if not uds1.valid_call(text):
            return ''
        resolve = getattr(self.partners, 'resolve', None)
        return resolve(text) if callable(resolve) else text

    def _send(self, partner: str, link: _Link, data: bytes) -> bool:
        send = link.send
        if send is None:
            return False
        try:
            return send(data) is not False
        except Exception as ex:
            logger.warning(f"User-DB sync: send to partner failed ({type(ex).__name__})")
            return False

    def _nak(self, partner: str, link: _Link, why: str, extra: Optional[Dict[str, str]] = None):
        """ signed with the partner's key if there is one (Nachtest N1: an unsigned NAK was dropped as
            'signature' by a partner that has a key); never for a bad signature (no oracle, 5.3) """
        if link.send is None or not link.own_call:
            return
        try:
            key = self.partners.key_bytes(partner) if self.partners.get(partner) else None
            data = uds1.encode('NAK', link.own_call, int(self._clock()), dict(extra or {}, why=why), key=key)
        except ValueError:
            return
        self._send(partner, link, data)

    def _reject(self, partner: str, link: _Link, why: str, nak: bool = True):
        """ one audit line per (partner, why) and REJECT_AUDIT_S at most, with the count since the last one
            (a forged call with garbage must not fill the audit archive; SECURITY>USERDB-27 SOLL 1) """
        link.last_error = why
        now = self._clock()
        last, count = self._reject_seen.get((partner, why), (None, 0))
        count += 1
        if last is None or now - last >= REJECT_AUDIT_S or now < last:
            self._audit('reject', partner, why=why, n=count)
            self._reject_seen[(partner, why)] = (now, 0)
            if len(self._reject_seen) > REJECT_KEYS_MAX:
                for key in sorted(self._reject_seen, key=lambda k: self._reject_seen[k][0])[:REJECT_KEYS_MAX // 2]:
                    self._reject_seen.pop(key, None)
        else:
            self._reject_seen[(partner, why)] = (last, count)
        if nak and why == 'dictionary':
            # a forged z=3 frame gives a real signed NAK as well: one a DICT_NAK_S per link, no amplification
            # (SECURITY>USERDB-40 B1)
            mono = self._mono()                     # SECURITY>USERDB-41 KANN 2
            if link.dict_nak is not None and 0 <= mono - link.dict_nak < DICT_NAK_S:
                return
            link.dict_nak = mono
            logger.warning(f"User-DB sync: z=3 refused from {partner}: dictionary or key mismatch")
        if nak:
            self._nak(partner, link, why)

    def _seen_before(self, partner: str, payload: bytes, now: float) -> bool:
        """ replay guard (KOORDINATION 25.12.): a REQ or offer that came from this partner before, byte for byte,
            within the freshness window. The id is a hash over the whole message (with a key it covers the
            signature). Entries leave after 2 * FRESH_S, at most SEEN_MAX (the oldest go first) """
        digest = hashlib.sha256(bytes(payload)).digest()[:16]
        seen = self._seen
        for key in [k for k, t in seen.items() if not now - 2 * FRESH_S <= t <= now + FRESH_S]:
            del seen[key]
        key = (partner, digest)
        if key in seen:
            return True
        if len(seen) >= SEEN_MAX:
            for old in sorted(seen, key=seen.get)[:SEEN_MAX // 2]:
                del seen[old]
        seen[key] = now
        return False

    def _abort(self, link: _Link, why: str = ''):
        kept = link.collected if why and link.state != IDLE and link.partner else []
        if why and link.state != IDLE and link.full:
            # a failed full fetch does not count for the brake (B1) - also when complete answers stay as a
            # preview: that part is no full fetch (F5, SECURITY>USERDB-39 KANN 1, Testwache R66)
            link.last_full = link.prev_full
        if kept:
            # F5 (KOORDINATION 26.12.): the complete answers of a fetch that broke off stay as a preview, the
            # cursor goes to the last complete one - only the half answer is lost, the next fetch goes on from
            # there as a delta (no full brake at the partner)
            self._audit('kept', link.partner, why=why, answers=len(kept), to=link.collected_to)
            # full=False: only a part came, the window must not say "full fetch" (SECURITY>USERDB-39 KANN 1)
            self._make_review(link.partner, 'fetch', kept, link.collected_to, False)
        link.state, link.collected, link.follow_ups, link.collected_to = IDLE, [], 0, 0
        link.collector.reset()
        if why:
            link.last_error = why

    # ------------------------------------------------------------------ transport side
    def _add_g(self, partner: str, records: list) -> list:
        """ S3a: G rows that changed since the last send to this partner go into records; returns them """
        source = self.g_source
        own = {str(c).upper().split('-', 1)[0] for c in self._own_or_none() if c}
        if source is None or not own:
            return []
        try:
            table = dict(source() or {})
        except Exception as ex:     # noqa: BLE001 - a source failure: no G this time, the delta goes
            logger.warning(f"User-DB sync: G not built ({type(ex).__name__})")
            return []
        sent = self.state.g_sent(partner)
        rows = sorted((c, d) for c, d in table.items() if sent.get(c) != d)
        return merge.add_g(records, rows, own)

    def _g_done(self, partner: str, taken: list):
        if taken:
            self._keep_cursor(lambda: self.state.set_g_sent(partner, taken))

    def _own_or_none(self) -> list:
        """ own calls for field A (PRIO 122 S2); unknown: [] - then A is not sent, the rest of the delta is """
        try:
            return list(self._own_calls() or ())
        except Exception:       # noqa: BLE001 - OwnCallsUnknown and any reader error: no A, nothing else changes
            return []

    def set_link(self, partner, send: Optional[Callable[[bytes], bool]], own_call: str = '', z3: bool = False):
        partner = self._norm(partner)
        if not partner:
            return
        with self._lock:
            link = self._link(partner)
            if send is None:
                link.send, link.own_call, link.z3, link.z3_full_prev = None, '', False, None
                link.login_there = None
                link.dict_nak = None    # a new link negotiates z=3 anew: its NAK throttle starts anew (TW-193)
                self._abort(link, 'link')
                link.offer_collector.reset()
                return
            own = str(own_call or '').strip().upper()     # the own call as it is (not resolved as a partner, B8)
            own = own if uds1.valid_call(own) else ''
            was_up = link.send is not None
            link.send, link.own_call = send, own
            if not was_up:
                link.z3 = bool(z3)                   # per link: a NAK dictionary turns it off until link down
        if not was_up:
            logger.info(f"OPT 29 user DB sync with {partner}: on")       # once per link (interop TEST02/03)

    def link_down(self, partner):
        self.set_link(partner, None)

    def set_login(self, partner, logged_in: bool):
        """ R83-2 D3: the transport tells whether we are logged in at the partner (PRP remote login_ok) - the
            partner takes our fetch and offer only then; with it the window tells 'not logged in there' from 'no
            partner or no right there' (both come as NAK not-partner, no new reason on the wire). Link up only. """
        partner = self._norm(partner)
        if not partner:
            return
        with self._lock:
            link = self._links.get(partner)
            if link is not None and link.send is not None:
                link.login_there = logged_in is True

    def has_link(self, partner) -> bool:
        partner = self._norm(partner)
        with self._lock:
            link = self._links.get(partner)
            return bool(link and link.send and link.own_call)

    def tick(self):
        now = self._clock()
        with self._lock:
            for partner, link in self._links.items():
                # the clock set back (NTP jump, a Pi without RTC) ends a waiting fetch as well - else it would
                # wait until the clock has caught up, a day maybe (F7, KOORDINATION 26.12.)
                if link.state != IDLE and not 0 <= now - link.last_part <= TIMEOUT_S:
                    self._abort(link, 'timeout')
                    self._audit('timeout', partner)

    def on_payload(self, partner, payload, sysop_ok: bool):
        """ one UDS1 message from the partner; never raises """
        try:
            self._on_payload(partner, payload, sysop_ok)
        except Exception as ex:                                     # a bug here must never break the link
            logger.error(f"User-DB sync: payload not handled ({type(ex).__name__}: {ex})")

    def _on_payload(self, partner, payload, sysop_ok: bool):
        partner = self._norm(partner)
        if not partner:
            return
        with self._lock:
            link = self._link(partner)
            if not sysop_ok or not self.partners.accepts(partner):
                self._reject(partner, link, 'not-partner')
                return
            try:
                msg = uds1.decode(payload, key=self.partners.key_bytes(partner))
            except uds1.UDSError as ex:
                if ex.reason == 'signature' and self._unsigned_nak(partner, link, payload):
                    return
                self._reject(partner, link, ex.reason, nak=ex.reason not in ('signature',))
                if link.state != IDLE:
                    self._abort(link, ex.reason)
                return
            if self._norm(msg.sender).split('-')[0] != partner.split('-')[0]:
                self._reject(partner, link, 'header')
                return
            if msg.kind == 'REQ' or (msg.kind == 'DATA' and link.state == IDLE):
                now = self._clock()
                if abs(msg.base_ts - now) > FRESH_S:        # out of the window: old copy or a wrong clock
                    self._reject(partner, link, 'stale')
                    return
                if self._seen_before(partner, payload, now):    # the same message again within the window
                    self._reject(partner, link, 'replay')
                    return
            if msg.kind == 'REQ':
                self._serve(partner, link, msg)
            elif msg.kind == 'DATA' and link.state in (REQUESTED, RECEIVING):
                self._answer_part(partner, link, msg)
            elif msg.kind == 'DATA':
                self._offer_part(partner, link, msg)
            elif msg.kind == 'NAK':
                self._on_nak(partner, link, msg, signed=True)
            # SUM / FILE over a link: not in S3, ignored

    def _on_nak(self, partner: str, link: _Link, msg: uds1.Message, signed: bool):
        why = ''.join(ch for ch in msg.params.get('why', '')[:16] if ch.isalnum() or ch == '-')
        if link.state != IDLE:
            self._abort(link, 'nak')
        if why == 'dictionary' and link.z3 and signed:
            link.z3 = False                          # this link only, until link down (spec 2.4, B2)
            held, link.z3_full_prev = link.z3_full_prev, None
            mono = self._mono()                     # window and hour both monotonic: a clock jump opens nothing
            if held is not None and 0 <= mono - held[1] <= TIMEOUT_S \
                    and not 0 <= mono - self._z3_unbrake.get(partner, -1e18) < SERVE_FULL_EVERY_S:
                # R67 hunt Z1: the partner could not read our full answer with z=3 (NAK right after it): it does
                # not count for the brake, so the retry (now z=1/z=2) goes at once, not an hour later. At most
                # once an hour per partner, whatever the link does (a new link turns z3 on again)
                self._z3_unbrake[partner] = mono
                link.last_served_full = held[0]
                self._keep_cursor(lambda: self.state.set_served_full(partner, max(0, int(held[0]))))
            self._audit('z3_off', partner)
            logger.warning(f"User-DB sync: z=3 off for {partner}: dictionary or key mismatch, or forged frame")
        link.last_error = 'nak:' + why + ('' if signed else ':unsigned')
        wait = msg.param_int('w', 0) if signed and why == 'rate' else 0
        if 0 < wait <= SERVE_FULL_EVERY_S:              # the partner says when (R66 H1): no full REQ before
            link.peer_full = self._clock() + wait
        if signed:
            self._audit('nak', partner, why=why, signed=True)
            return
        now = self._clock()                         # unsigned: one audit line per partner and why a minute at most
        key = (partner, 'nak-unsigned:' + why)
        last, count = self._reject_seen.get(key, (None, 0))
        if last is None or now - last >= REJECT_AUDIT_S or now < last:
            self._audit('nak', partner, why=why, signed=False, n=count + 1)
            self._reject_seen[key] = (now, 0)
        else:
            self._reject_seen[key] = (last, count + 1)

    def _unsigned_nak(self, partner: str, link: _Link, payload) -> bool:
        """ N1: a NAK the partner could not sign (it has no key for us: not-partner) still tells the reason. Only a
            NAK, only why not-partner / header, only while our fetch runs (SECURITY>USERDB-37), never data; it ends
            that fetch (as a timeout would) """
        if link.state == IDLE:
            return False
        head = bytes(payload).split(b'\n', 1)[0]
        if b' s=' in head:                          # signed, but not with our key: a wrong signature stays one
            return False
        try:
            msg = uds1.decode(payload)
        except uds1.UDSError:
            return False
        if msg.kind != 'NAK' or msg.params.get('why', '') not in NAK_UNSIGNED_WHYS \
                or self._norm(msg.sender).split('-')[0] != partner.split('-')[0]:
            return False
        self._on_nak(partner, link, msg, signed=False)
        return True

    # ------------------------------------------------------------------ deliverer
    def _serve(self, partner: str, link: _Link, msg: uds1.Message):
        if not link.own_call:
            return
        since = msg.param_int('c', -1)
        if since < 0:
            self._reject(partner, link, 'header')
            return
        now = self._clock()
        if since == 0:
            wait = link.last_served_full + SERVE_FULL_EVERY_S - now
            if 0 < wait <= SERVE_FULL_EVERY_S:
                self._reject(partner, link, 'rate', nak=False)    # its own reason (was 'size', Nachtest N1)
                self._nak(partner, link, 'rate', {'w': str(int(wait) + 1)})   # w: seconds until it goes (R66 H1)
                return
            prev_served, link.last_served_full = link.last_served_full, now
            link.z3_full_prev = (prev_served, self._mono()) if link.z3 else None
            self._keep_cursor(lambda: self.state.set_served_full(partner, int(now)))   # outlives a restart
        records, more, rev_to = merge.export_delta(self.db, since, skip_origin=partner,     # no echo (B3)
                                                   own_calls=self._own_or_none())
        g_taken = self._add_g(partner, records)
        rev_to = max(int(rev_to), since)
        params = {'r': str(rev_to)}
        if more:
            params['m'] = '1'
        parts = uds1.encode_parts('DATA', link.own_call, int(now), params, records,
                                  key=self.partners.key_bytes(partner), z3=link.z3)
        for part in parts:
            if not self._send(partner, link, part):
                link.last_error = 'send'
                if since == 0:
                    link.last_served_full = prev_served         # not delivered: does not count (B1)
                    self._keep_cursor(lambda: self.state.set_served_full(partner, max(0, int(prev_served))))
                self._nak(partner, link, 'size')    # PRP>USERDB-8: the fetcher ends at once, not after TIMEOUT_S
                return
        self._g_done(partner, g_taken)
        self._audit('served', partner, n=len(records), parts=len(parts), since=since)

    # ------------------------------------------------------------------ fetching
    def fetch(self, partner, full: bool = False) -> str:
        """ '' when the REQ went out, else an error key """
        self.tick()                                  # timeouts are checked on use as well
        partner = self._norm(partner)
        if not partner or not self.partners.accepts(partner):
            return E_NOT_PARTNER
        with self._lock:
            link = self._link(partner)
            if not link.send or not link.own_call:
                return E_NO_LINK
            if link.state != IDLE:
                return E_BUSY
            since = 0 if full else int(self.state.cursor(partner))
            now = self._clock()
            if since == 0:
                # a brake in the future (clock set back, SECURITY>USERDB-38) holds nothing back
                if 0 <= now - link.last_full < FULL_EVERY_S or now < link.peer_full <= now + SERVE_FULL_EVERY_S:
                    return E_RATE
                link.prev_full, link.last_full = link.last_full, now
            link.full, link.first_since, link.follow_ups, link.collected = since == 0, since, 0, []
            if not self._request(partner, link, since):
                self._abort(link, 'send')
                return E_SEND
            self._audit('fetch', partner, since=since)
            return ''

    def _request(self, partner: str, link: _Link, since: int) -> bool:
        data = uds1.encode('REQ', link.own_call, int(self._clock()), {'c': str(since)},
                           key=self.partners.key_bytes(partner))
        link.state, link.since, link.last_part = REQUESTED, since, self._clock()
        link.collector.reset()
        return self._send(partner, link, data)

    def _answer_part(self, partner: str, link: _Link, msg: uds1.Message):
        link.last_part = self._clock()
        link.state = RECEIVING
        try:
            whole = link.collector.add(msg)
            if whole is None:
                return
            to = uds1.check_range(whole, link.since)
        except uds1.UDSError as ex:
            self._abort(link, ex.reason)
            self._reject(partner, link, ex.reason, nak=False)
            return
        link.collected.append(whole)
        link.collected_to = to
        n = sum(len(m.records) for m in link.collected)
        if whole.params.get('m') == '1' and to > link.since and n < REVIEW_RECORDS_MAX \
                and link.follow_ups < FOLLOW_UPS_MAX:
            link.follow_ups += 1
            if not self._request(partner, link, to):
                self._abort(link, 'send')
            return
        link.last_error = ''                         # a fetch went through: an old error is gone (B2)
        self._make_review(partner, 'fetch', link.collected, to, link.full)
        link.state, link.collected = IDLE, []

    # ------------------------------------------------------------------ offers
    def offer(self, partner, full: bool = False) -> str:
        self.tick()                                  # timeouts are checked on use as well
        partner = self._norm(partner)
        if not partner or not self.partners.accepts(partner):
            return E_NOT_PARTNER
        with self._lock:
            link = self._link(partner)
            if not link.send or not link.own_call:
                return E_NO_LINK
            # per partner, kept in the cursor file (interop B3); full: from the start (partner set up its DB anew,
            # SECURITY>USERDB-32 KANN 1) - set_offered keeps the maximum, so full only widens this offer
            since = 0 if full else self.state.offered(partner)
            records, more, rev_to = merge.export_delta(self.db, since, skip_origin=partner,
                                                       own_calls=self._own_or_none())
            g_taken = self._add_g(partner, records)
            rev_to = max(int(rev_to), since)
            params = {'r': str(rev_to)}
            if more:
                params['m'] = '1'
            parts = uds1.encode_parts('DATA', link.own_call, int(self._clock()), params, records,
                                      key=self.partners.key_bytes(partner), z3=link.z3)
            for part in parts:
                if not self._send(partner, link, part):
                    return E_SEND
            link.last_error = ''                     # sent: an old error is gone (B2)
            self._g_done(partner, g_taken)
            self._audit('offer', partner, n=len(records), parts=len(parts))
            if not self._keep_cursor(lambda: self.state.set_offered(partner, rev_to, now=int(self._clock()))):
                return E_OFFER_UNSAVED                  # sent: a warning, no failure (R65 hunt H2)
            return ''

    def _offer_part(self, partner: str, link: _Link, msg: uds1.Message):
        try:
            whole = link.offer_collector.add(msg)
        except uds1.UDSError as ex:
            self._reject(partner, link, ex.reason, nak=False)
            return
        if whole is not None:
            self._make_review(partner, 'offer', [whole], None, False)

    # ------------------------------------------------------------------ reviews
    def _own_bases(self, partner: str) -> Optional[list]:
        """ the own base calls, None when they are not known completely (audited; fail closed) """
        try:
            calls = list(self._own_calls() or ())
        except Exception as ex:                 # OwnCallsUnknown or any failure of the source
            calls, why = [], type(ex).__name__
        else:
            why = 'empty'
        own = list(dict.fromkeys(str(c).strip().upper().split('-')[0] for c in calls if str(c or '').strip()))
        if not own:
            self._audit('own_unknown', partner or '-', why=why)
            logger.error("User-DB sync: own calls not known completely - no preview, nothing applied")
            return None
        return own

    def _notice_own_dropped(self, partner: str, n: int):
        """ a partner sent entries of the own station: a security notice, once per partner and day (SECURITY>
            USERDB-32 KANN 2: set up wrong, or an attempt) """
        try:
            from core.security import get_security
            day = time.strftime('%Y%m%d', time.gmtime(self._clock()))
            get_security().notice('userdb', 'sync_own_dropped', text_key='sec_ntc_udb_own_dropped',
                                  args={'call': partner, 'n': int(n)}, severity='warn', ref=f'call:{partner}',
                                  key=f'userdb|sync_own_dropped|{partner}|{day}')
        except Exception as ex:                 # noqa: BLE001 - the notice is a hint, the drop happened anyway
            logger.warning(f"User-DB sync: security notice failed ({type(ex).__name__})")

    def _make_review(self, partner: str, kind: str, msgs: List[uds1.Message], cursor_to, full: bool):
        cap = self.partners.cap(partner)
        own = self._own_bases(partner)
        if own is None:
            link = self._links.get(partner)
            if link is not None:
                link.last_error = 'own_unknown'
            return
        items: list = []
        dropped: list = []
        for m in msgs:
            items.extend(merge.preview(self.db, m, own_calls=own, cap=cap, dropped=dropped))
        if dropped:
            self._audit('own_dropped', partner, kind=kind, n=sum(dropped))
            self._notice_own_dropped(partner, sum(dropped))
        if all(it.action == merge.SAME for it in items):
            # empty, or only values we have already: no preview of its own (interop B1); a fetch moves the cursor
            self._audit('review', partner, kind=kind, n=0, closed=len(items))
            if cursor_to is not None:
                self._keep_cursor(lambda: self.state.set_cursor(partner, cursor_to, full=full,
                                                                now=int(self._clock())))
            return
        rid = next(self._ids)
        self._reviews[rid] = Review(rid, partner, kind, items, cursor_to, full,
                                    sum(m.skipped for m in msgs), self._clock())
        mine = sorted(r for r, v in self._reviews.items() if v.partner == partner)
        for old in mine[:-REVIEWS_PER_PARTNER]:
            self._reviews.pop(old, None)
        for old in sorted(self._reviews)[:-REVIEWS_MAX]:
            self._reviews.pop(old, None)
        self._audit('review', partner, kind=kind, n=len(items), **{k: v for k, v in merge.summary(items).items()})

    def file_review(self, msg: uds1.Message, link_call: str = '') -> int:
        """ case (b): a received UDS1 FILE (udb_file.read_file checked it) into a preview, rank cap C (I without a
            known origin); no partner needed, no cursor. The review id """
        partner = self._norm(link_call) or self._norm(msg.sender)
        cap = merge.FILE_CAP if partner else merge.UNKNOWN_FILE_CAP
        own = self._own_bases(partner or '-')
        if own is None:
            raise OwnCallsUnknown('file')
        dropped: list = []
        with self._lock:
            items = merge.preview(self.db, msg, own_calls=own, cap=cap, dropped=dropped)
            rid = next(self._ids)
            self._reviews[rid] = Review(rid, partner or '-', 'file', items, None, False, msg.skipped, self._clock())
            for old in sorted(self._reviews)[:-REVIEWS_MAX]:
                self._reviews.pop(old, None)
        if dropped:
            self._audit('own_dropped', partner or '-', kind='file', n=sum(dropped))
        self._audit('review', partner or '-', kind='file', n=len(items))
        return rid

    def mail_review(self, partner: str, msg: uds1.Message, cap: str, direct: bool = False):
        """ PRIO 122 S4: a UDS1 part by mail (UserDB/sync/mail.take_part checked it) into a preview with cap;
            direct (signed only, the partner's switch): applied at once. The review id, or an error key """
        own = self._own_bases(partner)
        if own is None:
            return E_OWN_UNKNOWN
        dropped: list = []
        with self._lock:
            items = merge.preview(self.db, msg, own_calls=own, cap=cap, dropped=dropped)
            rid = next(self._ids)
            self._reviews[rid] = Review(rid, partner, 'mail', items, None, False, msg.skipped, self._clock())
            mine = sorted(r for r, v in self._reviews.items() if v.partner == partner)
            for old in mine[:-REVIEWS_PER_PARTNER]:
                self._reviews.pop(old, None)
            for old in sorted(self._reviews)[:-REVIEWS_MAX]:
                self._reviews.pop(old, None)
        if dropped:
            self._audit('own_dropped', partner, kind='mail', n=sum(dropped))
        self._audit('review', partner, kind='mail', n=len(items), cap=cap)
        if direct:
            self.apply(rid)
        return rid

    def reviews(self) -> list:
        with self._lock:
            return [self._reviews[r].info() for r in sorted(self._reviews)]

    def review(self, rid: int) -> Optional[Review]:
        with self._lock:
            return self._reviews.get(rid)

    def apply(self, rid: int, selected=None):
        """ (error key, fields changed): applies the selection; a fetch review then moves the cursor """
        with self._lock:
            rev = self._reviews.get(rid)
        if rev is None:
            return E_NO_REVIEW, 0
        if rev.kind != 'file' and not self.partners.get(rev.partner):
            with self._lock:                         # partner removed meanwhile: its preview goes (USERDB-34 SOLL 1)
                self._reviews.pop(rid, None)
            self._audit('discard', rev.partner, kind=rev.kind, why='not_partner')
            return E_NOT_PARTNER, 0
        own = self._own_bases(rev.partner)
        if own is None:
            return E_OWN_UNKNOWN, 0                  # the preview stays: applied once the own calls are known
        with self._lock:
            if self._reviews.pop(rid, None) is None:
                return E_NO_REVIEW, 0                # applied or dropped meanwhile
        changed = merge.apply(self.db, rev.items, selected, own_calls=own)
        self._audit('apply', rev.partner, kind=rev.kind, n=changed)          # first: the data changed anyway
        if rev.cursor_to is not None and not self._keep_cursor(
                lambda: self.state.set_cursor(rev.partner, rev.cursor_to, full=rev.full, now=int(self._clock()))):
            return E_CURSOR_UNSAVED, changed
        return '', changed

    @staticmethod
    def _keep_cursor(write) -> bool:
        """ SECURITY>KOORDINATION-356 SOLL 3: a cursor file that cannot be written costs no applied data and no
            audit line; logged, the caller tells the window """
        try:
            write()
            return True
        except OSError as ex:
            logger.error(f"User-DB sync: cursor not saved ({type(ex).__name__}) - applied, the next fetch may "
                         f"show the same data again")
            return False

    def forget_partner(self, partner) -> int:
        """ partner removed by the sysop (udbsync.partner_remove, admin, local only): its link state starts anew -
            rate brake (last_full, last_served_full), a running fetch, collectors, last error - and its open
            previews go; an open PRP link stays. The replay guard stays (KOORDINATION 26.12., Testwache). How many
            previews went """
        partner = self._norm(partner)
        if not partner:
            return 0
        with self._lock:
            old = self._links.pop(partner, None)
            self.state.forget_full(partner)             # the brake kept for a restart goes too (F2)
            if old is not None and old.send is not None:
                fresh = self._links[partner] = _Link()
                fresh.send, fresh.own_call = old.send, old.own_call
            for key in [k for k in self._reject_seen if k[0] == partner]:
                del self._reject_seen[key]
        return self.drop_reviews(partner)

    def drop_reviews(self, partner) -> int:
        """ partner removed: its open fetch/offer previews go (file previews have no partner bond). How many """
        partner = self._norm(partner)
        with self._lock:
            gone = [r for r, rev in self._reviews.items() if rev.partner == partner and rev.kind != 'file']
            for r in gone:
                del self._reviews[r]
        if gone:
            self._audit('discard', partner, kind='partner_remove', n=len(gone))
        return len(gone)

    def discard(self, rid: int) -> bool:
        with self._lock:
            rev = self._reviews.pop(rid, None)
        if rev is not None:
            self._audit('discard', rev.partner, kind=rev.kind)
        return rev is not None

    def link_state(self, partner) -> dict:
        self.tick()                                  # timeouts are checked on use as well
        partner = self._norm(partner)
        with self._lock:
            link = self._links.get(partner)
            if link is None:
                return {'state': IDLE, 'link': False, 'error': '', 'own': '', 'next_full': 0, 'peer_full': 0,
                        'login': None}
            wait = link.last_full + FULL_EVERY_S - self._clock()
            return {'state': link.state, 'link': bool(link.send and link.own_call), 'error': link.last_error,
                    'own': link.own_call if link.send else '',     # R83-1 B8: the own call at the link (text)
                    'next_full': int(link.last_full + FULL_EVERY_S) if 0 < wait <= FULL_EVERY_S else 0,
                    'peer_full': int(link.peer_full) if link.peer_full > self._clock() else 0,
                    'login': link.login_there if link.send else None}     # R83-2 D3: our login at the partner

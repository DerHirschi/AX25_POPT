"""
NETX T1 (bbs_netx.md 3.9.2, 3.9.3): WP in. Reads WP update lines from

    - a WP PN of a partner (the service intake, 3.9.1): rank 'W', origin = the partner of the forward session;
    - a WP bulletin that came by forward from a partner: rank 'B' (never sets PRmail, never an origin - that rule
      is in the user DB's wp_apply; the bulletin itself stays a normal visible bulletin).

Nothing is ever answered. The day limits count BEFORE the parser runs (SECURITY>BBS-94 SOLL 4): 20 PNs a day per
partner, 50 bulletins a day in all and 10 a day per origin box (KANN 2). The own calls are never handed on
(userdb_sync.md 5.2 rule 0). Writing is the user DB's: apply(rows, rank, partner, now) -> dict; without it the
rows are only counted (one INFO line a day).
"""
import datetime
import logging
import time

from bbs import bbs_wp
from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import BBS_LOG

PN_DAY_PER_PARTNER = 20
BL_DAY = 50
BL_DAY_PER_ORIGIN = 10
RANK_PN, RANK_BL = 'W', 'B'
LOG_TAG = 'BBS WP in: '
_DAY_S = 86400
_DAY_LOG = Throttle(interval=_DAY_S)      # 'one INFO line a day' (3.9.3)


def _base(value) -> str:
    text = value.decode('latin-1', 'replace') if isinstance(value, bytes) else str(value or '')
    return text.strip().upper().split('.')[0].split('-')[0]


def is_wp_sender(record: dict) -> bool:
    """ rank W only for the WP update of a box: the sender (without SSID) is WP (SECURITY>BBS-96 MUSS 1) """
    return _base((record or {}).get('sender', '')) == 'WP'


def origin_box(path) -> str:
    """ the lowest R: line of a mail (its first box), '' when there is none - only for the B limit per box """
    for line in reversed(list(path or [])):
        text = str(line)
        if '@:' in text:
            return _base(text.split('@:', 1)[1].split()[0] if text.split('@:', 1)[1].split() else '')
    return ''


class WpIn:
    def __init__(self, own_calls=(), apply=None, clock=time.time):
        self._own = {_base(c) for c in own_calls if _base(c)}
        self._apply = apply
        self._clock = clock
        self._day = -1
        self._pn = {}           # partner -> PNs read today
        self._bl = {}           # origin box -> bulletins read today
        self._bl_all = 0
        self.stats = {'pn': 0, 'bl': 0, 'rows': 0, 'queries': 0, 'skipped': 0, 'limit': 0, 'own': 0, 'not_wp': 0,
                      'netx_part': 0}

    def set_apply(self, apply):
        self._apply = apply

    def _new_day(self):
        day = int(self._clock() // _DAY_S)
        if day != self._day:
            self._day, self._pn, self._bl, self._bl_all = day, {}, {}, 0

    # ------------------------------------------------------------------ PN (service intake reader)
    def read_pn(self, record: dict) -> bool:
        """ the reader of the service intake for kind WP; True when read """
        partner = _base(record.get('partner', ''))
        if not partner:
            return False
        if not is_wp_sender(record):
            # SECURITY>BBS-96 MUSS 1, KOORDINATION>BBS-203: any user of any box can write 'SP WP@<our box>'; only
            # a box sends as WP. A user's PN is read like a WP bulletin: rank B (never PRmail, never an origin),
            # under the bulletin day limits, its box (sender BBS, else the lowest R: line) as the origin of the limit
            self.stats['not_wp'] += 1
            origin = _base(record.get('sender_bbs', '')) or origin_box(record.get('path')) or '?'
            return self._read_b(record.get('msg', b''), partner, origin, record.get('bid', ''))
        self._new_day()
        if self._pn.get(partner, 0) >= PN_DAY_PER_PARTNER:
            self._limit(f'pn_{partner}', f'more than {PN_DAY_PER_PARTNER} WP PNs today from {partner}: kept, '
                                         f'not read')
            return False
        self._pn[partner] = self._pn.get(partner, 0) + 1
        self.stats['pn'] += 1
        self._read(record.get('msg', b''), RANK_PN, partner, record.get('bid', ''))
        return True

    def read_answer(self, record: dict, res) -> bool:
        """ T4 (bbs_netx.md 3.11.2): the answer to our open request, from the asked partner's session - rank W
            under the PN day limit; `res` is bbs_wp.parse_answer of its text """
        partner = _base(record.get('partner', ''))
        if not partner:
            return False
        self._new_day()
        if self._pn.get(partner, 0) >= PN_DAY_PER_PARTNER:
            self._limit(f'pn_{partner}', f'more than {PN_DAY_PER_PARTNER} WP PNs today from {partner}: kept, '
                                         f'not read')
            return False
        self._pn[partner] = self._pn.get(partner, 0) + 1
        self.stats['pn'] += 1
        self._take(res, RANK_PN, partner, record.get('bid', ''))
        return True

    def read_netx_part(self, text: str, partner: str, bid: str = '') -> bool:
        """ bbs_netx.md 3.2.3: the WP lines before the block of part 1 of a NETX mail of a configured partner's
            forward session (the box writes as NETX) - rank W under the PN day limit, like its WP PN """
        partner = _base(partner)
        if not partner or not str(text or '').strip():
            return False
        self._new_day()
        if self._pn.get(partner, 0) >= PN_DAY_PER_PARTNER:
            self._limit(f'pn_{partner}', f'more than {PN_DAY_PER_PARTNER} WP PNs today from {partner}: kept, '
                                         f'not read')
            return False
        self._pn[partner] = self._pn.get(partner, 0) + 1
        self.stats['netx_part'] += 1
        self._read(text, RANK_PN, partner, bid)
        return True

    # ------------------------------------------------------------------ bulletin (forward session, after storing)
    def read_bulletin(self, msg: dict, partner: str) -> bool:
        """ a bulletin to WP stored from the forward session of partner; True when read """
        partner = _base(partner)
        if not partner:
            return False
        origin = origin_box(msg.get('path')) or _base(msg.get('sender_bbs', '')) or '?'
        return self._read_b(msg.get('msg', b''), partner, origin, msg.get('bid_mid', ''))

    def _read_b(self, text, partner: str, origin: str, bid) -> bool:
        """ rank B under the bulletin day limits (50 in all, 10 per origin box) """
        self._new_day()
        if self._bl_all >= BL_DAY or self._bl.get(origin, 0) >= BL_DAY_PER_ORIGIN:
            self._limit(f'bl_{origin}', f'WP bulletin day limit reached ({BL_DAY} in all, {BL_DAY_PER_ORIGIN} '
                                        f'from {origin}): not read')
            return False
        self._bl_all += 1
        self._bl[origin] = self._bl.get(origin, 0) + 1
        self.stats['bl'] += 1
        self._read(text, RANK_BL, partner, bid)
        return True

    # ------------------------------------------------------------------ common
    def _limit(self, key: str, text: str):
        self.stats['limit'] += 1
        log_throttled(BBS_LOG, logging.INFO, f'wp_in_{key}', LOG_TAG + text, throttle=_DAY_LOG)

    def _read(self, text, rank: str, partner: str, bid: str):
        self._take(bbs_wp.parse(text, _date(self._clock())), rank, partner, bid)

    def _take(self, res, rank: str, partner: str, bid: str):
        now = self._clock()
        rows = [r for r in res.rows if r['call'] not in self._own]
        own = len(res.rows) - len(rows)
        for key, val in (('rows', len(rows)), ('queries', len(res.queries)), ('skipped', res.skipped),
                         ('own', own)):
            self.stats[key] += val
        taken = 0
        if rows and self._apply is not None:
            try:
                out = self._apply(rows, rank, partner, now) or {}
                taken = int(out.get('taken', 0)) if isinstance(out, dict) else 0
            except Exception as ex:     # noqa: BLE001 - a user DB error never stops the reader
                log_throttled(BBS_LOG, logging.ERROR, 'wp_in_apply', LOG_TAG + f'user DB: {ex!r}', exc_info=True)
        elif rows:
            log_throttled(BBS_LOG, logging.INFO, 'wp_in_no_apply', LOG_TAG + 'no WP apply in the user DB yet: '
                                                                              'lines read, nothing stored',
                          throttle=_DAY_LOG)
        BBS_LOG.info(LOG_TAG + f'{"PN" if rank == RANK_PN else "bulletin"} {str(bid)[:20]} from {partner}: '
                               f'{len(rows)} read, {res.skipped} skipped, {len(res.queries)} queries, {own} own, '
                               f'{taken} taken{", cut" if res.cut else ""}')


def _date(ts: float):
    return datetime.datetime.fromtimestamp(ts).date()

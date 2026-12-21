"""
Own BIDs, network wide unique (PRIO 58a, user decision C3, draft DEV-BBS/berichte/ENTWURF_BID_C3.md).

Format: <counter in base 36, first character A-Z, width 12 - len(call)><BBS call without SSID>, e.g. A0001KMD4BBS.
* The first character is always a letter: a new BID can never equal an old decimal one (000123MD4BBS).
* At most 12 characters of A-Z0-9, so FBB/OpenBCM/BayBox take it unchanged (they only compare for equality).
* The counter is independent of the MID; '#:' in the R: line stays the decimal MID.
* The table bbs_bid (DEV-DB) holds own and foreign BIDs. bbs_bid_allocate() counts on, skips every known BID and
  writes row and counter in one transaction: no number twice, also after a restart or an abort in between.
* Only when the range is used up the counter starts at A00.. again (skipping every known BID): not before
  ~43 000 years at 100 own mails a day for a 6 character call.
Existing mails and BIDs stay as they are.
"""
import logging

logger = logging.getLogger('PoPT')

BID_LEN = 12
_DIGITS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def base_call(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def bid_width(call) -> int:
    return max(1, BID_LEN - len(base_call(call)))


def first_value(width: int) -> int:
    """ value of 'A00..0': the first value whose first base 36 digit is a letter """
    return 10 * 36 ** (width - 1)


def range_size(width: int) -> int:
    return 26 * 36 ** (width - 1)


def to_base36(value: int, width: int) -> str:
    out = []
    for _ in range(width):
        value, rest = divmod(value, 36)
        out.append(_DIGITS[rest])
    return ''.join(reversed(out))


def make_fmt(call):
    """ fmt(counter) -> BID for bbs_bid_allocate (pure, no DB). Wraps to A00.. only after the whole range. """
    call = base_call(call)
    width = bid_width(call)
    first, size = first_value(width), range_size(width)

    def fmt(value: int) -> str:
        return to_base36(first + (int(value) - first) % size, width) + call
    return fmt


def is_new_format(bid, call) -> bool:
    call = base_call(call)
    bid = str(bid or '').upper()
    return (bid.endswith(call) and len(bid) == len(call) + bid_width(call)
            and bid[:1].isalpha() and bid[:len(bid) - len(call)].isalnum())


class OwnBids:
    """ The BBS's access to the BID table. Without the table (older DB layer) the old decimal BID is used. """
    def __init__(self, db, call: str):
        self._db = db
        self._call = base_call(call)
        self._backfilled = False

    def available(self) -> bool:
        """ The DB layer has the BID table (DEV-DB). Looked up on the class: a stand-in (mock) without it counts as
            not available, so it never answers 'known' by accident. """
        cls = type(self._db)
        return all(callable(getattr(cls, name, None))
                   for name in ('bbs_bid_allocate', 'bbs_bid_add_foreign', 'bbs_bid_exists', 'bbs_bid_set_ref',
                                'bbs_bid_backfill'))

    def _backfill(self):
        if self._backfilled:
            return
        self._backfilled = True
        try:
            own, foreign = self._db.bbs_bid_backfill() or (0, 0)
        except Exception as ex:
            logger.error(f'BBS BID: backfill failed: {ex!r}')
            return
        if own or foreign:
            logger.info(f'BBS BID: backfilled {own} own and {foreign} foreign BIDs')

    def new_bid(self, mid) -> str:
        """ A new own BID for the mail MID. '' when the table cannot give one (the caller uses the old form). """
        if not self._call or not self.available():
            return ''
        self._backfill()
        width = bid_width(self._call)
        try:
            bid = self._db.bbs_bid_allocate(make_fmt(self._call), first_value(width))
        except Exception as ex:
            logger.error(f'BBS BID: allocation failed: {ex!r}')
            return ''
        if not bid:
            logger.error('BBS BID: no free BID from the table')
            return ''
        try:
            self._db.bbs_bid_set_ref(bid, int(mid))
        except Exception as ex:
            logger.warning(f'BBS BID: msg_ref of {bid}: {ex!r}')
        return bid

    def note_foreign(self, bid, msg_ref=None, rejected=False):
        """ A foreign BID received (stored) or refused: kept so it is never taken again """
        if not bid or not self.available():
            return
        self._backfill()            # DB>BBS-10: the table is complete before the first use, not only the first new_bid
        try:
            self._db.bbs_bid_add_foreign(str(bid)[:20], msg_ref, 'R' if rejected else 'S')
        except Exception as ex:
            logger.warning(f'BBS BID: note {bid}: {ex!r}')

    def known(self, bid) -> bool:
        if not bid or not self.available():
            return False
        self._backfill()
        try:
            return bool(self._db.bbs_bid_exists(str(bid)[:20]))
        except Exception as ex:
            logger.warning(f'BBS BID: lookup {bid}: {ex!r}')
            return False

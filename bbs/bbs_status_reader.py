"""
NETX S2 (bbs_netx.md 3.3, PRIO 129 a): read the POPT-STATUS reports other PoPT stations send as bulletins and
keep them in the report store (core/netrep). The forward session only hands a stored bulletin over (take: a
short copy into a bounded queue); the reading runs in the BBS cron step (core tasker), never in the forward or the
Tk thread.

A bulletin is looked at when it came by forward from a configured partner, is not held, its topic is the report
topic (status_report.topic, POPTST by default) and its text holds the BEGIN line. Then:
    parse_block (core/notify/status_block, its limits)            -> none / damaged / unsupported
    origin: the box of the block (first label of 'bbs') must be the sender's BBS and the BBS of the lowest R: line
            and must not be the own box                           -> foreign / own
    period YYYY-MM (status_m) or YYYY-Www (status_w), gen          -> damaged
    store.put under the box (the checked origin)                   -> stored / replaced / older / refused
Counted per result (state()); a foreign block gives one throttled log line. Nothing of the block is executed.
"""
import logging
import threading

from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

QUEUE_MAX = 50
TEXT_MAX = 16 * 1024            # = status_block.MAIL_MAX: longer bulletins are not looked at
STEP_MAX = 3                    # reports read per cron step
RESULTS = ('stored', 'replaced', 'older', 'none', 'damaged', 'unsupported', 'foreign', 'own', 'refused',
           'queue_full')


def _base(call) -> str:
    return str(call or '').strip().upper().split('.')[0].split('-')[0]


def _text(raw) -> str:
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw).decode('ascii', 'replace')
    return str(raw or '')


def _lowest_r(path) -> str:
    """ the BBS of the lowest R: line (the origin) or '' """
    from bbs.bbs_net_data import parse_r_line
    for line in reversed(list(path or ())):
        hop = parse_r_line(line)
        if hop is not None:
            return _base(hop[0])
    return ''


def kind_of(period: str) -> str:
    return 'status_w' if '-W' in str(period or '') else 'status_m'


class StatusReader:
    def __init__(self, store_getter, own_call_getter, topic_getter):
        self._store = store_getter
        self._own = own_call_getter
        self._topic = topic_getter
        self._lock = threading.Lock()
        self._queue = []
        self._counts = {k: 0 for k in RESULTS}

    def _count(self, result: str):
        with self._lock:
            self._counts[result] = self._counts.get(result, 0) + 1

    def take(self, msg: dict, partner: str) -> bool:
        """ from the forward session: a stored bulletin of a configured partner. True if queued. """
        if str(msg.get('message_type', '')).upper() != 'B' or str(msg.get('flag', '')).upper() == 'H':
            return False
        try:
            topic = str(self._topic() or '').upper()
        except Exception:       # noqa: BLE001 - no readable notify config: the default topic
            topic = 'POPTST'
        if _base(msg.get('receiver')) != topic:
            return False
        text = _text(msg.get('msg', b''))
        if len(text) > TEXT_MAX or '-----BEGIN POPT-STATUS-----' not in text:
            return False
        item = {'text': text, 'sender_bbs': _base(msg.get('sender_bbs')), 'origin_r': _lowest_r(msg.get('path')),
                'via': _base(partner), 'bid': str(msg.get('bid_mid', '') or msg.get('bid', ''))[:20]}
        with self._lock:
            if len(self._queue) >= QUEUE_MAX:
                self._counts['queue_full'] += 1
                full = True
            else:
                self._queue.append(item)
                full = False
        if full:
            log_throttled(BBS_LOG, logging.WARNING, 'status_reader_full',
                          f'Status reports: {QUEUE_MAX} waiting, report {item["bid"]} not read')
            return False
        return True

    def run(self, step_max: int = STEP_MAX) -> int:
        """ the cron step: read up to step_max reports; the number read """
        done = 0
        while done < step_max:
            with self._lock:
                if not self._queue:
                    break
                item = self._queue.pop(0)
            self._count(self.read(item))
            done += 1
        return done

    def read(self, item: dict) -> str:
        from core.notify.status_block import parse_block
        res, values = parse_block(item['text'])
        if res != 'ok':
            return res
        box = _base(values.get('bbs'))
        try:
            own = _base(self._own())
        except Exception:       # noqa: BLE001 - no own call known: nothing is read (cannot tell the own report)
            return 'own'
        if box and box == own:
            return 'own'
        if not box or box != item['sender_bbs'] or box != item['origin_r']:
            log_throttled(BBS_LOG, logging.INFO, 'status_reader_foreign',
                          f'Status report {item["bid"]}: block of {box or "-"} does not match the sender '
                          f'{item["sender_bbs"] or "-"} / origin {item["origin_r"] or "-"}, not read')
            return 'foreign'
        period = values.get('period', '')
        store = self._store()
        if store is None:
            return 'refused'
        return store.put(box, kind_of(period), period, values.get('gen', ''), values,
                         via=item['via'], signed=False)

    def state(self) -> dict:
        with self._lock:
            return {'waiting': len(self._queue), 'counts': dict(self._counts)}

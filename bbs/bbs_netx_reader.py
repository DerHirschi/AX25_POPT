"""
NETX reader of the kinds routes and links (doc/protokolle/bbs_netx.md 2.3, 3.2, 3.2.1, 3.4; R82,
KOORDINATION>BBS-255 with SECURITY>KOORDINATION-839 SOLL 1 and 2 as a must).

A NETX service mail of a configured partner (bbs_service_mail, kind NETX) is read in the BBS cron, never in the
forward session or the Tk thread. Order of the checks (2.3, SECURITY MUSS 2):

    parse (patterns, head field types, lines, crc) -> the row types (here, SOLL 2) -> origin and signature
    (bbs_netx.check) -> seq / gen / rate (bbs_netx.SeqStore.take) -> the store (core/netrep, "reported by")

Rows (typed, any bad field: the block is damaged; the own call is left out, 5.2):
    routes  r.<i>=<target>,<tkind B|R>,<via>,<hops>,<age_d>,<n30>      id = target
    links   l.<i>=<call>,<ltype F|N|D>,<medium R|I|>,<state 1|0|>,<ok_pct 0-100|>,<age_d>   id = call
Gone rows of a delta (SOLL 2): rx with the target pattern, lx with the call pattern and at most 9 characters; the
same id in r and rx (l and lx) of one block is damaged.

Runs are stored per (sender, kind, seq) as kind netx_routes / netx_links, period = the seq (4 base-36 digits),
data {seq, n, parts, rows, gone, trunc, delta, complete, base}. Parts of one run are merged (same gen); a run is
complete when all n parts are there.
A delta (head delta=<base seq>, SOLL 1) is applied only when it is complete, of the same sender and kind, on top
of exactly the stored complete run with that seq; it only changes or deletes rows of that run (so only what this
sender reported). Without that base nothing is applied (result delta_no_base): never a part application. The
applied delta is stored as a whole run of its own seq (base named), so the next delta builds on it.

    Reader(store, seq_store, own_call, keys, allowed)    .read(record) -> result     .counts
    keys(call) -> (key bytes or None, key_expected)
    allowed(call, kind) -> bool: the sender is a configured partner with netx and this kind on (3.2, 6.4); else
    the result is 'off' and nothing is stored (no seq, no rate)
Kind udb (3.7, R83 A6): the block has no rows; its tail (one UDS1 DATA part, Base64) goes after the same checks
(sender NETX, origin, signature, seq / rate of kind udb) to udb_take(call, tail, signed, seq, meta) - the user DB
(UserDB.sync.mail.take_part: the sync partner, the UDS1 signature, the replay of the part, the review). Nothing of
udb goes into the netrep store. udb_take returns a review id (int: 'stored') or an error key: uds_signature ->
'signature', uds_mail_replay -> 'replay', any other -> 'refused'. Without udb_take: 'ignored'.
No Tk, no DB of the BBS. Nothing is executed or used as a path.
"""
import logging

from bbs import bbs_netx
from bbs.bbs_netx_change import TARGET_MAX, TARGET_RE
from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

KINDS = ('routes', 'links')
STORE_KIND = {'routes': 'netx_routes', 'links': 'netx_links'}
FIELDS = {'routes': 6, 'links': 6}
NUM_MAX = {'hops': 99, 'age_d': 9999, 'n30': 99999, 'ok_pct': 100}
CALL_LEN = 9
RESULTS = ('off', 'stored', 'part', 'complete', 'delta_applied', 'delta_wait', 'delta_no_base', 'older', 'none',
           'damaged', 'unsupported', 'foreign', 'signature', 'stale', 'replay', 'rate', 'duplicate', 'refused',
           'ignored')


def seq_period(seq36: str) -> str:
    return str(seq36 or '').rjust(4, '0')


def _int(text, top: int):
    if not text.isdigit() or len(text) > 5:
        return None
    n = int(text)
    return n if n <= top else None


def _call(text: str) -> str:
    """ a base call with SSID allowed, at most 9 characters (as links_rows sends) """
    text = str(text or '')
    return text if len(text) <= CALL_LEN and bbs_netx.CALL_RE.match(text.split('-')[0]) \
        and (text.count('-') == 0 or (text.count('-') == 1 and text.split('-')[1].isdigit()
                                      and 1 <= len(text.split('-')[1]) <= 2)) else ''


def _target(text: str) -> str:
    text = str(text or '')
    return text if text and len(text) <= TARGET_MAX and TARGET_RE.match(text) else ''


def row_value(kind: str, value: str):
    """ one r / l value -> the typed row (list) or None """
    parts = str(value or '').split(',')
    if len(parts) != FIELDS[kind]:
        return None
    if kind == 'routes':
        target, tkind, via, hops, age_d, n30 = parts
        if tkind not in ('B', 'R') or not _call(via):
            return None
        if (tkind == 'B' and not _call(target)) or not _target(target):
            return None
        nums = [_int(hops, NUM_MAX['hops']), _int(age_d, NUM_MAX['age_d']), _int(n30, NUM_MAX['n30'])]
        if None in nums:
            return None
        return [target, tkind, via] + nums
    call, ltype, medium, state, ok_pct, age_d = parts
    if not _call(call) or ltype not in ('F', 'N', 'D') or medium not in ('R', 'I', '') or state not in ('1', '0', ''):
        return None
    pct = None if ok_pct == '' else _int(ok_pct, NUM_MAX['ok_pct'])
    age = _int(age_d, NUM_MAX['age_d'])
    if (ok_pct != '' and pct is None) or age is None:
        return None
    return [call, ltype, medium, state, pct, age]


def gone_value(kind: str, value: str) -> str:
    """ SOLL 2: rx with the target pattern, lx with the call pattern (<= 9) """
    return _target(value) if kind == 'routes' else _call(value)


def block_rows(block: dict, own_call: str):
    """ -> ('ok', rows {id: row}, gone [ids]) | ('damaged', reason) """
    kind = block['head']['kind']
    own = bbs_netx.base(own_call)
    rows, gone = {}, []
    for _key, value in block.get('rows') or ():
        row = row_value(kind, value)
        if row is None:
            return 'damaged', 'bad row'
        if row[0] in rows:
            return 'damaged', 'row twice'
        if bbs_netx.base(row[0]) == own:
            continue                            # 5.2: we know our own links better
        rows[row[0]] = row
    for _key, value in block.get('gone') or ():
        ident = gone_value(kind, value)
        if not ident:
            return 'damaged', 'bad gone row'
        if ident in rows:
            return 'damaged', 'row and gone row'   # SOLL 2
        if ident not in gone:
            gone.append(ident)
    return 'ok', rows, gone


class Reader:
    def __init__(self, store, seq_store, own_call: str, keys=lambda call: (None, False),
                 allowed=lambda call, kind: False, udb_take=None):
        self._store = store
        self._udb_take = udb_take
        self._allowed = allowed
        self._seq = seq_store
        self._own = str(own_call or '')
        self._keys = keys
        self.counts = {k: 0 for k in RESULTS}

    def _count(self, result: str, call: str = '', kind: str = '', seq: str = '') -> str:
        self.counts[result] = self.counts.get(result, 0) + 1
        if result not in ('off', 'stored', 'part', 'complete', 'delta_applied', 'delta_wait', 'none', 'ignored'):
            log_throttled(BBS_LOG, logging.INFO, ('netx_read', result),
                          f"BBS NETX: {result} ({call or '?'} {kind} {seq})")
        return result

    def read(self, record: dict) -> str:
        msg = record.get('msg') or b''
        text = msg.decode('latin-1') if isinstance(msg, (bytes, bytearray)) else str(msg)
        res, block = bbs_netx.parse(text)
        if res != 'ok':
            return self._count(res if res in RESULTS else 'damaged')
        head = block['head']
        kind, call, seq = head['kind'], head['call'], head['seq']
        udb = kind == 'udb' and self._udb_take is not None
        if kind not in KINDS and not udb:
            return self._count('ignored', call, kind, seq)    # ask has its own reader (2.2)
        if not self._allowed(call, kind):
            return self._count('off', call, kind, seq)
        if udb:
            if block.get('rows') or block.get('gone') or not block.get('tail'):
                return self._count('damaged', call, kind, seq)     # 2.2: no rows, one UDS1 part after END
            rows, gone = {}, []
        else:
            typed = block_rows(block, self._own)
            if typed[0] != 'ok':
                return self._count('damaged', call, kind, seq)
            _ok, rows, gone = typed
        if str(record.get('sender') or '').strip().upper().split('-')[0] != 'NETX':
            return self._count('foreign', call, kind, seq)    # 2.3 (1): the From user is NETX
        from bbs.bbs_status_reader import _lowest_r
        lowest = _lowest_r(record.get('path'))      # 2.3 (2): the BBS of the lowest R: line
        key, expected = self._keys(call)
        res, signed = bbs_netx.check(block, record.get('sender_bbs', ''), lowest, self._own, key, expected)
        if res != 'ok':
            return self._count(res, call, kind, seq)
        res, marks = self._seq.take(block, signed, has_key=bool(key))
        if res != 'ok':
            return self._count(res, call, kind, seq)
        if udb:
            return self._count(self._take_udb(call, block, signed, marks), call, kind, seq)
        return self._count(self._store_part(block, rows, gone, signed, record.get('partner', '')), call, kind, seq)

    # ------------------------------------------------------------------ udb (3.7)
    UDB_ERRORS = {'uds_signature': 'signature', 'uds_mail_replay': 'replay'}

    def _take_udb(self, call, block, signed, marks) -> str:
        head = block['head']
        meta = {'gen': head.get('gen', ''), 'part': head.get('part', '1/1'), 'marks': sorted(marks or ())}
        try:
            res = self._udb_take(call, block['tail'], bool(signed), bbs_netx.seq_value(head['seq']), meta)
        except Exception as ex:     # noqa: BLE001 - a user DB error never stops the reader; the run counts as read
            log_throttled(BBS_LOG, logging.ERROR, ('netx_udb_take',), f'BBS NETX: udb part of {call}: {ex!r}')
            return 'refused'
        if isinstance(res, int) and not isinstance(res, bool):
            return 'stored'
        return self.UDB_ERRORS.get(str(res), 'refused')

    # ------------------------------------------------------------------ store
    def _store_part(self, block, rows, gone, signed, partner) -> str:
        head = block['head']
        kind, call, seq = head['kind'], head['call'], head['seq']
        skind, period = STORE_KIND[kind], seq_period(seq)
        i, n = (int(x) for x in head.get('part', '1/1').split('/'))
        old = self._store.get(call, skind, period)
        data = old['data'] if old and old.get('gen') == head['gen'] else None
        if data is None:
            data = {'seq': seq, 'n': n, 'parts': [], 'rows': [], 'gone': [], 'trunc': False,
                    'delta': head.get('delta', ''), 'complete': False, 'base': ''}
        if i in data['parts']:
            return 'older'
        if data.get('delta', '') != head.get('delta', '') or data.get('n') != n:
            return 'damaged'                    # a part of another form beside this run
        known = {r[0] for r in data['rows']}
        if known & set(rows):
            return 'damaged'                    # a row in two parts of one run
        data['parts'] = sorted(data['parts'] + [i])
        data['rows'] = data['rows'] + list(rows.values())
        data['gone'] = sorted(set(data['gone']) | set(gone))
        data['trunc'] = data['trunc'] or head.get('trunc') == '1'
        data['complete'] = len(data['parts']) == n
        if data['delta'] and data['complete']:
            return self._apply_delta(call, kind, seq, head['gen'], data, signed, partner)
        res = self._store.put(call, skind, period, head['gen'], data, via=partner, signed=signed, same_gen=True)
        if res not in ('stored', 'replaced'):
            return res
        if data['delta']:
            return 'delta_wait'                 # parts of a delta: applied when complete
        return 'complete' if data['complete'] and n > 1 else ('stored' if data['complete'] else 'part')

    def _apply_delta(self, call, kind, seq, gen, data, signed, partner) -> str:
        """ SOLL 1: on top of exactly the stored complete run <delta> of this sender and kind, or nothing """
        skind = STORE_KIND[kind]
        base = self._store.get(call, skind, seq_period(data['delta']))
        if not base or not base['data'].get('complete') or base['data'].get('seq') != data['delta']:
            return 'delta_no_base'
        if bool(base.get('signed')) and not signed:
            return 'delta_no_base'              # a signed base is never changed by an unsigned delta
        rows = {r[0]: r for r in base['data'].get('rows') or ()}
        for ident in data['gone']:
            rows.pop(ident, None)               # 3.2.1: a gone row the base has not is ignored
        for row in data['rows']:
            rows[row[0]] = row
        # review of A6 stage 2, F7: the whole run counts as signed only when the base and the delta are, both over
        # the same partner (stage 2 takes signed runs of P only; a base row of another way is never "signed").
        # via stays the delta partner: its limit of stations (store._limit_via) still counts the run
        same_way = str(base.get('via') or '').strip().upper() == str(partner or '').strip().upper()
        signed = bool(signed) and bool(base.get('signed')) and same_way
        whole = {'seq': seq, 'n': data['n'], 'parts': data['parts'], 'rows': sorted(rows.values()),
                 'gone': [], 'trunc': bool(base['data'].get('trunc')) or data['trunc'], 'delta': '',
                 'complete': True, 'base': data['delta']}
        res = self._store.put(call, skind, seq_period(seq), gen, whole, via=partner, signed=signed, same_gen=True)
        return 'delta_applied' if res in ('stored', 'replaced') else res

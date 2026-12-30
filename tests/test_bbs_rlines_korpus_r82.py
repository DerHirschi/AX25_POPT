"""
    R82 (KOORDINATION>TESTBBS-47, user task): R: lines of real box programs through every PoPT way that reads them.

    1. Corpus (only with POPT_FUNK_MD2BBS_JSON=<file> and optional POPT_FUNK_MD2BBS_JSON2=<file>, else skipped):
       the anonymized live data of a station (pms_in_msg, never in the repo). suite.sh passes only values without
       '/', so a bare file name is looked up in the root of the test copy and in tests/. Every R: line and every header goes through
         - the R: parser: date, @:/nnn@ address, region, #:, BID (bbs_net_data.parse_r_line, bbs_path.parse_path_line,
           bbs_fnc.spilt_regio), against an expectation built here from the line itself,
         - the receive parser (bbs_fwd_connection.parse_rx_mail): path = the R: lines, fwd_path = way and time,
         - the way table (WayTime, test_bbs_rlines_ways_r79): lastUpdate = time of the newest R: line, never back,
           lastPN only from a PN (PRIO 185 G),
         - SWAP (S1 apply_swap, S2 BBS.swap_msg) with one example rule,
         - the forward output (bbs_fnc.build_msg_header): own R: line on top, every received line unchanged, the
           partner reads the same way back.
       No exception, no WARNING in the log, every form understood. A JSON summary between the lines
       RLINES_KORPUS_JSON_BEGIN / _END on stderr (forms as 9/A only, counts, faults by software) for
       berichte/RLINES_KORPUS_R82.md - never a raw line.
    2. Fixed cases built from those forms (MD<n>xxx, invented regions), with a counter-check per way.
"""
import base64
import collections
import copy
import json
import logging
import os
import re
import sys
import time
import unittest
from datetime import datetime, timezone

import cli  # noqa: F401  (import order)
from bbs import bbs_swap
from bbs.bbs_constant import GET_MSG_STRUC
from bbs.bbs_fnc import build_msg_header, spilt_regio
from bbs.bbs_fwd_connection import parse_rx_mail
from bbs.bbs_main import BBS
from bbs.bbs_net_data import parse_r_line
from bbs.bbs_path import parse_path_line
from db_fixtures import make_memory_db
from log_assert import assert_no_logs
from sql_db.db_main import _fwd_hops, _fwd_time

CORPUS_ENV = 'POPT_FUNK_MD2BBS_JSON'
CORPUS_ENV2 = 'POPT_FUNK_MD2BBS_JSON2'
HERE = os.path.dirname(os.path.abspath(__file__))
OWN_ADDR = 'MD9OWN.#TS1.DEU.EU'
SWAP_NEW_VIA = 'MD9SWP.#TS1.DEU.EU'
OWN_STAMP_RX = re.compile(r'^R:\d{6}/\d{4}Z @:' + re.escape(OWN_ADDR) + r' #:\d{6} \$:\S+$')
STAMP_RX = re.compile(r'^R:(\d{2})(\d{2})(\d{2})/(\d{2})(\d{2})', re.IGNORECASE)   # spec 3.15.1: any case
CRLF = '\r\n'


# --------------------------------------------------------------------------------------------------------------
# expectation, built from the line itself (not with the code under test)

def form(line: str) -> str:
    """ the shape of a line: digits -> 9, letters -> A, runs as one sign (the report shows only this) """
    out = re.sub(r'\d+', '9', line)
    out = re.sub(r'[^\W\d_]+', 'A', out)
    return out


def software(line: str) -> str:
    """ the box program of an R: line by its tag, else by its shape """
    tokens = line.split()
    for tok in tokens[2:]:
        low = tok.lower()
        for prefix, name in (('linbpq', 'LinBPQ'), ('bpq', 'BPQ'), ('winfbb', 'WinFBB'), ('xfbb', 'XFBB'),
                             ('fbb', 'FBB'), ('openbcm', 'OpenBCM'), ('obcm', 'OpenBCM'), ('bcm', 'OpenBCM'),
                             ('wb', 'WinBox')):
            if low.startswith(prefix) and any(c.isdigit() for c in low):
                return name
        if re.fullmatch(r'sw[\d.]+', low):
            return 'SWnnn (unbekannt)'
    if '[dpbox' in line.lower():
        return 'DPBox'
    host = next((t for t in tokens[1:] if '@' in t), '')
    has_mid = any(t.startswith('#:') for t in tokens)
    has_bid = any(t.startswith('$:') for t in tokens)
    if host and not host.startswith('@'):
        return 'nnn@ ohne Kennung (BPQ-Form)'
    if re.search(r'#:\d{6} \$:\d{6}\S+$', line):
        return 'PoPT-Form (#:nnnnnn $:nnnnnnCALL)'
    if has_mid and has_bid:
        return 'FBB-Form ohne Kennung (#: .. $:)'
    if has_bid:
        return 'nur $: ohne Kennung'
    if has_mid:
        return 'nur #: ohne Kennung'
    if any(t.startswith('[') for t in tokens):
        return 'nur [..] ohne Kennung'
    return 'sonst'


def expect_line(line: str) -> dict:
    tokens = line.split()
    host_i = next((i for i, t in enumerate(tokens[1:], 1) if '@' in t), None)
    if host_i is None:
        return {}
    nr, _at, addr = tokens[host_i].partition('@')
    address = addr.lstrip(':').upper().strip('.')
    raw_call = addr.lstrip(':').split('.')[0]
    call = address.split('.')[0].split('-')[0]
    ts = None
    m = STAMP_RX.match(line)
    if m:
        yy, mo, dd, hh, mi = (int(x) for x in m.groups())
        try:
            ts = datetime(2000 + yy, mo, dd, hh, mi, tzinfo=timezone.utc).timestamp()
        except ValueError:
            ts = None
    rest = tokens[host_i + 1:]
    mid = next((t[2:] for t in rest if t.startswith('#:')), '')
    bid = next((t[2:] for t in reversed(rest) if t.startswith('$:') and t[2:]), '')
    if not bid and nr:
        bid = f'{nr}_{raw_call}'
    if not bid and mid:
        bid = f'{mid}_{raw_call}'
    regions = [p[1:] if p.startswith('#') else p for p in addr.lstrip(':').split('.')[1:]]
    return dict(call=call, address=address, ts=ts, mid=mid, bid=bid, regions=regions)


def check_line(line: str) -> list:
    """ faults of one R: line in the PoPT R: parser ([] = understood) """
    exp = expect_line(line)
    if not exp:
        return ['kein Host-Feld (@)']
    faults = []
    hop = parse_r_line(line)
    if hop is None:
        return ['parse_r_line: kein Hop']
    if hop[0] != exp['call']:
        faults.append('Call')
    if hop[1] != exp['address']:
        faults.append('Adresse')
    if hop[2] != exp['ts']:
        faults.append('Zeit')
    data = parse_path_line(line.encode('latin1'))
    if not data:
        return faults + ['parse_path_line: leer']
    if data.get('mid', '') != exp['mid']:
        faults.append('#:')
    if data.get('bid', '') != exp['bid']:
        faults.append('BID')
    if spilt_regio(data.get('bbs_address', '')) != exp['regions']:
        faults.append('Region')
    stamp = data.get('time_stamp', '')
    if exp['ts'] is not None and stamp[2:16] != datetime.fromtimestamp(exp['ts'], timezone.utc).strftime(
            '%y-%m-%d %H:%M'):
        faults.append('Zeit (parse_path_line)')
    return faults


# --------------------------------------------------------------------------------------------------------------
# one mail through receive, way table, SWAP and forward output

def header_r_lines(header: str) -> list:
    return [line for line in header.split('\n') if line.startswith('R:')]


def raw_mail(header: str, body: str) -> bytes:
    """ the text as the partner sent it: header, blank line, text (CR LF) """
    text = header.rstrip('\n') + '\n\n' + body
    return text.replace('\r\n', '\n').replace('\n', CRLF).encode('latin1')


def proposal(mail: dict) -> dict:
    struc = GET_MSG_STRUC()
    bid = mail['bid']
    struc.update(message_type=mail['typ'], sender=mail['from_call'], receiver=mail['to_call'],
                 recipient_bbs=mail['to_bbs'].split('.')[0], sender_bbs=mail['from_bbs'].split('.')[0],
                 bid_mid=bid, mid=bid.split('_')[0], message_size=str(max(1, len(mail['msg']))))
    return {bid: struc}


def receive(mail: dict):
    headers = proposal(mail)
    bid, _path_data, _from, _body = parse_rx_mail(headers, raw_mail(mail['header'], mail['msg']), 'T ')
    return headers[bid]


def check_receive(mail: dict, got: dict) -> list:
    faults = []
    lines = header_r_lines(mail['header'])
    if got.get('path') != lines:
        faults.append('Empfang: path != R:-Zeilen')
    exp_way = [(h[0], h[1]) for h in _expect_hops(lines)]
    if [(a.split('.')[0].split('-')[0], a) for a, _ts in got.get('fwd_path', [])] != exp_way[:len(got.get(
            'fwd_path', []))] or len(got.get('fwd_path', [])) != min(len(exp_way), 30):
        faults.append('Empfang: Weg (fwd_path)')
    exp_ts = [h[2] for h in _expect_hops(lines)][:30]
    if [ts for _a, ts in got.get('fwd_path', [])] != exp_ts[:len(got.get('fwd_path', []))]:
        faults.append('Empfang: Wegzeit')
    if not got.get('sender') or not got.get('receiver'):
        faults.append('Empfang: Absender/Empfänger leer')
    return faults


def _expect_hops(lines) -> list:
    hops = []
    for line in lines:
        exp = expect_line(line)
        if not exp or not (3 <= len(exp['call']) <= 6 and exp['call'].isalnum()
                           and any(c.isdigit() for c in exp['call']) and any(c.isalpha() for c in exp['call'])):
            continue
        if hops and hops[-1][0] == exp['call']:
            continue
        hops.append((exp['call'], exp['address'], exp['ts']))
    return hops


def check_forward(got: dict, mid) -> list:
    """ the own R: line on top (under a title extra line), every received line kept, read back the same way """
    faults = []
    struc = copy.deepcopy(got)
    struc['mid'] = mid
    old = bytes(struc.get('header', b'')).replace(b'\r\n', b'\n').split(b'\n')
    out = build_msg_header(struc, OWN_ADDR, lambda _m: '')
    new = out['header'].split(b'\r\n')
    own = [i for i, line in enumerate(new) if OWN_STAMP_RX.match(line.decode('latin1'))]
    if len(own) != 1:
        return ['Forward: eigene R:-Zeile fehlt oder doppelt']
    if own[0] not in (1, 2):
        faults.append('Forward: eigene R:-Zeile nicht oben')
    rest = new[:own[0]] + new[own[0] + 1:]
    if [line for line in rest if line] != [line for line in old if line]:
        faults.append('Forward: Kopfzeilen verändert')
    if out['path'][1:] != got['path']:
        faults.append('Forward: path verändert')
    # the partner: the same text again through the receive parser
    headers = {struc['bid_mid']: dict(GET_MSG_STRUC(), **{k: struc[k] for k in (
        'message_type', 'sender', 'receiver', 'recipient_bbs', 'sender_bbs', 'bid_mid', 'mid')},
        message_size='1')}
    raw = out['header'].rstrip(b'\r\n') + b'\r\n\r\n' + bytes(got.get('msg', b'')).replace(b'\n', b'\r\n')
    bid, *_ = parse_rx_mail(headers, raw, 'T2 ')
    back = headers[bid]
    if back['path'][1:] != got['path'] or not OWN_STAMP_RX.match(back['path'][0]):
        faults.append('Forward: Partner liest anderen Weg')
    if not back['fwd_path'] or back['fwd_path'][0][0] != OWN_ADDR:
        faults.append('Forward: Partner lernt nicht über uns')
    return faults


SWAP_FIELDS = ('bid_mid', 'sender', 'sender_bbs', 'receiver', 'path', 'fwd_path', 'header', 'message_type')


def check_swap(got: dict, rule: dict, bbs) -> list:
    faults = []
    via = str(got.get('recipient_bbs', '')).upper()
    should = got.get('message_type') == 'P' and (via == rule['via'] or via.split('.')[0] == rule['via'])
    new, index = bbs_swap.apply_swap(got, [rule], transit=True)
    if (index is not None) != should:
        faults.append('SWAP S1: Regel ' + ('nicht ' if should else '') + 'angewandt')
    if index is not None:
        if new['recipient_bbs'] != SWAP_NEW_VIA or any(new[k] != got[k] for k in SWAP_FIELDS):
            faults.append('SWAP S1: falsches Feld geändert')
        _again, index2 = bbs_swap.apply_swap(new, [rule], transit=True)
        if index2 is not None:
            faults.append('SWAP S1: zweimal getauscht')
    msg = copy.deepcopy(got)
    done = bbs.swap_msg(msg, transit=True)
    if done != should:
        faults.append('SWAP S2: swap_msg ' + ('nicht ' if should else '') + 'getauscht')
    if done and (msg['bid_mid'] != got['bid_mid'] or msg['path'] != got['path']
                 or 'swapped by MD9OWN' not in msg.get('x_info', '')):
        faults.append('SWAP S2: BID/Weg/X-Info')
    return faults


def swap_bbs():
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'T '
    bbs._pms_cfg = {'user': 'MD9OWN', 'swap_tab': []}
    return bbs


def check_ways(db, learned) -> list:
    """ learned: [(fwd_path, typ)] in arrival order -> faults of the way table. A way without time or with one in
        the future got 'now' at its insert: then only 'set / not set' is compared, not the exact time """
    faults = []
    want = {}
    now = time.time()
    for path, typ in learned:
        hops = _fwd_hops(path)
        if not hops:
            continue
        key = '>'.join(h[0] for h in hops)[:250]
        w = want.setdefault(key, {'times': [], 'pn': [], 'exact': True, 'pn_exact': True})
        ts, pn = hops[0][2], str(typ).upper() == 'P'
        if ts is not None and ts < now - 60:
            w['times'].append(_fwd_time(ts))
            if pn:
                w['pn'].append(_fwd_time(ts))
        else:
            w['exact'] = False
            if pn:
                w['pn'].append(None)
                w['pn_exact'] = False
    rows = {r[0]: (str(r[1]), r[2]) for r in db._send_query('SELECT path, lastUpdate, lastPN FROM fwdPaths;') or []}
    for key, w in want.items():
        if key not in rows:
            faults.append('Wegtabelle: Weg fehlt')
            continue
        last, last_pn = rows[key]
        if w['exact'] and last != max(w['times']):
            faults.append('Wegtabelle: lastUpdate != neueste R:-Zeit')
        if w['pn'] and last_pn is None:
            faults.append('Wegtabelle: PN setzt lastPN nicht')
        if not w['pn'] and last_pn is not None:
            faults.append('Wegtabelle: Bulletin setzt lastPN')
        if w['pn'] and w['pn_exact'] and str(last_pn) != max(w['pn']):
            faults.append('Wegtabelle: lastPN != neueste PN-Zeit')
    return faults


# --------------------------------------------------------------------------------------------------------------
# the corpus

def _txt(value) -> str:
    if isinstance(value, dict) and 'b64' in value:
        return base64.b64decode(value['b64']).decode('latin1')
    return '' if value is None else str(value)


def corpus_file(name: str) -> str:
    for path in (name, os.path.join(HERE, '..', name), os.path.join(HERE, name)):
        if os.path.isfile(path):
            return path
    raise FileNotFoundError(name)


def load_corpus(names) -> list:
    mails = []
    for path in [corpus_file(n) for n in names if n]:
        with open(path, encoding='utf-8') as fh:
            table = json.load(fh)['pms_in_msg']
        col = {c: i for i, c in enumerate(table['cols'])}
        for row in table['rows']:
            mails.append({k: _txt(row[col[c]]) for k, c in (
                ('mid', 'MSGID'), ('bid', 'BID'), ('from_call', 'from_call'), ('from_bbs', 'from_bbs'),
                ('to_call', 'to_call'), ('to_bbs', 'to_bbs'), ('header', 'header'), ('msg', 'msg'),
                ('typ', 'typ'))})
    return mails


class LogCollect(logging.Handler):
    """ WARNING and above while one mail runs: listed as a fault of that mail's form (text as 9/A only) """

    def __init__(self):
        super().__init__(logging.WARNING)
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def take(self) -> list:
        out = [f'Log {r.levelname}: {form(r.getMessage().split("> ")[-1])[:70]}' for r in self.records]
        self.records = []
        return out


def run_all(mails: list, faults: dict, forms: dict):
    """ every mail through every way; faults[(software, form, fault)] += 1, forms[(software, form)] += 1.
        Every WARNING or ERROR in the log counts as a fault of that mail (the corpus' assert_no_logs: one per mail,
        so the list says which form logged) """
    collect = LogCollect()
    root = logging.getLogger()
    level = root.level
    root.addHandler(collect)
    root.setLevel(min(level or logging.WARNING, logging.WARNING))
    try:
        return _run_all(mails, faults, forms, collect)
    finally:
        root.removeHandler(collect)
        root.setLevel(level)


def _run_all(mails, faults, forms, collect):
    db = make_memory_db(with_data=False)
    bbs = swap_bbs()
    pn_vias = collections.Counter(m['to_bbs'].split('.')[0].upper() for m in mails if m['typ'] == 'P')
    rule = dict(bbs_swap.getNew_BBS_SWAP_cfg(), msg_typ='P', via=(pn_vias.most_common(1) or [('MD9ZZZ', 0)])[0][0],
                new_via=SWAP_NEW_VIA)
    bbs._pms_cfg['swap_tab'] = [rule]
    learned = []

    def note(line, what):
        faults[(software(line), form(line), what)] += 1

    for mail in mails:
        lines = header_r_lines(mail['header'])
        for line in lines:
            forms[(software(line), form(line))] += 1
            for what in check_line(line):
                note(line, what)
        top = lines[0] if lines else '(ohne R:)'
        try:
            got = receive(mail)
        except Exception as ex:     # noqa: BLE001 - the corpus run lists, it does not stop at the first mail
            note(top, f'Empfang: {type(ex).__name__}')
            for what in collect.take():
                note(top, what)
            continue
        for what in check_receive(mail, got):
            note(top, what)
        try:
            for what in check_forward(got, mail['mid']):
                note(top, what)
        except Exception as ex:     # noqa: BLE001
            note(top, f'Forward: {type(ex).__name__}')
        try:
            for what in check_swap(got, rule, bbs):
                note(top, what)
        except Exception as ex:     # noqa: BLE001
            note(top, f'SWAP: {type(ex).__name__}')
        if got.get('fwd_path'):
            if not db._fwd_paths_insert(got['fwd_path'], got.get('message_type', '')):
                note(top, 'Wegtabelle: nicht gespeichert')
            db._fwd_path_node_insert(got['fwd_path'])
            learned.append((got['fwd_path'], got.get('message_type', '')))
        for what in collect.take():
            note(top, what)
    for what in check_ways(db, learned):
        faults[('Wegtabelle', '-', what)] += 1
    return rule


@unittest.skipUnless(os.environ.get(CORPUS_ENV), f'{CORPUS_ENV} not set (anonymized live data, never in the repo)')
class Corpus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mails = load_corpus([os.environ.get(CORPUS_ENV), os.environ.get(CORPUS_ENV2)])

    def test_every_form_through_every_way(self):
        faults, forms = collections.Counter(), collections.Counter()
        started = time.time()
        rule = run_all(self.mails, faults, forms)
        self._write_summary(faults, forms, rule, time.time() - started)
        self.assertGreater(len(forms), 0, 'the corpus holds no R: line')
        lines = [f'{n:5d}  {sw:32s} {what:40s} {fm}' for (sw, fm, what), n in faults.most_common()]
        self.assertEqual(lines, [], 'forms PoPT does not understand:\n' + '\n'.join(lines))

    def _write_summary(self, faults, forms, rule, secs):
        fh = sys.stderr
        fh.write('\nRLINES_KORPUS_JSON_BEGIN\n')
        json.dump(dict(
            mails=len(self.mails), r_lines=sum(forms.values()), seconds=round(secs, 1),
            pn=sum(1 for m in self.mails if m['typ'] == 'P'), swap_rule_via='(häufigste PN-Ziel-BBS)',
            forms=[[sw, fm, n] for (sw, fm), n in forms.most_common()],
            faults=[[sw, fm, what, n] for (sw, fm, what), n in faults.most_common()]), fh, ensure_ascii=False,
            indent=1)
        fh.write('\nRLINES_KORPUS_JSON_END\n')


# --------------------------------------------------------------------------------------------------------------
# fixed cases from the corpus forms (calls MD<n>xxx, invented regions; no line of the live data)

T = 'R:261227/1739Z'
TS = datetime(2026, 12, 27, 17, 39, tzinfo=timezone.utc).timestamp()
# (line, call, mid, bid, regions)
FORMS = [
    # PoPT
    (f'{T} @:MD2AAA.#TS1.TS2.DEU.EU #:000003 $:000003MD2AAA', 'MD2AAA', '000003', '000003MD2AAA',
     ['TS1', 'TS2', 'DEU', 'EU']),
    # FBB / WinFBB
    (f'{T} @:MD2AAA.#TS1.TS2.DEU.EU #:18122 [Qort] $:18122_MD2AAA', 'MD2AAA', '18122', '18122_MD2AAA',
     ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD2AAA.#TS1.TS2.DEU.EU #:18122 [Qort] $:18122-MD2AAA', 'MD2AAA', '18122', '18122-MD2AAA',
     ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD2AAA.#TS1.TS2.DEU.EU [Qort] FBB7.01i', 'MD2AAA', '', '', ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD2AAA.#TS1.TS2.DEU.EU #:328 [Q ORT] FBB7.01.35 alpha', 'MD2AAA', '328', '328_MD2AAA',
     ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD2AAA.#TS1.TS2.DEU.EU #:2624 [Qort] $:MD3BBB_004', 'MD2AAA', '2624', 'MD3BBB_004',
     ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD2AAA.TS1.TS2.DEU.EU #:5 [Qort] $:5_MD2AAA', 'MD2AAA', '5', '5_MD2AAA', ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD2AAA.#TS1.DEU.EU $:4C5MD3BBB', 'MD2AAA', '', '4C5MD3BBB', ['TS1', 'DEU', 'EU']),
    # BPQ / LinBPQ (nnn@)
    (f'{T} 2620@MD5BBB.#TS1.TS2.DEU.EU LinBPQ6.0.24', 'MD5BBB', '', '2620_MD5BBB', ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} 2620@MD5BBB.#TS1.TS2.DEU.EU [Qort] BPQ6.0.23', 'MD5BBB', '', '2620_MD5BBB', ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} 2620@MD5BBB.#TS1.TS2.DEU.EU [Qort] $:77_MD6CCC', 'MD5BBB', '', '77_MD6CCC',
     ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} 26@MD5BBB.TS1.DEU.EU BPQ6.0.23', 'MD5BBB', '', '26_MD5BBB', ['TS1', 'DEU', 'EU']),
    # OpenBCM
    (f'{T[:-1]}z @:MD3BCM.#TS1.TS2.DEU.EU [Qort JO50AA] obcm1.07b5 LT:007', 'MD3BCM', '', '',
     ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD3BCM.#TS1.TS2.DEU.EU [Qort] obcm1.08-3-1-g1234D NX:010', 'MD3BCM', '', '',
     ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD3BCM.#TS1.TS2.DEU.EU [Qort] #:12 OpenBcm1.07', 'MD3BCM', '12', '12_MD3BCM',
     ['TS1', 'TS2', 'DEU', 'EU']),
    # other / unknown tag
    (f'{T} @:MD4AAA.#TS1.TS2.DEU.EU #:9 [Qort] SW201', 'MD4AAA', '9', '9_MD4AAA', ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD4AAA.#TS1.TS2.DEU.EU [Qort]', 'MD4AAA', '', '', ['TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD4AAA.TS3.#TS1.TS2.DEU.EU #:000002 $:000002MD4AAA', 'MD4AAA', '000002', '000002MD4AAA',
     ['TS3', 'TS1', 'TS2', 'DEU', 'EU']),
    (f'{T} @:MD4AAA.#TS1.TS2.TS3.DEU.EU.WW $:7_MD4AAA', 'MD4AAA', '', '7_MD4AAA',
     ['TS1', 'TS2', 'TS3', 'DEU', 'EU', 'WW']),
]


# KOORDINATION>TESTBBS-48: forms the live data has not (its partners run BPQ, OpenBCM and FBB) - after the handbook of
# the box or seen on the test network (LinFBB 7.0.15, OpenBCM 1.13 on TEST02/03), calls MD<n>xxx
FORMS_MISSING = [
    # LinFBB / XFBB 7.0.15 as it stamps on the test network
    (f'{T} @:MD2XFB.#TS1.DEU.EU #:166 [Qtestnetz] $:166_MD2XFB', 'MD2XFB', '166', '166_MD2XFB', ['TS1', 'DEU', 'EU']),
    # OpenBCM 1.13 without a tag, as on the test network
    (f'{T[:-1]}z @:MD3BCM.#TS1.DEU.EU $:636_MD3BBB', 'MD3BCM', '', '636_MD3BBB', ['TS1', 'DEU', 'EU']),
    # DPBox: blank inside [..], LT:
    (f'{T} @:MD5DPB.#TS1.DEU.EU [DPBox 6.00] LT:010', 'MD5DPB', '', '', ['TS1', 'DEU', 'EU']),
    # WinBox: no number, no $: (BBS-18)
    (f'{T[:-1]}z @:MD2WBX.#TS1.DEU.EU [Qort] WB4.00', 'MD2WBX', '', '', ['TS1', 'DEU', 'EU']),
    # time without Z
    (f'{T[:-1]} @:MD2AAA.#TS1.DEU.EU #:5 $:5_MD2AAA', 'MD2AAA', '5', '5_MD2AAA', ['TS1', 'DEU', 'EU']),
]
LOWER = f'r:{T[2:-1]}z @:MD2LOW.#TS1.DEU.EU #:5 $:5_MD2LOW'
K3 = 'POPT_FUNK_RLINES_K3'     # held back until the fix: lower case r: in the receive parser (spec 3.15.1)


class FixedForms(unittest.TestCase):
    def test_every_form_understood(self):
        for line, call, mid, bid, regions in FORMS:
            with self.subTest(form=form(line)):
                self.assertEqual(check_line(line), [])
                exp = expect_line(line)
                self.assertEqual((exp['call'], exp['mid'], exp['bid'], exp['regions'], exp['ts']),
                                 (call, mid, bid, regions, TS))

    def test_software_groups(self):
        self.assertEqual(software(FORMS[0][0]), 'PoPT-Form (#:nnnnnn $:nnnnnnCALL)')
        self.assertEqual(software(FORMS[3][0]), 'FBB')
        self.assertEqual(software(FORMS[8][0]), 'LinBPQ')
        self.assertEqual(software(FORMS[12][0]), 'OpenBCM')
        self.assertEqual(software(FORMS[10][0]), 'nnn@ ohne Kennung (BPQ-Form)')

    def test_forms_missing_in_the_live_data(self):
        for line, call, mid, bid, regions in FORMS_MISSING:
            with self.subTest(form=form(line)):
                self.assertEqual(check_line(line), [])
                exp = expect_line(line)
                self.assertEqual((exp['call'], exp['mid'], exp['bid'], exp['regions'], exp['ts']),
                                 (call, mid, bid, regions, TS))
        self.assertEqual([software(f[0]) for f in FORMS_MISSING][2:4], ['DPBox', 'WinBox'])

    def test_forms_missing_through_every_way(self):
        mails = [mail([line, WAY[1]], bid=f'{i}_MD2AAA') for i, (line, *_r) in enumerate(FORMS_MISSING)]
        faults, forms = collections.Counter(), collections.Counter()
        with assert_no_logs(self, None, level='WARNING'):
            run_all(mails, faults, forms)
        self.assertEqual(dict(faults), {})

    def test_lower_case_r_way_table_and_path_check(self):
        """ spec 3.15.1: way table and path check read R: lines in any case """
        self.assertEqual(parse_r_line(LOWER), ('MD2LOW', 'MD2LOW.#TS1.DEU.EU', TS))

    @unittest.skipUnless(os.environ.get(K3), f'{K3}: held back until the receive parser reads r: (K3, DEV-BBS)')
    def test_lower_case_r_receive_and_forward(self):
        self.assertEqual(check_line(LOWER), [])
        got = receive(mail([LOWER, WAY[1]]))
        self.assertEqual(got['path'], [LOWER, WAY[1]], 'r: is an R: line, not a title extra line')
        out = build_msg_header(copy.deepcopy(dict(got, mid=42)), OWN_ADDR, lambda _m: '')
        self.assertTrue(OWN_STAMP_RX.match(out['header'].split(b'\r\n')[1].decode()), 'own R: line above the r: line')

    # counter-checks: a line the parser must not take as it is
    def test_counter_no_host_no_hop(self):
        line = f'{T} MD2AAA.#TS1.DEU.EU #:1'
        self.assertIsNone(parse_r_line(line))
        self.assertEqual(check_line(line), ['kein Host-Feld (@)'])

    def test_counter_bad_stamp_keeps_the_hop_without_time(self):
        hop = parse_r_line('R:2612x7/1739Z @:MD2AAA.#TS1.DEU.EU #:1')
        self.assertEqual(hop, ('MD2AAA', 'MD2AAA.#TS1.DEU.EU', None))

    def test_counter_comment_at_is_no_host(self):
        line = f'{T} @:MD2AAA.#TS1.DEU.EU [ops@md9xyz] #:1'
        self.assertEqual(parse_r_line(line)[0], 'MD2AAA')
        self.assertEqual(check_line(line), [])

    def test_counter_no_call_no_hop(self):
        self.assertIsNone(parse_r_line(f'{T} @:NOCALL.#TS1.DEU.EU #:1'))

    def test_counter_empty_bid_flag_keeps_host_bid(self):
        line = f'{T} 2620@MD5BBB.#TS1.DEU.EU $:'
        self.assertEqual(parse_path_line(line.encode())['bid'], '2620_MD5BBB')
        self.assertEqual(check_line(line), [])


def mail(lines, typ='P', subject='Qtitel', extra=None, to_bbs='MD7DST.#TS1.DEU.EU', bid='18122_MD2AAA'):
    head = [subject] + ([extra] if extra else []) + list(lines) + ['', 'From: MD1SND@MD2AAA.#TS1.TS2.DEU.EU',
                                                                  f'To  : MD1RCV@{to_bbs}', '']
    return dict(mid='42', bid=bid, from_call='MD1SND', from_bbs='MD2AAA.#TS1.TS2.DEU.EU', to_call='MD1RCV',
                to_bbs=to_bbs, header='\n'.join(head), msg='xxxx xxxx\nxxx', typ=typ)


WAY = [FORMS[1][0].replace('1739Z', '1745Z'), FORMS[8][0], FORMS[12][0].replace('1739z', '1700z')]


class FixedMails(unittest.TestCase):
    def test_receive_way_and_time(self):
        got = receive(mail(WAY))
        self.assertEqual(check_receive(mail(WAY), got), [])
        self.assertEqual([a.split('.')[0] for a, _t in got['fwd_path']], ['MD2AAA', 'MD5BBB', 'MD3BCM'])

    def test_counter_receive_twice_stamped_box_counts_once(self):
        got = receive(mail([WAY[0], WAY[0].replace('1745Z', '1744Z'), WAY[1]]))
        self.assertEqual([a.split('.')[0] for a, _t in got['fwd_path']], ['MD2AAA', 'MD5BBB'])

    def test_forward_own_line_on_top_nothing_lost(self):
        got = receive(mail(WAY))
        self.assertEqual(check_forward(got, 42), [])

    def test_forward_under_a_title_extra_line(self):
        got = receive(mail(WAY, extra='Qzweite Titelzeile'))
        self.assertEqual(check_forward(got, 42), [])
        out = build_msg_header(copy.deepcopy(dict(got, mid=42)), OWN_ADDR, lambda _m: '')
        self.assertTrue(OWN_STAMP_RX.match(out['header'].split(b'\r\n')[2].decode()))

    def test_counter_forward_without_title_extra_own_line_is_line_two(self):
        out = build_msg_header(copy.deepcopy(dict(receive(mail(WAY)), mid=42)), OWN_ADDR, lambda _m: '')
        self.assertTrue(OWN_STAMP_RX.match(out['header'].split(b'\r\n')[1].decode()))

    def test_ways_pn_sets_last_pn_bulletin_not(self):
        db = make_memory_db(with_data=False)
        pn, bl = receive(mail(WAY)), receive(mail(WAY[1:], typ='B', to_bbs='EU', bid='2620_MD5BBB'))
        for got in (pn, bl):
            db._fwd_paths_insert(got['fwd_path'], got['message_type'])
        learned = [(pn['fwd_path'], 'P'), (bl['fwd_path'], 'B')]
        self.assertEqual(check_ways(db, learned), [])
        rows = dict(db._send_query('SELECT path, lastPN FROM fwdPaths;'))
        self.assertIsNotNone(rows['MD2AAA>MD5BBB>MD3BCM'])
        self.assertIsNone(rows['MD5BBB>MD3BCM'], 'counter-check: a bulletin leaves lastPN empty')

    def test_ways_older_mail_never_moves_back(self):
        db = make_memory_db(with_data=False)
        new = receive(mail(WAY))
        old = receive(mail([WAY[0].replace('261227/1745Z', '250101/0900Z')] + WAY[1:]))
        for got in (new, old):
            db._fwd_paths_insert(got['fwd_path'], 'P')
        self.assertEqual(check_ways(db, [(new['fwd_path'], 'P'), (old['fwd_path'], 'P')]), [])

    def test_swap_pn_to_the_rule_bbs(self):
        bbs = swap_bbs()
        rule = dict(bbs_swap.getNew_BBS_SWAP_cfg(), msg_typ='P', via='MD7DST', new_via=SWAP_NEW_VIA)
        bbs._pms_cfg['swap_tab'] = [rule]
        with assert_no_logs(self, 'BBS', level='WARNING'):
            self.assertEqual(check_swap(receive(mail(WAY)), rule, bbs), [])
        msg = receive(mail(WAY))
        self.assertTrue(bbs.swap_msg(msg, transit=True))
        out = build_msg_header(dict(msg, mid=42), OWN_ADDR, lambda _m: '')
        self.assertEqual(out['path'][1:], receive(mail(WAY))['path'], 'SWAP leaves the R: lines')

    def test_counter_swap_bulletin_and_other_bbs_untouched(self):
        bbs = swap_bbs()
        rule = dict(bbs_swap.getNew_BBS_SWAP_cfg(), msg_typ='P', via='MD7DST', new_via=SWAP_NEW_VIA)
        bbs._pms_cfg['swap_tab'] = [rule]
        for m in (mail(WAY, typ='B', to_bbs='MD7DST.#TS1.DEU.EU'), mail(WAY, to_bbs='MD8OTH.#TS1.DEU.EU')):
            got = receive(m)
            with self.subTest(typ=m['typ'], to=m['to_bbs']):
                self.assertEqual(check_swap(got, rule, bbs), [])
                self.assertEqual(bbs_swap.apply_swap(got, [rule], transit=True)[1], None)

    def test_whole_run_on_fixed_mails(self):
        mails = [mail(WAY), mail(WAY, extra='Qx'), mail(WAY[1:], typ='B', to_bbs='EU', bid='2620_MD5BBB')]
        mails += [mail([line], bid=f'{i}_MD2AAA') for i, (line, *_r) in enumerate(FORMS)]
        faults, forms = collections.Counter(), collections.Counter()
        with assert_no_logs(self, None, level='WARNING'):
            run_all(mails, faults, forms)
        self.assertEqual(dict(faults), {})
        self.assertEqual(len(forms), len({(software(f[0]), form(f[0])) for f in FORMS} |
                                         {(software(w), form(w)) for w in WAY}))


if __name__ == '__main__':
    logging.basicConfig(level=logging.CRITICAL)
    unittest.main()

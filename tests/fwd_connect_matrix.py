"""
Driver of the expectation table tests/fixtures/fwd_connect_expect.json (TESTWACHE 209 A2-E, user decision 31.12.,
KOORDINATION>CORE-282): every entry of 'typen', 'fehltreffer', 'mehrstufig' and the examples of 'varianten' runs
against the onward connect detection of an outgoing link (ax25Connection.onward_rx on a stand-in connection).
The table is the measure; this module only maps its contexts to a link state and reads the effect back.
Start of every case: link MD1ABC -> MD2NOA, the node is NOA:MD2NOA, the stored alias of the start hop empty.
"""
import json
import os
import re
import time
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.fwd_connect import command_target, fwd_state, norm_call

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = os.path.join(HERE, 'fixtures', 'fwd_connect_expect.json')
START, TARGET, HOP2, HOP2_ALIAS = 'MD2NOA', 'MD4USR', 'MD2NOB', 'XRA'


def table() -> dict:
    with open(TABLE, encoding='utf-8') as f:
        return json.load(f)


def unescape(text: str) -> bytes:
    return text.replace('\\r', '\r').replace('\\n', '\n').encode('latin-1', 'replace')


def new_conn(incoming=False):
    return SimpleNamespace(is_incoming_conn=incoming, rx_buf_last_data=bytearray(), to_call_str=START,
                           _to_call_alias='', tx_byte_count=0, rx_byte_count=0, rx_buf_rawData=bytearray(),
                           _set_user_db_ent=mock.Mock(), _reinit_cli=mock.Mock(), ch_index=1, my_call_str='MD1ABC',
                           uid='MD1ABC:MD2NOA', port_id=0, _popt_handler=SimpleNamespace(get_gui=lambda: None))


class Link:
    """ one case: the link, what our side types, what the node sends """

    def __init__(self, incoming=False):
        self.conn = new_conn(incoming)
        self.taken = 0

    @property
    def fwd(self):
        return fwd_state(self.conn)

    def send(self, line: str):
        ax25Connection.onward_tx(self.conn, line.encode('latin-1') + b'\r')     # as AX25Conn (GCV-114)

    def rx(self, data: bytes) -> bool:
        ret = ax25Connection.onward_rx(self.conn, data)
        self.taken += bool(ret)
        return ret

    def call(self) -> str:
        return norm_call(self.conn.to_call_str)

    def stack(self) -> list:
        return [h[0] for h in self.fwd.hops]

    def hop(self, call: str, alias: str = '', cmd: str = None):
        """ an onward connect our side made and the node answered (the call taken) """
        self.send(cmd or f'C {call}')
        assert self.rx(f'*** connected to {alias + ":" if alias else ""}{call}\r'.encode()), call


def setup(link: Link, kontext: str, entry: dict):
    """ the link state of the table's context (kontexte, kontexte_zusatz) """
    typed = entry.get('getippt')
    m = re.search(r'getippt ([^;)]+)', kontext or '')
    if typed is None and m:
        typed = m.group(1).strip()
    k = (kontext or '').split(' ')[0]
    if entry.get('id') in SPECIAL:
        SPECIAL[entry['id']](link)
        return
    if k == 'nach_C':
        link.send(typed or f'C {entry.get("ziel") or TARGET}')
    elif k in ('nach_hop', 'lesefenster', 'bestaetigung'):
        if k == 'bestaetigung' and entry.get('erwartet') == 'answer':
            link.send(typed or f'C {entry.get("ziel") or TARGET}')
        else:
            link.hop(TARGET)
            if k == 'lesefenster':
                link.rx(b'(11) MD4USR BBS> ')       # the box prompt the read command is typed at (GCV-114)
            if typed:
                link.send(typed)
            if k == 'bestaetigung' and entry.get('ziel') == HOP2:
                link.conn.to_call_str = TARGET
                link.fwd.hops = [(START, '', False), (HOP2, HOP2_ALIAS, True)]
    elif k == 'nach_hop2':
        link.hop(HOP2, HOP2_ALIAS)
        link.hop(TARGET)
    elif k == 'kurzbefehl':
        link.send(typed or 'm')
    elif k == 'skript_schritt':
        steps = entry.get('schritt') or {}
        for step in (steps if isinstance(steps, list) else [steps]):
            exp = step.get('expect') or (step.get('dest_call') if not command_target(step['cmd'].encode()) else '')
            if exp:
                link.fwd.expect_target(exp, time.time(), explicit=True)
            link.send(step['cmd'])
            break                   # the first step is the one waiting for its answer
    # laufend, eingehend: nothing before


def _bl_03(link: Link):
    """ 181 s after the C: the window is over """
    link.fwd.note_tx(f'C {TARGET}\r'.encode(), time.time() - 181)


def _bl_06(link: Link):
    """ the answer was taken: a second bare line """
    link.hop(TARGET)


def _sk_06(link: Link):
    """ script step 1 answered with '*** connected to MD3NOB', step 2 sent """
    link.fwd.expect_target('MD3NOB', time.time(), explicit=True)
    link.send('C MD3NOB')
    assert link.rx(b'*** connected to MD3NOB\r')
    link.fwd.expect_target(TARGET, time.time(), explicit=True)
    link.send(f'C {TARGET}')


SPECIAL = {'BL-03': _bl_03, 'BL-06': _bl_06, 'SK-06': _sk_06}


def frames_of(entry: dict) -> list:
    if entry.get('frames'):
        return [unescape(f) for f in entry['frames']]
    return [unescape(entry['text']) + b'\r']


def effect(entry: dict, kontext: str = None) -> tuple:
    """ (ok, what happened) of one entry of 'typen' / 'fehltreffer' """
    kontext = kontext or entry.get('kontext', '')
    want = entry.get('erwartet', '')
    link = Link(incoming=kontext.startswith('eingehend'))
    patch = mock.patch.object(ax25Connection, 'hop_is_node', lambda conn: True) if kontext.startswith('kurzbefehl') \
        else mock.patch.object(ax25Connection, 'hop_is_node', ax25Connection.hop_is_node)
    with patch, mock.patch.object(ax25Connection, 'LOG_BOOK'), own_calls():
        setup(link, kontext, entry)
        before, stack = link.call(), link.stack()
        expect_before = link.fwd.expecting(time.time()) is not None
        typed_before = link.fwd.typed(time.time())
        taken0 = link.taken
        for data in frames_of(entry):
            link.rx(data)
        after = link.call()
        follow = entry.get('folgezeile')
        if follow and not follow.startswith('('):
            link.rx(unescape(follow) + (b'' if follow.endswith(' ') else b'\r'))     # a prompt has no CR
        changes = link.taken - taken0
        open_now = link.fwd.expecting(time.time()) is not None
        ziel = norm_call(entry.get('ziel') or '')
        got = dict(before=before, after=after, changes=changes, expect=open_now, stack=link.stack(),
                   route=link.fwd.route_result)
        if want == 'answer':
            ok = changes == 1 and after == (ziel or norm_call(command_target(
                (entry.get('getippt') or f'C {TARGET}').encode()) or TARGET))
        elif want == 'back':
            ok = changes == 1 and after == (ziel or (stack[-1] if stack else before))
        elif want == 'end':                 # the hop below the gone one (end_regel 1)
            ok = changes == 1 and bool(stack) and after == stack[-1] and link.stack() == stack[:-1]
        elif want == 'progress':
            ok = changes == 0 and after == before and open_now == expect_before and \
                link.fwd.typed(time.time()) == typed_before
        elif want == 'fail':
            ok = changes == 0 and after == before and not open_now
            if ok and expect_before:        # a later 'connected to' is not taken any more
                link.rx(f'*** connected to {ziel or TARGET}\r'.encode())
                ok = link.call() == before
        else:                               # none
            ok = changes == 0 and after == before
    return ok, got


def own_calls():
    """ UNK-21: MD2ABC is one of our own calls (BBS-243 a) """
    return mock.patch('core.routing.config.get_own_calls', lambda cfg: ['MD1ABC', 'MD2ABC'])


# cases of 'mehrstufig' in words (a command between the lines): own tests in test_fwd_connect_matrix_r83
BY_HAND = frozenset(('M-10', 'M-11', 'M-12'))


def mehrstufig(entry: dict) -> tuple:
    link = Link()
    with mock.patch.object(ax25Connection, 'LOG_BOOK'), own_calls():
        calls = list(entry.get('stapel_vorher') or [])
        for call in calls[1:] + [entry['aktuell']]:
            link.hop(call)
        if 'Lesefenster' in entry.get('beschreibung', ''):
            link.send('R 1')
        for line in entry['zeile'].split(', dann '):
            link.rx(unescape(line) + b'\r')
        for line in [entry['folgezeile']] if entry.get('folgezeile') else []:
            link.rx(unescape(line))
    got = dict(after=link.call(), stack=link.stack(), route=link.fwd.route_result)
    after = entry['danach_aktuell'].split(' ')[0].strip(',')
    ok = got['after'] == after and got['stack'] == list(entry.get('stapel_danach') or [])
    return ok, got

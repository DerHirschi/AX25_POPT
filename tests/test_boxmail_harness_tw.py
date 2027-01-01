""" TESTWACHE-213 M4 + M5 (harness part, KOORDINATION>CORE-311/316): box mail lists over a real link, on the
cli_states harness (tests/cli_states_harness.py).

M4 the PoPT box for real (forms real and delay: the user's PoPT U reads the box of S; the mock-up form: see M5):
the mails S holds for the user, 'LM' with a page stop of 20 lines, Return at each stop - the store of U holds every
mail of the list once; 'A' at the page stop - only the first page, nothing made up; the same way over the node of S
('C box', the box key follows the onward connect, WEITER_CONNECT.md). Maßstab: handbook "Seitenleiste: Box-Mails"
(PoPT remembers the lists a box sends; PoPT lists with page stop "kommen vollständig an").

M5 other boxes over a link (fixtures tests/data/boxmail_lists/forms.json, M3):
  mock   S is the reader: it connects out to a box of the AX.25 mock-up (PacLen 60), the mock-up sends the list -
         full duplex, the hard case;
  delay  U is the reader: it is connected to the node of S, S sends the list on that link (as a box would), relay
         delay and TXD 50; real the same without delay (counter-check).
Expected: the rows a reader sees, as over the hub (test_boxmail_forms_tw). The findings 213-M5-1/-2 are there.

Invented calls MD<n>xxx; S and U only on 127.0.0.1 (harness). Nothing of the core is changed. """
import binascii
import json
import os
import time
import unittest

from cli_states_harness import BOX_CALL, NODE_CALL, OP_PROMPT_MAIL, PROMPT, T, PairCase, form_classes

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'boxmail_lists', 'forms.json')
with open(FIX, encoding='ascii') as _fh:
    FORMS = json.load(_fh)['forms']
FIELDS = ('to', 'at', 'frm', 'date', 'title', 'size')
WAIT = T + 10


# ---------------------------------------------------------------------- hooks (run inside S or U)
def _conn(core, own: str, dest: str):
    for c in core.connection_manager.get_all_connections().values():
        if str(c.my_call_str).upper().split('-')[0] == own and str(c.to_call_str).upper().split('-')[0] == dest:
            return c
    return None


def hook_dial(core, own: str, dest: str, udp: int):
    res = core.connection_manager.new_outgoing_connection(dest_call=dest, own_call=own, via_calls=[], port_id=0,
                                                          axip_add=('127.0.0.1', int(udp)), exclusive=True)
    conn = res[0] if isinstance(res, tuple) else res
    return bool(conn)


def hook_push(core, own: str, dest: str, hexdata: str):
    conn = _conn(core, own, dest)
    if conn is None:
        return False
    conn.send_data(binascii.unhexlify(hexdata))
    return True


def hook_tx(core, own: str, dest: str, line: str):
    """ a line of the reader's operator to the box (the QSO TX path, as typed): the observer sees the command """
    conn = _conn(core, own, dest)
    if conn is None:
        return False
    data = line.encode('ascii') + b'\r'
    conn.send_data(data)
    conn._send_gui_QSO_tx(data)
    return True


def hook_rows(core, own: str, box: str):
    from core.boxmail import hub
    h = hub.get_hub()
    if h is None:
        return None
    rows, _unstored = h.rows(own, box)
    return {str(nr): [r.get(f) for f in FIELDS] for nr, r in rows.items()}


def hook_link_up(core, own: str, dest: str):
    conn = _conn(core, own, dest)
    return bool(conn is not None and getattr(conn, 'l3_state_id', None) == 5)


def want(form: dict) -> dict:
    return {str(r['nr']): [r[f] for f in FIELDS] for r in form['rows']}


class _Reader:
    """ waits until the store of the reader holds want (or the time is up), returns what it holds """
    def rows_of(self, own: str, box: str, reader: str = 's') -> dict:
        agent = self.pair.s if reader == 's' else self.pair.u
        got = agent.cmd('hook', fn='test_boxmail_harness_tw:hook_rows', args=dict(own=own, box=box))
        if 'result' not in got:
            raise AssertionError('hook_rows: %s' % got)
        return got['result'] or {}

    def wait_rows(self, own: str, box: str, n: int, reader: str = 's', t: float = WAIT) -> dict:
        end = time.monotonic() + t
        got = {}
        while time.monotonic() < end:
            got = self.rows_of(own, box, reader)
            if len(got) >= n:
                time.sleep(0.5)                     # a late row twice would show now
                return self.rows_of(own, box, reader)
            time.sleep(0.2)
        return got


# ====================================================================== M4 the PoPT box for real
class _PoptBox(_Reader, PairCase):
    USERS = {'MD1HBU': {'op': 20}, 'MD1HBN': {'op': 20}, 'MD1HBA': {'op': 20}}
    N = 25

    def _list(self, user: str, node: bool = False, abort: bool = False) -> dict:
        self.pair.mails(to=user, n=self.N, lines=2, subject='HB213 mail')
        sess = self.pair.via_node(user) if node else self.pair.connect(user, BOX_CALL)
        self.addCleanup(sess.disc)
        sess.send('LM')
        for _page in range(5):
            text = sess.expect(r'(?:%s|%s)' % (OP_PROMPT_MAIL, r'\(A\)=[^\r]*-->' + '|' + PROMPT[BOX_CALL]),
                               t=WAIT)
            if '-->' not in text[-40:]:
                break
            if abort:
                sess.send('A')
                sess.expect(PROMPT[BOX_CALL], t=WAIT)
                break
            sess.send('')
        return self.wait_rows(user, BOX_CALL, 20 if abort else self.N, reader='u')

    def test_every_page_once(self):
        got = self._list('MD1HBU')
        self.assertEqual(len(got), self.N, sorted(got))
        self.assertEqual(sorted(r[4] for r in got.values()), sorted('HB213 mail %d' % i for i in range(self.N)))
        self.assertEqual({r[2] for r in got.values()}, {'MD3TSE'})

    def test_over_the_node(self):
        got = self._list('MD1HBN', node=True)
        self.assertEqual(len(got), self.N, sorted(got))

    def test_abort_at_the_page_stop(self):
        got = self._list('MD1HBA', abort=True)
        self.assertGreater(len(got), 0)
        self.assertLess(len(got), self.N)
        self.assertTrue({r[4] for r in got.values()} <= {'HB213 mail %d' % i for i in range(self.N)})


globals().update(form_classes(_PoptBox, forms=('real', 'delay')))


# ====================================================================== M5 other boxes, mock-up: S reads
class _ForeignMock(_Reader, PairCase):
    # the boxes of the fixtures: as users S knows the AXIP address of (the mock-up's port)
    USERS = {FORMS[n]['box']: {} for n in ('popt', 'fbb', 'openbcm')}

    def _read(self, name: str):
        form = FORMS[name]
        box = form['box']
        lk = self.pair.mock.link(box, NODE_CALL, ('127.0.0.1', self.pair.s_udp), paclen=60)
        self.assertTrue(self.pair.hook('test_boxmail_harness_tw:hook_dial', own=NODE_CALL, dest=box,
                                       udp=self.pair.mock.port))
        end = time.monotonic() + WAIT
        while lk.state != 'up' and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(lk.state, 'up')
        self.assertTrue(self.pair.hook('test_boxmail_harness_tw:hook_tx', own=NODE_CALL, dest=box, line=form['cmd']))
        lk.send(('\r'.join(form['lines']) + '\r' + form['prompt']).encode('ascii'))
        got = self.wait_rows(NODE_CALL, box, len(form['rows']))
        lk.disc(t=T)
        return got

    def test_popt(self):
        self.assertEqual(self._read('popt'), want(FORMS['popt']))

    def test_fbb(self):
        self.assertEqual(self._read('fbb'), want(FORMS['fbb']))

    def test_openbcm(self):
        self.assertEqual(self._read('openbcm'), want(FORMS['openbcm']))


globals().update(form_classes(_ForeignMock, forms=('mock',)))


# ====================================================================== M5 other boxes, real/delay: U reads
def cfg_paclen_60(cfg):
    """ setup hook of S: PacLen 60 on its port (the list comes in frames of 60) """
    from cfg.popt_config import POPT_CFG
    pc = dict(POPT_CFG.get_port_CFGs()[0])
    pc.update(parm_PacLen=60)
    assert POPT_CFG.set_port_CFG_fm_id(0, pc)


class _ForeignLink(_Reader, PairCase):
    USERS = {'MD1HFP': {}, 'MD1HFF': {}, 'MD1HFB': {}}
    S_CFG = {'hook': 'test_boxmail_harness_tw:cfg_paclen_60'}

    def _read(self, user: str, name: str):
        form = FORMS[name]
        sess = self.pair.connect(user, NODE_CALL)
        self.addCleanup(sess.disc)
        data = ('\r'.join(form['lines']) + '\r' + form['prompt']).encode('ascii')
        self.assertTrue(self.pair.hook('test_boxmail_harness_tw:hook_push', own=NODE_CALL, dest=user,
                                       hexdata=binascii.hexlify(data).decode()))
        sess.expect(form['prompt'].replace('(', r'\(').replace(')', r'\)'), t=WAIT)
        return self.wait_rows(user, NODE_CALL, len(form['rows']), reader='u')

    def test_popt(self):
        self.assertEqual(self._read('MD1HFP', 'popt'), want(FORMS['popt']))

    def test_fbb(self):
        self.assertEqual(self._read('MD1HFF', 'fbb'), want(FORMS['fbb']))

    def test_openbcm(self):
        self.assertEqual(self._read('MD1HFB', 'openbcm'), want(FORMS['openbcm']))


globals().update(form_classes(_ForeignLink, forms=('real', 'delay')))


if __name__ == '__main__':
    unittest.main()

""" TESTWACHE-213 M1 + M2: box mail lists over the core's hub as the RX/TX path feeds it (boxmail_tap per frame, then
the core tick), no harness, no Tk.

M1 frames and charset: a list cut into frames as with PacLen 60 and 80, line ends CR / CRLF / LF, a CRLF right over
a frame border (V3), a UTF-8 umlaut right over a frame border (V2), lists with cp437 and latin-1 umlauts at the
station's Encoding. Expected: the store holds the same entries as with one frame, titles exact, nothing twice,
nothing lost. Maßstab: handbook "Seitenleiste: Box-Mails" (PoPT remembers the lists a box sends; PoPT lists with
page stop "kommen vollständig an"); line ends and charset: VORSCHLAG (no text in the handbook).

M2 disconnect and abort: the link ends in the middle of the list the way the core sees it (no call into the hub:
observer.close is never called, V4), then a new connection on the same channel sends text; 'A' at the page stop of
a PoPT box; the page stop of another box without '> : ?' at its end (V5). Maßstab: handbook (lists remembered, page
stop of a PoPT box) and doc/specs/cli_sidestop.md ('A' drops the rest); other boxes' page stops: VORSCHLAG.

Invented lists, calls MD<n>xxx only, temporary folders. """
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace as NS

from core.boxmail import hub as hub_mod
from core.boxmail.formats import FORMATS, parse_loose
from core.boxmail.store import BoxMailStore
from test_boxmail_core import RULE, TestRealBoxPages, popt_row

OWN, BOX, BOX2 = 'MD1USR', 'MD1BBS', 'MD2BBS'
HEADER = 'Msg#  TSLD Byte   To    @ BBS   From   Dat./Time Head'
POPT = FORMATS['popt']
PROMPT = '(12:00:00) MD1BBS>'

ROWS = [(301, 'PN', 1530, 'MD1USR', 'MD1BBS', 'MD2ABC', '1229/2315', 'Antenna for 2m portable'),
        (302, 'B', 240, 'ALL', 'DEU', 'MD3XYZ', '1229/0805', 'Meeting on Saturday at the club'),
        (303, 'B', 7120, 'ALL', 'EU', 'MD4QRP', '1230/1101', 'Contest results of the winter run'),
        (304, 'P', 88, 'MD1USR', 'MD1BBS', 'MD5DX', '1230/1230', 'Re: your question about the TNC'),
        (305, 'B', 4004, 'TECH', 'DEU', 'MD2ABC', '1230/1500', 'Firmware update for the node'),
        (306, 'B', 512, 'ALL', 'DEU', 'MD6NEW', '1231/0001', 'Happy new year to all'),
        (307, 'PN', 61, 'MD1USR', 'MD1BBS', 'MD3XYZ', '1231/0815', 'Short one'),
        (308, 'B', 99999, 'SAT', 'WW', 'MD7SAT', '1231/0900', 'Keplerian elements of the week')]
ROWS_UML = [(311, 'B', 1200, 'ALL', 'DEU', 'MD2ABC', '1230/1000', 'Grüße aus Köln'),
            (312, 'PN', 300, 'MD1USR', 'MD1BBS', 'MD3XYZ', '1230/1100', 'Übung für Ärger mit Öl'),
            (313, 'B', 77, 'ALL', 'DEU', 'MD4QRP', '1230/1200', 'Straße, Maß und Fuß'),
            (314, 'B', 5000, 'TECH', 'EU', 'MD5DX', '1230/1300', 'Läuft: Dämpfung über Kabel'),
            (315, 'P', 12, 'MD1USR', 'MD1BBS', 'MD6NEW', '1230/1400', 'Hallo Jürgen, schön!')]


def popt_text(rows, eol='\r') -> str:
    """ the LM output of a PoPT box (cliBOX f-string) with the given line end, then the box prompt """
    lines = ['', HEADER, RULE] + [popt_row(*r) for r in rows] + ['']
    return eol.join(lines) + eol + PROMPT


def frames(data: bytes, paclen: int) -> list:
    return [data[i:i + paclen] for i in range(0, len(data), paclen)]


def frames_cut(data: bytes, cut: int, paclen: int) -> list:
    """ frames of paclen with one frame border exactly at byte cut """
    return frames(data[:cut], paclen) + frames(data[cut:], paclen)


def want_popt(rows) -> dict:
    out = {}
    for r in rows:
        p = POPT.parse_row(popt_row(*r))
        out[p.nr] = (p.flag, p.size, p.to, p.at, p.frm, p.date, p.title, False)
    return out


def view(rows: dict) -> dict:
    """ the store's rows as (flag, size, to, at, frm, date, title, has raw) """
    return {nr: (r.get('flag'), r.get('size'), r.get('to'), r.get('at'), r.get('frm'), r.get('date'),
                 r.get('title'), 'raw' in r) for nr, r in rows.items()}


class _Hub(unittest.TestCase):
    maxDiff = None
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='tw213_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.hub = hub_mod.BoxMailHub(enabled=lambda: True, clock=lambda: 100.0, publish=lambda kind, **f: 0,
                                      store_for=lambda own: BoxMailStore(os.path.join(self.dir, own),
                                                                         clock=lambda: 1000.0))
        hub_mod.attach(None, self.hub)
        self.addCleanup(hub_mod.detach)

    @staticmethod
    def conn(enc='CP437', ch=1, box=BOX):
        return NS(my_call_str=OWN, to_call_str=box, ch_index=ch, user_db_ent=NS(Encoding=enc),
                  is_incoming_conn=False)

    def send(self, conn, kind, chunks):
        """ the RX/TX path: one tap per frame; the core tick after each frame (worst case: every frame alone) """
        for c in chunks:
            hub_mod.boxmail_tap(conn, kind, c)
            self.hub.tick()

    def rows(self, box=BOX) -> dict:
        return view(self.hub.rows(OWN, box)[0])


# ====================================================================== M1 frames and charset
class TestFramesPopt(_Hub):
    """ M1: PoPT list, CR (as cliBOX sends), cut like PacLen 60 / 80 """

    def test_one_frame_is_the_reference(self):
        self.send(self.conn(), 'RX', [popt_text(ROWS).encode('CP437')])
        self.assertEqual(self.rows(), want_popt(ROWS))

    def test_paclen_60(self):
        self.send(self.conn(), 'RX', frames(popt_text(ROWS).encode('CP437'), 60))
        self.assertEqual(self.rows(), want_popt(ROWS))

    def test_paclen_80(self):
        self.send(self.conn(), 'RX', frames(popt_text(ROWS).encode('CP437'), 80))
        self.assertEqual(self.rows(), want_popt(ROWS))

    def test_paclen_60_one_tick_for_all(self):
        """ many frames in the queue, one core tick (busy link) """
        for c in frames(popt_text(ROWS).encode('CP437'), 60):
            hub_mod.boxmail_tap(self.conn(), 'RX', c)
        self.hub.tick()
        self.assertEqual(self.rows(), want_popt(ROWS))

    def test_list_twice_nothing_double(self):
        data = popt_text(ROWS).encode('CP437')
        self.send(self.conn(), 'RX', frames(data, 60) + frames(data, 80))
        self.assertEqual(self.rows(), want_popt(ROWS))


class TestFramesLineEnds(_Hub):
    """ M1: line ends LF and CRLF (another box, a telnet or a node in between); VORSCHLAG: same entries as CR """

    def test_lf_paclen_60_80(self):
        for paclen in (60, 80):
            with self.subTest(paclen=paclen):
                self.setUp()
                self.send(self.conn(), 'RX', frames(popt_text(ROWS, '\n').encode('CP437'), paclen))
                self.assertEqual(self.rows(), want_popt(ROWS))

    def test_crlf_one_frame(self):
        self.send(self.conn(), 'RX', [popt_text(ROWS, '\r\n').encode('CP437')])
        self.assertEqual(self.rows(), want_popt(ROWS))

    def test_crlf_paclen_60_80_no_border_in_crlf(self):
        """ PacLen 60 / 80 where no frame border falls between CR and LF (checked) """
        data = popt_text(ROWS, '\r\n').encode('CP437')
        for paclen in (60, 80):
            chunks = frames(data, paclen)
            if any(c.endswith(b'\r') for c in chunks[:-1]):
                continue                    # that cut is the V3 case below
            with self.subTest(paclen=paclen):
                self.setUp()
                self.send(self.conn(), 'RX', chunks)
                self.assertEqual(self.rows(), want_popt(ROWS))

    def _crlf_cut_after_row(self, k: int, paclen: int):
        data = popt_text(ROWS, '\r\n').encode('CP437')
        row_end = data.index(popt_row(*ROWS[k]).encode('CP437')) + len(popt_row(*ROWS[k]))
        self.assertEqual(data[row_end:row_end + 2], b'\r\n')
        self.send(self.conn(), 'RX', frames_cut(data, row_end + 1, paclen))   # CR ends a frame, LF starts the next
        self.assertEqual(self.rows(), want_popt(ROWS))

    @unittest.expectedFailure     # GCV-57 (F213-1): CRLF over a frame border ends the PoPT block
    def test_crlf_over_frame_border_paclen_60(self):
        """ V3: CR as last byte of a frame, LF as first of the next, after the 3rd row """
        self._crlf_cut_after_row(2, 60)

    @unittest.expectedFailure     # GCV-57 (F213-1): CRLF over a frame border ends the PoPT block
    def test_crlf_over_frame_border_paclen_80(self):
        """ V3: as above after the 6th row (only 2 rows follow: a block of the tolerant parser would be dropped) """
        self._crlf_cut_after_row(5, 80)


class TestFramesCharset(_Hub):
    """ M1: umlauts in the titles, decoded with the Encoding of the station's user DB entry """

    def _list(self, enc: str, paclen: int, eol='\r'):
        data = popt_text(ROWS_UML, eol).encode({'LATIN_1': 'latin-1'}.get(enc, enc))
        chunks = frames(data, paclen) if paclen else [data]
        self.send(self.conn(enc), 'RX', chunks)
        got = self.rows()
        self.assertEqual(got, want_popt(ROWS_UML))
        self.assertEqual([got[r[0]][6] for r in ROWS_UML], [r[7] for r in ROWS_UML])    # titles char exact

    def test_cp437_one_frame(self):
        self._list('CP437', 0)

    def test_cp437_paclen_60(self):
        self._list('CP437', 60)

    def test_cp437_paclen_80(self):
        self._list('CP437', 80)

    def test_latin1_one_frame(self):
        self._list('LATIN_1', 0)

    def test_latin1_paclen_60_crlf(self):
        self._list('LATIN_1', 60, '\n')

    def test_latin1_paclen_80(self):
        self._list('LATIN_1', 80)

    def test_utf8_one_frame(self):
        self._list('UTF-8', 0)

    def _utf8_cut_in(self, ch: str, which: int, paclen: int):
        data = popt_text(ROWS_UML).encode('UTF-8')
        pos, at = -1, 0
        for _ in range(which):
            pos = data.index(ch.encode('UTF-8'), at)
            at = pos + 1
        self.send(self.conn('UTF-8'), 'RX', frames_cut(data, pos + 1, paclen))    # inside the 2-byte char
        got = self.rows()
        self.assertEqual([got.get(r[0], (None,) * 7)[6] for r in ROWS_UML], [r[7] for r in ROWS_UML])
        self.assertEqual(got, want_popt(ROWS_UML))

    @unittest.expectedFailure     # GCV-58 (F213-2): each frame decoded alone, errors=ignore
    def test_utf8_umlaut_over_frame_border_paclen_60(self):
        """ V2: the 'ü' of 'Grüße' split over two frames """
        self._utf8_cut_in('ü', 1, 60)

    @unittest.expectedFailure     # GCV-58 (F213-2): each frame decoded alone, errors=ignore
    def test_utf8_umlaut_over_frame_border_paclen_80(self):
        """ V2: the 'Ö' of 'Öl' split over two frames """
        self._utf8_cut_in('Ö', 1, 80)


# ====================================================================== M2 disconnect and abort
class TestDisconnect(_Hub):
    """ M2 (V4): the link ends in the middle of the list. The core calls nothing on the hub then (observer.close is
    never called): the next text on the channel is all the observer gets. Expected: the full rows seen are stored,
    no half row, and nothing of the old link stands in front of the new link's text. """

    def _cut_list(self, conn, enc='CP437'):
        """ the list up to the middle of the title of row 5 (304 is the last complete row) """
        text = popt_text(ROWS)
        cut = text.index(popt_row(*ROWS[4])) + len(popt_row(*ROWS[4])) - 6
        self.assertIn('node', text[cut - 4:cut + 6])
        self.send(conn, 'RX', frames(text[:cut].encode(enc), 60))

    @unittest.expectedFailure     # GCV-59 a (F213-3): the hub never calls observer.close
    def test_rows_seen_are_stored_after_disconnect(self):
        """ the link is gone, nothing more on the channel, core ticks go on: the 4 full rows are in the store """
        self._cut_list(self.conn())
        for _ in range(3):
            self.hub.tick()
        self.assertEqual(self.rows(), want_popt(ROWS[:4]))

    @unittest.expectedFailure     # GCV-59 b (F213-3): the half row is glued to the new link text
    def test_new_link_same_box_text_first(self):
        """ new link to the same box on the same channel, its C text comes without a leading CR """
        self._cut_list(self.conn())
        self.send(self.conn(), 'RX', [b'Welcome to the MD1BBS mailbox\r' + PROMPT.encode()])
        self.assertEqual(self.rows(), want_popt(ROWS[:4]))

    def test_new_link_same_box_list_again(self):
        """ the new link lists again: every row exact, row 5 not cut and not glued to the new text """
        self._cut_list(self.conn())
        self.send(self.conn(), 'RX', frames(('Hello MD1USR\r' + popt_text(ROWS)).encode('CP437'), 80))
        self.assertEqual(self.rows(), want_popt(ROWS))

    def test_new_link_other_box_same_channel(self):
        self._cut_list(self.conn())
        self.send(self.conn(box=BOX2), 'RX', frames(('Hello MD1USR\r' + popt_text(ROWS[5:])).encode('CP437'), 60))
        self.assertEqual(self.rows(), want_popt(ROWS[:4]))
        self.assertEqual(self.rows(BOX2), want_popt(ROWS[5:]))


class TestPageStopAbort(_Hub):
    """ M2: 'A' at the page stop of a PoPT box (real cliBOX output, cli_sidestop 20; doc/specs/cli_sidestop.md:
    'A' drops the rest, prompt). Expected: exactly the rows of page 1, exact. """

    def test_abort_at_popt_page_stop(self):
        sent = TestRealBoxPages._box_output(30, 20)
        page1 = sent[0][1]
        self.assertIn(b'(A)=', page1)
        want = {}
        for line in page1.decode().replace('\r\n', '\r').split('\r'):
            p = POPT.parse_row(line)
            if p is not None:
                want[p.nr] = (p.flag, p.size, p.to, p.at, p.frm, p.date, p.title, False)
        self.assertGreater(len(want), 10)
        self.send(self.conn('UTF-8'), 'RX', frames(page1, 80))
        self.send(self.conn('UTF-8'), 'TX', [b'A\r'])
        self.send(self.conn('UTF-8'), 'RX', [b'\r' + PROMPT.encode()])
        self.assertEqual(self.rows(), want)

    def test_page_stop_paged_on_paclen_60(self):
        """ counter-check: Return at every stop, frames of 60: all 30 rows """
        sent = TestRealBoxPages._box_output(30, 20)
        for kind, data in sent:
            self.send(self.conn('UTF-8'), kind, frames(data, 60) if kind == 'RX' else [data])
        self.send(self.conn('UTF-8'), 'RX', [b'\r' + PROMPT.encode()])
        self.assertEqual(sorted(self.hub.rows(OWN, BOX)[0]), list(range(100, 130)))


# a list of another box (invented form, read by the tolerant parser): nr flag size to @at from date title
FOREIGN = [(4101 + i, 'B', 300 + 17 * i, 'ALL', 'EU', 'MD%dABC' % (2 + i % 6), '%d-Dec' % (20 + i), 'Topic number %d' % i)
           for i in range(10)]
MORE = '-- more, A=abort --'      # a page stop without '> : ?' at its end


def foreign_line(r) -> str:
    nr, flag, size, to, at, frm, date, title = r
    return f"{nr:<6}{flag:<4}{size:>6} {to:<6}@{at:<7}{frm:<7}{date} {title}"


def want_loose(rows) -> dict:
    out = {}
    for r in rows:
        p = parse_loose(foreign_line(r))
        out[p.nr] = (p.flag, p.size, p.to, p.at, p.frm, p.date, p.title, True)
    return out


class TestForeignPageStop(_Hub):
    """ M2 (V5): the page stop of another box ends without '> : ?'. VORSCHLAG (no Maßstab for other boxes): the
    rows of every page are stored as without a stop. """

    def _page(self, rows, lead='\r') -> bytes:
        return (lead + '\r'.join(foreign_line(r) for r in rows) + '\r' + MORE).encode('CP437')

    def test_reference_without_stop(self):
        text = '\r' + '\r'.join(foreign_line(r) for r in FOREIGN) + '\rMD1BBS>'
        self.send(self.conn(), 'RX', frames(text.encode('CP437'), 60))
        self.assertEqual(self.rows(), want_loose(FOREIGN))

    @unittest.expectedFailure     # GCV-60 a (F213-4): foreign page stop kept as rest, next row glued
    def test_next_page_starts_without_cr(self):
        """ Return at the stop; the box sends the next page at once (like the PoPT box did, GUI-97) """
        self.send(self.conn(), 'RX', frames(self._page(FOREIGN[:5]), 60))
        self.send(self.conn(), 'TX', [b'\r'])
        self.send(self.conn(), 'RX', frames(self._page(FOREIGN[5:], lead='')[:-len(MORE)] + b'MD1BBS>', 60))
        self.assertEqual(self.rows(), want_loose(FOREIGN))

    @unittest.expectedFailure     # GCV-60 b (F213-4): OPEN, question to the user - a short page after a foreign stop is a block of < 3 lines
    def test_short_last_page(self):
        """ the last page has 2 rows, after a CR: the rows of both pages, not only the first block.
        GCV-60 b: the behaviour is OPEN (question to the user): the handbook takes only blocks of 3 or more clear
        lines from unknown boxes; whether a short page after a page stop belongs to the block above is not decided """
        self.send(self.conn(), 'RX', frames(self._page(FOREIGN[:8]), 60))
        self.send(self.conn(), 'TX', [b'\r'])
        self.send(self.conn(), 'RX', frames(('\r' + '\r'.join(foreign_line(r) for r in FOREIGN[8:])
                                             + '\rMD1BBS>').encode('CP437'), 60))
        self.assertEqual(self.rows(), want_loose(FOREIGN))

    def test_abort_at_foreign_page_stop(self):
        self.send(self.conn(), 'RX', frames(self._page(FOREIGN[:5]), 60))
        self.send(self.conn(), 'TX', [b'A\r'])
        self.send(self.conn(), 'RX', [b'\rMD1BBS>'])
        self.assertEqual(self.rows(), want_loose(FOREIGN[:5]))


if __name__ == '__main__':
    unittest.main()

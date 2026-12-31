""" GCV-57/58/59/60 (TESTWACHE-213, KOORDINATION>BBS-310): box mail lists over the hub, frame by frame, beside the
Testwache tests (test_boxmail_frames_tw): the link end hook, the quiet-tick storing written once, the page stop
forms, the counter checks against the old ways. Invented lists, calls MD<n>xxx only, temporary folders. """
import unittest
from unittest import mock

from core.boxmail import hub as hub_mod
from core.boxmail import observer as obs_mod
from core.boxmail.formats import is_page_stop
from core.boxmail.observer import line_ends
from test_boxmail_frames_tw import (BOX, FOREIGN, MORE, OWN, PROMPT, ROWS, ROWS_UML, _Hub, foreign_line, frames,
                                    popt_text, want_loose, want_popt)


class TestLinkEnd(_Hub):
    def _cut(self, conn):
        text = popt_text(ROWS)
        cut = text.index('Firmware update for th') + len('Firmware update for th')
        self.send(conn, 'RX', frames(text[:cut].encode('CP437'), 60))

    def test_end_then_new_link_text_first(self):
        """ GCV-59 b with the end hook: nothing of the old link in front of the new link's text """
        self._cut(self.conn())
        hub_mod.boxmail_link_end(self.conn())
        self.send(self.conn(), 'RX', [b'Welcome to the MD1BBS mailbox\r' + PROMPT.encode()])
        self.assertEqual(self.rows(), want_popt(ROWS[:4]))

    def test_counter_check_without_the_end(self):
        """ without the hook the cut row takes the new link's text as its title (what GCV-59 b saw) """
        self._cut(self.conn())
        self.send(self.conn(), 'RX', [b'Welcome to the MD1BBS mailbox\r' + PROMPT.encode()])
        self.assertIn('Welcome', self.hub.rows(OWN, BOX)[0][305]['title'])

    def test_end_comes_after_the_last_frame(self):
        """ the end is queued behind the data: one tick for all, still every full row """
        text = popt_text(ROWS)
        cut = text.index('Firmware update for th') + len('Firmware update for th')
        conn = self.conn()
        for c in frames(text[:cut].encode('CP437'), 60):
            hub_mod.boxmail_tap(conn, 'RX', c)
        hub_mod.boxmail_link_end(conn)
        self.hub.tick()
        self.assertEqual(self.rows(), want_popt(ROWS[:4]))

    def test_end_x10_channels(self):
        for ch in range(1, 11):
            self._cut(self.conn(ch=ch))
        for ch in range(1, 11):
            hub_mod.boxmail_link_end(self.conn(ch=ch))
        self.hub.tick()
        self.assertEqual(self.rows(), want_popt(ROWS[:4]))
        self.assertEqual(self.hub._decoders, {})

    def test_end_while_off_or_not_attached(self):
        hub_mod.detach()
        hub_mod.boxmail_link_end(self.conn())              # nothing attached: nothing, no error
        hub_mod.attach(None, self.hub)
        self.hub.on = False
        hub_mod.boxmail_link_end(self.conn())
        self.assertEqual(len(self.hub._q), 0)

    def test_end_never_raises(self):
        hub_mod.boxmail_link_end(object())                 # no ch_index: logged, not raised


class TestQuietTick(_Hub):
    def test_written_once_per_block_state(self):
        """ GCV-59 a: the quiet tick stores the open block once, not every tick (SD cards, PRIO 164) """
        text = popt_text(ROWS)
        cut = text.index('Firmware update for th')
        self.send(self.conn(), 'RX', frames(text[:cut].encode('CP437'), 60))
        store = self.hub.store_for(OWN)
        with mock.patch.object(store, 'merge_rows', wraps=store.merge_rows) as merge:
            for _ in range(5):
                self.hub.tick()
        self.assertEqual(merge.call_count, 1)
        self.assertEqual(self.rows(), want_popt(ROWS[:4]))

    def test_no_store_while_text_comes(self):
        """ every tick with text: the block is not written before it ends or the channel is quiet """
        store = self.hub.store_for(OWN)
        with mock.patch.object(store, 'merge_rows', wraps=store.merge_rows) as merge:
            self.send(self.conn(), 'RX', frames(popt_text(ROWS).encode('CP437'), 60))
        self.assertEqual(merge.call_count, 1)               # once, at the prompt
        self.assertEqual(self.rows(), want_popt(ROWS))

    def test_counter_check_without_the_quiet_tick(self):
        text = popt_text(ROWS)
        cut = text.index('Firmware update for th')
        with mock.patch.object(obs_mod.BoxMailObserver, '_keep_open_block', lambda self, ch: None):
            self.send(self.conn(), 'RX', frames(text[:cut].encode('CP437'), 60))
            for _ in range(3):
                self.hub.tick()
        self.assertEqual(self.rows(), {})


class TestBorders(_Hub):
    def test_crlf_every_border_x10(self):
        """ GCV-57: a CRLF cut at each of 10 places in the list """
        data = popt_text(ROWS, eol='\r\n').encode('CP437')
        cuts = [i + 1 for i in range(len(data) - 1) if data[i:i + 2] == b'\r\n'][:10]
        for cut in cuts:
            with self.subTest(cut=cut):
                self.setUp()
                self.send(self.conn(), 'RX', [data[:cut], data[cut:]])
                self.assertEqual(self.rows(), want_popt(ROWS))

    def test_crcr_is_still_a_blank_line(self):
        """ counter check: CR, then CR in the next frame stays a blank line (the block ends there) """
        hub_mod.boxmail_tap(self.conn(), 'RX', ('\r' + popt_text(ROWS[:4])[:-len(PROMPT)]).encode('CP437'))
        self.hub.tick()
        ob = self.hub.observer._chans[1]
        self.assertEqual(ob.cr_end, '\r')
        hub_mod.boxmail_tap(self.conn(), 'RX', b'\r' + PROMPT.encode())
        self.hub.tick()
        self.assertEqual(self.rows(), want_popt(ROWS[:4]))

    def test_utf8_every_border_of_every_umlaut(self):
        """ GCV-58: each 2-byte umlaut cut in its middle """
        data = popt_text(ROWS_UML).encode('UTF-8')
        cuts = [i + 1 for i in range(len(data)) if data[i] in (0xc3,)]
        self.assertGreater(len(cuts), 10)
        for cut in cuts:
            with self.subTest(cut=cut):
                self.setUp()
                self.send(self.conn('UTF-8'), 'RX', [data[:cut], data[cut:]])
                self.assertEqual(self.rows(), want_popt(ROWS_UML))

    def test_counter_check_per_frame_decoding(self):
        data = popt_text(ROWS_UML).encode('UTF-8')
        cut = data.index('Grüße'.encode()) + 3                # in the middle of the ü
        with mock.patch.object(hub_mod.BoxMailHub, '_decode', lambda self, key, who, rx, raw:
                               raw.decode(who[2], 'ignore')):
            self.send(self.conn('UTF-8'), 'RX', [data[:cut], data[cut:]])
        self.assertNotEqual(self.rows(), want_popt(ROWS_UML))

    def test_new_encoding_new_decoder(self):
        data = 'Grüße'.encode('UTF-8')
        hub_mod.boxmail_tap(self.conn('UTF-8'), 'RX', data[:3])      # a half ü waits in the decoder
        self.hub.tick()
        hub_mod.boxmail_tap(self.conn('CP437'), 'RX', b'x\r')         # another encoding: fresh decoder
        self.hub.tick()
        self.assertEqual(list(self.hub._decoders[1][0]), [OWN, BOX, 'CP437'])


class TestLineEndRule(unittest.TestCase):
    """ KOORDINATION>BBS-311: CR, LF, CRLF, LFCR = one line end; doubled = a blank line; also over a border """
    def test_rule(self):
        for raw, want in (('a\rb', 'a\rb'), ('a\nb', 'a\rb'), ('a\r\nb', 'a\rb'), ('a\n\rb', 'a\rb'),
                          ('a\r\rb', 'a\r\rb'), ('a\n\nb', 'a\r\rb'), ('a\r\n\r\nb', 'a\r\rb'),
                          ('a\n\r\n\rb', 'a\r\rb'), ('a\r\n\rb', 'a\r\rb'), ('a\r\n\nb', 'a\r\rb')):
            with self.subTest(raw=raw):
                self.assertEqual(line_ends(raw)[0], want)

    def test_over_the_border(self):
        for first, second, blank in (('a\r', '\nb', False), ('a\n', '\rb', False), ('a\r', '\rb', True),
                                     ('a\n', '\nb', True), ('a\r\n', '\nb', True), ('a\r\n', '\rb', True)):
            with self.subTest(first=first, second=second):
                one, open_end = line_ends(first)
                two, _ = line_ends(second, open_end)
                self.assertEqual(one + two, 'a\r\rb' if blank else 'a\rb')

    def test_lists_with_each_line_end_over_every_border(self):
        for eol in ('\r', '\n', '\r\n', '\n\r'):
            data = popt_text(ROWS, eol=eol).encode('CP437')
            for paclen in (7, 60, 80):
                with self.subTest(eol=eol, paclen=paclen):
                    t = _Hub('setUp')
                    t.setUp()
                    try:
                        t.send(t.conn(), 'RX', frames(data, paclen))
                        self.assertEqual(t.rows(), want_popt(ROWS))
                    finally:
                        t.doCleanups()


class TestPageStops(_Hub):
    def test_forms(self):
        for line in (MORE, 'ENTER=continue, A=Abort -->', ' # (A)=Cancel, (R)=Read, (Return)=continue -->',
                     ' # (A)=Abbruch, (O)=weiter ohne Stop, (Return)=weiter -->', '--more-- A=abort'):
            with self.subTest(line=line):
                self.assertEqual(is_page_stop(line), line != '--more-- A=abort')
        for line in ('', PROMPT, '(12:00) MD1BBS>', foreign_line(FOREIGN[0]), 'Topic about A=B and more',
                     'x' * 130 + ' A=abort -->'):
            with self.subTest(line=line):
                self.assertFalse(is_page_stop(line))

    def test_fbb_form_pages_on(self):
        """ the FBB form (its language file): the last page after Return belongs to the list """
        stop = 'ENTER=continue, A=Abort -->'
        self.send(self.conn(), 'RX', frames(('\r' + '\r'.join(foreign_line(r) for r in FOREIGN[:8]) + '\r' + stop)
                                            .encode('CP437'), 60))
        self.send(self.conn(), 'TX', [b'\r'])
        self.send(self.conn(), 'RX', frames(('\r' + '\r'.join(foreign_line(r) for r in FOREIGN[8:]) + '\rMD1BBS>')
                                            .encode('CP437'), 60))
        self.assertEqual(self.rows(), want_loose(FOREIGN))

    def test_o_at_the_stop_goes_on(self):
        self.send(self.conn(), 'RX', frames(('\r' + '\r'.join(foreign_line(r) for r in FOREIGN[:8]) + '\r' + MORE)
                                            .encode('CP437'), 60))
        self.send(self.conn(), 'TX', [b'O\r'])
        self.send(self.conn(), 'RX', [('\r'.join(foreign_line(r) for r in FOREIGN[8:]) + '\rMD1BBS>')
                                      .encode('CP437')])
        self.assertEqual(self.rows(), want_loose(FOREIGN))

    def test_a_command_at_the_stop_ends_the_list(self):
        """ counter check: another command at the stop ends the block, the next text is no part of it """
        self.send(self.conn(), 'RX', frames(('\r' + '\r'.join(foreign_line(r) for r in FOREIGN[:8]) + '\r' + MORE)
                                            .encode('CP437'), 60))
        self.send(self.conn(), 'TX', [b'L\r'])
        self.send(self.conn(), 'RX', [('\r'.join(foreign_line(r) for r in FOREIGN[8:]) + '\rMD1BBS>')
                                      .encode('CP437')])
        self.assertEqual(self.rows(), want_loose(FOREIGN[:8]))

    def test_counter_check_stop_not_known(self):
        with mock.patch.object(obs_mod, 'is_page_stop', lambda line: False):
            self.send(self.conn(), 'RX', frames(('\r' + '\r'.join(foreign_line(r) for r in FOREIGN[:8]) + '\r'
                                                 + MORE).encode('CP437'), 60))
            self.send(self.conn(), 'TX', [b'\r'])
            self.send(self.conn(), 'RX', frames(('\r' + '\r'.join(foreign_line(r) for r in FOREIGN[8:])
                                                 + '\rMD1BBS>').encode('CP437'), 60))
        self.assertEqual(self.rows(), want_loose(FOREIGN[:8]))       # what GCV-60 b saw


class TestCoreCallsTheEnd(unittest.TestCase):
    """ GCV-59 b (KOORDINATION, 31.12.): the end of an AX.25 link (end_connection) and of a NET/ROM L4 session
        (on_netrom_disconnect) each call boxmail_link_end once - one line each, no other logic there """
    def test_ax25_end_connection(self):
        from ax25.ax25_l3 import ax25Connection as mod
        conn = mock.MagicMock()
        with mock.patch.object(mod, 'boxmail_link_end') as end, mock.patch.object(mod, 'ft_link_end'):
            mod.AX25Conn.end_connection(conn)
        end.assert_called_once_with(conn)

    def test_l4_on_netrom_disconnect(self):
        from ax25.ax25_netrom import l4_session as mod
        sess = mock.MagicMock(_disconnected=False, cli_uplink=False, l2_uplink=False)
        sess._popt_handler.connection_manager = None
        with mock.patch.object(mod, 'boxmail_link_end') as end:
            mod.NetRomL4Session.on_netrom_disconnect(sess, 'disc')
            mod.NetRomL4Session.on_netrom_disconnect(mock.MagicMock(_disconnected=True), 'disc')   # once only
        end.assert_called_once_with(sess)

    def test_the_real_hub_through_end_connection(self):
        """ the cut list, then the AX.25 end path: nothing of the old link in front of the next text """
        t = _Hub('setUp')
        t.setUp()
        try:
            conn = t.conn()
            text = popt_text(ROWS)
            cut = text.index('Firmware update for th') + len('Firmware update for th')
            t.send(conn, 'RX', frames(text[:cut].encode('CP437'), 60))
            from ax25.ax25_l3 import ax25Connection as mod
            fake = mock.MagicMock(ch_index=conn.ch_index)
            with mock.patch.object(mod, 'ft_link_end'):
                mod.AX25Conn.end_connection(fake)
            t.send(t.conn(), 'RX', [b'Welcome to the MD1BBS mailbox\r' + PROMPT.encode()])
            self.assertEqual(t.rows(), want_popt(ROWS[:4]))
        finally:
            t.doCleanups()


if __name__ == '__main__':
    unittest.main()

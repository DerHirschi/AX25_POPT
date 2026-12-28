"""
PRIO 113 (R75): converse detection per connection (cli/conv_detect.py), sketch
DEV-TNC/berichte/SKIZZE_P113_CONVERSE_ERKENNEN.md section 6. The frames of the PoPT node are rebuilt from the
structure of an anonymised live capture (AXIP, 27./28.12.): calls MD<n>X.., free text invented. The other hosts are
synthetic (marked), after the conversd texts of the host descriptions and of our own converse server.
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from cfg.constant import CLI_TYP_CONVERSE
from cli import conv_detect as cd
from cli.conv_detect_const import CONV_DETECTED, CONV_HERE, CONV_OFF, LINE_MAX, MAYBE_S

NODE = 'MD0XAA'
GREET = b'Hello from the node\r\rWelcome to MD0XAA\rType ? for help\r\rHave a nice day\r\r\rMD0XAA (01:12:36)>'
ENTER_1 = (b'\r*** Looking up Converse-Mode\rconversd @ MD0XAA PoPT-Converse 1.0 - Type /HELP for help.\r'
           b'*** ( 1:12) You are now talking to channel 0. There are 3 users.\r'
           b'*** current Topic by: MD5XAE (  9:40):\rsome topic text here')
ENTER_2 = b' and more\r*** Please set your personal text. ( /H PERS )\r'
ENTER_3 = b'<MD5XAE>: hello all\r<MD6XAF>: hi\r'
RECONNECT = b'ok\r\r*** Reconnected to MD7XAG\r\rMD0XAA (03:40:54)>'
FAILURE = b'Hello from the node\r\rMD0XAA (05:40:48)>\r*** Failure with MD7XAG\r\rMD0XAA (05:40:48)>'


def feed(det, *frames, now=1000.0, step=1.0, **kw):
    kw.setdefault('calls', [NODE])
    for i, frame in enumerate(frames):
        det.feed_rx(frame, now + i * step, **kw)
    return det


class Capture(unittest.TestCase):
    """ test plan 1-2: the sequence of the PoPT node and its false alarms """

    def test_greeting_then_converse(self):
        det = feed(cd.ConvDetect(), GREET)
        self.assertEqual(det.state, cd.OFF)
        self.assertTrue(det.feed_rx(ENTER_1, 1001.0, calls=[NODE]))     # E1: changed
        self.assertEqual(det.state, cd.CONV)
        for frame in (ENTER_2, ENTER_3, b'*** ( 1:28) a time line\r', b'*** ( 3:26) MD8XAH joined channel 0\r'):
            self.assertFalse(det.feed_rx(frame, 1002.0, calls=[NODE]))
            self.assertEqual(det.state, cd.CONV)

    def test_node_messages_are_no_converse(self):
        det = cd.ConvDetect()
        for i in range(4):
            feed(det, GREET, RECONNECT, FAILURE, now=1000.0 + i * 1800)
            self.assertEqual(det.state, cd.OFF)


class EntryAndExit(unittest.TestCase):
    """ test plan 3-7 """

    def test_entry_split_over_frames(self):
        det = feed(cd.ConvDetect(), GREET, b'\r*** Looking up Conv', b'erse-Mode\r')
        self.assertEqual(det.state, cd.CONV)

    def test_exit_terminated(self):
        det = feed(cd.ConvDetect(), GREET, ENTER_1)
        self.assertTrue(det.feed_rx(b'\r*** time connected: 0:05\r*** Converse session terminated.\r\r', 1010.0))
        self.assertEqual(det.state, cd.OFF)

    def test_exit_prompt(self):
        """ the node prompt again: with or without our /q before it """
        for quit_first in (True, False):
            with self.subTest(quit_first=quit_first):
                det = feed(cd.ConvDetect(), GREET, ENTER_1, ENTER_2)
                if quit_first:
                    det.feed_tx(b'/q\r', 1010.0)
                self.assertTrue(det.feed_rx(b'\r\rMD0XAA (01:20:00)>', 1011.0, calls=[NODE]))
                self.assertEqual(det.state, cd.OFF)

    def test_learned_prompt_shape(self):
        """ a prompt without a call of the connection counts when it has the shape seen before """
        det = feed(cd.ConvDetect(), b'\rNODE-A (01:00:00)>', calls=['MD9XAZ'])
        self.assertEqual(det.state, cd.OFF)
        feed(det, ENTER_1, calls=['MD9XAZ'])
        self.assertEqual(det.state, cd.CONV)
        feed(det, b'\rNODE-A (02:13:14)>', calls=['MD9XAZ'])
        self.assertEqual(det.state, cd.OFF)

    def test_reset(self):
        det = feed(cd.ConvDetect(), ENTER_1)
        self.assertTrue(det.reset())
        self.assertEqual(det.state, cd.OFF)

    def test_silent_converse_stays(self):
        det = feed(cd.ConvDetect(), ENTER_1)
        det.feed_rx(b'<MD5XAE>: back after 3 hours\r', 1000.0 + 3 * 3600)
        self.assertEqual(det.state, cd.CONV)


class Maybe(unittest.TestCase):
    """ test plan 8-9 """

    def test_two_medium_lines(self):
        det = feed(cd.ConvDetect(), b'<MD5XAE>: hello\r')
        self.assertEqual(det.state, cd.MAYBE)
        self.assertFalse(det.shown())                                   # MAYBE is never shown
        self.assertTrue(det.feed_rx(b'<MD6XAF>: hi\r', 1050.0))
        self.assertEqual(det.state, cd.CONV)

    def test_medium_times_out(self):
        det = feed(cd.ConvDetect(), b'<MD5XAE>: hello\r')
        det.feed_rx(b'just text\r', 1000.0 + MAYBE_S + 1)
        self.assertEqual(det.state, cd.OFF)
        det.feed_rx(b'<MD6XAF>: hi\r', 1000.0 + MAYBE_S + 2)
        self.assertEqual(det.state, cd.MAYBE)                           # a new start, not CONV

    def test_prompt_between(self):
        det = feed(cd.ConvDetect(), b'<MD5XAE>: hello\r', b'\rMD0XAA (01:00:00)>', b'<MD6XAF>: hi\r')
        self.assertEqual(det.state, cd.MAYBE)

    def test_conv_command_helps(self):
        det = cd.ConvDetect()
        det.feed_tx(b'conv 5\r', 1000.0)
        feed(det, b'*** (13:05) MD5XAE@MD0XAA joined channel 5\r', now=1005.0)
        self.assertEqual(det.state, cd.CONV)

    def test_old_conv_command_no_help(self):
        det = cd.ConvDetect()
        det.feed_tx(b'convers\r', 1000.0)
        feed(det, b'<MD5XAE>: hello\r', now=1100.0)
        self.assertEqual(det.state, cd.MAYBE)

    def test_connect_command_is_no_conv(self):
        det = cd.ConvDetect()
        for line in (b'c MD1XAB\r', b'connect MD1XAB\r', b'conversation\r'):
            det.feed_tx(line, 1000.0)
        feed(det, b'<MD5XAE>: hello\r', now=1001.0)
        self.assertEqual(det.state, cd.MAYBE)


class FalseAlarms(unittest.TestCase):
    """ test plan 10-12 """

    def test_bbs_bulletin_quotes_a_converse(self):
        det = feed(cd.ConvDetect(), ENTER_1, ENTER_2, ENTER_3, is_bbs=True)
        self.assertFalse(det.shown())

    def test_bbs_with_our_conv(self):
        det = cd.ConvDetect()
        det.feed_tx(b'conv\r', 1000.0)
        feed(det, ENTER_1, is_bbs=True)
        self.assertEqual(det.state, cd.CONV)

    def test_quoted_lines(self):
        det = feed(cd.ConvDetect(), b'> *** Looking up Converse-Mode\r  *** Please set your personal text.\r'
                                    b'>*** current Topic by: MD5XAE\r')
        self.assertEqual(det.state, cd.OFF)

    def test_help_page_with_prompt(self):
        det = feed(cd.ConvDetect(), b'conversd @ MD0XAA PoPT-Converse - Type /HELP for help.\r\rMD0XAA (01:00:00)>')
        self.assertEqual(det.state, cd.OFF)

    def test_conversd_without_help_is_no_banner(self):
        det = feed(cd.ConvDetect(), b'conversd @ MD0XAA is a program\r')
        self.assertEqual(det.state, cd.OFF)

    def test_conv_station(self):
        det = cd.ConvDetect()
        self.assertTrue(det.set_conv_station())
        self.assertEqual(det.state, cd.CONV)


class OtherHosts(unittest.TestCase):
    """ test plan 13, synthetic: conversd greetings without '*** Looking up' (TNN/PingPong kind) """

    def test_conversd_greetings(self):
        for frame in (b'conversd @ MD0XAA PingPong-Release 3.14 - Type /HELP for help.\r',
                      b'*** You are now talking to channel 0. There are 7 users.\r',
                      b'*** (21:07) You are now talking to channel 4711. You\'re alone.\r',
                      b'*** (21:07) You created a new channel 9.\r',
                      b'*** Personal text and data set.\rHello, Hans\r'):
            with self.subTest(frame=frame):
                det = feed(cd.ConvDetect(), GREET, frame)
                self.assertEqual(det.state, cd.CONV)


class Robust(unittest.TestCase):
    """ test plan 14 """

    def test_long_lines_control_chars_encodings(self):
        det = cd.ConvDetect()
        det.feed_rx(b'x' * (LINE_MAX * 4), 1000.0)                      # no line end: dropped
        det.feed_rx(b'\r' + b'*' * (LINE_MAX + 5) + b'\r', 1001.0)
        det.feed_rx(b'\x00\x1b[0m\xc3\xa4\xe4\x9b\r', 1002.0)
        self.assertEqual(det.state, cd.OFF)
        det.feed_rx(b'\x1b*** Looking up Converse-Mode\n', 1003.0)      # ESC out, LF as a line end
        self.assertEqual(det.state, cd.CONV)

    def test_rest_is_capped(self):
        det = cd.ConvDetect()
        for _ in range(50):
            det.feed_rx(b'y' * 200, 1000.0)
        self.assertLessEqual(len(det._rest), LINE_MAX)


def conn(**kw):
    kw.setdefault('is_incoming_conn', False)
    kw.setdefault('to_call_str', NODE)
    kw.setdefault('cli_type', '')
    kw.setdefault('cli', SimpleNamespace(stat_identifier=None))
    events = []
    kw.setdefault('_popt_handler', SimpleNamespace(ui_events=SimpleNamespace(
        publish=lambda kind, **f: events.append((kind, f)))))
    obj = SimpleNamespace(**kw)
    return obj, events


class Tap(unittest.TestCase):
    """ test plan 15: conv_tap / conv_state, the connection side """

    def test_detected_and_event(self):
        c, events = conn()
        cd.conv_tap(c, 'RX', GREET, 1000.0)
        self.assertEqual(cd.conv_state(c), CONV_OFF)
        self.assertEqual(events, [])
        cd.conv_tap(c, 'RX', ENTER_1, 1001.0)
        self.assertEqual(cd.conv_state(c), CONV_DETECTED)
        self.assertEqual(events, [('channel_changed', {'what': 'buttons'})])
        cd.conv_tap(c, 'RX', ENTER_2, 1002.0)
        self.assertEqual(len(events), 1)                                # no change, no event
        cd.conv_tap(c, 'RX', b'\rMD0XAA (01:30:00)>', 1003.0)
        self.assertEqual(cd.conv_state(c), CONV_OFF)
        self.assertEqual(len(events), 2)

    def test_tx_conv_command(self):
        c, _ = conn()
        cd.conv_tap(c, 'TX', b'conv\r', 1000.0)
        cd.conv_tap(c, 'RX', b'<MD5XAE>: hello\r', 1001.0)
        self.assertEqual(cd.conv_state(c), CONV_DETECTED)

    def test_incoming_not_guessed(self):
        """ a station connected to us: its text is no node's converse (it could type the lines) """
        c, events = conn(is_incoming_conn=True)
        cd.conv_tap(c, 'RX', ENTER_1, 1000.0)
        self.assertEqual(cd.conv_state(c), CONV_OFF)
        self.assertNotIn('_conv_det', c.__dict__)
        self.assertEqual(events, [])

    def test_here_known(self):
        """ case B: the remote station in our converse (cli_type), told on the next text of the connection """
        c, events = conn(is_incoming_conn=True, cli_type=CLI_TYP_CONVERSE)
        self.assertEqual(cd.conv_state(c), CONV_HERE)
        cd.conv_tap(c, 'TX', b'\r*** Looking up Converse-Mode\r', 1000.0)
        self.assertEqual(events, [('channel_changed', {'what': 'buttons'})])
        c.cli_type = 'NODE'
        cd.conv_tap(c, 'TX', b'*** Converse session terminated.\r\r', 1001.0)
        self.assertEqual(cd.conv_state(c), CONV_OFF)
        self.assertEqual(len(events), 2)

    def test_bbs_and_conv_station_by_sid(self):
        c, _ = conn(cli=SimpleNamespace(stat_identifier=SimpleNamespace(typ='BBS')))
        cd.conv_tap(c, 'RX', ENTER_1, 1000.0)
        self.assertEqual(cd.conv_state(c), CONV_OFF)
        c2, _ = conn(cli=SimpleNamespace(stat_identifier=SimpleNamespace(typ='CONVERS')))
        cd.conv_tap(c2, 'RX', b'hello\r', 1000.0)
        self.assertEqual(cd.conv_state(c2), CONV_DETECTED)

    def test_never_raises(self):
        class Bad:
            is_incoming_conn = False

            @property
            def __dict__(self):
                raise RuntimeError('x')
        cd.conv_tap(Bad(), 'RX', ENTER_1)
        self.assertEqual(cd.conv_state(Bad()), CONV_OFF)

    def test_via_call_prompt(self):
        """ a prompt of the node in the path (digi/node call) ends the converse too """
        c, _ = conn(to_call_str='MD1XAB', via_calls=[NODE])
        cd.conv_tap(c, 'RX', ENTER_1, 1000.0)
        cd.conv_tap(c, 'RX', b'\r\rMD0XAA (01:30:00)>', 1001.0)
        self.assertEqual(cd.conv_state(c), CONV_OFF)


if __name__ == '__main__':
    unittest.main()

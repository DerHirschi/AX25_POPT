"""KOORDINATION R72 (user wish): the QSO state field of the status bar gets C (compression in use) and P (PRP
handshake done) on places 4 and 5; width 7, '-' when off or not known; a tooltip names every letter (11 languages).

  * qso_state_text on the core's own state row (chan_port.state_row), frozen as the remote GUI gets it (freeze)
  * C only while the link compresses (on / tx / rx), not while it asks, failed or is only set up
  * P from PRPremote.is_handshake, read only; a stub without it, a broken one or no PRP is '-'
  * the status frame shows it and has the tooltip
Tk-free but the last test (stand-in frame); calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import inspect
import unittest
from types import SimpleNamespace

from cfg.string_tab_qsomenu import STR_TABLE_QSOMENU as TAB
from core.ui_port import chan_port
from core.ui_port.plain import freeze, plain
from gui.guiMain.frames import guiMain_ConnStatusFrame as frame_mod
from gui.guiMain.frames.qso_state import WIDTH, qso_state_text


class Comp:
    def __init__(self, state):
        self._state = state

    def snapshot(self):
        return {'state': self._state, 'family': 'huf', 'peer_can': True, 'error': '', 'slow': False}


class Prp:
    def __init__(self, done):
        self.is_handshake = done


class BrokenPrp:
    @property
    def is_handshake(self):
        raise RuntimeError('gone')


def conn(sysop=False, holder=False, rnr=False, comp=None, prp=None):
    return SimpleNamespace(cli=SimpleNamespace(sysop_priv=sysop), link_holder_on=holder, is_RNR=rnr,
                           comp_link=Comp(comp) if comp else None, prp=prp, my_call_str='MD2ABC')


def text_of(c):
    return qso_state_text(freeze(plain(chan_port.state_row(c))))     # as the remote GUI holds it


class TestLetters(unittest.TestCase):
    def test_nothing(self):
        self.assertEqual(text_of(conn()), '-------')

    def test_all(self):
        self.assertEqual(text_of(conn(True, True, True, 'on', Prp(True))), 'SLRCP--')

    def test_places(self):
        self.assertEqual(text_of(conn(sysop=True)), 'S------')
        self.assertEqual(text_of(conn(holder=True)), '-L-----')
        self.assertEqual(text_of(conn(rnr=True)), '--R----')
        self.assertEqual(text_of(conn(comp='on')), '---C---')
        self.assertEqual(text_of(conn(prp=Prp(True))), '----P--')

    def test_compression_only_when_in_use(self):
        for state in ('on', 'tx', 'rx'):
            self.assertEqual(text_of(conn(comp=state))[3], 'C', state)
        for state in ('off', 'ask', 'err'):
            self.assertEqual(text_of(conn(comp=state))[3], '-', state)

    def test_prp_not_done_stub_broken(self):
        self.assertEqual(text_of(conn(prp=Prp(False)))[4], '-')
        self.assertEqual(text_of(conn(prp=Prp(1)))[4], '-')            # only True counts
        self.assertEqual(text_of(conn(prp=SimpleNamespace()))[4], '-')
        self.assertEqual(text_of(conn(prp=BrokenPrp()))[4], '-')

    def test_missing_fields_are_dashes(self):
        self.assertEqual(qso_state_text(freeze({})), '-' * WIDTH)
        self.assertEqual(qso_state_text(freeze({'rnr': True, 'comp': 'on'})), '--R----')
        self.assertEqual(qso_state_text(None), '-' * WIDTH)
        # a row off the wire is not trusted: only True counts, never a truthy other value
        self.assertEqual(qso_state_text(freeze({'sysop_priv': 1, 'link_holder': 'yes', 'rnr': [1],
                                                'comp': {'state': 'on'}, 'prp_handshake': 1})), '---C---')
        for row in ({'sysop_priv': True, 'link_holder': True, 'rnr': True, 'comp': {'state': 'on'},
                     'prp_handshake': True}, {}):
            self.assertEqual(len(qso_state_text(freeze(row))), WIDTH)

    def test_state_row_has_the_field(self):
        row = chan_port.state_row(conn(prp=Prp(True)))
        self.assertIs(row['prp_handshake'], True)
        self.assertIs(chan_port.state_row(conn())['prp_handshake'], False)


class TestFrameAndTip(unittest.TestCase):
    def test_frame_uses_it_and_has_the_tooltip(self):
        src = inspect.getsource(frame_mod)
        self.assertIn('status = qso_state_text(conn)', src)
        self.assertIn("Tooltip(self.status_label, lambda: get_strTab('qso_state_tip'", src)

    def test_tooltip_in_eleven_languages_names_every_letter(self):
        texts = TAB['qso_state_tip']
        self.assertEqual(len(texts), 11)
        for text in texts:
            for letter in ('S =', 'L =', 'R =', 'C =', 'P =', '- ='):
                self.assertIn(letter, text)
        self.assertEqual(len(set(texts)), 11)


if __name__ == '__main__':
    unittest.main()

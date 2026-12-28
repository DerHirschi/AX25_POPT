"""
P151-7 (Testwache, KOORDINATION>GUI-237): channel commands of the main window stay with their channel.
- chan.send / chan.disconnect go with uid / gen of the connection the 'channels' snapshot shows (DEV-Core P151
  refuses them once another connection holds the channel); other channel commands go without;
- a refusal of a command without ch_id lands in the channel shown when it was given, not the one shown when the
  answer comes (chan_refusal._show took channel_index at answer time);
- the side frame's undo of a shared check box (RNR, link holder, CLI remote) only while its channel is shown.
Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import chan_refusal, ui_access
from gui.guiMain.frames.guiMain_TabbedSideFrame import undo_on


class _Main:

    def __init__(self, ch=3):
        self.channel_index, self.lines = ch, []

    def sysMsg_to_qso(self, text, ch):
        self.lines.append((ch, text))


ROWS = {3: {'uid': 'MD1AAA>MD2BBB:1', 'gen': 7, 'to_call': 'MD2BBB'}, 4: {'to_call': 'MD3CCC'}}


class Base(unittest.TestCase):

    def setUp(self):
        self.main = _Main()
        self.calls = []
        self.done = None

        def call(_owner, name, done, **args):
            self.calls.append((name, args))
            self.done = done
            return 11, ''
        for target, kw in ((ui_access, dict(core_call_then_try=call, main_of=lambda _o: self.main,
                                             channel_snap=lambda _o, ch: ROWS.get(int(ch)))),
                           (chan_refusal, dict(_lang=lambda: 1))):
            for attr, value in kw.items():
                p = mock.patch.object(target, attr, value)
                p.start()
                self.addCleanup(p.stop)
        chan_refusal._LAST.clear()


class ConnRef(Base):

    def test_uid_and_gen_of_the_snapshot(self):
        self.assertEqual(ui_access.conn_ref(self.main, 3), {'uid': 'MD1AAA>MD2BBB:1', 'gen': 7})

    def test_unknown_parts_left_out(self):
        self.assertEqual(ui_access.conn_ref(self.main, 4), {})
        self.assertEqual(ui_access.conn_ref(self.main, 9), {})
        with mock.patch.object(ui_access, 'channel_snap', lambda _o, _ch: {'uid': '', 'gen': 'x'}):
            self.assertEqual(ui_access.conn_ref(self.main, 3), {})


class ChanCall(Base):

    def test_send_and_disconnect_carry_the_connection(self):
        chan_refusal.chan_call(self.main, 'chan.send', ch_id=3, text='hi', encoding='', use_prp=True)
        chan_refusal.chan_call(self.main, 'chan.disconnect', ch_id=3)
        for _name, args in self.calls:
            self.assertEqual((args['uid'], args['gen']), ('MD1AAA>MD2BBB:1', 7))

    def test_other_commands_unchanged(self):
        chan_refusal.chan_call(self.main, 'chan.set_rnr', ch_id=3, on=True)
        chan_refusal.chan_call(self.main, 'chan.disconnect_all')
        self.assertEqual(self.calls, [('chan.set_rnr', {'ch_id': 3, 'on': True}), ('chan.disconnect_all', {})])

    def test_linkholder_and_cli_remote_carry_the_connection(self):
        """ R78 F2 (KOORDINATION>CORE-165): both reach the connection the user acted on only """
        chan_refusal.chan_call(self.main, 'chan.linkholder', ch_id=3, on=True)
        chan_refusal.chan_call(self.main, 'chan.cli_remote', ch_id=3, on=True)
        ref = {'uid': 'MD1AAA>MD2BBB:1', 'gen': 7}
        self.assertEqual(self.calls, [('chan.linkholder', dict({'ch_id': 3, 'on': True}, **ref)),
                                      ('chan.cli_remote', dict({'ch_id': 3, 'on': True}, **ref))])

    def test_no_connection_known_sends_as_before(self):
        chan_refusal.chan_call(self.main, 'chan.send', ch_id=4, text='hi')
        self.assertEqual(self.calls, [('chan.send', {'ch_id': 4, 'text': 'hi'})])

    def test_given_uid_wins(self):
        chan_refusal.chan_call(self.main, 'chan.disconnect', ch_id=3, uid='MD4DDD>MD5EEE:2')
        self.assertEqual(self.calls, [('chan.disconnect', {'ch_id': 3, 'uid': 'MD4DDD>MD5EEE:2'})])

    def test_late_refusal_stays_in_the_channel_of_the_call(self):
        chan_refusal.chan_call(self.main, 'chan.disconnect_all')
        self.main.channel_index = 5             # switched before the answer came
        self.done(False, 'refused here')
        self.assertEqual([ch for ch, _t in self.main.lines], [3])


class SideUndo(unittest.TestCase):

    def test_undo_only_while_the_channel_is_shown(self):
        root = SimpleNamespace(channel_index=3)
        hits = []
        undo = undo_on(root, 3, lambda: hits.append(1))
        root.channel_index = 5
        undo()
        self.assertEqual(hits, [])
        root.channel_index = 3
        undo()
        self.assertEqual(hits, [1])


if __name__ == '__main__':
    unittest.main()

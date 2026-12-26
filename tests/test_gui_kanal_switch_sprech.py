"""GUI-190 (R58): _kanal_switch_sprech_th used 'conn' (the live connection before S2), unset since the channel
comes as a row of the query 'channel' - a channel switch with a connection and t2speech off (or an empty buffer)
raised NameError. The call comes from the row now. Also: no undefined global names in gui/guiMain."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import builtins
import os
import symtable
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain as gm
from tests.gui_sound_fake import CoreSound


def _fake(row, t2speech=False, buf=''):
    ch_vars = SimpleNamespace(t2speech=t2speech, t2speech_buf=buf)
    fake = SimpleNamespace(channel_index=3, get_ch_var=lambda ch_index=None: ch_vars,
                           _getTabStr=lambda key: {'channel': 'Kanal'}.get(key, key),
                           _spoken=gm.PoPT_GUI_Main._spoken)
    fake._speak_channel = lambda wait=False: gm.PoPT_GUI_Main._speak_channel(fake, wait)
    return fake, ch_vars, row


class TestSwitchSpeech(unittest.TestCase):
    """ R63 S2: the texts go to the core as sound.speak (tests/gui_sound_fake.CoreSound) """

    def run_switch(self, row, sound=None, **kw):
        sound = (sound or CoreSound()).patch(self)
        fake, ch_vars, row = _fake(row, **kw)
        with mock.patch.object(gm, 'channel_snap', return_value=row):     # R68: the snapshot row, no query
            gm.PoPT_GUI_Main._kanal_switch_sprech_th(fake)
        return sound, ch_vars

    def test_connected_t2speech_off_says_channel_and_call(self):
        sound, ch_vars = self.run_switch({'ch': 3, 'to_call': 'MD2AAA-7'}, t2speech=False, buf='old')
        self.assertEqual(sound.spoken, [('Kanal 3 . MD2AAA-7 .', False)])
        self.assertEqual(ch_vars.t2speech_buf, '')

    def test_connected_empty_buffer_says_channel_and_call(self):
        sound, _ch_vars = self.run_switch({'ch': 3, 'to_call': 'MD2AAA'}, t2speech=True, buf='')
        self.assertEqual(sound.spoken, [('Kanal 3 . MD2AAA .', False)])

    def test_connected_buffer_is_spoken(self):
        sound, ch_vars = self.run_switch({'ch': 3, 'to_call': 'MD2AAA'}, t2speech=True, buf='hallo')
        self.assertEqual(sound.spoken, [('hallo', True)])
        self.assertEqual(ch_vars.t2speech_buf, '')

    def test_buffer_kept_when_not_queued(self):
        sound, ch_vars = self.run_switch({'ch': 3, 'to_call': 'MD2AAA'}, CoreSound(queued=False),
                                         t2speech=True, buf='hallo')
        self.assertEqual(ch_vars.t2speech_buf, 'hallo')

    def test_switch_asks_no_query(self):
        """ R68 (WARTESTELLEN_R67 #14): a channel switch, the disconnect and the connect button read the row of the
        snapshot 'channels' (version kept) - the query 'channel' was a round trip each time """
        import inspect
        for fnc in (gm.PoPT_GUI_Main._kanal_switch_sprech_th, gm.PoPT_GUI_Main.disco_conn,
                    gm.PoPT_GUI_Main.conn_btn_update_task):
            src = inspect.getsource(fnc)
            with self.subTest(fnc.__name__):
                self.assertNotIn('channel_row(', src)
                self.assertIn('channel_snap(', src)

    def test_text_that_came_in_meanwhile_stays(self):
        sound, ch_vars = self.run_switch({'ch': 3, 'to_call': 'MD2AAA'}, CoreSound(answer=False),
                                         t2speech=True, buf='hallo')
        ch_vars.t2speech_buf += ' welt'
        sound.release()
        self.assertEqual(ch_vars.t2speech_buf, ' welt')

    def test_not_connected_says_channel(self):
        sound, _ch_vars = self.run_switch(None)
        self.assertEqual(sound.spoken, [('Kanal 3 .', False)])

    def test_not_connected_buffer_or_the_channel(self):
        sound, ch_vars = self.run_switch(None, t2speech=True, buf='hallo')
        self.assertEqual((sound.spoken, ch_vars.t2speech_buf), ([('hallo', True)], ''))
        sound, ch_vars = self.run_switch(None, CoreSound(queued=False), t2speech=True, buf='hallo')
        self.assertEqual(sound.spoken, [('hallo', True), ('Kanal 3 .', False)])


class TestBufferEachRound(unittest.TestCase):
    """ R63 S2: check_sprech_ch_buf (tasker, every round) sends one text at a time """

    def round(self, fake, sound):
        with mock.patch.object(gm, 'busy_channels', return_value={3}):
            gm.PoPT_GUI_Main.check_sprech_ch_buf(fake)
        return sound.spoken

    def test_one_text_at_a_time(self):
        sound = CoreSound(answer=False).patch(self)
        fake, ch_vars, _row = _fake(None, t2speech=True, buf='a')
        self.assertEqual(self.round(fake, sound), [('a', True)])
        ch_vars.t2speech_buf += 'b'
        self.assertEqual(self.round(fake, sound), [('a', True)])      # waits for the answer
        sound.release()
        self.assertEqual(ch_vars.t2speech_buf, 'b')
        self.assertEqual(self.round(fake, sound), [('a', True), ('b', True)])

    def test_speech_off_empties_the_buffer(self):
        sound = CoreSound(speech_on=False).patch(self)
        fake, ch_vars, _row = _fake(None, t2speech=True, buf='a')
        self.assertEqual(self.round(fake, sound), [])
        self.assertEqual(ch_vars.t2speech_buf, '')


class TestNoUndefinedNames(unittest.TestCase):
    """ a global name read in a function of gui/guiMain that the module neither binds nor imports (pyflakes is
        not installed on every test host: symtable) """

    def test_gui_main_package(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'gui', 'guiMain')
        found = []
        for folder, _dirs, files in os.walk(root):
            for name in sorted(f for f in files if f.endswith('.py')):
                path = os.path.join(folder, name)
                with open(path, encoding='utf-8') as f:
                    table = symtable.symtable(f.read(), path, 'exec')
                bound = {s.get_name() for s in table.get_symbols()
                         if s.is_assigned() or s.is_imported() or s.is_namespace()} | {'__file__', '__name__'}
                found += [f'{os.path.relpath(path, root)}: {scope}: {sym}' for scope, sym in _free(table, bound)]
        self.assertEqual(found, [])


def _free(table, bound):
    for child in table.get_children():
        for sym in child.get_symbols():
            name = sym.get_name()
            if sym.is_referenced() and sym.is_global() and not sym.is_declared_global() and name not in bound \
                    and not hasattr(builtins, name):
                yield child.get_name(), name
        yield from _free(child, bound)


if __name__ == '__main__':
    unittest.main()

import cli  # noqa: F401  (import order: avoids circular imports)
"""R47 (KOORDINATION>GUI-2-37, SECURITY>KOORDINATION-217): the remote lock switch of the GUI is in the side frame,
tab Global, group Operation ('Remote off', side_global, through remote_lock.set_remote_locked(on, by='gui'), stored at
once and audited). Lifting the lock asks first; locking does not ask. No: the switch stays on, nothing is stored."""
import inspect
import os
import unittest
from unittest import mock

from gui.guiMain.frames import side_global as sg
from tests import test_gui_side_pages as base


class TestRemoteLockSwitch(unittest.TestCase):
    def test_gui_calls_the_security_api_with_by_gui(self):
        self.assertIn("remote_lock.set_remote_locked(on, by=BY)", inspect.getsource(sg._rlock_set))
        self.assertEqual(sg.BY, 'gui')
        self.assertIn('rlock', sg.SERVICES)

    def test_question_in_every_language(self):
        from cfg.string_tab_mon import _build
        texts = _build()['gtab_glb_rlock_ask']
        self.assertEqual(len(texts), 11)
        self.assertEqual(len(set(texts)), 11)


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display')
class TestRemoteLockAsk(base.TestGlobalTab):
    """ the setUp of the Global tab test (fake root, side frame) """
    def rl(self, locked):
        state = {'locked': locked}
        rl = mock.Mock(is_remote_locked=mock.Mock(side_effect=lambda: state['locked']),
                       lock_state=mock.Mock(return_value={'locked': locked, 'by': 'gui', 'since': 0, 'error': ''}))
        rl.set_remote_locked = mock.Mock(side_effect=lambda on, by: state.update(locked=on) or True)
        return rl

    def flip(self, rl, answer):
        asked = []
        with mock.patch.object(sg, 'remote_lock', rl), mock.patch.object(sg, 'dx_of', return_value=None), \
                mock.patch.object(self.tab, '_ask', side_effect=lambda t, q: asked.append(q) or answer):
            self.tab.sync()
            self.tab.svc_vars['rlock'].set(not self.tab.svc_vars['rlock'].get())
            self.tab._on_service('rlock')
        return asked

    def test_lifting_asks_and_no_keeps_the_lock(self):
        rl = self.rl(True)
        self.assertEqual(self.flip(rl, False), ['gtab_glb_rlock_ask'])
        rl.set_remote_locked.assert_not_called()
        self.assertTrue(self.tab.svc_vars['rlock'].get())

    def test_lifting_with_yes(self):
        rl = self.rl(True)
        self.assertEqual(self.flip(rl, True), ['gtab_glb_rlock_ask'])
        rl.set_remote_locked.assert_called_once_with(False, by='gui')
        self.assertFalse(self.tab.svc_vars['rlock'].get())

    def test_locking_does_not_ask(self):
        rl = self.rl(False)
        self.assertEqual(self.flip(rl, False), [])
        rl.set_remote_locked.assert_called_once_with(True, by='gui')
        self.assertTrue(self.tab.svc_vars['rlock'].get())


# only the tests above (the base class tests run in test_gui_side_pages)
for _name in [n for n in dir(base.TestGlobalTab) if n.startswith('test_')]:
    if getattr(TestRemoteLockAsk, _name) is getattr(base.TestGlobalTab, _name):
        setattr(TestRemoteLockAsk, _name, None)

if __name__ == '__main__':
    unittest.main()

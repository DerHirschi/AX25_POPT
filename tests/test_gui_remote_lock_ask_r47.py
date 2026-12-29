import cli  # noqa: F401  (import order: avoids circular imports)
"""R47 (KOORDINATION>GUI-2-37, SECURITY>KOORDINATION-217): the remote lock switch of the GUI is in the side frame,
tab Global, group Operation ('Remote off', side_global; since R62b the command security.remote_lock_set, stored at
once and audited by the core with by='gui'). Lifting the lock asks first; locking does not ask. No: the switch stays
on, nothing is stored."""
import inspect
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.frames import side_global as sg
from tests import test_gui_side_pages as base
from tests.display_ok import display_ok


class TestRemoteLockSwitch(unittest.TestCase):
    def test_gui_calls_the_security_api_with_by_gui(self):
        self.assertIn("'security.remote_lock_set'", inspect.getsource(sg._rlock_set))
        self.assertEqual(sg.BY, 'gui')
        self.assertIn('rlock', sg.SERVICES)

    def test_question_in_every_language(self):
        from cfg.string_tab_mon import _build
        texts = _build()['gtab_glb_rlock_ask']
        self.assertEqual(len(texts), 11)
        self.assertEqual(len(set(texts)), 11)


@unittest.skipUnless(display_ok(), 'no display')
class TestRemoteLockAsk(base.TestGlobalTab):
    """ the setUp of the Global tab test (fake root, side frame) """
    def rl(self, locked):
        """ the facade of DEV-Security (R62b): snapshot security.icon, command security.remote_lock_set """
        rl = SimpleNamespace(locked=locked, sent=[])
        snap0 = sg.snapshot

        def snap(root, name):
            if name == 'security.icon':
                return {'remote_lock': {'locked': rl.locked, 'by': 'gui', 'since': 0, 'error': ''}}
            return snap0(root, name)

        def call(_root, name, done, **args):
            rl.sent.append((name, args))
            rl.locked = args['on']
            done(True, '', {'ok': True, 'stored': True, 'error': ''})
            return 7
        rl.snap, rl.call = snap, call
        return rl

    def flip(self, rl, answer):
        asked = []
        with mock.patch.object(sg, 'snapshot', rl.snap), mock.patch.object(sg, 'core_call_result', rl.call), \
                mock.patch.object(sg, 'dx_of', return_value=None), \
                mock.patch.object(self.tab, '_ask', side_effect=lambda t, q: asked.append(q) or answer):
            self.tab.sync()
            self.tab.svc_vars['rlock'].set(not self.tab.svc_vars['rlock'].get())
            self.tab._on_service('rlock')
        return asked

    def test_lifting_asks_and_no_keeps_the_lock(self):
        rl = self.rl(True)
        self.assertEqual(self.flip(rl, False), ['gtab_glb_rlock_ask'])
        self.assertEqual(rl.sent, [])
        self.assertTrue(self.tab.svc_vars['rlock'].get())

    def test_lifting_with_yes(self):
        rl = self.rl(True)
        self.assertEqual(self.flip(rl, True), ['gtab_glb_rlock_ask'])
        self.assertEqual(rl.sent, [('security.remote_lock_set', {'on': False})])
        self.assertFalse(self.tab.svc_vars['rlock'].get())

    def test_locking_does_not_ask(self):
        rl = self.rl(False)
        self.assertEqual(self.flip(rl, False), [])
        self.assertEqual(rl.sent, [('security.remote_lock_set', {'on': True})])
        self.assertTrue(self.tab.svc_vars['rlock'].get())


# only the tests above (the base class tests run in test_gui_side_pages)
for _name in [n for n in dir(base.TestGlobalTab) if n.startswith('test_')]:
    if getattr(TestRemoteLockAsk, _name) is getattr(base.TestGlobalTab, _name):
        setattr(TestRemoteLockAsk, _name, None)

if __name__ == '__main__':
    unittest.main()

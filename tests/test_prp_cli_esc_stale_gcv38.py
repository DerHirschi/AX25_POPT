import cli  # noqa: F401  (import order: avoids circular imports)
"""
GCV-38 (TESTWACHE-452, Klasse A): in the remote GUI under load (x10) the check box CLI-ESC of the PRP side page
stayed on 1 for more than 120 s after the link ended, locally it went to 0. The box was set only by a sync while a
link with handshake was shown; the end of the link left it alone. Locally the end passed a row "handshake, cli_esc
off" on its way, the remote GUI (rows every 0.5 s, throttled under x10) went from "handshake, cli_esc on" straight
to "no link". A write of that GUI could then send the old 1 back.
Now (gui/prp/guiPRP_control.py) the edges of the link sync the box: no link (or no handshake) -> off, a new
handshake -> taken over, whatever events came in between. A write sends expect (the value the box showed, as
cfg.patch GCV-13): another value at the core now is a conflict there (prp.state_update) and in PRPremote, nothing
is sent. Calls made up (MD<n>xxx).
"""
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.prp import guiPRP_control as gc
from gui.prp.admin.station_proxy import StationProxy
from tests import test_prp_ui_port as tpu


class FakeLink:
    """ what the side page reads of a link (ChannelProxy), with the writes it makes """
    def __init__(self, cli_esc=True, hs=True):
        self.is_handshake, self.is_handshake_pending = hs, False
        self.st = {'login_ok': False, 'gui_rem_mon': False, 'cli_esc': cli_esc}
        self.rem_mon_wish = {}
        self.sent = []

    def get_rem_state_by_key(self, k):
        return self.st.get(k)

    @property
    def get_rem_states(self):
        return dict(self.st)

    @property
    def get_own_states(self):
        return {'cli_esc': self.st['cli_esc']}

    def update_own_states(self, upd):
        return True

    def send_remote_state_update(self, updates, expect=None):
        self.sent.append((dict(updates), expect))
        return True


class _Side(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.link = FakeLink()
        holder = tk.Frame(self.root)
        with mock.patch.object(gc.POPT_CFG, 'get_guiCFG_language', return_value=0):
            self.side = gc.PRP_ControlFrame(holder, main_gui=NS(), get_station=lambda: self.link,
                                            frame_title='PRP', polling_fallback=True)

    def box(self):
        return self.side._prp_cli_esc_var.get()

    def tick(self):
        self.side.refresh(sync_vars=False)      # the side page's tasker: no sync of the boxes


class TestBoxFollowsTheLink(_Side):
    def test_link_end_without_intermediate_row_resets_the_box(self):
        """ the x10 run: 'handshake, cli_esc on' -> 'no link', no event with sync between """
        self.assertTrue(self.box())
        self.link = None
        self.tick()
        self.assertFalse(self.box(), 'remote GUI: the box stayed on 1 after the end (GCV-38)')

    def test_handshake_gone_resets_the_box(self):
        self.link.is_handshake = False
        self.tick()
        self.assertFalse(self.box())

    def test_new_handshake_is_taken_over_without_sync(self):
        self.link = None
        self.tick()
        self.link = FakeLink(cli_esc=True)
        self.tick()
        self.assertTrue(self.box(), 'a new handshake sets the box at the edge, not only at a channel event')

    def test_the_user_choice_stays_while_the_link_stays(self):
        self.side._prp_cli_esc_var.set(False)
        self.tick()
        self.assertFalse(self.box(), 'the box is the user\'s while the link is up (as before)')

    def test_local_and_remote_end_alike(self):
        """ local: the end passes 'handshake, cli_esc off'; remote: straight to no link. Both end on off """
        other = FakeLink()
        with mock.patch.object(gc.POPT_CFG, 'get_guiCFG_language', return_value=0):
            remote = gc.PRP_ControlFrame(tk.Frame(self.root), main_gui=NS(), get_station=lambda: other,
                                         frame_title='PRP', polling_fallback=True)
        self.link.st['cli_esc'] = False
        self.side.refresh(sync_vars=True)
        self.link = None
        self.tick()
        other = None
        remote.refresh(sync_vars=False)
        self.assertEqual(self.box(), remote._prp_cli_esc_var.get())


class TestWriteExpects(_Side):
    def test_write_sends_the_shown_value_as_expect(self):
        self.side._cmd_start_rem_mon()
        updates, expect = self.link.sent[-1]
        self.assertEqual(expect, {'cli_esc': True})
        self.assertTrue(updates['gui_rem_mon'])

    def test_no_link_shown_no_cli_esc_sent(self):
        self.link.is_handshake = False
        self.tick()
        self.link.is_handshake = True
        self.side._esc_seen = None          # as right at the edge, before a row with handshake was painted
        self.side._cmd_start_rem_mon()
        updates, expect = self.link.sent[-1]
        self.assertNotIn('cli_esc', updates)
        self.assertIsNone(expect)


class TestCoreConflict(tpu._Step1):
    """ prp.state_update with expect, against real PRPremote instances """
    def test_expect_other_value_is_a_conflict(self):
        self.handshake()
        cur = self.a.prp.get_rem_states.get('cli_esc')
        done = self.run_cmd('prp.state_update', updates={'cli_esc': not cur, 'batch_wait': 45},
                            expect={'cli_esc': not cur})
        self.assertFalse(done['ok'])
        self.assertIn('conflict', done['error'])
        self.pump(10)
        self.assertNotEqual(self.a.prp.get_rem_states.get('batch_wait'), 45, 'nothing sent at a conflict')

    def test_expect_shown_value_sends(self):
        self.handshake()
        cur = self.a.prp.get_rem_states.get('cli_esc')
        self.assertTrue(self.run_cmd('prp.state_update', updates={'cli_esc': not cur}, expect={'cli_esc': cur})['ok'])

    def test_expect_only_keys_of_updates(self):
        self.handshake()
        done = self.run_cmd('prp.state_update', updates={'batch_wait': 45}, expect={'cli_esc': True})
        self.assertFalse(done['ok'])

    def test_old_client_without_expect(self):
        """ coordination: expect stays optional - an old remote client sends none and works as before, also with a
        value that differs from what it may show (no check without expect) """
        self.handshake()
        self.assertTrue(self.run_cmd('prp.state_update', updates={'batch_wait': 46})['ok'])
        cur = self.a.prp.get_rem_states.get('cli_esc')
        self.assertTrue(self.run_cmd('prp.state_update', updates={'cli_esc': not cur})['ok'])
        self.assertTrue(self.a.prp.send_remote_state_update({'batch_wait': 47}), 'PRPremote without expect')

    def proxy(self):
        owner = NS(ui_client=self.client('admin'), ui_collector=NS(job_waiters={}))
        p = StationProxy(owner, self.rows()[str(self.a.prp.uid)])
        p.on_failed = lambda name, error: self.failed.append((name, error))
        self.failed = []
        return p

    def test_proxy_without_expect_sends_none(self):
        self.handshake()
        p = self.proxy()
        with mock.patch.object(p, '_call', return_value=True) as call:
            p.send_remote_state_update({'batch_wait': 48})
        self.assertNotIn('expect', call.call_args.kwargs)

    def test_old_core_refusing_expect_at_once(self):
        """ a core before GCV-38: 'unknown argument(s) expect' - sent once more without it """
        self.handshake()
        p = self.proxy()
        cur = p.get_rem_state_by_key('cli_esc')
        old = (0, 'prp.state_update: unknown argument(s) expect')
        with mock.patch('gui.prp.admin.station_proxy.core_call_then_try', return_value=old), \
                mock.patch.object(p, '_call', return_value=7) as call:
            self.assertTrue(p.send_remote_state_update({'cli_esc': not cur}, expect={'cli_esc': cur}))
        self.assertEqual(call.call_args.kwargs, {'updates': {'cli_esc': not cur}, 'own': False})

    def test_old_core_refusing_expect_in_job_done(self):
        self.handshake()
        p = self.proxy()
        cur = p.get_rem_state_by_key('cli_esc')
        got = {}

        def fake(_owner, _name, done, **args):
            got['done'] = done
            return 5, ''
        with mock.patch('gui.prp.admin.station_proxy.core_call_then_try', side_effect=fake), \
                mock.patch.object(p, '_call', return_value=8) as call:
            self.assertTrue(p.send_remote_state_update({'cli_esc': not cur}, expect={'cli_esc': cur}))
            got['done'](False, 'prp.state_update: unknown argument(s) expect')
        self.assertEqual(call.call_args.kwargs, {'updates': {'cli_esc': not cur}, 'own': False})
        self.assertEqual(self.failed, [])

    def test_conflict_is_no_retry(self):
        """ a conflict of a new core is the refusal: never sent again without expect """
        self.handshake()
        p = self.proxy()
        cur = p.get_rem_state_by_key('cli_esc')
        got = {}

        def fake(_owner, _name, done, **args):
            got['done'] = done
            return 5, ''
        with mock.patch('gui.prp.admin.station_proxy.core_call_then_try', side_effect=fake), \
                mock.patch.object(p, '_call', return_value=8) as call:
            p.send_remote_state_update({'cli_esc': not cur}, expect={'cli_esc': cur})
            got['done'](False, 'conflict: the PRP state changed since it was shown - read it again')
        call.assert_not_called()
        self.assertEqual(len(self.failed), 1)

    def test_prpremote_refuses_a_stale_expect(self):
        self.handshake()
        cur = self.a.prp.get_rem_states.get('cli_esc')
        self.assertFalse(self.a.prp.send_remote_state_update({'cli_esc': not cur}, expect={'cli_esc': not cur}))

    def test_proxy_passes_expect_of_sent_keys(self):
        self.handshake()
        p = self.proxy()
        cur = p.get_rem_state_by_key('cli_esc')
        with mock.patch('gui.prp.admin.station_proxy.core_call_then_try', return_value=(3, '')) as call:
            p.send_remote_state_update({'cli_esc': not cur, 'batch_wait': cur and 1 or 2},
                                       expect={'cli_esc': cur, 'login_ok': True})
        self.assertEqual(call.call_args.kwargs['expect'], {'cli_esc': cur})


def setUpModule():
    tpu.setUpModule()


if __name__ == '__main__':
    unittest.main()

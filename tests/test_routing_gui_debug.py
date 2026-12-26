import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Tab 'Debug' of the routing window (gui/routing/tab_debug.py): limits of file size, file
count and status block from DEBUG_LIMITS, apply passes them to debug_set, sysop mark."""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from core.routing.debug_log import LOG, DEBUG_LIMITS
from gui.routing.tab_debug import DebugTab


class FakeWindow:
    """Routing window stand-in: submit() and command() run at once (no runner thread, no core)."""

    def __init__(self, admin=None, snap=None):
        self._admin = admin
        self.snap = snap
        self.engine = None
        self.calls = []

    def admin(self):
        return self._admin

    def has_routing(self):
        return self._admin is not None

    def debug_status(self, fresh=False):
        from core.routing.debug_log import LOG
        return LOG.status()

    def submit(self, fnc, *args, done_text='', on_done=None, **kwargs):
        self.calls.append((fnc, args, kwargs))
        result = fnc(*args, **kwargs)
        if on_done is not None:
            on_done(result, None)

    def command(self, name, done_text='', on_done=None, values=None, **args):
        """ commands routing.* (S2 facade, NETROM-121): routing.debug_set ends in admin.debug_set """
        self.calls.append((name, (), dict(values or {}, **args)))
        if name == 'routing.debug_mark':            # the real handler (it only writes the log line)
            from core.routing.routing_ui_port import _debug_mark
            result = _debug_mark(None, **args)
        else:
            result = getattr(self._admin, name.split('.', 1)[1])(**dict(values or {}, **args))
        if on_done is not None:
            on_done(result, None)

    def set_status(self, text, tag=''):
        pass


def spinboxes(widget):
    found = []
    for child in widget.winfo_children():
        if isinstance(child, ttk.Spinbox):
            found.append(child)
        found.extend(spinboxes(child))
    return found


class TestDebugTab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def make(self, **kw):
        win = FakeWindow(**kw)
        tab = DebugTab(self.root, win)
        return tab, win

    def test_spinbox_limits_come_from_debug_limits(self):
        tab, _win = self.make()
        boxes = spinboxes(tab)
        self.assertEqual(len(boxes), len(DEBUG_LIMITS))
        ranges = sorted((float(b.cget('from')), float(b.cget('to'))) for b in boxes)
        self.assertEqual(ranges, sorted((float(low), float(high)) for _d, low, high in DEBUG_LIMITS.values()))
        self.assertEqual(set(tab._lim), set(DEBUG_LIMITS))

    def test_disk_maximum_follows_the_spinboxes(self):
        tab, _win = self.make()
        tab._lim['log_mb'].set('4')
        tab._lim['log_files'].set('3')
        self.assertIn('12', tab._disk_var.get())
        tab._lim['log_files'].set('x')              # no number: no crash, no maximum
        self.assertEqual(tab._disk_var.get(), '')

    def test_apply_passes_limits_to_debug_set(self):
        admin = mock.Mock()
        admin.debug_set.return_value = {}
        tab, _win = self.make(admin=admin)
        tab._lim['log_mb'].set('7')
        tab._lim['log_files'].set('999')            # above the range: clamped
        tab._lim['status_min'].set('0')
        tab._apply()
        kwargs = admin.debug_set.call_args.kwargs
        self.assertEqual((kwargs['log_mb'], kwargs['log_files'], kwargs['status_min']),
                         (7, DEBUG_LIMITS['log_files'][2], 0))

    def test_apply_skips_invalid_input(self):
        admin = mock.Mock()
        admin.debug_set.return_value = {}
        tab, _win = self.make(admin=admin)
        tab._lim['log_mb'].set('abc')
        tab._apply()
        kwargs = admin.debug_set.call_args.kwargs
        self.assertNotIn('log_mb', kwargs)
        self.assertIn('log_files', kwargs)

    def test_mark_calls_log_mark_and_clears_the_field(self):
        tab, _win = self.make(snap={'status': {'node_call': 'MD1XYZ'}})
        active = dict(LOG.status(), file='routing.log')
        with mock.patch.object(LOG, 'mark', return_value='===== MARK MD1XYZ: odd route =====') as mark, \
                mock.patch.object(LOG, 'status', return_value=active):
            tab._mark_var.set('  odd route ')
            tab._mark()
        mark.assert_called_once_with('odd route', by='MD1XYZ')
        self.assertEqual(tab._mark_var.get(), '')
        self.assertIn('MARK MD1XYZ', tab._mark_info.get())

    def test_mark_without_node_call_uses_gui(self):
        tab, _win = self.make()
        with mock.patch.object(LOG, 'mark', return_value='x') as mark:
            tab._mark_var.set('hello')
            tab._mark()
        self.assertEqual(mark.call_args.kwargs['by'], 'GUI')

    def test_empty_mark_calls_nothing(self):
        tab, win = self.make()
        with mock.patch.object(LOG, 'mark') as mark:
            tab._mark_var.set('   ')
            tab._mark()
        mark.assert_not_called()
        self.assertEqual(win.calls, [])

    def test_status_shows_the_status_block(self):
        tab, _win = self.make()
        base = LOG.status()
        with mock.patch.object(LOG, 'status', return_value=dict(base, status_min=0, file='')):
            tab._show_status()
            self.assertIn(tab._getTabStr('rt_dbg_status_off'), tab._file_var.get())
            self.assertEqual(tab._mark_info.get(), tab._getTabStr('rt_dbg_mark_inactive'))
        with mock.patch.object(LOG, 'status', return_value=dict(base, status_min=30, file='x.log')):
            tab._show_status()
            self.assertIn('30', tab._file_var.get())
            self.assertEqual(tab._mark_info.get(), '')

    def test_new_texts_have_all_languages(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING as tab
        width = len(tab['rt_dbg_log'])
        for key in ('rt_dbg_log_mb', 'rt_dbg_log_files', 'rt_dbg_status_min', 'rt_dbg_disk_max',
                    'rt_dbg_status_every', 'rt_dbg_status_off', 'rt_dbg_mark', 'rt_dbg_mark_set',
                    'rt_dbg_mark_tip', 'rt_dbg_mark_inactive'):
            self.assertEqual(len(tab[key]), width, key)


if __name__ == '__main__':
    unittest.main()

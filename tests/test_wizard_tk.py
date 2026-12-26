"""
Wizard Tk display (DEV-Wizard S1): renders every step, errors at the field, tiles select, language
switch, cancel asks and writes nothing, finish calls apply once, every icon draws.
Needs a display: run headless with xvfb-run -a (skipped without DISPLAY).
"""
import os
import unittest
from unittest import mock

import tkinter as tk
from tkinter import ttk

from core.wizard import first_start
from core.wizard.model import ApplyResult, WizardRun


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')

def _destroy(root):
    """ addCleanup: the Tk root goes also when setUp or the test fails (a left root takes the images of
    later tests, DEV-Testwache 'image pyimageN doesn't exist') """
    try:
        root.destroy()
    except Exception:
        pass

class TestWizardWindow(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        self.applied = []
        wizard = first_start.build(themes=['clam'], cur_theme='clam', cur_lang=0)
        wizard.apply = lambda state, ctx: self.applied.append(dict(state)) or [ApplyResult(True, 'wz_res_station',
                                                                                             ('MD1ABC',))]
        self.run = WizardRun(wizard)
        self.closed = []
        from gui.wizard.tk_wizard import WizardWindow
        self.win = WizardWindow(self.run, master=self.root, lang=0, on_close=self.closed.append)
        self.root.update_idletasks()


    def _texts(self, widget=None):
        widget = widget or self.win.win
        out = []
        for child in widget.winfo_children():
            if isinstance(child, (ttk.Label, ttk.Button)):
                out.append(str(child.cget('text')))
            out += self._texts(child)
        return out

    def test_walk_through_and_finish(self):
        self.assertIn('Willkommen', self._texts())
        self.win._next()
        self.win._vars['call'].set('md1-a-b')
        self.win._next()
        self.assertTrue(any('kein gültiges Rufzeichen' in t for t in self._texts()))
        self.win._vars['call'].set('MD1ABC')
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'modules')       # N131 M3: the view, default 'all'
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'way')
        self.win._choice_set('way', 'axip', rerender=True)
        self.assertTrue(any('● Über das Internet' in t for t in self._texts()))
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'port_axip')
        self.win._next()
        self.assertTrue(self.run.is_preview())
        self.assertIn('Das wird jetzt gespeichert:', self._texts())
        self.assertEqual(self.applied, [])
        self.win._finish()
        self.assertEqual(len(self.applied), 1)
        self.assertIn('Geschafft! Alles ist gespeichert.', self._texts())
        self.win.close()
        self.assertEqual(self.closed, [self.run])

    def test_language_switch_rerenders(self):
        self.win._choice_set('lang', 1)
        self.assertIn('Welcome', self._texts())
        self.win._choice_set('lang', 2)
        self.assertIn('Welkom', self._texts())

    def test_cancel_asks_and_writes_nothing(self):
        with mock.patch('gui.wizard.tk_wizard.messagebox.askyesno', return_value=False):
            self.win._ask_cancel()
        self.assertFalse(self.run.cancelled)
        with mock.patch('gui.wizard.tk_wizard.messagebox.askyesno', return_value=True):
            self.win._ask_cancel()
        self.assertTrue(self.run.cancelled)
        self.assertEqual(self.applied, [])
        self.assertEqual(self.closed, [self.run])

    def test_failing_build_leaves_no_window(self):
        """ review R17b S2: an error while building destroys the window (no empty window stays) """
        from gui.wizard.tk_wizard import WizardWindow
        before = set(self.root.winfo_children())
        with mock.patch.object(WizardWindow, 'render', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                WizardWindow(WizardRun(first_start.build(themes=['clam'])), master=self.root, lang=0)
        self.root.update()
        self.assertEqual(set(self.root.winfo_children()), before)

    def test_back_via_step_list(self):
        self.run.set('call', 'MD1ABC')
        self.win._next()
        self.win._next()
        self.win._goto('welcome')
        self.assertEqual(self.run.current_step().id, 'welcome')


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestIcons(unittest.TestCase):

    def test_logo_with_a_second_tk_root(self):
        """ DEV-Testwache: an older Tk root still alive (e.g. a test that failed before destroy) must not take
        the logo image: it belongs to the canvas of this window (get_image master). """
        import os
        if not os.path.isfile('popt.png'):
            self.skipTest('popt.png not in the working folder')
        old = tk.Tk()
        self.addCleanup(_destroy, old)
        old.withdraw()
        root = tk.Tk()
        self.addCleanup(_destroy, root)
        root.withdraw()
        tk._default_root = old                  # what Tk does when the old root was made first
        from gui.wizard.tk_wizard import WizardWindow
        win = WizardWindow(WizardRun(first_start.build(themes=['clam'], cur_theme='clam', cur_lang=0)),
                           master=root, lang=0)
        canvas = win._icon(win.win, 'logo', 56)
        self.assertTrue(canvas.find_withtag('all'))
        self.assertEqual(canvas.type(canvas.find_all()[0]), 'image')

    def test_every_icon_draws(self):
        from gui.wizard.icons import NAMES, draw_icon, step_marker
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        try:
            canvas = tk.Canvas(root, width=64, height=64)
            for name in NAMES + ('unknown',):
                canvas.delete('all')
                draw_icon(canvas, name, 0, 0, 64, fg='#000000')
                self.assertTrue(canvas.find_all(), name)
            for state in ('done', 'current', 'todo'):
                canvas.delete('all')
                step_marker(canvas, state, 0, 0, 24, 3, '#000000', '#3a9a5b')
                self.assertTrue(canvas.find_all(), state)
        finally:
            root.destroy()




@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestPortWizardWindow(unittest.TestCase):
    """ W2: station list as check boxes, probes run on step entry, 'go on anyway',
    radio switch only in the preview, the done page asks the port status. """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        from core.wizard import port_wizard
        self.pw = port_wizard
        self.status = {'poll': None}
        wizard = port_wizard.build({}, {'MD1ABC': 'USER', 'MD2NOD': 'NODE'}, devices=lambda: [])

        def apply(state, ctx):
            res = ApplyResult(True, 'wz_res_port_starting', (0,), poll=lambda: self.status['poll'])
            return [ApplyResult(True, 'wz_res_port_saved', (0, state['port_name'])), res]
        wizard.apply = apply
        self.run = WizardRun(wizard)
        from gui.wizard.tk_wizard import WizardWindow
        self.win = WizardWindow(self.run, master=self.root, lang=0, lang_key='')
        self.root.update_idletasks()


    def _all(self, widget, cls):
        out = []
        for child in widget.winfo_children():
            if isinstance(child, cls):
                out.append(child)
            out += self._all(child, cls)
        return out

    def _wait(self, cond, sec=5.0):
        import time
        end = time.monotonic() + sec
        while time.monotonic() < end:
            self.root.update()
            if cond():
                return True
            time.sleep(0.02)
        return False

    def test_modem_walk(self):
        self.assertEqual(self.run.current_step().id, 'kind')
        self.win._choice_set('kind', 'modem', rerender=True)
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'modem')
        # the probe ran by itself (nothing listens on the test port: a warning, no block)
        self.win._vars['modem_port'].set('10097')
        self.win.render()
        self.assertTrue(self._wait(lambda: 'modem' in self.run.probe_results))
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'stations')
        boxes = self._all(self.win._body, ttk.Checkbutton)
        self.assertEqual([str(b.cget('text')) for b in boxes], ['MD1ABC', 'MD2NOD'])
        boxes[0].invoke()
        self.assertEqual(self.run.get('stations'), ['MD2NOD'])
        boxes[0].invoke()
        self.assertEqual(self.run.get('stations'), ['MD1ABC', 'MD2NOD'])
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'link')         # R42: factory values ticked
        self.assertTrue(self.run.get('link_factory'))
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'name')
        self.assertEqual(self.win._vars['port_name'].get(), 'Modem')
        self.assertNotIn('start_now', self.win._vars)      # sends-field: preview only
        self.win._next()
        self.assertTrue(self.run.is_preview())
        radio = [b for b in self._all(self.win._body, ttk.Checkbutton)]
        self.assertEqual(len(radio), 1)
        radio[0].invoke()
        self.assertTrue(self.run.get('start_now'))
        self.win._finish()
        self.assertTrue(self.run.is_done())
        texts = lambda: [str(lbl.cget('text')) for lbl in self._all(self.win._body, ttk.Label)]
        self.assertTrue(any('prüfe' in t for t in texts()))
        self.status['poll'] = (True, 'wz_res_port_running', (0,))
        self.assertTrue(self._wait(lambda: any('Port 0 läuft' in t for t in texts())))

    def test_busy_udp_port_blocks_until_anyway(self):
        import socket
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(('0.0.0.0', 0))
            busy = str(sock.getsockname()[1])
            self.win._choice_set('kind', 'axip', rerender=True)
            self.win._next()
            self.win._vars['axip_port'].set(busy)
            self.win._next()                 # runs the probe first: busy -> stays
            self.assertEqual(self.run.current_step().id, 'axip')
            self.assertEqual(self.run.errors[''][0], 'wz_pr_bind_busy')
            over = self.win._probe_labels.get('axip#over')
            self.assertTrue(over.winfo_ismapped() or over.winfo_manager() == 'pack')
            over.invoke()
            self.win._next()
            self.assertEqual(self.run.current_step().id, 'stations')
        finally:
            sock.close()

    def test_hunt_stale_probe_answer_cleared(self):
        """ hunt 22.12.: an answer for old values is not left on screen when the value changes """
        self.win._choice_set('kind', 'axip', rerender=True)
        self.win._next()
        self.win._vars['axip_port'].set('10098')
        self.win.render()
        lbl = self.win._probe_labels['axip']
        # free or (shared host) busy: an answer shows
        self.assertTrue(self._wait(lambda: str(lbl.cget('text'))[:1] in ('✔', '✖')))
        self.win._vars['axip_port'].set('10099')        # the user types a new port
        self.root.update()
        self.assertNotIn('axip', self.run.probe_results)
        self.assertEqual(str(lbl.cget('text')), '')

    def test_hunt_slow_probe_dropped_does_not_stay_checking(self):
        """ a probe still running when the value changes: its answer is dropped and the label cleared """
        import threading
        gate = threading.Event()
        step = next(s for s in self.run.wizard.steps if s.id == 'modem')
        probe = step.probes[0]
        orig = probe.run
        probe.run = lambda st: gate.wait(5) and orig(st)
        self.addCleanup(gate.set)
        self.win._choice_set('kind', 'modem', rerender=True)
        self.win._next()                                  # starts the (blocked) probe
        lbl = self.win._probe_labels['modem']
        self.assertNotEqual(str(lbl.cget('text')), '')   # 'checking ...'
        self.win._vars['modem_port'].set('10096')
        gate.set()
        self.assertTrue(self._wait(lambda: str(lbl.cget('text')) == ''))
        self.assertNotIn('modem', self.run.probe_results)

    def test_hunt_cancel_while_probe_runs(self):
        """ cancel in the middle: the probe thread ends later, nothing is written, no Tk error """
        import threading
        gate = threading.Event()
        written = []
        self.run.wizard.apply = lambda st, ctx: written.append(st) or []
        step = next(s for s in self.run.wizard.steps if s.id == 'modem')
        orig = step.probes[0].run
        step.probes[0].run = lambda st: gate.wait(5) and orig(st)
        self.addCleanup(gate.set)
        self.win._choice_set('kind', 'modem', rerender=True)
        self.win._next()
        with mock.patch('gui.wizard.tk_wizard.messagebox.askyesno', return_value=True):
            self.win._ask_cancel()
        gate.set()
        self.root.update()
        import time
        time.sleep(0.3)
        self.root.update()
        self.assertTrue(self.run.cancelled)
        self.assertFalse(self.run.finish())
        self.assertEqual(written, [])

    def test_hunt_probe_without_network(self):
        """ no network: the modem probe answers with a warning at once and does not block 'next' """
        import socket
        with mock.patch('core.wizard.probes.socket.create_connection',
                        side_effect=OSError(101, 'Network is unreachable')):
            self.win._choice_set('kind', 'modem', rerender=True)
            self.win._next()
            self.assertTrue(self._wait(lambda: 'modem' in self.run.probe_results))
        self.assertEqual(self.run.probe_results['modem'].text_key, 'wz_pr_tcp_error')
        self.root.update()
        self.assertTrue(str(self.win._probe_labels['modem'].cget('text')).startswith('⚠'))
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'stations')
        self.assertIsNotNone(socket)

    def test_hunt_radio_tick_dropped_after_back_and_change(self):
        """ hunt 22.12.: tick 'start now' in the preview, go back, change the port kind, forward again:
        the tick is off and the preview box shows it off (here: the modem port changes) """
        self.win._choice_set('kind', 'modem', rerender=True)
        while not self.run.is_preview():
            self.assertTrue(self.run.next(), self.run.errors)
        self.win.render()
        radio = self._all(self.win._body, ttk.Checkbutton)
        radio[-1].invoke()
        self.assertTrue(self.run.get('start_now'))
        self.win._goto('modem')
        self.win._vars['modem_port'].set('10095')
        while not self.run.is_preview():
            self.assertTrue(self.run.next(), self.run.errors)
        self.win.render()
        self.assertFalse(self.run.get('start_now'))
        box = self._all(self.win._body, ttk.Checkbutton)[-1]
        self.assertNotIn('selected', box.state())


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestBeaconWizardWindow(unittest.TestCase):
    """ W3: calls of the chosen port, text over several lines with a byte counter, the switch-on
    box only in the preview radio block. """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        from core.wizard import beacon_wizard
        ports = {0: {'parm_PortName': 'Modem', 'parm_StationCalls': ['MD1ABC', 'MD2NOD']},
                 1: {'parm_PortName': 'AXIP', 'parm_StationCalls': ['MD2NOD']}}
        wizard = beacon_wizard.build(ports, ['MD1ABC', 'MD2NOD'])
        self.applied = []
        wizard.apply = lambda state, ctx: self.applied.append(dict(state)) or [
            ApplyResult(True, 'wz_res_bw_saved', ('MD2NOD', 'BEACON', 1))]
        self.run = WizardRun(wizard)
        from gui.wizard.tk_wizard import WizardWindow
        self.win = WizardWindow(self.run, master=self.root, lang=0, lang_key='')
        self.root.update_idletasks()


    def _all(self, widget, cls):
        out = []
        for child in widget.winfo_children():
            if isinstance(child, cls):
                out.append(child)
            out += self._all(child, cls)
        return out

    def test_walk(self):
        self.assertEqual(self.run.current_step().id, 'port')
        self.win._vars['port_id'].set('1: AXIP')
        self.win._choice_set('port_id', 1)
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'call')
        self.assertEqual(self.win._vars['own_call'].get(), 'MD2NOD')
        self.assertEqual(list(self.win._body.nametowidget(str(self._all(self.win._body, ttk.Combobox)[0]))
                              .cget('values')), ['MD2NOD'])
        self.win._next()
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'text')
        memo = self._all(self.win._body, tk.Text)
        self.assertEqual(len(memo), 1)
        self.assertEqual(memo[0].get('1.0', 'end-1c'), 'MD2NOD - $ver')
        memo[0].delete('1.0', 'end')
        memo[0].insert('1.0', 'MD2NOD\nQTH Testhausen')
        self.root.update()
        self.assertEqual(self.run.get('text'), 'MD2NOD\nQTH Testhausen')
        labels = [str(lbl.cget('text')) for lbl in self._all(self.win._body, ttk.Label)]
        self.assertIn('21/256', labels)
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'interval')
        self.assertNotIn('enable_now', self.win._vars)      # sends-field: preview only
        self.win._next()
        self.assertTrue(self.run.is_preview())
        radio = self._all(self.win._body, ttk.Checkbutton)
        self.assertEqual(len(radio), 1)
        radio[0].invoke()
        self.assertTrue(self.run.get('enable_now'))
        self.win._finish()
        self.assertTrue(self.run.is_done())
        self.assertEqual(len(self.applied), 1)
        self.assertEqual((self.applied[0]['port_id'], self.applied[0]['own_call']), (1, 'MD2NOD'))

if __name__ == '__main__':
    unittest.main()


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestFileReportChecklist(unittest.TestCase):
    """ W17 additions: file field with 'choose file', report button in the preview, checklist on the done
    page that can be saved as text. """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        from core.wizard.model import KIND_FILE, Field, Step, Wizard
        steps = [Step('file', 'wz_cw_title', fields=[Field('path', KIND_FILE, 'wz_btn_browse', required=True)])]
        wizard = Wizard('rc', 'wz_cw_title', steps, lambda s: [], lambda s, c: [ApplyResult(True, 'wz_res_cw_saved')],
                        report=lambda s: 'REPORT-LINE', checklist=lambda s, r: [('Routing', ['Z. 3 PAR 5'])])
        self.run = WizardRun(wizard)
        from gui.wizard.tk_wizard import WizardWindow
        self.win = WizardWindow(self.run, master=self.root, lang=0)
        self.root.update_idletasks()


    def _texts(self, widget=None):
        widget = widget or self.win.win
        out = []
        for child in widget.winfo_children():
            if isinstance(child, (ttk.Label, ttk.Button, ttk.Checkbutton)):
                out.append(str(child.cget('text')))
            out += self._texts(child)
        return out

    def test_walk(self):
        import tempfile
        self.assertIn('Datei wählen …', self._texts())
        with mock.patch('tkinter.filedialog.askopenfilename', return_value='/tmp/node.tnb'):
            btn = [w for w in self._all(self.win.win) if isinstance(w, ttk.Button)
                   and w.cget('text') == 'Datei wählen …'][0]
            btn.invoke()
        self.assertEqual(self.run.get('path'), '/tmp/node.tnb')
        self.win._next()
        self.assertTrue(self.run.is_preview())
        self.assertIn('Bericht ansehen', self._texts())
        top = self.win._show_text('Bericht ansehen', self.run.report())
        text = [w for w in self._all(top) if isinstance(w, tk.Text)][0]
        self.assertIn('REPORT-LINE', text.get('1.0', 'end'))
        top.destroy()
        self.win._finish()
        texts = self._texts()
        self.assertIn('Bitte noch von Hand erledigen:', texts)
        self.assertIn('Z. 3 PAR 5', texts)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'todo.txt')
            with mock.patch('tkinter.filedialog.asksaveasfilename', return_value=path):
                self.win._save_checklist()
            with open(path, encoding='utf-8') as fh:
                self.assertEqual(fh.read(), 'Routing\n  [ ] Z. 3 PAR 5\n')

    def _all(self, widget):
        out = []
        for child in widget.winfo_children():
            out.append(child)
            out += self._all(child)
        return out

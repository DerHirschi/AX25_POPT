"""
Testwache R72 (KOORDINATION): BLIND tests of the window "Fern-GPIO" (SKIZZE_FERN_GPIO 4-5, entries
GUI-2>TESTWACHE-3), without the code: the window sends nothing on opening, every switch asks first (win.confirm;
None = cancelled, nothing sent), from the remote GUI nothing reaches core_link, the click menu offers durations
only within the LIST limits. core_link is a stand-in; the rows come from the REAL GpioClient over two real hubs
(harness of test_tw_prp_gpio_spec.Mixed) so their shape is the real one.
"""
import cli  # noqa: F401
import importlib.util
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_tw_prp_gpio_spec import Mixed, OPER, PI

SENDING = {'refresh', 'set', 'pulse'}


def there():
    return importlib.util.find_spec('gui.automation.guiRemoteGpio') is not None


@unittest.skipUnless(there(), 'remote GPIO window not built')
class Window(Mixed):
    test_old_pi_no_answer_nothing_switched = test_new_pi_refresh_and_switch = None
    REMOTE = False

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        super().setUp()
        self.pi.register_service(1, 'GPIO', self.handler, max_digis=2)
        _cl, c = self.client()
        c.refresh()
        self._run(rounds=20, step=10.0)
        self.rows = c.rows()
        self.sent = []
        self.touched = []
        test = self

        def query(win, name, **a):
            test.touched.append(('query', name, a))
            if name == 'prp.gpio_client':
                return test.rows
            if name == 'prp.ui_keys':
                return {'usable': True, 'pairs': [[OPER, PI]], 'more': False}
            return None

        self.pending = []

        def query_async(win, name, done, **a):
            """ like core_link: done(ok, error, value) in a later collector round (see flush) """
            test.touched.append(('query_async', name, a))
            test.pending.append((done, query(win, name, **a)))
            test.touched.pop(-1)            # query() above recorded it twice
            return len(test.pending)

        def call_result(win, name, done, **a):
            test.touched.append(('call_result', name, a))
            test.sent.append(a.get('op'))
            done(True, '', {'ok': True, 'dropped': 0})
            return 1, ''        # (job, reason) like core_link

        def call(win, name, **a):
            test.touched.append(('call', name, a))
            test.sent.append(a.get('op'))
        import gui.automation.guiRemoteGpio as gw
        self.gw = gw
        ps = [patch('gui.settings.core_link.query', query), patch('gui.settings.core_link.call_result', call_result),
              patch('gui.settings.core_link.query_async', query_async, create=True),
              patch('gui.settings.core_link.call', call),
              patch('gui.settings.core_link.remote', lambda win: test.REMOTE),
              patch.object(gw, 'TICK_MS', 10 ** 7),
              patch.object(gw, 'mirror_of', lambda owner: SimpleNamespace(
                  get_port_CFGs=lambda: {0: {'parm_PortName': 'P0', 'parm_StationCalls': [OPER]}}))]
        for p in ps:
            p.start()
            self.addCleanup(p.stop)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(remote_gpio_win=None))
        self.win = gw.RemoteGpioWin(root_win)
        self.addCleanup(self._close)
        self.flush()

    def flush(self, rounds=5):
        """ the collector rounds: deliver the async answers in the Tk thread, then let Tk run """
        for _ in range(rounds):
            todo, self.pending = self.pending, []
            for done, value in todo:
                done(True, '', value)
            self.root.update()
            if not self.pending:
                break

    def _close(self):
        try:
            self.win.destroy()
        except Exception:       # noqa
            pass

    def pins(self):
        rows = self.win._rows
        return rows.get('pins', []) if isinstance(rows, dict) else list(rows or [])

    def pick(self, bcm):
        row = [r for r in self.pins() if isinstance(r, dict) and r.get('bcm') == bcm]
        self.assertTrue(row, self.win._rows)
        self.win._click(row[0]['phys'])
        self.flush()
        return row[0]


class Local(Window):
    def test_nothing_sent_on_open(self):
        self.win._tick()
        self.assertFalse(SENDING & set(self.sent), self.sent)

    def test_cancel_sends_nothing(self):
        self.pick(17)
        self.win.confirm = lambda row, item, spec=None: None
        for op in ('on', 'off', 'pulse', 'on_for'):
            with self.subTest(op=op):
                try:
                    self.win._detail_op(op)
                except Exception:       # noqa: a grey button may refuse
                    pass
        self.assertFalse({'set', 'pulse'} & set(self.sent), self.sent)

    def test_confirm_then_sent(self):
        self.pick(17)
        asked = []
        self.win.confirm = lambda row, item, spec=None: asked.append(item) or True
        self.win._detail_op('on')
        self.assertTrue(asked, 'every switch asks first')
        self.assertIn('set', self.sent)

    def test_menu_within_limits(self):
        row = self.pick(17)
        from gui.automation import remote_gpio_view as v
        items = v.switch_menu(row)
        self.assertTrue(items)
        for it in items:
            mx = getattr(it, 'max_value', None)
            dur = getattr(it, 'dur', None)
            if it.op == 'pulse' and mx is not None:
                self.assertLessEqual(mx, row.get('max_pulse_ms') or 0, it)
            if it.op in ('set', 'on_for', 'on') and mx is not None and row.get('max_on_s'):
                self.assertLessEqual(mx, row['max_on_s'] / 60.0 + 1e-9 if mx <= row['max_on_s'] / 60.0 + 1
                                     else row['max_on_s'], it)
            if dur is not None and row.get('max_on_s'):
                self.assertLessEqual(dur, row['max_on_s'], it)

    def test_input_and_locked_no_menu(self):
        from gui.automation import remote_gpio_view as v
        for bcm in (27, 5):
            r = [x for x in self.pins() if isinstance(x, dict) and x.get('bcm') == bcm]
            if r:
                with self.subTest(bcm=bcm):
                    self.assertEqual(list(v.switch_menu(r[0])), [])


class Remote(Window):
    REMOTE = True

    def test_no_core_call_from_remote(self):
        self.win._tick()
        try:
            self.pick(17)
            self.win.confirm = lambda row, item, spec=None: True
            self.win._detail_op('on')
        except AssertionError:
            pass
        except Exception:       # noqa: refusal is fine
            pass
        self.assertEqual([t for t in self.touched if t[0] != 'query' or t[1] not in ('prp.ui_keys',)], [],
                         self.touched)


if __name__ == '__main__':
    unittest.main()

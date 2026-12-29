"""B17 (gap audit group B, user 29.12.: before the release; prp.md D.10 'local'): the console dialog of PRP > Options
shows the running console (prp.shell_state.session: owner, age, idle) beside the brake and ends it with 'End session'
(prp.shell_end, DEV-PRP 07d832c06). It asks first and names the call (SECURITY>PRP-105 KANN 2); 'No' sends nothing.
Without a session, with an odd answer or without the core the button is greyed. Counter-checks: no send without the
question's yes, no button without a session."""
import os
import tkinter as tk
import unittest

from cfg.string_tab import STR_TABLE
from gui.settings import prp_shell_section as ps
from test_gui_prp_shell_section import FakeProxy

KEYS = ('prp_sh_session', 'prp_sh_session_short', 'prp_sh_session_none', 'prp_sh_session_end', 'prp_sh_session_ask',
        'prp_sh_session_ended', 'prp_sh_session_gone', 'prp_sh_session_tip')
SESSION = {'owner': 'MD1ABC-15', 'age_s': 754, 'idle_s': 61}


def de(key):
    return STR_TABLE[key][0]


class TkFree(unittest.TestCase):
    def test_texts_eleven_languages_same_fields(self):
        for key in KEYS:
            with self.subTest(key=key):
                row = STR_TABLE[key]
                self.assertEqual(len(row), 11)
                self.assertTrue(all(row))
                self.assertEqual({t.count('{}') for t in row}, {row[0].count('{}')})

    def test_session_of_odd_answers(self):
        for state in (None, {}, {'session': None}, {'session': 'x'}, {'session': {'owner': ''}},
                      {'session': {'owner': '  '}}, {'session': []}):
            with self.subTest(state=state):
                self.assertIsNone(ps.session_of(state))
        self.assertEqual(ps.session_of({'session': SESSION}), SESSION)

    def test_session_text(self):
        self.assertEqual(ps.session_text(de, SESSION), de('prp_sh_session').format('MD1ABC-15', 12, 1))
        self.assertEqual(ps.session_text(de, None), de('prp_sh_session_none'))
        odd = {'owner': 'MD1ABC\n-15\tX' + 'Y' * 40, 'age_s': 'x', 'idle_s': -5}
        text = ps.session_text(de, odd)
        self.assertNotIn('\n', text)
        self.assertIn(de('prp_sh_session').format(('MD1ABC -15 X' + 'Y' * 40)[:ps.OWNER_MAX], 0, 0), text)


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class InDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.asked = []
        self.answer = True

    def section(self, proxy):
        def ask(title, text):
            self.asked.append((title, text))
            return self.answer
        sec = ps.PRPShellSection(self.root, de, own_calls=['MD2XYZ'], proxy=proxy, ask=ask)
        sec.pack()
        self.root.update()
        return sec

    @staticmethod
    def disabled(widget) -> bool:
        return widget.instate(['disabled'])

    def test_line_and_end_with_question(self):
        proxy = FakeProxy(dict(FakeProxy().st, session=dict(SESSION)))
        sec = self.section(proxy)
        self.assertEqual(sec.session_label.cget('text'), de('prp_sh_session_short').format('MD1ABC-15', 12))
        self.assertEqual(sec._session_tip.text, de('prp_sh_session').format('MD1ABC-15', 12, 1))   # idle in the tip
        self.assertFalse(self.disabled(sec.end_button))
        proxy.answer = (True, '', {'ended': True, 'owner': 'MD1ABC-15'})

        def ended(name, done, **args):
            proxy.sent.append((name, dict(args)))
            proxy.st['session'] = None              # the core ended it
            done(*proxy.answer)
        proxy.send = ended
        sec.end_button.invoke()
        self.assertEqual(len(self.asked), 1)
        self.assertIn('MD1ABC-15', self.asked[0][1])                # the question names the call
        self.assertEqual(proxy.sent, [('prp.shell_end', {})])
        self.assertEqual(sec.msg.cget('text'), de('prp_sh_session_ended').format('MD1ABC-15'))
        self.assertEqual(sec.session_label.cget('text'), de('prp_sh_session_none'))    # read again
        self.assertTrue(self.disabled(sec.end_button))

    def test_counter_no_sends_nothing(self):
        proxy = FakeProxy(dict(FakeProxy().st, session=dict(SESSION)))
        sec = self.section(proxy)
        self.answer = False
        sec.end_button.invoke()
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(proxy.sent, [])
        self.assertFalse(self.disabled(sec.end_button))

    def test_already_gone_and_error(self):
        proxy = FakeProxy(dict(FakeProxy().st, session=dict(SESSION)))
        sec = self.section(proxy)
        proxy.answer = (True, '', {'ended': False, 'owner': ''})
        sec.end_session()
        self.assertEqual(sec.msg.cget('text'), de('prp_sh_session_gone'))
        proxy.answer = (False, 'refused', {})
        sec.end_session()
        self.assertIn('refused', sec.msg.cget('text'))

    def test_counter_no_session_no_button(self):
        sec = self.section(FakeProxy())
        self.assertEqual(sec.session_label.cget('text'), de('prp_sh_session_none'))
        self.assertTrue(self.disabled(sec.end_button))
        self.assertFalse(sec.end_session())
        self.assertEqual(self.asked, [])

    def test_no_core_greyed(self):
        sec = self.section(FakeProxy(fail="only at the core's computer"))
        self.assertTrue(self.disabled(sec.end_button))
        self.assertEqual(sec.session_label.cget('text'), de('prp_sh_session_none'))


if __name__ == '__main__':
    unittest.main()

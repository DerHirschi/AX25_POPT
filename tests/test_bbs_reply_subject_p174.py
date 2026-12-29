"""PRIO 174 (KOORDINATION>BBS-218, user): the subject of a reply counts up like other boxes do -
'X' -> 'Re: X' -> 'Re^2: X' -> 'Re^3: X'. One function (bbs/bbs_subject.py) for the message center, the window
'New mail' and the box CLI; spec doc/protokolle/bbs_forward.md 3.25. Invented calls (MD<n>xxx) only."""
import unittest
from types import SimpleNamespace

from bbs import bbs_subject as bs


class TestCount(unittest.TestCase):
    def test_up_from_nothing(self):
        subject = 'Abwesenheit'
        seen = []
        for _ in range(4):
            subject = bs.reply_subject(subject)
            seen.append(subject)
        self.assertEqual(seen, ['Re: Abwesenheit', 'Re^2: Abwesenheit', 'Re^3: Abwesenheit', 'Re^4: Abwesenheit'])

    def test_forms_of_other_boxes(self):
        for given, want in (('Re: x', 'Re^2: x'), ('RE: x', 'Re^2: x'), ('re: x', 'Re^2: x'), ('RE:x', 'Re^2: x'),
                            ('Re :  x', 'Re^2: x'), ('Re^2: x', 'Re^3: x'), ('RE^9: x', 'Re^10: x'),
                            ('Re^ 3 : x', 'Re^4: x'), ('Re[2]: x', 'Re^3: x'), ('Re(4): x', 'Re^5: x'),
                            ('AW: x', 'Re^2: x'), ('Aw: Re: x', 'Re^3: x'), ('Re: Re: Re: x', 'Re^4: x'),
                            ('Re^2: AW: x', 'Re^4: x'), ('Re^0: x', 'Re^2: x')):
            self.assertEqual(bs.reply_subject(given), want, given)

    def test_not_a_reply_prefix(self):
        """ counter-check: only Re/AW at the start count - a word that begins with re, Fwd/WG, a rubric stay text """
        for given, want in (('Rest: x', 'Re: Rest: x'), ('Reply x', 'Re: Reply x'), ('Fwd: x', 'Re: Fwd: x'),
                            ('WG: x', 'Re: WG: x'), ('[NEWS] x', 'Re: [NEWS] x'), ('x Re: y', 'Re: x Re: y'),
                            ('Re^x: y', 'Re: Re^x: y'), ('Are: y', 'Re: Are: y')):
            self.assertEqual(bs.reply_subject(given), want, given)

    def test_empty_and_bytes(self):
        self.assertEqual(bs.reply_subject(''), 'Re:')
        self.assertEqual(bs.reply_subject(None), 'Re:')
        self.assertEqual(bs.reply_subject('Re:'), 'Re^2:')
        self.assertEqual(bs.reply_subject(b'Re: \xe4'), 'Re^2: \xe4')     # stored subjects are latin-1
        self.assertEqual(bs.reply_subject('  Re: x  '), 'Re^2: x')

    def test_count_bound(self):
        self.assertEqual(bs.reply_subject('Re^999999: x'), 'Re^9999: x')
        self.assertEqual(bs.reply_subject('Re^9999: x'), 'Re^9999: x')


class TestCopyMark(unittest.TestCase):
    def test_cp_stays_in_front(self):
        self.assertEqual(bs.reply_subject('CP SYSOP: Abwesenheit'), 'CP SYSOP: Re: Abwesenheit')
        self.assertEqual(bs.reply_subject('CP SYSOP: Re: Abwesenheit'), 'CP SYSOP: Re^2: Abwesenheit')
        self.assertEqual(bs.reply_subject('CP MD2ABC: Re^2: x'), 'CP MD2ABC: Re^3: x')
        self.assertEqual(bs.reply_subject('cp md2abc : re: x'), 'CP MD2ABC: Re^2: x')
        self.assertEqual(bs.reply_subject('CP MD2ABC-5: x'), 'CP MD2ABC-5: Re: x')

    def test_cp_only_at_the_start(self):
        """ counter-check: 'CP' later in the text, or without a call, is text """
        self.assertEqual(bs.reply_subject('Re: CP MD2ABC: x'), 'Re^2: CP MD2ABC: x')
        self.assertEqual(bs.reply_subject('CP: x'), 'Re: CP: x')
        self.assertEqual(bs.reply_subject('CPU MD2ABC: x'), 'Re: CPU MD2ABC: x')


class TestLength(unittest.TestCase):
    def test_end_of_the_text_is_cut(self):
        text = 'A' * 70 + 'ENDE'
        got = bs.reply_subject('Re^9: ' + text)
        self.assertEqual(len(got), bs.SUBJECT_MAX)
        self.assertTrue(got.startswith('Re^10: AAAA'))
        self.assertNotIn('ENDE', got)
        cp = bs.reply_subject('CP MD2ABC: Re: ' + 'B' * 90)
        self.assertEqual(len(cp), bs.SUBJECT_MAX)
        self.assertTrue(cp.startswith('CP MD2ABC: Re^2: BBB'))

    def test_short_subject_is_not_cut(self):
        self.assertEqual(bs.reply_subject('x' * 75), 'Re: ' + 'x' * 75)          # 79 exactly
        self.assertEqual(len(bs.reply_subject('x' * 76)), bs.SUBJECT_MAX)

    def test_same_bound_as_submit(self):
        from bbs.bbs_submit import SUBJECT_MAX
        self.assertEqual(bs.SUBJECT_MAX, SUBJECT_MAX)


class TestOneFunctionEverywhere(unittest.TestCase):
    def test_cli_and_center_use_it(self):
        from bbs import bbs_fnc
        from gui.msgcenter import compose_model as cm
        from cli.cli_frontends import cliBOX
        self.assertIs(bbs_fnc.reply_subject, bs.reply_subject)
        self.assertIs(cliBOX.reply_subject, bs.reply_subject)
        for given in ('x', 'Re: x', 'CP SYSOP: Re^2: x', 'AW: Re: x'):
            self.assertEqual(cm.reply_subject(given), bs.reply_subject(given), given)

    def test_window_new_mail_reply(self):
        """ guiBBS_newMSG: the reply of a mail (not a draft) counts up; before it took the subject unchanged """
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG

        class Var:
            def __init__(self, value=''):
                self.value = value

            def set(self, value):
                self.value = value

            def get(self):
                return self.value
        win = SimpleNamespace(
            _reply_msg={'to_call': 'MD1USR', 'to_bbs': '', 'from_call': 'MD2ABC', 'from_bbs': 'MD2BBS', 'typ': 'P',
                        'subject': 'CP SYSOP: Re: Abwesenheit', 'msg': b'Hallo', 'enc': 'UTF-8', 'time': '28.12.'},
            _msg_typ_var=Var(), _to_call_var=Var(), _subject_var=Var(), _var_encoding=Var(),
            _text=SimpleNamespace(insert=lambda *_a: None, focus_set=lambda: None), _preset_sender=lambda _c: None)
        BBS_newMSG._data_for_reply_msg(win)
        self.assertEqual(win._subject_var.get(), 'CP SYSOP: Re^2: Abwesenheit')
        self.assertEqual(win._to_call_var.get(), 'MD2ABC@MD2BBS')

    def test_pure_module(self):
        import ast
        import inspect
        tree = ast.parse(inspect.getsource(bs))
        names = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(names | {m for m in mods if m}, {'re'})


if __name__ == '__main__':
    unittest.main()

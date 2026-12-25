"""N162 (5), user decision 25.12. via coordination: line breaks in the APRS beacon text become spaces - in the
sent beacon (also after $Var replacement) and when the settings store the text. Fakes only, nothing sent."""
import unittest
from unittest import mock

from ax25aprs.aprs_checks import beacon_text_one_line
from schedule.tasks.APRSbeaconTask import APRSbeaconTask


class TestOneLine(unittest.TestCase):
    def test_cases(self):
        for text, want in (('a\nb', 'a b'), ('a\r\nb', 'a b'), ('a\rb', 'a b'), ('a\n\nb', 'a  b'),
                           ('plain', 'plain'), ('', ''), (None, '')):
            with self.subTest(text=text):
                self.assertEqual(beacon_text_one_line(text), want)


class TestBeaconTask(unittest.TestCase):
    def _sent_text(self, text, var_text=None):
        ais = mock.Mock(spec=['send_it', 'count_stat'])
        handler = mock.Mock()
        handler.get_aprs_ais.return_value = ais
        seen = []
        task = APRSbeaconTask(handler, {'be_text': text, 'be_ports': [0], 'be_from': 'MD9OWN', 'be_via': '',
                                        'be_wide': 1})

        def build(cfg):
            seen.append(cfg['be_text'])
            return '!5130.00N/00730.00E-' + cfg['be_text']
        repl = (lambda t, **kw: var_text) if var_text is not None else (lambda t, **kw: t)
        with mock.patch('schedule.tasks.APRSbeaconTask.replace_StringVARS', side_effect=repl), \
                mock.patch.object(APRSbeaconTask, '_build_aprs_beacon', side_effect=build):
            task.send_it()
        return seen[0], ais.send_it.call_args[0][0]['raw_message_text']

    def test_line_break_in_text(self):
        comment, raw = self._sent_text('PoPT\nnode')
        self.assertEqual(comment, 'PoPT node')
        self.assertNotIn('\r', raw)
        self.assertNotIn('\n', raw)

    def test_line_break_from_variable(self):
        comment, _raw = self._sent_text('$wx', var_text='5 C\r\n80 %')
        self.assertEqual(comment, '5 C 80 %')

    def test_conf_keeps_placeholder(self):
        conf = {'be_text': '$wx\nx', 'be_ports': [], 'be_from': 'MD9OWN'}
        task = APRSbeaconTask(mock.Mock(), conf)
        with mock.patch('schedule.tasks.APRSbeaconTask.replace_StringVARS', side_effect=lambda t, **kw: t), \
                mock.patch.object(APRSbeaconTask, '_build_aprs_beacon', return_value='!x'):
            task.send_it()
        self.assertEqual(task._conf['be_text'], '$wx\nx')       # T1: the stored text is not changed


if __name__ == '__main__':
    unittest.main()

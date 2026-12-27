"""R70 KOORDINATION>CORE-143: the channel topic in the converse window - engine.snapshot carries 'topic' (text);
converse.win_view (operator) leaves it empty for secret (s) and private (p) channels, like for a non-member in
Converse, and masks addresses in it; converse.win_state (admin) shows it. Addresses RFC 5737.
Counter check: without _topic_seen in redact test_operator_no_text_of_secret_or_private fails."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

import converse.converse_ui_port as CP
from converse.engine import ConverseEngine
from tests.test_converse_engine import Clock, User


class TestTopic(unittest.TestCase):
    def setUp(self):
        self.eng = ConverseEngine(hostname='md1nod', version='9.9', clock=Clock())
        self.a = User(self.eng, 'MD1AAA-2')
        self.a.say('/topic Funkwetter 192.0.2.7')
        for number, flag in ((5, 's'), (6, 'p'), (7, 't')):
            self.a.say(f'/join {number}')
            self.a.say(f'/topic geheim {number}')
            self.a.say(f'/mode {number} +{flag}')
        self.a.out()

    def channels(self, pic):
        return {c['number']: c for c in pic['snapshot']['channels']}

    def test_engine_snapshot_has_the_text(self):
        rows = {c['number']: c for c in self.eng.snapshot()['channels']}
        self.assertEqual(rows[0]['topic'], 'Funkwetter 192.0.2.7')
        self.assertIn('s', rows[5]['flags'])
        self.assertIn('p', rows[6]['flags'])
        self.assertEqual(rows[5]['topic'], 'geheim 5')

    def test_admin_sees_every_topic(self):
        rows = self.channels({'snapshot': self.eng.snapshot()})
        self.assertEqual({n: rows[n]['topic'] for n in (5, 6, 7)}, {5: 'geheim 5', 6: 'geheim 6', 7: 'geheim 7'})

    def test_operator_no_text_of_secret_or_private(self):
        rows = self.channels(CP.redact({'snapshot': self.eng.snapshot()}))
        self.assertEqual((rows[5]['topic'], rows[6]['topic']), ('', ''))
        self.assertTrue(rows[5]['topic_set'])               # set or not stays
        self.assertEqual(rows[7]['topic'], 'geheim 7')      # an other flag: the text

    def test_operator_addresses_masked(self):
        rows = self.channels(CP.redact({'snapshot': self.eng.snapshot()}))
        self.assertTrue(rows[0]['topic'].startswith('Funkwetter '))
        self.assertNotIn('192.0.2.7', rows[0]['topic'])


if __name__ == '__main__':
    unittest.main()

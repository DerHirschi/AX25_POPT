import cli  # noqa: F401
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from cli_fake import make_cli


class TestLocAnswer(unittest.TestCase):
    """ LOC <locator>: the km value is shown only when a distance is known (was swapped). """
    def run_loc(self, distance):
        c, _sent = make_cli('NODE')
        mod = c._user_db_cmds
        ent = SimpleNamespace(LOC='', Distance=0, last_edit='', call_str='MD1USR')
        db = MagicMock()
        db.set_distance.side_effect = lambda call: setattr(ent, 'Distance', distance)
        mod._user_db_ent, mod._user_db = ent, db
        c.set_parameter([b'JO40AA'])
        return mod.cmd_set_loc(), ent

    def test_with_distance(self):
        out, ent = self.run_loc(123.4)
        self.assertEqual(ent.LOC, 'JO40AA')
        self.assertIn('JO40AA > 123 km', out)

    def test_without_distance(self):
        for distance in (0, None):
            out, _ent = self.run_loc(distance)
            self.assertIn('JO40AA', out)
            self.assertNotIn('km', out)


if __name__ == '__main__':
    unittest.main()

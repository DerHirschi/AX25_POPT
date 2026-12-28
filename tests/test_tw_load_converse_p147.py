"""
Testwache PRIO 147, part Converse: converse.win_state / converse.win_view (slow, RESULT_MAX_BYTES) with many local
and remote users, channels and destinations. Blind: the answer fits or the job refuses it with a text ('result too
large'), never a broken connection; the numbers show from which factor the window gets no picture. x1 (start value
of this part): 25 local and 25 remote users, 20 channels, 5 links. Calls MD<n>xxx.
"""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace

import converse.converse_ui_port  # noqa: F401
import tw_bloat_p147 as bl
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import RESULT_MAX_BYTES, _sized
from test_tw_load_mh_p147 import ask, note


def conv_core(factor):
    conv = bl.ConvStub(bl.BASE['conv_local'] * factor, bl.BASE['conv_remote'] * factor,
                       min(bl.BASE['conv_channels'] * factor, 32767), bl.BASE['conv_links'] * factor)
    return SimpleNamespace(get_loConverse=lambda: conv)


class Sizes(unittest.TestCase):
    def test_picture_fits_or_is_refused_with_a_text(self):
        for factor in bl.FACTORS:
            core = conv_core(factor)
            for name in ('converse.win_state', 'converse.win_view'):
                with self.subTest(factor=factor, name=name):
                    try:
                        value, dt = bl.timed(lambda: _sized(name, ask(core, name)))
                    except JobFailed as ex:
                        self.assertIn('too large', str(ex))
                        note(name, f'x{factor}', 'refused', ex)
                        continue
                    self.assertIsNotNone(value, 'the stub converse is seen')
                    size = bl.wire_size(value)
                    note(name, f'x{factor}', f'{size} bytes', f'{dt:.3f} s')
                    self.assertLessEqual(size - 32, RESULT_MAX_BYTES)

    def test_x1_picture_complete(self):
        value = ask(conv_core(1), 'converse.win_state')
        self.assertEqual(len(value['snapshot']['users']), bl.BASE['conv_local'])
        self.assertEqual(len(value['snapshot']['remote_users']), bl.BASE['conv_remote'])


if __name__ == '__main__':
    unittest.main()

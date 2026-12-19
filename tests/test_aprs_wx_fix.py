"""APRS-WX correction of common station bugs (F9): only the WX fields are touched."""
import unittest

import aprslib

from aprs_fakes import CfgStore, aprs_cfg_patch
from ax25aprs.aprs_wx import APRSwx

HEAD = 'MD1AAA>APRS:@191200z5130.00N/00730.00E_090/005g010t050'


def fix(info):
    pack = aprslib.parse(HEAD + info)
    pack.update(locator='JO31aa', distance=12.0, port_id='0', rx_time=None)
    return APRSwx._correct_wrong_wx_data(pack)


class TestWxFix(unittest.TestCase):

    def setUp(self):
        self._p = aprs_cfg_patch(CfgStore())
        self._p.__enter__()

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def test_humidity_and_pressure_fixed(self):
        pack = fix('h100b9876 wx')
        self.assertEqual(pack['weather']['humidity'], 100)
        self.assertEqual(pack['weather']['pressure'], 987.6)
        self.assertEqual(pack['raw'], HEAD + 'h00b09876 wx')
        self.assertEqual((pack['locator'], pack['port_id']), ('JO31aa', '0'))

    def test_comment_not_touched(self):
        pack = fix('h45b10132 web9 and h100b')
        self.assertEqual(pack['raw'], HEAD + 'h45b10132 web9 and h100b')

    def test_valid_packet_unchanged(self):
        pack = fix('h00b09876 wx')
        self.assertEqual(pack['raw'], HEAD + 'h00b09876 wx')


if __name__ == '__main__':
    unittest.main()

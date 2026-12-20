"""
AX25Frame.get_frame_conf builds a new dict per call without a deepcopy of the whole dict (load test S7):
changing a returned conf must still not reach the frame or a later conf. Calls are free inventions.
"""
import unittest

from ax25.ax25_l2.ax25dec_enc import AX25Frame, Call


def frame():
    f = AX25Frame()
    f.from_call.call = 'MD2BBB'
    f.to_call.call = 'MD3CCC'
    via = Call()
    via.call = 'MD1DIG'
    f.via_calls = [via]
    f.ctl_byte.cmd = True
    f.ctl_byte.UIcByte()
    f.payload = b'hello'
    f.encode_ax25frame()
    return f


class TestFrameConfCopy(unittest.TestCase):
    def test_lists_and_netrom_dict_are_not_shared(self):
        f = frame()
        f._netrom_cfg = {'nodes': [{'call': 'MD4NOD'}]}
        conf = f.get_frame_conf()
        conf['via_calls_str'].append('MD9XXX')
        conf['via_calls_str_c_bit'].clear()
        conf['netrom_cfg']['nodes'][0]['call'] = 'CHANGED'
        again = f.get_frame_conf()
        self.assertEqual(again['via_calls_str'], ['MD1DIG'])
        self.assertEqual(again['via_calls_str_c_bit'], [('MD1DIG', False)])
        self.assertEqual(f._netrom_cfg['nodes'][0]['call'], 'MD4NOD')
        self.assertEqual(again['netrom_cfg']['nodes'][0]['call'], 'MD4NOD')

    def test_values(self):
        conf = frame().get_frame_conf()
        self.assertEqual((conf['from_call_str'], conf['to_call_str'], conf['ctl_flag'], conf['payload']),
                         ('MD2BBB', 'MD3CCC', 'UI', b'hello'))
        self.assertIsNot(frame().get_frame_conf(), conf)


if __name__ == '__main__':
    unittest.main()

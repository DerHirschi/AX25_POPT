"""
KOORDINATION (Fehlerjagd r42 b): the message number counter is saved as soon as a number is given out, not only
at the runtime sync every 300 s. Before, a crash in between set the counter back and the next message got a
number already used (the receiver takes it for a duplicate). Book-keeping only: what is sent stays the same.
Example calls MD<n>xxx only; the runtime file is never written (fakes take a snapshot).
"""
import pickle
import time
import unittest

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main


class TestCounterSaved(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.main, self.handler = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        self.sms = self.main.aprs_sms

    @staticmethod
    def pack(dest):
        return {'from': 'MD9OWN', 'to': 'APZPOP', 'addresse': dest, 'port_id': '0', 'path': ['WIDE1-1']}

    def saves(self, count, timeout=3.0):
        deadline = time.time() + timeout
        while len(self.store.runtime_saves) < count and time.time() < deadline:
            time.sleep(0.01)
        return self.store.runtime_saves

    def test_saved_at_once_and_a_crash_keeps_the_numbers(self):
        self.sms.send_pn_msg(self.pack('MD1AAA'), 'first', with_ack=True)
        snaps = self.saves(1)
        self.assertEqual(len(snaps), 1)
        on_disk = pickle.loads(snaps[-1])
        first_no = self.sms.aprs_msg_pool['message'][-1]['msgNo']
        self.assertEqual(on_disk['aprs_msg_ack_c'], int(first_no) + 1)
        self.assertEqual(on_disk['aprs_msg_pool']['message'][-1]['msgNo'], first_no)

        # crash right now: the next start reads what is on disk
        self.store.runtime.replace(on_disk)
        main2, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        main2.aprs_sms.send_pn_msg(self.pack('MD1AAA'), 'second', with_ack=True)
        second_no = main2.aprs_sms.aprs_msg_pool['message'][-1]['msgNo']
        self.assertNotEqual(second_no, first_no)

    def test_one_save_per_message_not_per_line(self):
        self.sms.send_pn_msg(self.pack('MD1AAA'), 'x' * 150, with_ack=True)      # three lines, three numbers
        time.sleep(0.3)
        self.assertEqual(len(self.saves(1)), 1)

    def test_no_ack_no_number_no_save(self):
        self.sms.send_pn_msg(self.pack('MD1AAA'), 'plain', with_ack=False)
        time.sleep(0.3)
        self.assertEqual(self.store.runtime_saves, [])

    def test_nothing_sent_differently(self):
        self.sms.send_pn_msg(self.pack('MD1AAA'), 'hi', with_ack=True)
        self.assertEqual(self.handler.ports[0].sent, [])        # the spooler sends, as before
        self.sms._spooler_task()
        self.assertEqual(len(self.handler.ports[0].sent), 1)


if __name__ == '__main__':
    unittest.main()

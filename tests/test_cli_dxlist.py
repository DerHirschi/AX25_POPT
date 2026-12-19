import cli  # noqa: F401
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock

from cli_fake import make_cli


def hist_entry(call, reason=None, unseen_days=0, typ='MHEARD'):
    ent = dict(ts=datetime.now() - timedelta(minutes=5), port_id=0, call_str=call, via='',
               loc='JO40AA', dist=0, typ=typ)
    if reason is not None:
        ent['reason'] = reason
        ent['unseen_days'] = unseen_days
    return ent


class TestDxList(unittest.TestCase):
    """ DXLIST: reason column (STATISTIK>CLI-5) and DXLIST RESET for sysops (STATISTIK>CLI-6). """
    def make(self, sysop=False, trigger=True, with_ack=True):
        c, _sent = make_cli('NODE', sysop=sysop)
        mod = c._my_heard_cmds
        mod._popt_handler = MagicMock()
        mod._popt_handler.get_aprs_ais.return_value = None
        spec = ['dx_alarm_perma_hist', 'dx_alarm_trigger'] + (['acknowledge_dx_alarm'] if with_ack else [])
        mod._mh = MagicMock(spec=spec)
        mod._mh.dx_alarm_trigger = trigger
        mod._mh.dx_alarm_perma_hist = {
            '1': hist_entry('MD1AAA', 'new'),
            '2': hist_entry('MD1BBB', 'lastseen', 12),
            '3': hist_entry('MD1CCC', 'dist'),
            '4': hist_entry('MD1DDD'),                  # entry from before ef076202
        }
        return c, mod

    def run_cmd(self, c, mod, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return mod.cmd_dxlist()

    def test_reason_column(self):
        c, mod = self.make()
        out = self.run_cmd(c, mod)
        rows = [ln for ln in out.split('\r') if 'MD1' in ln]
        self.assertEqual(len(rows), 4, out)
        self.assertIn('Reason', out)
        by_call = {next(w for w in ln.split() if w.startswith('MD1')): ln for ln in rows}
        self.assertTrue(by_call['MD1AAA'].rstrip().endswith('MHEARD new'))
        self.assertTrue(by_call['MD1BBB'].rstrip().endswith('seen 12d'))
        self.assertTrue(by_call['MD1CCC'].rstrip().endswith('dist'))
        self.assertTrue(by_call['MD1DDD'].rstrip().endswith('-'))
        for ln in out.split('\r'):
            self.assertLessEqual(len(ln), 79, ln)

    def test_count_still_works(self):
        c, mod = self.make()
        out = self.run_cmd(c, mod, '2')
        self.assertEqual(len([ln for ln in out.split('\r') if 'MD1' in ln]), 2)

    def test_reset_needs_sysop(self):
        c, mod = self.make(sysop=False)
        out = self.run_cmd(c, mod, 'RESET')
        self.assertIn('Sysop login', out)
        mod._mh.acknowledge_dx_alarm.assert_not_called()

    def test_reset_as_sysop(self):
        c, mod = self.make(sysop=True)
        for arg in ('RESET', 'res', 'R'):
            mod._mh.acknowledge_dx_alarm.reset_mock()
            mod._mh.dx_alarm_trigger = True
            out = self.run_cmd(c, mod, arg)
            self.assertIn('DX alarm reset', out, arg)
            mod._mh.acknowledge_dx_alarm.assert_called_once_with()

    def test_reset_without_active_alarm(self):
        c, mod = self.make(sysop=True, trigger=False)
        out = self.run_cmd(c, mod, 'RESET')
        self.assertIn('No active DX alarm', out)
        mod._mh.acknowledge_dx_alarm.assert_called_once_with()

    def test_reset_without_kernel_support(self):
        c, mod = self.make(sysop=True, with_ack=False)
        out = self.run_cmd(c, mod, 'RESET')
        self.assertIn('not available', out)


if __name__ == '__main__':
    unittest.main()

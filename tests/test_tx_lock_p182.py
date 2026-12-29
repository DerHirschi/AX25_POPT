"""
P182 layer A (KOORDINATION>DIREWOLF-60): core/ext_process/tx_lock - the TX lock between Dire Wolf ports, pure (a
fake clock, no port, no Dire Wolf). The port side (claim before the hand-over, T1 held) follows after the agreement
with DEV-Core.

  * factory: no rule - every claim True; a port in no rule is never locked
  * 'tx' mutual: the other's PTT and its claim (before the PTT line) lock; PTT-off ends the claim; hold_ms after it
  * 'rx': the other's DCD locks; longer than max_ms it is ignored until it drops once (stuck squelch)
  * 'tx' longer than max_ms stays locked, marked stuck (the carrier protection's job, sketch 7.3)
  * unknown state: busy for at most max_ms; a port that is gone locks nothing (fail open)
  * one_way: only ports[0] locks the others, never waits for them
  * fairness: a refused port comes first when the channel is free; a waiter that stopped asking loses its turn
  * one claimant at a time with threads; the rules are checked, a wrong set is not taken
"""
import threading
import unittest

from core.ext_process import tx_lock as tl


class _Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def _lock(**rule):
    clock = _Clock()
    return tl.TxLock([tl.new_rule(ports=[1, 2], **rule)], clock=clock), clock


class TestFactory(unittest.TestCase):
    def test_no_rule(self):
        lock = tl.TxLock()
        lock.note(2, 'tx', True)
        self.assertFalse(lock.active)
        self.assertTrue(lock.claim(1, 5.0))
        self.assertEqual(lock.state(1)['rules'], 0)

    def test_port_in_no_rule(self):
        lock, _c = _lock()
        lock.note(2, 'tx', True)
        self.assertTrue(lock.claim(3, 1.0))
        self.assertEqual(lock.state(3), {'rules': 0, 'locked': False, 'by': [], 'waiting': False})

    def test_switched_off_rule(self):
        lock = tl.TxLock([tl.new_rule(ports=[1, 2], on=False)])
        lock.note(2, 'tx', True)
        self.assertTrue(lock.claim(1))


class TestTx(unittest.TestCase):
    def test_ptt_and_hold(self):
        lock, c = _lock(hold_ms=300)
        lock.note(2, 'tx', True, c.t)
        self.assertFalse(lock.claim(1, 1.0))
        st = lock.state(1)
        self.assertEqual((st['locked'], st['by'][0][:2], st['waiting']), (True, (2, 'tx'), True))
        c.t += 2
        lock.note(2, 'tx', False, c.t)
        c.t += 0.29
        self.assertFalse(lock.claim(1, 1.0), 'hold after PTT-off')
        c.t += 0.02
        self.assertTrue(lock.claim(1, 1.0))

    def test_claim_locks_the_other_until_ptt_off(self):
        lock, c = _lock(hold_ms=0)
        self.assertTrue(lock.claim(1, 2.0))
        self.assertFalse(lock.claim(2, 1.0), 'before the PTT line of port 1 came')
        lock.note(1, 'tx', True, c.t + 0.2)
        c.t += 1.0
        lock.note(1, 'tx', False, c.t)
        self.assertTrue(lock.claim(2, 1.0), 'PTT-off ends the claim')

    def test_claim_runs_out(self):
        lock, c = _lock()
        self.assertTrue(lock.claim(1, 1.0))
        c.t += 1.0 + tl.GUARD_S - 0.01
        self.assertFalse(lock.claim(2))
        c.t += 0.02
        self.assertTrue(lock.claim(2), 'no PTT line (no -d o): the estimate ends it')

    def test_long_tx_stays_locked_stuck(self):
        lock, c = _lock(max_ms=5000)
        lock.note(2, 'tx', True, c.t)
        c.t += 6
        self.assertFalse(lock.claim(1))
        self.assertTrue(lock.state(1)['by'][0][3])
        self.assertEqual(lock.stats['stuck'], 1)

    def test_own_events_do_not_lock(self):
        lock, c = _lock()
        lock.note(1, 'tx', True, c.t)
        lock.note(1, 'rx', True, c.t)
        self.assertTrue(lock.claim(1))


class TestRx(unittest.TestCase):
    def test_dcd(self):
        lock, c = _lock(events='rx', hold_ms=0, max_ms=5000)
        lock.note(2, 'tx', True, c.t)
        self.assertTrue(lock.claim(1), "'rx' rule: the other's PTT does not count")
        lock.note(2, 'rx', True, c.t)
        self.assertFalse(lock.claim(1))
        c.t += 5.1
        self.assertTrue(lock.claim(1), 'stuck squelch: ignored after max_ms')
        lock.note(2, 'rx', False, c.t)
        lock.note(2, 'rx', True, c.t)
        self.assertFalse(lock.claim(1), 'it dropped once: counts again')

    def test_both(self):
        lock, c = _lock(events='both', hold_ms=0)
        lock.note(2, 'rx', True, c.t)
        self.assertFalse(lock.claim(1))
        lock.note(2, 'rx', False, c.t)
        lock.note(2, 'tx', True, c.t)
        self.assertFalse(lock.claim(1))


class TestUnknownAndGone(unittest.TestCase):
    def test_unknown_busy_at_most_max(self):
        lock, c = _lock(max_ms=2000)
        lock.note(2, 'tx', None, c.t)
        self.assertFalse(lock.claim(1))
        c.t += 2.1
        self.assertTrue(lock.claim(1))

    def test_gone_fail_open(self):
        lock, c = _lock()
        lock.note(2, 'tx', True, c.t)
        lock.gone(2)
        self.assertTrue(lock.claim(1))
        lock.note(2, 'tx', True, c.t)
        self.assertFalse(lock.claim(1), 'back: counts again')


class TestOneWay(unittest.TestCase):
    def test_right_of_way(self):
        lock, c = _lock(direction='one_way', hold_ms=0)
        lock.note(1, 'tx', True, c.t)
        self.assertFalse(lock.claim(2))
        lock.note(1, 'tx', False, c.t)
        lock.note(2, 'tx', True, c.t)
        self.assertTrue(lock.claim(1), 'ports[0] is never locked')
        self.assertTrue(lock.claim(1), 'and never waits for a refused port')


class TestFairness(unittest.TestCase):
    def test_refused_comes_first(self):
        lock = tl.TxLock([tl.new_rule(ports=[1, 2, 3], hold_ms=0)], clock=_Clock())
        c = lock._clock
        lock.note(1, 'tx', True, c.t)
        self.assertFalse(lock.claim(2))
        c.t += 0.5
        self.assertFalse(lock.claim(3))
        lock.note(1, 'tx', False, c.t)
        self.assertFalse(lock.claim(3), 'port 2 waits longer')
        self.assertTrue(lock.claim(2))
        lock.note(2, 'tx', False, c.t)
        self.assertTrue(lock.claim(3))

    def test_waiter_that_stopped_asking_loses_its_turn(self):
        lock, c = _lock(hold_ms=0)
        lock.note(1, 'tx', True, c.t)
        self.assertFalse(lock.claim(2))
        lock.note(1, 'tx', False, c.t)
        self.assertFalse(lock.claim(1), 'port 2 asked just now')
        c.t += tl.WAIT_FRESH_S + 0.1
        self.assertTrue(lock.claim(1))

    def test_one_claimant_with_threads(self):
        lock = tl.TxLock([tl.new_rule(ports=list(range(1, 9)), hold_ms=0)])
        won = []
        start = threading.Barrier(8)

        def run(port):
            start.wait()
            if lock.claim(port, 10.0):
                won.append(port)
        threads = [threading.Thread(target=run, args=(p,)) for p in range(1, 9)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
        self.assertEqual(len(won), 1)


class TestRules(unittest.TestCase):
    def test_check(self):
        self.assertEqual(tl.check_rules([tl.new_rule(ports=[1, 2])], [1, 2, 3]), [])
        bad = [dict(ports=[1]), dict(ports=[1, 1]), dict(ports=[1, 9]), dict(ports=[1, 2], events='x'),
               dict(ports=[1, 2], direction='x'), dict(ports=[1, 2], hold_ms=-1), dict(ports=[1, 2], max_ms=10),
               dict(ports=[1, 2], on='yes'), 'x', dict(ports=[True, 2])]
        errors = tl.check_rules(bad, [1, 2, 3])
        self.assertEqual(len(errors), len(bad))
        self.assertEqual(tl.check_rules('x'), ['txlock.rules: a list'])
        self.assertTrue(tl.check_rules([tl.new_rule(ports=[1, 2])] * (tl.RULES_MAX + 1)))

    def test_wrong_set_not_taken(self):
        lock, c = _lock()
        self.assertTrue(lock.set_rules([dict(ports=[1])]))
        lock.note(2, 'tx', True, c.t)
        self.assertFalse(lock.claim(1), 'the old rules stay')
        self.assertEqual(lock.set_rules([]), [])
        self.assertTrue(lock.claim(1))


if __name__ == '__main__':
    unittest.main()

"""core_only (KOORDINATION>GUI-215, 26.12.): a settings save over the net whose parts the core refuses with
StepUpRequired (cfg.set of endpoints or secrets) asks once for the password (one step-up dialog per save) and
sends those parts again: the same values with the base_version of the first send (an area changed meanwhile is
refused as stale - nothing written twice), the transaction's commands after them; parts the core took are not
sent again. The window's callbacks run once with the failures of both rounds; closed without password the
refusals stay. Calls MD<n>xxx. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from types import SimpleNamespace
from unittest import mock

from cfg import cfg_mirror as M
from core.ui_port.commands import CommandRefused
from gui.guiMain import ui_access
from gui.settings import cfg_write as W
from test_cfg_mirror_tx import Base, FakeClient


class StepClient(FakeClient):
    """ refuses cfg.set / cfg.set_many of the areas in step (while self.step_up) with StepUpRequired """

    def __init__(self, step=('digi_cfg',), **kw):
        super().__init__(**kw)
        self.step, self.step_up, self.sent = set(step), True, []

    def call(self, name, **args):
        self.sent.append((name, args))
        areas = {args.get('area')} | {i['area'] for i in args.get('items', ())}
        if self.step_up and name in ('cfg.set', 'cfg.set_many') and areas & self.step:
            raise CommandRefused(f'StepUpRequired: {name}: enter the password again')
        return super().call(name, **args)


class Asked:
    def __init__(self, shown=True):
        self.calls, self.shown = [], shown

    def __call__(self, owner, retry=None, cancel=None):
        self.calls.append((retry, cancel))
        return self.shown


class TestSave(Base):
    def setUp(self):
        super().setUp()
        self.asked = Asked()
        p = mock.patch.object(ui_access, 'ask_step_up', self.asked)
        p.start()
        self.addCleanup(p.stop)

    def save(self, client, both=False, call=True):
        self.polls = []
        widget = SimpleNamespace(after=lambda ms, fn, *a: self.polls.append(fn))
        self.cfg.versions.bump('digi_cfg', 'digi_cfg')      # a base_version other than 0
        self.mirror = M.CfgMirror(client=client, cfg=self.cfg)
        with self.mirror.transaction() as tx:
            tx.set_digi_CFG({'MD2ABC': self.cfg.get_digi_default_CFG()})
            if both:
                tx.set_prp_cfg(dict(self.cfg.prp_cfg, handshake_timeout=120))
            if call:
                tx.call('beacon.reinit')
        self.got = []
        tx.on_done(self.got.append)
        self.base = int(tx._base.get('digi_cfg', 0))
        assert self.base, 'test needs a version'
        W.CfgJobWatch(widget, tx)
        return tx

    def answer(self, client, ok=True):
        """ job_done for every job the client took so far (ids 1..n), then poll until the watch is done """
        for sub in client.subs:
            sub.queue.extend(('job_done', {'id': n, 'ok': ok}) for n in range(1, len(client.calls) + 1))
        while self.polls and not self.got:
            self.polls.pop()()

    def test_one_dialog_then_the_refused_area_again(self):
        client = StepClient(set_many=False)
        self.save(client, both=True)
        self.answer(client)                     # prp_cfg and beacon.reinit taken, digi_cfg refused
        self.assertEqual((len(self.asked.calls), self.got), (1, []))
        client.step_up = False                  # the password was accepted
        before = len(client.calls)
        self.asked.calls[0][0]()
        again = client.calls[before:]
        self.assertEqual([n for n, _a in again], ['cfg.set', 'beacon.reinit'])
        self.assertEqual((again[0][1]['area'], again[0][1]['base_version']), ('digi_cfg', self.base))
        self.answer(client)
        self.assertEqual(self.got, [[]])                                # callbacks once, nothing failed
        self.assertNotIn('prp_cfg', [a.get('area') for _n, a in again])  # taken: not written twice

    def test_closed_without_the_refusal_stays(self):
        client = StepClient(set_many=False)
        self.save(client)
        self.answer(client)
        self.asked.calls[0][1]()
        self.assertEqual(len(self.got), 1)
        self.assertEqual([w for w, _e in self.got[0]], ['digi_cfg'])
        self.assertTrue(ui_access.needs_step_up(self.got[0][0][1]))

    def test_refused_again_no_second_dialog(self):
        client = StepClient(set_many=False)
        self.save(client)
        self.answer(client)
        self.asked.calls[0][0]()                # still refused (step_up stays on)
        self.answer(client)
        self.assertEqual(len(self.asked.calls), 1)
        self.assertEqual([w for w, _e in self.got[0]], ['digi_cfg'])

    def test_stale_meanwhile_is_reported(self):
        client = StepClient(set_many=False)
        self.save(client, call=False)
        self.answer(client)
        client.step_up = False
        self.asked.calls[0][0]()
        for sub in client.subs:
            sub.queue.append(('job_done', {'id': len(client.calls), 'ok': False, 'error': 'StaleVersion: digi_cfg'}))
        while self.polls and not self.got:
            self.polls.pop()()
        self.assertEqual(self.got, [[('digi_cfg', 'StaleVersion: digi_cfg')]])

    def test_other_failure_of_the_first_round_stays_once(self):
        client = StepClient(set_many=False)
        self.save(client, both=True)
        for sub in client.subs:                 # prp_cfg (job 1) stale, beacon.reinit (job 2) refused
            sub.queue.extend([('job_done', {'id': 1, 'ok': False, 'error': 'StaleVersion: prp_cfg'}),
                              ('job_done', {'id': 2, 'ok': False, 'error': 'busy'})])
        while self.polls and not self.asked.calls:
            self.polls.pop()()
        client.step_up = False
        self.asked.calls[0][0]()
        self.answer(client)
        self.assertEqual(self.got, [[('prp_cfg', 'StaleVersion: prp_cfg')]])    # beacon.reinit went again: ok

    def test_set_many_refused_one_set_many_again(self):
        client = StepClient(step=('digi_cfg', 'prp_cfg'))
        self.save(client, both=True, call=False)
        self.answer(client)
        self.assertEqual(len(self.asked.calls), 1)          # one dialog for the whole save
        client.step_up = False
        before = len(client.calls)
        self.asked.calls[0][0]()
        self.assertEqual([n for n, _a in client.calls[before:]], ['cfg.set_many'])
        self.answer(client)
        self.assertEqual(self.got, [[]])

    def test_without_dialog_as_before(self):
        self.asked.shown = False
        client = StepClient(set_many=False)
        self.save(client)
        self.answer(client)
        self.assertEqual([w for w, _e in self.got[0]], ['digi_cfg'])

    def test_other_refusal_no_dialog(self):
        client = FakeClient(set_many=False, refuse=('beacon.reinit',))
        self.save(client)
        self.answer(client)
        self.assertEqual((self.asked.calls, self.got), ([], [[('beacon.reinit', 'refused')]]))


if __name__ == '__main__':
    import unittest
    unittest.main()

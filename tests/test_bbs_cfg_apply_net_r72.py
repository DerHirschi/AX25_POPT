"""
R72 (Fehlersuche DEV-BBS): the BBS settings saved from the remote GUI (admin over the net).

The remote GUI fills its mirror from cfg.get: leaks.redact gives '***' for sf_pw_type, axip_add and
axip_no_addr_strict of every forward partner. The window sent those marks back with bbs.cfg_apply; the check refused
sf_pw_type '***' (bbs_err_choice) - no remote save of a box with a partner was possible, and only that check kept
'***' from replacing the stored values. Now '***' from the net means: unchanged, the stored value at its place
(cfg_port._keep_redacted, as cfg.set and bbs.mailsrv_apply). Local clients send what they mean.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from types import SimpleNamespace

from bbs import bbs_cfg_check
from bbs import bbs_ui_port_settings as ups
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from core.ui_port import commands, leaks
from core.ui_port.jobs import JobFailed

SECRET_FIELDS = ('sf_pw_type', 'axip_add', 'axip_no_addr_strict')


def stored_cfg():
    cfg = getNew_BBS_cfg()
    cfg.update(user='MD1BOX', regio='#NRW.DEU.EU', sysop='MD1ABC')
    partner = getNew_BBS_FWD_cfg()
    partner.update(dest_call='MD2BBS', regio='#NRW.DEU.EU', sf_pw_type='MD5',
                   axip_add=('203.0.113.5', 10093), axip_no_addr_strict=True)
    cfg['fwd_bbs_cfg'] = {'MD2BBS': partner}
    return cfg


class Box:
    """ a running BBS: apply_cfg takes what the command hands on """
    def __init__(self):
        self.got = None

    def apply_cfg(self, cfg):
        self.got = copy.deepcopy(cfg)
        return True, [], False


class Store:
    """ POPT_CFG for bbs_cfg_check.prepare: the stored BBS config, empty for the rest """
    def __init__(self, cfg):
        self._cfg = copy.deepcopy(cfg)

    def get_BBS_cfg(self):
        return copy.deepcopy(self._cfg)

    def __getattr__(self, name):
        return lambda *a, **k: {}


def run(origin, cfg, stored):
    box = Box()
    core = SimpleNamespace(get_bbs=lambda: box)
    from unittest import mock
    with mock.patch('cfg.popt_config.POPT_CFG.get_BBS_cfg', lambda: copy.deepcopy(stored)):
        answer = commands._as_origin(lambda: ups._cfg_apply(core, cfg), origin)()
    return answer, box.got


class TestRemoteSave(unittest.TestCase):
    def test_the_marks_are_what_the_remote_gui_gets(self):
        """ the premise: these four fields come as '***' to the remote GUI """
        partner = leaks.redact(stored_cfg())['fwd_bbs_cfg']['MD2BBS']
        for key in SECRET_FIELDS:
            self.assertEqual(partner[key], leaks.REDACTED, key)

    def test_from_the_net_the_stored_values_stay(self):
        stored = stored_cfg()
        form = leaks.redact(copy.deepcopy(stored))
        form['motd'] = 'Neu'                                        # what the remote admin changed
        answer, got = run('net', form, stored)
        self.assertTrue(answer['ok'], answer)
        for key in SECRET_FIELDS:
            self.assertEqual(got['fwd_bbs_cfg']['MD2BBS'][key], stored['fwd_bbs_cfg']['MD2BBS'][key], key)
        self.assertEqual(got['motd'], 'Neu')

    def test_a_real_new_value_from_the_net_is_taken(self):
        stored = stored_cfg()
        form = leaks.redact(copy.deepcopy(stored))
        form['fwd_bbs_cfg']['MD2BBS']['sf_pw_type'] = 'BAYCOM'
        _answer, got = run('net', form, stored)
        self.assertEqual(got['fwd_bbs_cfg']['MD2BBS']['sf_pw_type'], 'BAYCOM')

    def test_the_check_passes_after_the_marks_are_resolved(self):
        """ the refusal of the remote save: sf_pw_type '***' -> bbs_err_choice (bbs_cfg_check.prepare); resolved
            it is gone """
        stored = stored_cfg()
        form = leaks.redact(copy.deepcopy(stored))

        def choice_errors(cfg):
            _ok, errors, _warnings, _new = bbs_cfg_check.prepare(cfg, Store(stored))
            return [e for e in errors if str(e[0]).endswith('.sf_pw_type')]
        self.assertTrue(choice_errors(form))                        # the bug as the remote GUI saw it
        resolved = commands._as_origin(lambda: ups.keep_redacted(form, stored), 'net')()
        self.assertEqual(choice_errors(resolved), [])

    def test_a_mark_without_a_stored_value_writes_nothing(self):
        stored = stored_cfg()
        form = leaks.redact(copy.deepcopy(stored))
        form['fwd_bbs_cfg']['MD3BBS'] = form['fwd_bbs_cfg'].pop('MD2BBS')     # renamed: no stored partner there
        with self.assertRaises(JobFailed) as ctx:
            run('net', form, stored)
        self.assertIn('MD3BBS', str(ctx.exception))

    def test_local_sends_what_it_means(self):
        stored = stored_cfg()
        form = copy.deepcopy(stored)
        form['fwd_bbs_cfg']['MD2BBS']['conn_script'] = leaks.REDACTED     # a local value that is the mark itself
        _answer, got = run('local', form, stored)
        self.assertEqual(got['fwd_bbs_cfg']['MD2BBS']['conn_script'], leaks.REDACTED)


if __name__ == '__main__':
    unittest.main()

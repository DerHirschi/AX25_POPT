"""
C9 (KOORDINATION>BBS-244, audit N3/D4): a new forward partner gets 30 min dead-connection timeout (a saved value
stays), and the timeout can be set per state group of the session (t_o_state: login, wait, rx, tx; 0 or missing =
t_o_dead_conn). Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest

from bbs import bbs_cfg_check as chk
from cfg.default_config import getNew_BBS_FWD_cfg
from test_bbs_dead_conn_timeout import _conn


class TestDefaults(unittest.TestCase):

    def test_new_partner_has_30_min_and_no_state_values(self):
        cfg = getNew_BBS_FWD_cfg()
        self.assertEqual(cfg['t_o_dead_conn'], 30)
        self.assertEqual(cfg['t_o_state'], {})

    def test_new_partner_of_the_settings_model(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        new_cfg, err = pm.new_partner({'fwd_bbs_cfg': {}}, 'MD2BBS')
        self.assertFalse(err)
        self.assertEqual(new_cfg['fwd_bbs_cfg']['MD2BBS']['t_o_dead_conn'], 30)

    def test_saved_value_and_bad_value_stay_as_before(self):
        self.assertEqual(chk.state_timeout_minutes({'t_o_dead_conn': 5}, 3), 5)
        self.assertEqual(chk.state_timeout_minutes({'t_o_dead_conn': 0}, 3), chk.DEAD_CONN_DEFAULT)


class TestStateMinutes(unittest.TestCase):
    CFG = {'t_o_dead_conn': 30, 't_o_state': {'login': 3, 'rx': 90, 'wait': 0}}

    def test_each_group(self):
        m = chk.state_timeout_minutes
        self.assertEqual(m(self.CFG, 20), 3)            # until the SID
        self.assertEqual(m(self.CFG, 30), 3)            # W0RLI prompt
        self.assertEqual(m(self.CFG, 4), 90)            # receiving
        self.assertEqual(m(self.CFG, 34), 90)
        self.assertEqual(m(self.CFG, 3), 30)            # wait 0 -> t_o_dead_conn
        self.assertEqual(m(self.CFG, 2), 30)            # tx not set
        self.assertEqual(m(self.CFG, 99), 30)           # unknown state

    def test_every_state_of_the_session_has_a_group(self):
        from bbs.bbs_fwd_connection import BBSConnection
        waiting = set(BBSConnection._WAIT_TEXT) | {20, 30, 31, 33, 34}
        self.assertEqual(waiting - set(chk.STATE_GROUP), set())
        self.assertEqual(set(chk.STATE_GROUP.values()), set(chk.STATE_TIMEOUT_KEYS))

    def test_bad_group_values_fall_back(self):
        for bad in ('x', None, -1, 1441, [1]):
            self.assertEqual(chk.state_timeout_minutes({'t_o_dead_conn': 7, 't_o_state': {'rx': bad}}, 4), 7, bad)
        self.assertEqual(chk.state_timeout_minutes({'t_o_dead_conn': 7, 't_o_state': 'rx=1'}, 4), 7)
        self.assertEqual(chk.state_timeout_minutes(None, 4), chk.DEAD_CONN_DEFAULT)


class TestCheck(unittest.TestCase):

    def test_good(self):
        self.assertEqual(chk.check_state_timeouts({}), [])
        self.assertEqual(chk.check_state_timeouts(None), [])
        self.assertEqual(chk.check_state_timeouts({'login': '5', 'wait': 0, 'rx': 1440, 'tx': 1}), [])

    def test_bad(self):
        self.assertEqual(chk.check_state_timeouts({'rx': 1441}), [('t_o_state.rx', 'bbs_err_range', 1441)])
        self.assertEqual(chk.check_state_timeouts({'rx': 'x'})[0][0], 't_o_state.rx')
        self.assertEqual(chk.check_state_timeouts({'idle': 5}), [('t_o_state', 'bbs_err_choice', 'idle')])
        self.assertEqual(chk.check_state_timeouts([5]), [('t_o_state', 'bbs_err_choice', [5])])


class TestSession(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)

    def tearDown(self):
        logging.disable(logging.NOTSET)

    def _ends(self, state, idle_min, per_state):
        c = _conn(state, idle_s=idle_min * 60, dead_min=30)
        c._fwd_cfg['t_o_state'] = per_state
        c._tx_fs_list, c._rx_total = [], 0
        c._check_conn_timeout()
        return 'end_fwd_conn' in c._bbs.calls

    def test_short_login_ends_early(self):
        self.assertTrue(self._ends(20, 4, {'login': 3}))
        self.assertFalse(self._ends(20, 4, {}))             # 30 min
        self.assertFalse(self._ends(4, 4, {'login': 3}))    # other group

    def test_long_receive_waits(self):
        self.assertFalse(self._ends(4, 60, {'rx': 90}))
        self.assertTrue(self._ends(4, 91, {'rx': 90}))
        self.assertTrue(self._ends(3, 31, {'rx': 90}))      # wait group: t_o_dead_conn


if __name__ == '__main__':
    unittest.main()


class TestPartnerModel(unittest.TestCase):
    """ C9 GUI fields (KOORDINATION>BBS-247): four small fields t_o_state.<group>, '' = t_o_dead_conn """

    def _cfg(self, **kw):
        entry = dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=0)
        entry.update(kw)
        return {'fwd_bbs_cfg': {'MD2BBS': entry}}

    def test_form_shows_set_groups_only(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        form = pm.form_from_cfg(self._cfg(t_o_state={'login': 3, 'rx': 0}), 'MD2BBS')
        self.assertEqual([form[f] for f in pm.STATE_FIELDS], ['3', '', '', ''])

    def test_round_trip_and_clear(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        cfg = self._cfg()
        form = pm.form_from_cfg(cfg, 'MD2BBS')
        form.update({'t_o_state.login': '3', 't_o_state.rx': ' 90 ', 't_o_state.tx': '0'})
        entry, errors = pm._entry_from_form(cfg['fwd_bbs_cfg']['MD2BBS'], form)
        self.assertEqual(errors, [])
        self.assertEqual(entry['t_o_state'], {'login': 3, 'rx': 90})
        form.update({'t_o_state.login': '', 't_o_state.rx': ''})
        entry, _err = pm._entry_from_form(entry, form)
        self.assertEqual(entry['t_o_state'], {})

    def test_bad_number_and_range(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        cfg = self._cfg()
        form = dict(pm.form_from_cfg(cfg, 'MD2BBS'), **{'t_o_state.wait': 'x'})
        _entry, errors = pm._entry_from_form(cfg['fwd_bbs_cfg']['MD2BBS'], form)
        self.assertEqual(errors, [('t_o_state.wait', 'bbs_err_number', 'x')])
        form['t_o_state.wait'] = '2000'
        entry, errors = pm._entry_from_form(cfg['fwd_bbs_cfg']['MD2BBS'], form)
        self.assertEqual(chk.check_state_timeouts(entry['t_o_state']), [('t_o_state.wait', 'bbs_err_range', 2000)])

    def test_old_entry_without_the_key_keeps_its_form(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        old = {k: v for k, v in getNew_BBS_FWD_cfg().items() if k != 't_o_state'}
        entry, _err = pm._entry_from_form(old, {f: '' for f in pm.STATE_FIELDS})
        self.assertNotIn('t_o_state', entry)

    def test_texts_in_every_language(self):
        from test_bbs_settings_bs3 import untranslated
        keys = ['bbs_lbl_t_o_state', 'bbs_lbl_t_o_state_wait', 'bbs_tip_t_o_state']
        self.assertEqual(untranslated(keys), [])

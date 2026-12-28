"""Characterisation tests of the AXIP MCast server (DEV-Multicast M0).

They pin the CURRENT behaviour. Tests marked 'Ist-Zustand, Frage <n>' describe forwarding/flood behaviour that
may only change after a decision of the user (berichte/BERICHT_MULTICAST_ANALYSE.md, section 10) - if one of them
fails, the forwarding behaviour was changed. Tests named 'B<n> (M1)' were expectedFailure in M0 and are fixed.
"""
import logging
import time
import unittest
from unittest import mock
from types import SimpleNamespace

from ax25.ax25Error import AX25DeviceERROR
import ax25.ax25_ports.ax25Multicast as mcast_mod
from log_capture import LogCapture
from mcast_fake import McastEnv, make_frame, mcast_cfg, SERVER_CALL, IP_A, IP_B, IP_C, IP_D


def three_members():
    return mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094), 'MD3CCC': (IP_C, 10095),
                              'MD4DDD': (IP_D, 10096)},
                     channels={0: ['MD1AAA', 'MD2BBB', 'MD3CCC'], 1: ['MD4DDD']})


class TestForwarding(McastEnv):
    """ What reaches whom (must stay unchanged without a decision of the user). """

    def setUp(self):
        self.make_server(three_members())

    def test_member_frame_goes_to_other_members_of_its_channel(self):
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(sorted(self.port.tx_targets()), [(IP_B, 10094), (IP_C, 10095)])
        self.assertEqual({c for c, _a in self.port.tx}, {'MD1AAA'})      # original sender call kept

    def test_other_channel_hears_nothing(self):
        self.rx(make_frame('MD4DDD', IP_D, 10096))
        self.assertEqual(self.port.tx, [])                                  # alone in channel 1
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertNotIn((IP_D, 10096), self.port.tx_targets())

    def test_ssid_of_member_is_member(self):
        self.rx(make_frame('MD1AAA', IP_A, 10093, ssid=7))
        self.assertEqual(len(self.port.tx), 2)

    def test_timed_out_member_gets_nothing(self):
        self.srv._mcast_member_timeout['MD3CCC'] = time.time() - 2 * 3600
        with LogCapture() as cap:
            self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(self.port.tx_targets(), [(IP_B, 10094)])
        self.assertEqual(cap.messages(logging.WARNING), [])             # M1: timeout is normal, DEBUG only

    def test_same_address_only_once(self):
        self.store.cfg['mcast_axip_list']['MD3CCC'] = (IP_B, 10094)
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(self.port.tx_targets(), [(IP_B, 10094)])

    def test_connection_frames_of_the_port_are_not_forwarded(self):
        frame = make_frame('MD1AAA', IP_A, 10093, to_call=SERVER_CALL)
        self.port.connections[frame.addr_uid] = object()
        self.rx(frame)
        self.assertEqual(self.port.tx, [])

    def test_frame_with_server_call_is_dropped(self):
        with LogCapture() as cap:
            self.rx(make_frame(SERVER_CALL, IP_A, 10093))
        self.assertEqual(self.port.tx, [])
        self.assertTrue(any('Loop detected' in m for m in cap.messages(logging.WARNING)))

    def test_frames_with_server_call_do_not_flood_the_log(self):
        """ Bug hunt 22.12.: each frame with the server call (loop over another server, forged sender) wrote two
            WARNING lines (address update and mcast_rx), unthrottled. Now one throttled line, nothing learned. """
        with LogCapture() as cap:
            for n in range(50):
                self.rx(make_frame(SERVER_CALL, IP_D, 10093 + n, to_call='CH2ALL', payload=f'n{n}'))
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)
        self.assertEqual(self.port.tx, [])
        self.assertNotIn(SERVER_CALL, self.srv.get_mcast_timeout_list())
        self.assertEqual(self.srv.get_member_ip(SERVER_CALL), ())
        self.assertEqual(self.reports, [])

    def test_no_server_call_warns_only_with_a_multicast_port(self):
        """ DEV-Logs LOGS>MULTICAST-1: without a MCAST station the server is inactive - normal (INFO) as long as no
            port has multicast on; a WARNING only when a port sets itself as multicast port """
        with LogCapture() as cap:
            srv = self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}, server_call=''), port=False)
        self.assertEqual(cap.messages(logging.WARNING), [])
        self.assertTrue(any('CLI type MCAST' in m for m in cap.messages(logging.INFO)))
        with LogCapture() as cap:
            srv.set_mcast_port(self.port)
        self.assertTrue(any('CLI type MCAST' in m for m in cap.messages(logging.WARNING)))
        self.assertFalse(srv.is_active())

    def test_member_alternating_between_two_ips_is_reported_once_per_ip(self):
        """ Bug hunt 22.12.: a call heard alternately from two IPs (two instances, forger) gave an 'ip_change'
            security report on every frame. Now once per call and IP in 10 minutes; forwarding unchanged. """
        for n in range(50):
            ip = IP_D if n % 2 == 0 else IP_A
            self.rx(make_frame('MD1AAA', ip, 10093, payload=f'n{n}'))
        changes = [kw for a, kw in self.reports if a[2] == 'ip_change']
        self.assertEqual(len(changes), 2)
        self.assertEqual(self.srv.get_member_ip('MD1AAA'), (IP_A, 10093))      # last heard wins, as before

    def test_no_port_no_forwarding(self):
        self.srv.del_mcast_port()
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(self.port.tx, [])

    def test_identical_frames_without_filter_are_forwarded_every_time(self):
        """ parm_Multicast_anti_spam = 0: filter off (old behaviour) """
        frame = make_frame('MD1AAA', IP_A, 10093)
        for _ in range(3):
            self.rx(frame)
        self.assertEqual(len(self.port.tx), 6)

    def test_learned_member_address_follows_any_frame(self):
        """ Frage 3: an address that was only learned (not set by sysop/SETAXIP) follows the frames as before """
        self.rx(make_frame('MD2BBB', IP_D, 10099))
        self.assertEqual(self.srv.get_member_ip('MD2BBB'), (IP_D, 10099))
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertIn((IP_D, 10099), self.port.tx_targets())
        self.assertNotIn((IP_B, 10094), self.port.tx_targets())
        kinds = [a[2] for a, _kw in self.reports]
        self.assertIn('ip_change', kinds)

    def test_tx_error_stops_multicast(self):
        """ Ist-Zustand (B13): one TX error detaches the port until the next port reinit """
        self.port.tx_error = AX25DeviceERROR()
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertIsNone(self.srv.get_mcast_port())


class TestRegistrationPort(McastEnv):
    """ review MULTICAST-5 e): registration only via the MCast port """

    def setUp(self):
        self.make_server(three_members())
        self.rx(make_frame('MD7XYZ', IP_D, 10097))

    def test_other_port_refused(self):
        self.assertIn('only via AXIP', self.srv.register_new_member('MD7XYZ', port_id=0))
        self.assertIn('only via AXIP', self.srv.register_new_member('MD7XYZ'))
        self.assertIsNone(self.srv.get_member_channel('MD7XYZ'))

    def test_mcast_port_accepted(self):
        self.assertIn('registered', self.srv.register_new_member('MD7XYZ', port_id=self.port.port_id))

    def test_no_port_refused(self):
        self.srv.del_mcast_port()
        self.assertIn('only via AXIP', self.srv.register_new_member('MD7XYZ', port_id=3))


class TestFixedAddress(McastEnv):
    """ Frage 3 (M3): addresses set by the sysop or by SETAXIP are fixed """

    def setUp(self):
        cfg = three_members()
        cfg['mcast_fixed_add'] = ['MD2BBB']
        self.make_server(cfg)

    def test_frame_from_other_address_is_dropped(self):
        with LogCapture() as cap:
            self.rx(make_frame('MD2BBB', IP_D, 10099))
        self.assertEqual(self.port.tx, [])
        self.assertEqual(self.srv.get_member_ip('MD2BBB'), (IP_B, 10094))
        args, kw = self.reports[-1]
        self.assertEqual((args[0], args[1], args[2]), ('mcast', IP_D, 'ip_change'))
        self.assertEqual((kw['call'], kw['action']), ('MD2BBB', 'dropped'))
        info = cap.messages(logging.INFO)
        self.assertTrue(any('MD2BBB' in m and 'dropped' in m for m in info))
        self.assertFalse(any(IP_D in m for m in info))                     # no IP on INFO

    def test_spoofed_frames_reported_once(self):
        for n in range(5):
            self.rx(make_frame('MD2BBB', IP_D, 10099, payload=str(n)))
        self.assertEqual(len([r for r in self.reports if r[1].get('action') == 'dropped']), 1)
        self.assertEqual(self.srv.spoof_dropped, 5)

    def test_ssid_of_fixed_member_from_other_address_is_dropped(self):
        self.rx(make_frame('MD2BBB', IP_D, 10099, ssid=3))
        self.assertEqual(self.port.tx, [])

    def test_fixed_address_other_udp_port_is_accepted(self):
        """ review MULTICAST-5 b): only the IP counts (NAT may change the source port) """
        self.rx(make_frame('MD2BBB', IP_B, 10099))
        self.assertEqual(sorted(self.port.tx_targets()), [(IP_A, 10093), (IP_C, 10095)])
        self.assertNotIn('dropped', [kw.get('action') for _a, kw in self.reports])

    def test_unresolvable_fixed_host_is_not_dropped(self):
        """ review MULTICAST-5 b): a DNS failure never makes a member a spoofer; event once """
        self.srv.set_member_ip('MD2BBB', ('gone.example', 10094))
        for n in range(3):
            self.rx(make_frame('MD2BBB', IP_B, 10094, payload=str(n)))
        self.assertEqual(len(self.port.tx), 6)
        actions = [kw.get('action') for _a, kw in self.reports]
        self.assertEqual(actions.count('unresolved'), 1)
        self.assertNotIn('dropped', actions)

    def test_no_dns_lookup_under_the_server_lock(self):
        """ review MULTICAST-5 c): host names are resolved before the lock is taken """
        self.srv.set_member_ip('MD2BBB', ('mcast-a.example', 10094))
        locked = []
        orig = self._resolve
        def resolve(host):
            locked.append(self.srv._lock._is_owned())
            return orig(host)
        self.dns_lookups = []
        with mock.patch.object(mcast_mod, 'get_ip_by_hostname', side_effect=resolve):
            self.rx(make_frame('MD2BBB', IP_A, 10094))
            self.rx(make_frame('MD2BBB', IP_D, 10094, payload='x'))
        self.assertTrue(locked)
        self.assertEqual(locked, [False] * len(locked))

    def test_pruned_learned_address_is_not_fixed(self):
        """ review MULTICAST-5 d) """
        self.srv.set_member_ip('MD5OLD', (IP_D, 10093))
        self.srv._mcast_member_timeout['MD5OLD'] = time.time() - 25 * 3600
        self.srv._prune_learned()
        self.assertFalse(self.srv.is_fixed('MD5OLD'))

    def test_frame_from_fixed_address_is_forwarded(self):
        self.rx(make_frame('MD2BBB', IP_B, 10094))
        self.assertEqual(sorted(self.port.tx_targets()), [(IP_A, 10093), (IP_C, 10095)])
        self.assertEqual(self.reports, [])

    def test_fixed_member_still_receives(self):
        self.rx(make_frame('MD2BBB', IP_D, 10099))
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertIn((IP_B, 10094), self.port.tx_targets())

    def test_fixed_host_name_matches_resolved_ip(self):
        self.srv.set_member_ip('MD2BBB', ('mcast-a.example', 10094))
        self.rx(make_frame('MD2BBB', IP_A, 10094))
        self.assertEqual(len(self.port.tx), 2)

    def test_set_member_ip_fixes_and_is_saved(self):
        self.assertFalse(self.srv.is_fixed('MD1AAA'))
        self.assertTrue(self.srv.set_member_ip('MD1AAA', (IP_C, 10093)))
        self.assertTrue(self.srv.is_fixed('MD1AAA'))
        self.srv.mcast_save_cfgs()
        self.assertEqual(self.store.cfg['mcast_fixed_add'], ['MD1AAA', 'MD2BBB'])
        self.srv.reinit_mcast_cfgs()
        self.assertTrue(self.srv.is_fixed('MD1AAA'))

    def test_set_member_ip_replaces_host_name(self):
        """ before M3 the sysop could not replace a still resolving host name (kept the DN) """
        self.srv.set_member_ip('MD2BBB', ('localhost', 10094))
        self.assertTrue(self.srv.set_member_ip('MD2BBB', (IP_C, 10094)))
        self.assertEqual(self.srv.get_member_ip('MD2BBB'), (IP_C, 10094))

    def test_set_member_ip_not_fixed(self):
        self.srv.set_member_ip('MD2BBB', (IP_C, 10094), fixed=False)
        self.assertFalse(self.srv.is_fixed('MD2BBB'))

    def test_deleted_member_is_not_fixed(self):
        self.srv.del_member('MD2BBB')
        self.assertFalse(self.srv.is_fixed('MD2BBB'))
        self.assertNotIn('MD2BBB', self.srv.get_mcast_cfgs()['mcast_fixed_add'])

    def test_server_call_cannot_be_set(self):
        self.assertFalse(self.srv.set_member_ip(SERVER_CALL, (IP_C, 10094)))


class TestOwnStationFeed(McastEnv):
    """ Frage 6 (M3): frames the own station / RX echo sends on the MCast port, per channel option """

    def setUp(self):
        self.make_server(three_members())

    def feed(self, ch_id=0, on=True):
        self.store.cfg['mcast_ch_conf'][ch_id]['ch_rx_feed'] = on
        self.srv.reinit_mcast_cfgs()
        self.wake_all()

    def test_default_off(self):
        self.wake_all()
        self.srv.mcast_tx(make_frame('MD5RAD', '', 0))
        self.assertEqual(self.port.tx, [])

    def test_rx_echo_frame_goes_to_channel(self):
        """ B15: RX echo frames have no address, they were dropped """
        self.feed()
        self.srv.mcast_tx(make_frame('MD5RAD', '', 0))
        self.assertEqual(sorted(self.port.tx_targets()), [(IP_A, 10093), (IP_B, 10094), (IP_C, 10095)])

    def test_other_channel_without_option_gets_nothing(self):
        self.feed()
        self.srv.mcast_tx(make_frame('MD5RAD', '', 0))
        self.assertNotIn((IP_D, 10096), self.port.tx_targets())

    def test_addressed_member_not_twice(self):
        self.feed()
        self.srv.mcast_tx(make_frame('MD1OWN', IP_B, 10094))
        self.assertEqual(sorted(self.port.tx_targets()), [(IP_A, 10093), (IP_C, 10095)])

    def test_server_messages_not_fed(self):
        self.feed()
        self.srv.mcast_tx(make_frame(SERVER_CALL, IP_B, 10094))
        self.assertEqual(self.port.tx, [])

    def test_inactive_server_feeds_nothing(self):
        self.feed()
        self.srv._mcast_server_call = ''
        self.srv.mcast_tx(make_frame('MD5RAD', '', 0))
        self.assertEqual(self.port.tx, [])

    def test_never_raises(self):
        self.feed()
        with LogCapture() as cap:
            self.srv.mcast_tx(SimpleNamespace(from_call=None))
        self.assertTrue(cap.messages(logging.ERROR))
        self.port.tx_error = AX25DeviceERROR()
        self.srv.mcast_tx(make_frame('MD5RAD', '', 0))           # TX error: port detached, no exception
        self.assertIsNone(self.srv.get_mcast_port())

    def test_option_survives_save(self):
        self.feed()
        self.srv.mcast_save_cfgs()
        self.assertTrue(self.store.cfg['mcast_ch_conf'][0]['ch_rx_feed'])


class TestOwnStationFeedLoop(McastEnv):
    anti_spam = 2

    def test_same_frame_fed_once(self):
        self.make_server(three_members())
        self.store.cfg['mcast_ch_conf'][0]['ch_rx_feed'] = True
        self.srv.reinit_mcast_cfgs()
        self.wake_all()
        frame = make_frame('MD5RAD', '', 0)
        self.srv.mcast_tx(frame)
        self.srv.mcast_tx(frame)
        self.assertEqual(len(self.port.tx), 3)

    def test_fed_frame_coming_back_is_dropped(self):
        self.make_server(three_members())
        self.store.cfg['mcast_ch_conf'][0]['ch_rx_feed'] = True
        self.srv.reinit_mcast_cfgs()
        self.wake_all()
        self.srv.mcast_tx(make_frame('MD5RAD', '', 0))
        sent = len(self.port.tx)
        self.rx(make_frame('MD5RAD', IP_A, 10093))                # a member sends it back
        self.assertEqual(len(self.port.tx), sent)


class TestDuplicateFilter(McastEnv):
    """ Frage 4 (M3): the same frame within parm_Multicast_anti_spam seconds is a loop/duplicate """
    anti_spam = 2

    def setUp(self):
        self.make_server(three_members())

    def test_duplicate_is_forwarded_once(self):
        for _ in range(3):
            self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(len(self.port.tx), 2)
        self.assertEqual(self.srv.get_dup_stats()['dropped'], 2)

    def test_looped_frame_from_other_address_moves_nothing(self):
        """ the copy coming back over another server neither moves the address nor is forwarded """
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.rx(make_frame('MD1AAA', IP_D, 10099))
        self.assertEqual(self.srv.get_member_ip('MD1AAA'), (IP_A, 10093))
        self.assertEqual(len(self.port.tx), 2)

    def test_different_frames_pass(self):
        for n in range(3):
            self.rx(make_frame('MD1AAA', IP_A, 10093, payload=str(n)))
        self.assertEqual(len(self.port.tx), 6)

    def test_after_window_frame_passes_again(self):
        frame = make_frame('MD1AAA', IP_A, 10093)
        self.rx(frame)
        self.srv._dup._clock = lambda: time.time() + 3
        self.rx(frame)
        self.assertEqual(len(self.port.tx), 4)

    def test_window_from_port_parameter(self):
        self.assertEqual(self.srv.get_dup_stats()['window'], 2.0)

    def test_duplicate_of_non_member_is_not_welcomed_twice(self):
        self.rx(make_frame('MD7XYZ', IP_D, 10097, to_call=SERVER_CALL))
        self.rx(make_frame('MD7XYZ', IP_D, 10097, to_call=SERVER_CALL))
        self.assertEqual(len(self.port.ui), 1)


class TestDupFilterUnit(unittest.TestCase):
    def test_off_and_bounded(self):
        from ax25.ax25_ports.mcast.dupfilter import DupFilter
        flt = DupFilter(window=0)
        self.assertFalse(flt.is_dup(b'x'))
        self.assertFalse(flt.is_dup(b'x'))
        now = [1000.0]
        flt = DupFilter(window=2, max_entries=10, clock=lambda: now[0])
        for n in range(50):
            flt.is_dup(str(n).encode())
        self.assertLessEqual(len(flt._seen), 10)
        self.assertTrue(flt.is_dup(b'49'))
        flt.set_window('bad')
        self.assertEqual(flt.window, 0.0)


class TestDomainNameMember(McastEnv):
    def setUp(self):
        self.make_server(mcast_cfg(members={'MD1AAA': ('localhost', 10093), 'MD2BBB': (IP_B, 10094)}))

    def test_dn_member_gets_no_echo(self):
        """ Frage 5 (M3, B7): sender compared by the resolved IP of the stored host name """
        self.rx(make_frame('MD1AAA', '127.0.0.1', 10093))
        self.assertEqual(self.port.tx_targets(), [(IP_B, 10094)])

    def test_dn_member_still_gets_frames_of_others(self):
        self.rx(make_frame('MD1AAA', '127.0.0.1', 10093))
        self.port.tx.clear()
        self.rx(make_frame('MD2BBB', IP_B, 10094))
        self.assertEqual(self.port.tx_targets(), [('localhost', 10093)])

    def test_same_ip_other_udp_port_is_not_the_sender(self):
        hosts = self.srv._hosts
        self.assertTrue(hosts.same_address(('localhost', 10093), ('127.0.0.1', 10093)))
        self.assertFalse(hosts.same_address(('localhost', 10093), ('127.0.0.1', 10099)))
        self.assertFalse(hosts.same_address((IP_A, 10093), (IP_B, 10093)))
        self.assertFalse(hosts.same_address(('gone.example', 10093), ('', 10093)))

    def test_dn_lookup_is_cached(self):
        for _ in range(5):
            self.rx(make_frame('MD1AAA', '127.0.0.1', 10093))
        self.assertEqual(self.dns_lookups.count('localhost'), 1)

    def test_reinit_clears_dn_cache(self):
        self.rx(make_frame('MD1AAA', '127.0.0.1', 10093))
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD1AAA', '127.0.0.1', 10093))
        self.assertEqual(self.dns_lookups.count('localhost'), 2)

    def test_unresolvable_dn_member_is_replaced_by_ip(self):
        self.store.cfg['mcast_axip_list']['MD1AAA'] = ('gone.example', 10093)
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD1AAA', IP_C, 10093))
        self.assertEqual(self.srv.get_member_ip('MD1AAA'), (IP_C, 10093))
        self.assertEqual(self.port.tx_targets(), [(IP_B, 10094)])

    def test_dn_is_kept(self):
        self.rx(make_frame('MD1AAA', '127.0.0.1', 10093))
        self.assertEqual(self.srv.get_member_ip('MD1AAA'), ('localhost', 10093))

    def test_no_warning_per_frame_for_dn_member(self):
        """ B8 (M1): keeping the DN is intended, not a failure """
        with LogCapture() as cap:
            for _ in range(3):
                self.rx(make_frame('MD1AAA', '127.0.0.1', 10093))
        self.assertEqual(cap.messages(logging.WARNING), [])


class TestNonMember(McastEnv):
    def setUp(self):
        self.make_server(three_members())

    def test_non_member_is_not_forwarded_but_welcomed(self):
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.assertEqual(self.port.tx, [])
        self.assertEqual(len(self.port.ui), 1)
        own, to, add, text = self.port.ui[0]
        self.assertEqual((own, to, add), (SERVER_CALL, 'MD7XYZ', (IP_D, 10097)))
        self.assertIn(SERVER_CALL.encode(), text)
        self.assertIn('mcast_new_member', [a[2] for a, _kw in self.reports])

    def test_notice_once_per_station_and_cooldown(self):
        """ N17: notice on the first frame, again only after the cooldown (default 10 min); per station since
            CORE-171 (before per call/IP). B18: one security report per call/IP """
        for n in range(5):
            self.rx(make_frame('MD7XYZ', IP_D, 10097, payload=str(n)))
        self.assertEqual(len(self.port.ui), 1)
        self.assertEqual([a[2] for a, _kw in self.reports].count('mcast_new_member'), 1)
        self.rx(make_frame('MD7XYZ', IP_C, 10097))                       # other IP: same station, no notice
        self.assertEqual(len(self.port.ui), 1)
        self.srv._welcome._sent = {k: t - 601 for k, t in self.srv._welcome._sent.items()}
        self.rx(make_frame('MD7XYZ', IP_D, 10097, payload='x'))
        self.assertEqual(len(self.port.ui), 2)

    def test_notice_cooldown_configurable(self):
        self.store.cfg['mcast_welcome_cooldown'] = 0                    # 0 = every frame
        self.srv.reinit_mcast_cfgs()
        for n in range(5):
            self.rx(make_frame('MD7XYZ', IP_D, 10097, payload=str(n)))
        self.assertEqual(len(self.port.ui), 5)
        self.store.cfg['mcast_welcome_cooldown'] = 1
        self.srv.reinit_mcast_cfgs()
        self.srv._welcome._sent = {k: t - 61 for k, t in self.srv._welcome._sent.items()}
        self.rx(make_frame('MD7XYZ', IP_D, 10097, payload='y'))
        self.assertEqual(len(self.port.ui), 6)

    def test_notice_total_cap(self):
        """ question 2: at most 20 notices per minute in total, security event once """
        with LogCapture() as cap:
            for n in range(30):
                self.rx(make_frame(f'MD5X{n:02d}', IP_D, 10093))
        self.assertEqual(len(self.port.ui), 20)
        self.assertEqual([a[2] for a, _kw in self.reports].count('mcast_notice_limit'), 1)
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)
        self.assertFalse(any(IP_D in m for m in cap.messages(logging.WARNING)))

    def test_notice_total_cap_off(self):
        self.store.cfg['mcast_welcome_max_per_min'] = 0
        self.srv.reinit_mcast_cfgs()
        for n in range(30):
            self.rx(make_frame(f'MD5X{n:02d}', IP_D, 10093))
        self.assertEqual(len(self.port.ui), 30)

    def test_notice_memory_bounded(self):
        from ax25.ax25_ports.mcast.limits import WelcomeLimiter, WELCOME_MEMORY_MAX
        lim = WelcomeLimiter(max_per_min=0)
        for n in range(3 * WELCOME_MEMORY_MAX):
            lim.allow(f'MD5Z{n}', IP_D)
        self.assertLessEqual(len(lim._sent), WELCOME_MEMORY_MAX)

    def test_notice_default_text(self):
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        text = self.port.ui[0][3].decode()
        self.assertIn(f'connect {SERVER_CALL}', text)
        self.assertIn('anmelden', text)
        self.assertNotIn('$', text)

    def test_notice_text_from_config_with_stringvars(self):
        from cfg.constant import VER
        self.store.cfg['mcast_welcome_text'] = 'Hi $destCall, connect $serverCall first ($ver)'
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.assertEqual(self.port.ui[0][3].decode(), f'Hi MD7XYZ, connect {SERVER_CALL} first (PoPT {VER})')

    def test_learned_addresses_stay_in_memory(self):
        """ question 1 (B1): learned non-member addresses are usable (registration) but never saved """
        for n in range(20):
            self.rx(make_frame(f'MD5X{n:02d}', IP_D, 10100 + n))
        self.assertEqual(self.srv.get_member_ip('MD5X07'), (IP_D, 10107))
        self.assertEqual(len(self.srv.get_mcast_cfgs()['mcast_axip_list']), 4)
        self.srv.mcast_save_cfgs()
        self.assertEqual(sorted(self.store.cfg['mcast_axip_list']), ['MD1AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD'])
        self.srv.register_new_member('MD5X07', port_id=self.port.port_id)
        self.assertIn('MD5X07', self.srv.get_mcast_cfgs()['mcast_axip_list'])

    def test_learned_addresses_limited_and_aged(self):
        """ question 1: at most 256 learned addresses, none older than 24 h """
        for n in range(300):
            self.srv._mcast_member_add_list[f'MD5Y{n:03d}'] = (IP_D, 10100)
            self.srv._mcast_member_timeout[f'MD5Y{n:03d}'] = time.time() - 300 + n
        self.srv._mcast_member_timeout['MD5Y299'] = time.time() - 25 * 3600
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        learned = [c for c in self.srv._mcast_member_add_list if c.startswith('MD5Y') or c == 'MD7XYZ']
        self.assertEqual(len(learned), 256)
        self.assertNotIn('MD5Y299', learned)                            # too old
        self.assertNotIn('MD5Y000', learned)                            # oldest beyond the limit
        self.assertIn('MD7XYZ', learned)
        for call in ('MD1AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD'):          # members are never dropped
            self.assertIn(call, self.srv._mcast_member_add_list)

    def test_partners_and_own_calls_are_no_candidates(self):
        """ question 7: routing AXIP partners (UserDB AXIP entries no more since CORE-172) and frames to own stations:
            no learning, no welcome """
        self.partner_calls = ('MD6LNK',)
        self.partner_ips = (IP_C,)
        self.make_server(three_members())
        self.rx(make_frame('MD6LNK', IP_D, 10097, ssid=2))               # partner call
        self.rx(make_frame('MD6OTH', IP_C, 10098))                       # partner IP
        self.rx(make_frame('MD7XYZ', IP_D, 10099, to_call='MD1OWN'))     # to an own station
        self.assertEqual(self.port.ui, [])
        self.assertEqual(self.srv.get_member_ip('MD6LNK-2'), ())
        self.assertEqual(self.srv.get_member_ip('MD7XYZ'), ())
        self.rx(make_frame('MD6LNK', IP_D, 10097, ssid=2, to_call=SERVER_CALL))   # to the server: registration
        self.assertEqual(self.srv.get_member_ip('MD6LNK-2'), (IP_D, 10097))
        self.assertEqual(len(self.port.ui), 1)


class TestRegistration(McastEnv):
    def setUp(self):
        self.make_server(three_members())

    def test_register_heard_station(self):
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.port.ui.clear()
        with LogCapture() as cap:
            ret = self.srv.register_new_member('MD7XYZ', port_id=self.port.port_id)
        self.assertIn('registered', ret)
        self.assertEqual(cap.messages(logging.WARNING), [])             # M1: no 'not in Member list' noise
        self.assertEqual(self.srv.get_member_channel('MD7XYZ'), 0)
        targets = [(to, add) for _o, to, add, _t in self.port.ui]
        self.assertTrue(targets)
        self.assertIn(('MD7XYZ', (IP_D, 10097)), targets)               # registration UI
        self.assertIn(('CH2ALL', (IP_A, 10093)), targets)                # "has entered" to the channel
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.assertEqual(len(self.port.tx), 3)

    def test_register_unknown_station(self):
        """ never heard via AXIP (e.g. connected via radio): friendly answer, INFO (question 15) """
        with LogCapture() as cap:
            self.assertIn('only via AXIP', self.srv.register_new_member('MD7XYZ', port_id=self.port.port_id))
        self.assertEqual([r for r in cap.records if r.levelno >= logging.WARNING], [])

    def test_register_timed_out_station(self):
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.srv._mcast_member_timeout['MD7XYZ'] = time.time() - 2 * 3600
        self.assertIn('only via AXIP', self.srv.register_new_member('MD7XYZ', port_id=self.port.port_id))

    def test_register_twice(self):
        self.assertIn('already registered', self.srv.register_new_member('MD1AAA', port_id=self.port.port_id))

    def test_register_only_by_sysop(self):
        self.store.cfg['mcast_new_user_reg'] = False
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.assertIn('contact Sysop', self.srv.register_new_member('MD7XYZ', port_id=self.port.port_id))
        self.assertIsNone(self.srv.get_member_channel('MD7XYZ'))

    def test_channel_command_is_no_way_around_the_registration(self):
        """ Bug hunt 22.12.: CH of a learned non-member joined the channel - past 'registration by sysop only' """
        self.store.cfg['mcast_new_user_reg'] = False
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD7XYZ', IP_D, 10097, to_call=SERVER_CALL))     # connects the server: address learned
        self.port.ui.clear()
        self.assertIn('not registered', self.srv.move_channel('MD7XYZ', 0))
        self.assertIsNone(self.srv.get_member_channel('MD7XYZ'))
        self.assertEqual(self.port.ui, [])                                  # no "has entered" to the channel
        self.port.tx.clear()
        self.rx(make_frame('MD7XYZ', IP_D, 10097, payload='x'))
        self.assertEqual(self.port.tx, [])

    def test_channel_command_after_refused_radio_registration(self):
        """ registration only via AXIP (question 15): heard via AXIP, connected via radio, CH refused too """
        self.rx(make_frame('MD7XYZ', IP_D, 10097, to_call=SERVER_CALL))
        self.assertIn('only via AXIP', self.srv.register_new_member('MD7XYZ', port_id=self.port.port_id + 1))
        self.assertIn('not registered', self.srv.move_channel('MD7XYZ', 1))
        self.assertIsNone(self.srv.get_member_channel('MD7XYZ'))


class TestStartFromUserDb(McastEnv):
    """ spec 3.6: on start addresses from the user DB fill missing entries """

    def user_db(self, entries):
        return SimpleNamespace(get_AXIP=lambda call: entries.get(call, ('', 0)))

    def test_member_without_entry_gets_the_user_db_address(self):
        """ Bug hunt 22.12. (DEV-Plan-Protokoll KANN): a channel member without any mcast_axip_list entry was not
            looked up and stayed without address """
        cfg = mcast_cfg(members={'MD1AAA': (IP_A, 10093)}, channels={0: ['MD1AAA', 'MD2BBB']})
        self.make_server(cfg, user_db=self.user_db({'MD2BBB': (IP_B, 10094)}))
        self.assertEqual(self.srv.get_member_ip('MD2BBB'), (IP_B, 10094))
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(self.port.tx_targets(), [(IP_B, 10094)])

    def test_host_name_is_kept_against_an_ip_of_the_user_db(self):
        """ Bug hunt 22.12.: the start replaced a (fixed) host name by the IP of the user DB - inverted to the spec """
        cfg = mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': ('mcast-a.example', 10094)},
                        mcast_fixed_add=['MD2BBB'])
        self.make_server(cfg, user_db=self.user_db({'MD2BBB': (IP_B, 10094)}))
        self.assertEqual(self.srv.get_member_ip('MD2BBB'), ('mcast-a.example', 10094))
        self.assertTrue(self.srv.is_fixed('MD2BBB'))

    def test_ip_is_replaced_by_the_host_name_of_the_user_db(self):
        cfg = mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094)})
        self.make_server(cfg, user_db=self.user_db({'MD2BBB': ('mcast-a.example', 10094)}))
        self.assertEqual(self.srv.get_member_ip('MD2BBB'), ('mcast-a.example', 10094))

    def test_member_unknown_to_the_user_db_stays_without_address(self):
        cfg = mcast_cfg(members={'MD1AAA': (IP_A, 10093)}, channels={0: ['MD1AAA', 'MD2BBB']})
        self.make_server(cfg, user_db=self.user_db({}))
        self.assertEqual(self.srv.get_member_ip('MD2BBB'), ())


class TestChannels(McastEnv):
    def setUp(self):
        cfg = three_members()
        cfg['mcast_ch_conf'][2] = dict(ch_id=2, ch_name='Hidden', ch_private=True, ch_members=[])
        self.make_server(cfg)

    def test_move_channel(self):
        ret = self.srv.move_channel('MD1AAA', 1)
        self.assertIn('Channel 1', ret)
        self.assertEqual(self.srv.get_member_channel('MD1AAA'), 1)
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(self.port.tx_targets(), [(IP_D, 10096)])

    def test_private_and_missing_channel(self):
        self.assertIn('Private', self.srv.move_channel('MD1AAA', 2))
        self.assertIn('not exists', self.srv.move_channel('MD1AAA', 9))
        self.assertEqual(self.srv.get_member_channel('MD1AAA'), 0)

    def test_user_input_writes_no_error_lines(self):
        """ Bug hunt 22.12.: 'CH 99' of a member and CHINFO of a non-member wrote ERROR lines (user input) """
        self.rx(make_frame('MD7XYZ', IP_D, 10099, to_call=SERVER_CALL))   # learned, not registered
        with LogCapture() as cap:
            self.assertIn('not exists', self.srv.move_channel('MD1AAA', 99))
            self.assertIn('not in any channel', self.srv.get_channel_info_fm_member('MD7XYZ'))
        self.assertEqual([r.getMessage() for r in cap.records if r.levelno >= logging.WARNING], [])

    def test_channel_list_and_info(self):
        text = self.srv.get_channels()
        self.assertIn('Total Channels: 3', text)
        self.assertIn('Members: 3', text)
        info = self.srv.get_channel_info_fm_member('MD2BBB')
        self.assertIn('> MD1AAA', info)

    def test_del_member(self):
        self.srv.del_member('MD2BBB')
        self.assertIsNone(self.srv.get_member_channel('MD2BBB'))
        self.assertNotIn('MD2BBB', self.srv.get_mcast_cfgs()['mcast_axip_list'])

    def test_del_channel_moves_members_to_default(self):
        """ question 14 """
        self.assertEqual(self.srv.del_channel(1), '')
        self.assertEqual(self.srv.get_member_channel('MD4DDD'), 0)
        self.assertTrue(any(b'MD4DDD' in t for *_x, t in self.port.ui))   # "has entered" to the channel
        self.rx(make_frame('MD4DDD', IP_D, 10096))
        self.assertEqual(len(self.port.tx), 3)

    def test_default_channel_not_deletable(self):
        self.assertEqual(self.srv.del_channel(0), 'default channel')
        self.assertEqual(self.srv.get_member_channel('MD1AAA'), 0)

    def test_reinit_keeps_last_heard_and_learned(self):
        """ B17 (M2): reinit keeps the last-heard times and learned addresses """
        self.srv._mcast_member_timeout['MD3CCC'] = time.time() - 2 * 3600
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertNotIn((IP_C, 10095), self.port.tx_targets())
        self.assertEqual(self.srv.get_member_ip('MD7XYZ'), (IP_D, 10097))

    def test_member_in_two_channels_is_moved_out_of_both(self):
        """ B17 (M2): a move removes the member from every channel """
        self.srv._mcast_channels[1].add_ch_member('MD1AAA')
        self.srv.move_member_to_channel('MD1AAA', 1)
        self.assertEqual([ch for ch in (0, 1) if self.srv._mcast_channels[ch].is_member('MD1AAA')], [1])


class TestServerUi(McastEnv):
    def test_beacon_to_all_once_per_address(self):
        cfg = three_members()
        cfg['mcast_axip_list']['MD3CCC'] = (IP_B, 10094)
        self.make_server(cfg)
        self.srv.send_UI_to_all(dict(own_call='MD1BEA', add_str='BEACON', text=b'hello'))
        self.assertEqual(sorted(add for _o, _t, add, _x in self.port.ui), [(IP_A, 10093), (IP_B, 10094),
                                                                         (IP_D, 10096)])

    def test_server_call_from_mcast_station(self):
        """ question 8: the call of the station with CLI type MCAST, not the saved tab value """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        self.assertTrue(self.srv.is_active())
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.assertEqual(self.port.ui[0][0], SERVER_CALL)

    def test_no_mcast_station_server_inactive(self):
        """ question 8: without such a station nothing is learned, forwarded or answered; one WARNING """
        with LogCapture() as cap:
            self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094)},
                                       server_call=''))
        self.assertFalse(self.srv.is_active())
        self.assertEqual(len([m for m in cap.messages(logging.WARNING) if 'inactive' in m]), 1)
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual((self.port.ui, self.port.tx), ([], []))
        self.assertNotIn('MD7XYZ', self.srv.get_mcast_cfgs()['mcast_axip_list'])


class TestConfig(McastEnv):
    def test_save_writes_server_state(self):
        self.make_server(three_members())
        self.srv.move_channel('MD1AAA', 1)
        self.srv.mcast_save_cfgs()
        self.assertEqual(self.store.cfg['mcast_ch_conf'][1]['ch_members'], ['MD4DDD', 'MD1AAA'])

    def test_config_changed_outside_is_overwritten_on_save(self):
        """ B5 mechanism: the server keeps its own copy, mcast_save_cfgs() writes it back """
        self.make_server(three_members())
        new = dict(self.store.cfg)
        new['mcast_member_timeout'] = 15
        self.store.set(new)
        self.srv.mcast_save_cfgs()
        self.assertEqual(self.store.cfg['mcast_member_timeout'], 60)

    def test_server_does_not_share_dicts_with_config(self):
        """ B9 (M1): learned addresses must not change POPT_CFG behind its lock """
        cfg = three_members()
        self.make_server(cfg)
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.assertNotIn('MD7XYZ', cfg['mcast_axip_list'])
        saved = self.srv.get_mcast_cfgs()
        self.srv.move_channel('MD1AAA', 9)                              # no channel 9: refused
        saved['mcast_ch_conf'][0]['ch_members'].append('MD9ZZZ')
        self.assertNotIn('MD9ZZZ', self.srv.get_mcast_cfgs()['mcast_ch_conf'][0]['ch_members'])

    def test_lock_is_reentrant(self):
        """ B9 (M1): public methods take the server lock; nested calls must not deadlock """
        self.make_server(three_members())
        with self.srv._lock:
            self.assertIn('registered', self.srv.register_new_member('MD1AAA', port_id=self.port.port_id))


if __name__ == '__main__':
    unittest.main()

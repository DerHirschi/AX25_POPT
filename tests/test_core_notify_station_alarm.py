"""R41 D7: notify category 'station_alarm' (successor of 'dx_alarm', skizze MH/User-DB version 4 section 3).
The MH (DEV-Statistik, doc/specs/station_alarm.txt section 5) calls hub.on_station_alarm(event) in the tasker
thread; the hub only queues. The reason goes into the text, call/port/km/days only into the detail. 'more' of the
alarm's flood brake is one message '+n more'. Until the category is in cfg/notify_cfg (DEV-Config) the tests add it.
Calls are inventions (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import notify_cfg
from core.notify import texts
from core.notify.hub import STATION_ALARM_REASONS
import core.notify as notify
from test_core_notify import _HubCase, _cfg, setUpModule, tearDownModule  # noqa: F401  (host key)


def _event(reason='dx', **over):
    ev = dict(event='station_alarm', ts=1798000000.0, call='MD2XYZ-7', base='MD2XYZ', reason=reason, port=2,
              source='ax25', km=312.4, bearing=None, locator='', path=[], days=0, pattern='', more=0)
    ev.update(over)
    return ev


class _Base(_HubCase):
    def setUp(self):
        p = mock.patch.dict(notify_cfg.CATEGORIES, {'station_alarm': False})
        p.start()
        self.addCleanup(p.stop)

    def hub(self, details=False, on=True):
        cfg = _cfg(details=details)
        cfg['categories']['station_alarm'] = on
        return self.make(cfg)


class TestHub(_Base):
    def test_reason_in_text_call_only_in_detail(self):
        hub = self.hub()
        hub.on_station_alarm(_event('dx'))
        hub.on_station_alarm(_event('new', call='MD3NEW', base='MD3NEW', km=None))
        hub.process()
        self.assertEqual(sorted(self.texts()), ['Station alarm: DX (port 2)', 'Station alarm: new station (port 2)'])
        self.assertNotIn('MD2XYZ', '\n'.join(self.texts()))

    def test_details(self):
        hub = self.hub(details=True)
        hub.on_station_alarm(_event('back', km=None, days=45, port=None))
        hub.process()
        out = '\n'.join(self.texts())
        self.assertIn('MD2XYZ-7', out)
        self.assertIn('45 d', out)
        self.assertIn('Station alarm: back again', out)              # without port: no '(port ...)'
        self.assertNotIn('port', out)
        hub.on_station_alarm(_event('dx', call='MD4FAR', base='MD4FAR'))
        hub.process()
        self.assertIn('MD4FAR, 312 km', '\n'.join(self.texts()))

    def test_more_is_one_message(self):
        hub = self.hub()
        hub.on_station_alarm(_event('more', call='', base='', more=17, km=None, port=None))
        hub.on_station_alarm(_event('more', call='', base='', more=0, km=None, port=None))    # nothing held back
        hub.process()
        self.assertEqual(self.texts(), ['Station alarm: +17 more'])

    def test_off_sends_nothing(self):
        hub = self.hub(on=False)
        hub.on_station_alarm(_event())
        hub.process()
        self.assertEqual(self.texts(), [])

    def test_bad_events_ignored(self):
        hub = self.hub()
        for ev in (None, 'x', {}, _event(event='other'), _event(reason='aprs_is'), _event(reason='')):
            hub.on_station_alarm(ev)
        hub.process()
        self.assertEqual(self.texts(), [])

    def test_texts_both_languages(self):
        for lang in ('DE', 'EN'):
            for key in ('station_alarm', 'station_alarm_port', 'station_alarm_more', 'station_alarm_plain'):
                self.assertIn(key, texts.TEXTS[lang])
            for reason in STATION_ALARM_REASONS:
                self.assertIn('sa_' + reason, texts.TEXTS[lang])
        self.assertEqual(texts.text('station_alarm', 'DE', reason=texts.text('sa_rare', 'DE')),
                         'Stations-Alarm: selten gehört')


class _Mh:
    def __init__(self):
        self.listeners = []

    def add_station_alarm_listener(self, fn):
        self.listeners.append(fn)


class TestWiring(unittest.TestCase):
    """ STATISTIK>CORE-6: core/popt_core.py has get_MH as a property, not a method """
    def _create(self, core):
        cfg = SimpleNamespace(get_notify_cfg=lambda: _cfg())
        with mock.patch('core.notify.status_report.StatusReportJob'), \
                mock.patch('core.notify.uptime.UptimeJournal'), \
                mock.patch('core.headless_status.status_line', return_value=''):
            return notify.create_notify(cfg, popt_core=core)

    def test_property_like_popt_core(self):
        mh = _Mh()
        core_cls = type('Core', (), {'get_MH': property(lambda s: mh), 'is_gui_app': lambda s: False,
                                     'get_bbs': None})
        hub = self._create(core_cls())
        self.assertEqual(mh.listeners, [hub.on_station_alarm])
        self.assertTrue(hub.station_alarm_on)

    def test_real_popt_core_get_mh_is_a_property(self):
        from core.popt_core import PoPTCore
        self.assertIsInstance(vars(PoPTCore)['get_MH'], property)

    def test_method_still_works(self):
        mh = _Mh()
        hub = self._create(SimpleNamespace(get_MH=lambda: mh, is_gui_app=lambda: False, get_bbs=None))
        self.assertEqual(mh.listeners, [hub.on_station_alarm])

    def test_old_mh_without_listener_is_fine(self):
        hub = self._create(SimpleNamespace(get_MH=object(), is_gui_app=lambda: False, get_bbs=None))
        self.assertFalse(hub.station_alarm_on)
        hub = self._create(SimpleNamespace(get_MH=None, is_gui_app=lambda: False, get_bbs=None))
        self.assertFalse(hub.station_alarm_on)


class TestCoreApiDxAlarm(unittest.TestCase):
    """ core_api.set_dxAlarm: GUI symbol, tracer and DX mode stay; notify 'dx_alarm' only while the hub is not
        subscribed to the station alarm (then the event brings the notification with its reason) """
    def _api(self):
        from core.core_api import CoreAPI
        api = CoreAPI.__new__(CoreAPI)
        api._aprs = lambda: None
        api._mh = lambda: _Mh()
        api._gui = lambda: None
        api._dx_mode_alarm = lambda on: None
        return api

    def _run(self, subscribed):
        hub = mock.Mock(station_alarm_on=subscribed)
        with mock.patch.object(notify, '_instance', hub):
            self._api().set_dxAlarm(True)
        return [c.args[0] for c in hub.publish.call_args_list]

    def test_no_dx_alarm_when_subscribed(self):
        self.assertEqual(self._run(True), [])

    def test_dx_alarm_when_not_subscribed(self):
        self.assertEqual(self._run(False), ['station_alarm', 'dx_alarm'])  # hub missed it: not silent
        # the config knows only one of them (DEV-Config 02cd102f: station_alarm); the hub drops the other

if __name__ == '__main__':
    unittest.main()

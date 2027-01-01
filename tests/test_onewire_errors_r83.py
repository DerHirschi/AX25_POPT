"""
R83 (GCV-24/25, TESTWACHE-204): 1-Wire errors per sensor, on a simulated w1 tree in a tmp directory.
- GCV-24: one sensor with EIO (CRC error on 'temperature') or 'crc=.. NO' in w1_slave gets its own error state;
  the other sensors are read as before (SensorManager store, onewire.sensors page).
- GCV-25: 85.000 °C (DS18B20 power-on value) is dropped unless the sensor was near 85 °C or it repeats
  POWER_ON_REPEAT times.
- C: a configured sensor gone from the bus is 'missing', not 'ok'; locally and in the remote GUI the same
  answer (onewire.sensors notes).
"""
import errno
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import fnc.one_wire_fnc as ow
from automation import sensors as se
from automation.stat_provider import SensorStatProvider
from core import onewire_ui_port as owp
from gui.settings import onewire_model as model

A, B, C = '28-00000000000a', '28-00000000000b', '28-00000000000c'


class W1Tree:
    """ a w1 bus directory: temperature files, w1_slave files, EIO sensors """

    def __init__(self):
        self.base = tempfile.mkdtemp(prefix='w1_')
        self.eio = set()

    def temp(self, dev, milli):
        os.makedirs(os.path.join(self.base, dev), exist_ok=True)
        with open(os.path.join(self.base, dev, 'temperature'), 'w') as f:
            f.write(f'{milli}\n')

    def slave(self, dev, crc_ok, milli):
        os.makedirs(os.path.join(self.base, dev), exist_ok=True)
        with open(os.path.join(self.base, dev, 'w1_slave'), 'w') as f:
            f.write(f"72 01 4b 46 7f ff 0e 10 57 : crc=57 {'YES' if crc_ok else 'NO'}\n"
                    f"72 01 4b 46 7f ff 0e 10 57 t={milli}\n")

    def remove(self, dev):
        shutil.rmtree(os.path.join(self.base, dev), ignore_errors=True)

    def reader(self):
        """ get_str_fm_file with the kernel's EIO for the sensors in self.eio """
        real = ow.get_str_fm_file

        def read(path):
            if any(f'/{dev}/' in path for dev in self.eio):
                raise OSError(errno.EIO, 'Input/output error')
            return real(path)
        return read

    def close(self):
        shutil.rmtree(self.base, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        ow.clear_1wire_state()
        self.addCleanup(ow.clear_1wire_state)
        self.tree = W1Tree()
        self.addCleanup(self.tree.close)
        for p in (patch.object(ow, 'ONE_WIRE_PATH', self.tree.base),
                  patch.object(ow, 'is_1wire_device', return_value=True),
                  patch.object(ow, 'get_str_fm_file', self.tree.reader()),
                  patch.object(ow, 'log_throttled')):
            p.start()
            self.addCleanup(p.stop)


class ReadOneTest(Base):
    def test_ok(self):
        self.tree.temp(A, 21562)
        self.assertEqual(ow.read_1wire(A), (21.6, ''))
        self.assertEqual(ow.get_1wire_temperature(A), (21.6, 70.8))

    def test_eio_is_per_sensor(self):
        self.tree.temp(A, 21500)
        self.tree.temp(B, 22000)
        self.tree.eio.add(B)
        self.assertEqual(ow.read_1wire(B), (None, ow.W1_EIO))
        self.assertEqual(ow.read_1wire(A), (21.5, ''))
        self.assertEqual(ow.get_1wire_temperature(B), ())      # the old API: no value, no exception

    def test_other_oserror(self):
        self.tree.temp(A, 21500)
        with patch.object(ow, 'get_str_fm_file', side_effect=PermissionError(errno.EACCES, 'denied')):
            self.assertEqual(ow.read_1wire(A), (None, ow.W1_IO))

    def test_w1_slave_crc(self):
        self.tree.slave(A, True, 23125)
        self.tree.slave(B, False, 23125)
        self.assertEqual(ow.read_1wire(A), (23.1, ''))
        self.assertEqual(ow.read_1wire(B), (None, ow.W1_CRC))

    def test_missing(self):
        self.tree.temp(A, 21500)
        self.tree.remove(A)
        self.assertEqual(ow.read_1wire(A), (None, ow.W1_MISSING))

    def test_garbage(self):
        self.tree.temp(A, 'xx')
        self.assertEqual(ow.read_1wire(A), (None, ow.W1_BAD))
        self.assertEqual(ow.read_1wire('../etc'), (None, ow.W1_BAD))

    def test_power_on_after_jump_dropped(self):
        self.tree.temp(A, 21500)
        self.assertEqual(ow.read_1wire(A), (21.5, ''))
        self.tree.temp(A, 85000)
        self.assertEqual(ow.read_1wire(A), (None, ow.W1_POWER_ON))
        self.tree.temp(A, 21600)
        self.assertEqual(ow.read_1wire(A), (21.6, ''))

    def test_power_on_first_reading_dropped(self):
        self.tree.temp(A, 85000)
        self.assertEqual(ow.read_1wire(A), (None, ow.W1_POWER_ON))
        self.assertEqual(ow.get_1wire_temperature(A), ())

    def test_power_on_repeated_is_real(self):
        self.tree.temp(A, 85000)
        got = [ow.read_1wire(A) for _ in range(ow.POWER_ON_REPEAT + 1)]
        self.assertEqual(got[:ow.POWER_ON_REPEAT - 1], [(None, ow.W1_POWER_ON)] * (ow.POWER_ON_REPEAT - 1))
        self.assertEqual(got[ow.POWER_ON_REPEAT - 1:], [(85.0, '')] * 2)

    def test_85_near_last_value_is_real(self):
        self.tree.temp(A, 83500)
        ow.read_1wire(A)
        self.tree.temp(A, 85000)
        self.assertEqual(ow.read_1wire(A), (85.0, ''))
        self.tree.temp(A, 85062)                             # not the power-on value
        self.assertEqual(ow.read_1wire(A), (85.1, ''))


def _source(cfg):
    old = {}
    src = se.OneWireSource(get_cfg=lambda: cfg, get_interval=lambda: 10, is_device=lambda: True,
                           set_old=old.__setitem__)
    return src, old


class StoreTest(Base):
    CFG = {'$1wire-1': {'device_path': A}, '$1wire-2': {'device_path': B}, '$1wire-3': {'device_path': C}}

    def _poll(self):
        src, old = _source(self.CFG)
        store = se.SensorStore()
        mgr = se.SensorManager([src], store=store, history=_NoHistory())
        mgr.poll(force=True)
        return store, old

    def test_mixed(self):
        """ A ok, B EIO, C gone: A keeps its value and status ok """
        self.tree.temp(A, 21500)
        self.tree.temp(B, 22000)
        self.tree.eio.add(B)
        store, old = self._poll()
        a, b, c = (store.get(n) for n in ('1wire-1', '1wire-2', '1wire-3'))
        self.assertEqual((a.value, a.status, a.reason), (21.5, se.OK, ''))
        self.assertEqual((b.value, b.status, b.reason), (None, se.ERROR, 'eio'))
        self.assertEqual((c.value, c.status, c.reason), (None, se.MISSING, 'missing'))
        self.assertEqual(old, {'$1wire-1': 21.5, '$1wire-2': None, '$1wire-3': None})
        rows = {r[0]: r[4] for r in SensorStatProvider(store=store)._current_rows()}
        self.assertEqual(rows, {'1wire-1': 'ok', '1wire-2': 'error (eio)', '1wire-3': 'missing'})

    def test_power_on_in_store(self):
        self.tree.temp(A, 85000)
        self.tree.temp(B, 20000)
        self.tree.temp(C, 20000)
        store, _old = self._poll()
        self.assertEqual((store.value('1wire-1'), store.get('1wire-1').reason), (None, 'power_on'))
        self.assertEqual(store.value('1wire-2'), 20.0)

    def test_reader_exception_stays_per_sensor(self):
        cfg = {'$1wire-1': {'device_path': A}, '$1wire-2': {'device_path': B}}

        def read(dev):
            if dev == B:
                raise RuntimeError('boom')
            return 21.5, ''
        src = se.OneWireSource(get_cfg=lambda: cfg, get_interval=lambda: 10, is_device=lambda: True,
                               set_old=lambda *a: None, read_w1=read)
        self.assertEqual(src.read(), [('1wire-1', 21.5, se.TEMPERATURE),
                                      ('1wire-2', None, se.TEMPERATURE, se.ERROR, 'RuntimeError')])


class _NoHistory:
    def add(self, *a):
        pass


class PageTest(Base):
    """ onewire.sensors: the same answer for the local and the remote GUI """

    def test_notes(self):
        self.tree.temp(A, 21500)
        self.tree.temp(B, 22000)
        self.tree.temp(C, 85000)
        self.tree.eio.add(B)
        with patch.object(ow, 'get_all_1wire_paths', return_value=[A, B, C]), \
                patch.object(ow, 'get_max_1wire', return_value=10):
            answer = owp.read_result()
        self.assertEqual(answer, {'readings': {A: '21.5', B: None, C: None}, 'max': 10, 'error': '',
                                  'notes': {B: 'eio', C: 'power_on'}})

    def test_notes_reach_the_remote_gui(self):
        """ the remote GUI gets the answer of onewire.sensors as JSON over the net: notes survive the round
        trip and equal the local answer; the query stays open to network operators """
        import json
        from core.ui_port import QUERIES
        from test_ui_port_s2_facade import fake_core
        self.tree.temp(A, 21500)
        self.tree.slave(B, False, 1)
        q = QUERIES['onewire.sensors']
        self.assertFalse(q.local_only)
        self.assertEqual(q.role, 'operator')
        with patch.object(ow, 'get_all_1wire_paths', return_value=[A, B, C]), \
                patch.object(ow, 'get_max_1wire', return_value=10), patch.dict(owp._last, clear=True):
            local = q.fnc(fake_core())
        remote = json.loads(json.dumps(local))
        self.assertEqual(remote['notes'], {B: 'crc', C: 'missing'})
        self.assertEqual(remote, local)

    def test_old_reader_without_notes(self):
        self.assertEqual(owp.read_result(lambda: ({A: '1.0'}, 3)),
                         {'readings': {A: '1.0'}, 'max': 3, 'error': '', 'notes': {}})

    def test_state_column(self):
        self.assertEqual(model.state_key(True), 'cfg_ow_found_yes')
        self.assertEqual(model.state_key(False, 'eio'), 'cfg_ow_missing')
        self.assertEqual(model.state_key(True, 'crc'), 'cfg_ow_err_crc')
        self.assertEqual(model.state_key(True, 'eio'), 'cfg_ow_err_io')
        self.assertEqual(model.state_key(True, 'power_on'), 'cfg_ow_power_on')
        self.assertEqual(model.state_key(True, 'missing'), 'cfg_ow_missing')
        self.assertEqual(model.state_key(True, 'OSError'), 'cfg_ow_err_io')

    def test_texts_in_all_languages(self):
        from cfg.string_tab import STR_TABLE
        for key in set(model.NOTE_KEYS.values()):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.strip() for t in texts), key)


if __name__ == '__main__':
    unittest.main()


class StateColumnFitTest(unittest.TestCase):
    """ the state texts fit the 160 px state column of the 1-Wire page in all 11 languages, +10 % """

    def test_fit(self):
        try:
            import tkinter as tk
            from tkinter import font as tkfont
            root = tk.Tk()
        except Exception as ex:                          # noqa: BLE001 - no display
            self.skipTest(f'no Tk: {ex}')
        self.addCleanup(root.destroy)
        from cfg.string_tab import STR_TABLE
        fnt = tkfont.nametofont('TkDefaultFont')
        keys = set(model.NOTE_KEYS.values()) | {'cfg_ow_found_yes'}
        for key in keys:
            for lang, text in enumerate(STR_TABLE[key]):
                width = fnt.measure(text) * 1.1 + 12            # +10 %, cell padding
                self.assertLessEqual(width, 160, f'{key}[{lang}] {text!r}: {width:.0f} px')

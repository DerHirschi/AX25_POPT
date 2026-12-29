"""
R82 (KOORDINATION>DIREWOLF-59): Dire Wolf 1.6 ignores FX25TX / IL2PTX lines in the conf without a word (measured on
ws2: the same PTT time with and without; the 1.7 changelog: FX.25 per channel and IL2P are new in 1.7).

  * dw_version: the version from the instance's first log line, a log listener of the manager
  * the generator gives FX.25 as '-X n' (works in 1.6 and 1.7, channel 0), before the sysop's extra arguments; the
    conf only has a comment; an own conf gets nothing added
  * the checks: IL2P refused under a known 1.6, an own conf with FX25TX / IL2PTX warned about under 1.6
  * the air time: under 1.6 the FX25TX line of an own conf counts as off, only -X of the extra arguments
The real Dire Wolf part: tests/test_fec_airtime_direwolf_r82.py. Calls MD<n>xxx.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from core.ext_process import direwolf_gen as dwg
from core.ext_process import dw_version as dv
from core.ext_process import fec_airtime as fa


def _inst(**gen):
    g = dwg.new_gen(mycall='MD1DW')
    g.update(gen)
    return dict(dwg.new_instance_cfg(name='dw1', exe='/usr/bin/direwolf', conf='/x/dw.conf'), conf_mode='popt',
                gen=g, kiss_port=10093)


class TestVersion(unittest.TestCase):
    def setUp(self):
        dv.forget()
        self.addCleanup(dv.forget)

    def test_parse(self):
        self.assertEqual(dv.parse('Dire Wolf version 1.6'), (1, 6))
        self.assertEqual(dv.parse('Dire Wolf version 1.7'), (1, 7))
        self.assertEqual(dv.parse('Dire Wolf DEVELOPMENT version 1.8 A (Mar  1 2025)'), (1, 8))
        for line in ('Dire Wolf version', 'MD1DW>APRS:Dire Wolf version 1.7', ' Dire Wolf version 1.6', '', None):
            self.assertIsNone(dv.parse(line))

    def test_listener(self):
        dv.note('dw1', 'Reading config file dw.conf')
        self.assertIsNone(dv.of('dw1'))
        dv.note('dw1', 'Dire Wolf version 1.6')
        dv.note('dw2', 'Dire Wolf version 1.7')
        self.assertEqual((dv.of('dw1'), dv.of('dw2')), ((1, 6), (1, 7)))
        dv.note('dw1', 'Dire Wolf version 1.7')                       # a new exe, read at its start
        self.assertEqual(dv.of('dw1'), (1, 7))
        self.assertEqual((dv.knows_conf_fec((1, 6)), dv.knows_conf_fec((1, 7)), dv.knows_conf_fec(None)),
                         (False, True, None))
        self.assertEqual((dv.text((1, 6)), dv.text(None)), ('1.6', '?'))

    def test_attached_to_the_manager(self):
        from core.ext_process import core_setup
        manager = core_setup.create_ext_process([])
        self.addCleanup(manager.stop_supervisor)
        self.assertIn(dv.note, manager._log_listeners)
        manager._emit_log('dw9', 'Dire Wolf version 1.6')
        self.assertEqual(dv.of('dw9'), (1, 6))


class TestGenerator(unittest.TestCase):
    def test_fx25_on_the_command_line(self):
        inst = _inst(fx25tx=32)
        argv = dwg.build_argv(dict(inst, extra_args=['-X', '64']))
        self.assertEqual(argv[-4:], ['-X', '32', '-X', '64'], 'before the extra arguments: the sysop wins')
        conf = dwg.build_conf(inst['gen'], 10093)
        self.assertNotIn('\nFX25TX', conf)
        self.assertEqual(dwg.parse_conf(conf).fx25tx, {})

    def test_nothing_without_fx25_or_for_an_own_conf(self):
        self.assertNotIn('-X', dwg.build_argv(_inst(fx25tx=0)))
        self.assertNotIn('-X', dwg.build_argv(dict(_inst(fx25tx=16), conf_mode='own')))
        self.assertEqual(dwg.fec_argv(dict(_inst(fx25tx=16), gen='x')), [])

    def test_il2p_refused_under_1_6(self):
        inst = _inst(il2ptx=1)
        errors = dwg.check_instance_cfg(inst, version=(1, 6))[0]
        self.assertEqual([e for e in errors if e.startswith('gen.il2ptx')],
                         ['gen.il2ptx: IL2P needs Dire Wolf 1.7 or newer (this one: 1.6)'])
        for version in ((1, 7), (1, 8), None):
            with self.subTest(version=version):
                self.assertFalse([e for e in dwg.check_instance_cfg(inst, version=version)[0] if 'IL2P' in e])
        self.assertFalse([e for e in dwg.check_instance_cfg(_inst(fx25tx=16), version=(1, 6))[0] if 'gen.' in e],
                         'FX.25 is fine under 1.6: it goes as -X')

    def test_own_conf_warned_under_1_6(self):
        class Files:
            @staticmethod
            def conf(_path):
                return dwg.parse_conf('CHANNEL 0\nFX25TX 16\nKISSPORT 10093\n'), ''

            @staticmethod
            def real_name(path):
                return path.rsplit('/', 1)[-1]

            @staticmethod
            def exe(_path):
                return '', ''
        inst = dict(_inst(), conf_mode='own')
        with mock.patch.object(dwg, 'os') as fake_os:
            fake_os.path.isabs.return_value = True
            warns = dwg.check_instance_cfg(inst, files=Files(), version=(1, 6))[1]
            self.assertTrue([w for w in warns if 'ignores FX25TX' in w], warns)
            self.assertFalse([w for w in dwg.check_instance_cfg(inst, files=Files(), version=(1, 7))[1]
                              if 'ignores FX25TX' in w])

    def test_core_check_passes_the_version(self):
        from core.ext_process import direwolf as dw
        dv.forget()
        self.addCleanup(dv.forget)
        dv.note('dw1', 'Dire Wolf version 1.6')
        errors = dw.check_instance_cfg(_inst(il2ptx=0))[0]
        self.assertTrue([e for e in errors if e.startswith('gen.il2ptx: IL2P needs')], errors)


class TestAirTime(unittest.TestCase):
    PORT = {'parm_ext_instance': 'dw1'}
    EXT = [dict(name='dw1', conf_mode='own', conf='/x/dw.conf')]

    def fec(self, version, args=None):
        ext = [dict(self.EXT[0], extra_args=args or [])]
        return fa.port_fec(self.PORT, ext, lambda p: 'CHANNEL 0\nFX25TX 16\n', lambda name: version)

    def test_own_conf_line_only_from_1_7(self):
        self.assertEqual(self.fec((1, 7)), fa.FX25_16)
        self.assertEqual(self.fec(None), fa.FX25_16, 'version not known yet: the line taken (the fec row checks)')
        self.assertEqual(self.fec((1, 6)), fa.OFF)
        self.assertEqual(self.fec((1, 6), ['-X', '32']), fa.FX25_32, '-X works in 1.6')

    def test_generated_is_independent_of_the_version(self):
        ext = [dict(name='dw1', conf_mode='popt', gen={'fx25tx': 64, 'il2ptx': -1})]
        for version in ((1, 6), (1, 7), None):
            self.assertEqual(fa.port_fec(self.PORT, ext, lambda p: None, lambda name: version), fa.FX25_64)


if __name__ == '__main__':
    unittest.main()

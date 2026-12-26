import cli  # noqa: F401  (import order: avoids circular imports)
"""BBS mail servers in the config export (CONFIG>KOORDINATION F1 for KOORDINATION>BBS-126): pop3 bind, tls_cert and
tls_key are this computer's and never exported (NOT_EXPORTED_PATHS, like aprs_srv bind/allow); an import keeps the
local values (LOCAL_FIELDS). Counter-check: the other POP3 settings are exported and imported.
NNTP the same (spec bbs_nntp.md 6.7, finding N-C1, R58): bind and the TLS paths stay out, port, group prefix and
the numbers go out, an import keeps the local values.

Example values only: RFC 5737 addresses, ports 10093+n, dummy paths."""
import os
import unittest

from cfg import cfg_transfer as T
from cfg.mail_srv_cfg import getNew_nntp_cfg, getNew_pop3_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs

HIDDEN = ('bind', 'tls_cert', 'tls_key')


def mail_cfg(cfg, nntp=None, **pop3):
    cfg.set_CFG_mail_srv({'pop3': dict(getNew_pop3_cfg(), **pop3), 'nntp': dict(getNew_nntp_cfg(), **(nntp or {}))})
    return cfg


NNTP = dict(bind='192.0.2.6', port=10094, tls_cert='/srv/popt/nntp.crt', tls_key='/srv/popt/nntp.key',
            group_prefix='mdtest')


class MailServerExportTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = mail_cfg(Main_CFG(), nntp=NNTP, bind='192.0.2.5', port=10093, tls_cert='/srv/popt/pop3.crt',
                            tls_key='/srv/popt/pop3.key', max_conn=5, dele_mode='read')

    def test_local_fields_not_exported(self):
        with assert_no_logs(self, 'PoPT'):
            doc = T.loads_export(T.dumps_export(T.build_export(self.cfg, sections=['bbs'])))
        pop3 = doc['sections']['bbs']['bbs_mail_servers']['pop3']
        for key in HIDDEN:
            self.assertNotIn(key, pop3)
        text = T.dumps_export(T.build_export(self.cfg))
        for value in ('192.0.2.5', 'pop3.crt', 'pop3.key'):
            self.assertNotIn(value, text)
        # counter-check: the other settings go out; the local config keeps everything
        self.assertEqual((pop3['max_conn'], pop3['dele_mode'], pop3['port']), (5, 'read', 10093))
        local = self.cfg.get_CFG_mail_srv()['pop3']
        self.assertEqual((local['bind'], local['tls_key']), ('192.0.2.5', '/srv/popt/pop3.key'))

    def test_import_keeps_the_local_values(self):
        doc = T.loads_export(T.dumps_export(T.build_export(self.cfg, sections=['bbs'])))
        other = mail_cfg(Main_CFG(), bind='198.51.100.7', tls_cert='/etc/other.crt', tls_key='/etc/other.key',
                         max_conn=8, dele_mode='trash')
        os.makedirs('backup', exist_ok=True)
        T.apply_import(other, doc, sections=['bbs'], backup=False)
        pop3 = other.get_CFG_mail_srv()['pop3']
        self.assertEqual((pop3['bind'], pop3['tls_cert'], pop3['tls_key']),
                         ('198.51.100.7', '/etc/other.crt', '/etc/other.key'))
        self.assertEqual((pop3['max_conn'], pop3['dele_mode']), (5, 'read'))      # counter-check: taken over
        self.assertFalse(pop3['on'])                                             # never switched on by a file

    def test_nntp_local_fields_not_exported(self):
        with assert_no_logs(self, 'PoPT'):
            doc = T.loads_export(T.dumps_export(T.build_export(self.cfg, sections=['bbs'])))
        nntp = doc['sections']['bbs']['bbs_mail_servers']['nntp']
        for key in HIDDEN:
            self.assertNotIn(key, nntp)
        text = T.dumps_export(T.build_export(self.cfg))
        for value in ('192.0.2.6', 'nntp.crt', 'nntp.key'):
            self.assertNotIn(value, text)
        # counter-check: the other NNTP settings go out, the local config keeps everything
        self.assertEqual((nntp['port'], nntp['group_prefix']), (10094, 'mdtest'))
        local = self.cfg.get_CFG_mail_srv()['nntp']
        self.assertEqual((local['bind'], local['tls_cert']), ('192.0.2.6', '/srv/popt/nntp.crt'))

    def test_nntp_import_keeps_the_local_values(self):
        doc = T.loads_export(T.dumps_export(T.build_export(self.cfg, sections=['bbs'])))
        other = mail_cfg(Main_CFG(), nntp=dict(bind='198.51.100.8', tls_cert='/etc/n.crt', tls_key='/etc/n.key',
                                               group_prefix='mdother'))
        os.makedirs('backup', exist_ok=True)
        T.apply_import(other, doc, sections=['bbs'], backup=False)
        nntp = other.get_CFG_mail_srv()['nntp']
        self.assertEqual((nntp['bind'], nntp['tls_cert'], nntp['tls_key']),
                         ('198.51.100.8', '/etc/n.crt', '/etc/n.key'))
        self.assertEqual(nntp['group_prefix'], 'mdtest')                        # counter-check: taken over
        self.assertFalse(nntp['on'])                                             # never switched on by a file

    def test_listed(self):
        self.assertEqual(T.NOT_EXPORTED_PATHS['bbs_mail_servers'],
                         tuple((server, key) for server in ('pop3', 'nntp', 'smtp') for key in HIDDEN))


if __name__ == '__main__':
    unittest.main()

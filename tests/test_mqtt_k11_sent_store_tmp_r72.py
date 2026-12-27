"""
SECURITY>KOORDINATION-540 K11 (R72 PRIO 107): the tmp file of mqtt_client/sent_store.py (discovery_sent.json.tmp)
is made with O_EXCL and O_NOFOLLOW. A tmp left by a crash or a symbolic link put there is removed first (the link
itself, never its target); if one is there again at the open, nothing is written (fail closed) and the target of a
link is never touched. Only a scratch folder, no PoPT start.
"""
import json
import logging
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from cfg import log_helpers
from mqtt_client import sent_store as SS

TOPIC = 'homeassistant/sensor/popt_md1abc/status_state/config'


class SentStoreTmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='mqtt_sent_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, 'mqtt')
        os.makedirs(self.folder)
        self.path = os.path.join(self.folder, SS.FILE_NAME)
        self.tmpfile = self.path + '.tmp'
        log_helpers._THROTTLE.reset(('mqtt', 'sent_store'))
        self.addCleanup(log_helpers._THROTTLE.reset, ('mqtt', 'sent_store'))

    def saved(self):
        with open(self.path, encoding='utf-8') as f:
            return json.load(f)

    def test_normal_save_mode_0600_no_tmp_left(self):
        SS.SentStore(self.folder).set_topics('b', [TOPIC])
        self.assertEqual(self.saved(), {'b': [TOPIC]})
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertFalse(os.path.lexists(self.tmpfile))

    def test_stale_tmp_from_a_crash_is_replaced(self):
        with open(self.tmpfile, 'w') as f:
            f.write('{"halb')
        SS.SentStore(self.folder).set_topics('b', [TOPIC])
        self.assertEqual(self.saved(), {'b': [TOPIC]})
        self.assertFalse(os.path.lexists(self.tmpfile))

    @unittest.skipUnless(hasattr(os, 'symlink') and SS._NOFOLLOW, 'no symbolic links here')
    def test_link_as_tmp_never_writes_its_target(self):
        target = os.path.join(self.tmp, 'fremd.txt')
        with open(target, 'w') as f:
            f.write('fremd')
        os.symlink(target, self.tmpfile)
        SS.SentStore(self.folder).set_topics('b', [TOPIC])
        with open(target) as f:
            self.assertEqual(f.read(), 'fremd')
        self.assertEqual(self.saved(), {'b': [TOPIC]})
        self.assertFalse(os.path.islink(self.path))

    @unittest.skipUnless(hasattr(os, 'symlink') and SS._NOFOLLOW, 'no symbolic links here')
    def test_link_put_back_at_the_open_fails_closed(self):
        target = os.path.join(self.tmp, 'fremd.txt')
        with open(target, 'w') as f:
            f.write('fremd')
        os.symlink(target, self.tmpfile)
        store = SS.SentStore(self.folder)
        real_unlink = os.unlink

        def keep_tmp(path, *a, **kw):            # the link comes back between unlink and open
            if path == self.tmpfile:
                return None
            return real_unlink(path, *a, **kw)
        with mock.patch.object(SS.os, 'unlink', keep_tmp), self.assertLogs('mqtt_client.sent_store', 'WARNING') as logs:
            store.set_topics('b', [TOPIC])
        self.assertIn('FileExistsError', '\n'.join(logs.output))
        with open(target) as f:
            self.assertEqual(f.read(), 'fremd')
        self.assertFalse(os.path.exists(self.path))
        self.assertTrue(os.path.islink(self.tmpfile), 'the foreign link is not ours to remove here')

    def test_half_written_tmp_is_removed(self):
        store = SS.SentStore(self.folder)
        with mock.patch.object(SS.json, 'dump', side_effect=OSError(28, 'full')), \
                self.assertLogs('mqtt_client.sent_store', logging.WARNING):
            store.set_topics('b', [TOPIC])
        self.assertFalse(os.path.lexists(self.tmpfile))
        self.assertFalse(os.path.exists(self.path))


if __name__ == '__main__':
    unittest.main()

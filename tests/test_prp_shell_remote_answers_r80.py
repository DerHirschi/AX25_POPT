""" R80 (prp.md D.11, S26, SECURITY>PRP-97/-98): prp.shell_state is readable by a remote admin and prp.shell_check
runs under REMOTE_SYSTEM without step-up - so their answers, as a remote admin sees them (leaks.reveal: the plain
standing of a TLS / loopback login, also with reveal), never carry a key, a hash or a check value; shell_check
changes nothing. """
import json
import unittest
from unittest import mock

from core.ui_port import leaks
from prp.prp_shell import host
from prp.prp_shell import ui_port as up
from test_prp_shell_k1b import ADMIN, KEY, OWN, _Facade


def _strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


class RemoteAnswersTest(_Facade):
    @property
    def _path(self):
        import os
        return os.path.join(self.dir, 'k.json')

    def _remote(self, value):
        out, _paths = leaks.reveal(value)          # what a remote admin with reveal / plain standing gets
        return json.dumps(out)

    def _needles(self):
        """ the key (hex and raw text) and every long value of the key file (the stored pair_key and the like) """
        found = [KEY.hex(), KEY.decode('latin-1')]
        with open(self._path, encoding='utf-8') as f:
            raw = f.read()
        found.extend(v for v in _strings(json.loads(raw)) if len(v) >= 16)
        self.assertGreater(len(found), 2, 'the key file holds the key material')
        return found

    def test_shell_state_no_key_no_hash(self):
        self.store.set_key(OWN, ADMIN, KEY)
        text = self._remote(up.shell_state(None))
        for needle in self._needles():
            self.assertNotIn(needle, text)
        self.assertEqual(leaks.find_secrets(json.loads(text)), [])

    def test_shell_state_no_part_of_a_key_with_and_without_plain(self):
        """ KOORDINATION>PRP-106 / SECURITY>PRP-101: as a remote admin without secrets_plain (redact_result) and
        with it or with reveal (reveal) - not even a part of the key or of a stored value: no 8 characters of them
        in a row """
        self.store.set_key(OWN, ADMIN, KEY)
        state = up.shell_state(None)
        for label, text in (('redacted', json.dumps(leaks.redact_result(state))), ('plain', self._remote(state))):
            for needle in self._needles():
                for i in range(len(needle) - 7):
                    self.assertNotIn(needle[i:i + 8], text, f'{label}: a part of the key material')

    def test_shell_check_no_key_and_changes_nothing(self):
        self.store.set_key(OWN, ADMIN, KEY)
        before = up.shell_state(None)
        with mock.patch.object(host, 'is_root', return_value=False):
            text = self._remote(up.shell_check(None))
        for needle in self._needles():
            self.assertNotIn(needle, text)
        self.assertEqual(leaks.find_secrets(json.loads(text)), [])
        self.assertEqual(up.shell_state(None), before)
        self.assertEqual(self.audits(), [], 'shell_check writes nothing')


if __name__ == '__main__':
    unittest.main()

"""
R80 KOORDINATION>GUI-2-132 (TESTWACHE-145, 9c1f83449): a whitelist group of security.cfg came remotely as '***' (not
{'enabled', 'nets'}) and the rules tab raised AttributeError in _wl_show. Now every unexpected form of a net list
(whitelist group, proxy list, manual protection list) shows empty and read only with a hint in the status line,
and Save leaves it exactly as it came (the core keeps the value in force; a changed masked value it refuses).
Counter-checks: the well formed lists as before.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace as NS

from gui.security import model
from gui.security import tab_rules

RT = tab_rules.RulesTab


class _Text:
    def __init__(self, text=''):
        self.text, self.state = text, 'normal'

    def get(self, *_a):
        return self.text

    def delete(self, *_a):
        if self.state == 'normal':
            self.text = ''

    def insert(self, _i, text):
        assert self.state == 'normal'
        self.text += text

    def configure(self, state=None, **_kw):
        self.state = state or self.state


def tab(edit, svc='telnet', text=''):
    status = []
    t = NS(_edit=edit, _base=dict(edit), _snap={}, _wl_text=_Text(text), _px_text=_Text(text),
           _wl_service=NS(get=lambda: svc), _px_service=NS(get=lambda: svc), _px_shown=svc,
           _wl_enabled=NS(set=lambda v: status.append(('enabled', v)), get=lambda: True),
           _win=NS(set_status=lambda s, tag='': status.append(s)),
           _p_net=NS(get=lambda: '192.0.2.5', set=lambda v: None), _p_note=NS(get=lambda: '', set=lambda v: None),
           _protect=NS(selected=lambda: '192.0.2.5/32', set_rows=lambda rows: status.append(('rows', rows))))
    for name in ('_show_nets', '_net_error', '_protect_locked', '_show_protect_edit'):
        setattr(t, name, getattr(RT, name).__get__(t))
    return t, status


class TestShapes(unittest.TestCase):
    def test_helpers(self):
        self.assertIsNone(model.net_list('***'))
        self.assertIsNone(model.net_list([{'net': 1}]))
        self.assertIsNone(model.net_list(['192.0.2.1']))
        self.assertEqual(model.net_list([{'net': '192.0.2.0/24'}]), [{'net': '192.0.2.0/24', 'note': ''}])
        self.assertIsNone(model.net_group('***'))
        self.assertIsNone(model.net_group({'enabled': True, 'nets': '***'}))
        self.assertEqual(model.net_group(None), (False, []))
        self.assertEqual(model.net_group({'enabled': 1, 'nets': []}), (True, []))

    def test_masked_whitelist_group_shows_hidden(self):
        t, status = tab({'whitelist': {'telnet': '***'}})
        RT._wl_show(t)                                          # before: AttributeError
        self.assertEqual(t._wl_text.text, '')
        self.assertEqual(t._wl_text.state, 'disabled')
        self.assertIn(model.tr('sec_masked_group').format('telnet'), status)
        self.assertTrue(RT._wl_store(t))
        self.assertEqual(t._edit['whitelist']['telnet'], '***')     # Save leaves it as it came

    def test_whole_whitelist_masked(self):
        t, status = tab({'whitelist': '***'})
        RT._wl_show(t)
        self.assertTrue(RT._wl_store(t))
        self.assertEqual(t._edit['whitelist'], '***')

    def test_masked_proxies_and_protect(self):
        t, status = tab({'trusted_proxies': {'telnet': '***'}, 'protect': '***'})
        RT._px_show(t)
        self.assertEqual(t._px_text.state, 'disabled')
        self.assertTrue(RT._px_store(t))
        self.assertEqual(t._edit['trusted_proxies']['telnet'], '***')
        RT._protect_add(t)
        RT._protect_remove(t)
        self.assertEqual(t._edit['protect'], '***')
        self.assertEqual(model.protect_rows({'protect': '***'}, {'protect': '***'}), [])

    def test_counter_check_well_formed(self):
        t, status = tab({'whitelist': {'telnet': {'enabled': True, 'nets': [{'net': '192.0.2.0/24', 'note': 'lan'}]}}})
        RT._wl_show(t)
        self.assertEqual(t._wl_text.text, '192.0.2.0/24  lan')
        self.assertEqual(t._wl_text.state, 'normal')
        self.assertIn(('enabled', True), status)
        t._wl_text.text = '192.0.2.0/24  lan\n198.51.100.9\n'
        self.assertTrue(RT._wl_store(t))
        self.assertEqual(t._edit['whitelist']['telnet']['nets'][1], {'net': '198.51.100.9/32', 'note': ''})
        t2, _ = tab({'protect': []})
        RT._protect_add(t2)
        self.assertEqual(t2._edit['protect'], [{'net': '192.0.2.5/32', 'note': ''}])


if __name__ == '__main__':
    unittest.main()

"""
R80 KOORDINATION>GUI-2-130 (SECURITY>KOORDINATION-777): without TLS/loopback and with secrets_plain off the core
hands a remote admin the addresses of the security area as tokens '***#' + 10 hex digits. The window:
- shows a hint line why (and how plain text goes) as soon as an answer holds '***' - never for a plain answer;
- sends a token back unchanged: the row menus (events of, ban form, show ban) take it as the address, the
  whitelist / protection / proxy editors keep it (before: parse_net refused it - nothing could be saved);
- refuses an edited token or a bare '***' itself with its own text (the core would: 'a masked value cannot be
  saved'), a plain new address is normalized as before.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from core.security import net_mask
from gui.security import model
from gui.security import row_menus as rmenu
from gui.security import security_window as sw
from gui.security import tab_rules

TOKEN = net_mask.mask_text('192.0.2.7')
NET_TOKEN = net_mask.mask_text('198.51.100.0/24')


class TestHelpers(unittest.TestCase):
    def test_token_shape(self):
        self.assertTrue(TOKEN.startswith('***#'))
        self.assertTrue(model.is_token(TOKEN))
        self.assertTrue(model.is_token(f'  {TOKEN} '))
        for text in ('***', '***#12', TOKEN + 'x', '192.0.2.7', '', None, f'{TOKEN} note'):
            self.assertFalse(model.is_token(text), text)

    def test_net_or_token(self):
        self.assertEqual(model.net_or_token(TOKEN), TOKEN)                 # unchanged: the core resolves it
        self.assertEqual(model.net_or_token('192.0.2.7'), '192.0.2.7/32')  # counter-check: as before
        self.assertIsNone(model.net_or_token('***'))
        self.assertIsNone(model.net_or_token(TOKEN[:-1] + 'g'))             # edited token
        self.assertIsNone(model.net_or_token('no net'))

    def test_has_masked(self):
        self.assertTrue(model.has_masked({'bans': [{'key': TOKEN}]}))
        self.assertTrue(model.has_masked({'events': [{'text': f'login from {TOKEN} failed'}]}))
        self.assertTrue(model.has_masked({'secret': '***'}))
        self.assertFalse(model.has_masked({'bans': [{'key': '192.0.2.7'}], 'n': 3, 'x': None}))

    def test_host_of_token(self):
        self.assertEqual(rmenu.host_of(TOKEN), TOKEN)
        self.assertTrue(rmenu.has_host({'ip': TOKEN}))
        self.assertEqual(rmenu.host_of('192.0.2.7/32'), '192.0.2.7')       # counter-checks as before
        self.assertEqual(rmenu.host_of('198.51.100.0/24'), '')
        self.assertEqual(rmenu.host_of('***'), '')


class _Text:
    def __init__(self, text):
        self.text = text

    def get(self, *_a):
        return self.text


class TestEditors(unittest.TestCase):
    def _tab(self, text, svc='telnet'):
        status = []
        tab = NS(_wl_text=_Text(text), _px_text=_Text(text), _wl_service=NS(get=lambda: svc),
                 _wl_enabled=NS(get=lambda: True), _px_shown=svc,
                 _edit={'whitelist': {}, 'trusted_proxies': {}, 'protect': []},
                 _win=NS(set_status=lambda t, tag='': status.append(t)),
                 _p_net=NS(get=lambda: text.split()[0] if text.split() else '', set=lambda v: None),
                 _p_note=NS(get=lambda: '', set=lambda v: None), _show_protect_edit=lambda: None)
        tab._net_error = tab_rules.RulesTab._net_error.__get__(tab)
        tab._protect_locked = tab_rules.RulesTab._protect_locked.__get__(tab)
        return tab, status

    def test_whitelist_keeps_tokens(self):
        tab, status = self._tab(f'{TOKEN}  office\n192.0.2.9\n')
        self.assertTrue(tab_rules.RulesTab._wl_store(tab))
        self.assertEqual(tab._edit['whitelist']['telnet']['nets'],
                         [{'net': TOKEN, 'note': 'office'}, {'net': '192.0.2.9/32', 'note': ''}])

    def test_whitelist_refuses_edited_token(self):
        for bad in (TOKEN[:-1] + 'z', '***'):
            tab, status = self._tab(f'{bad}\n')
            self.assertFalse(tab_rules.RulesTab._wl_store(tab))
            self.assertEqual(status, [model.tr('sec_err_masked').format(bad)])

    def test_counter_check_bad_plain_net(self):
        tab, status = self._tab('no-net\n')
        self.assertFalse(tab_rules.RulesTab._wl_store(tab))
        self.assertEqual(status, [model.tr('sec_err_net').format('no-net')])

    def test_proxy_keeps_tokens(self):
        tab, status = self._tab(f'{NET_TOKEN}  gw\n')
        self.assertTrue(tab_rules.RulesTab._px_store(tab))
        self.assertEqual(tab._edit['trusted_proxies']['telnet'], [{'net': NET_TOKEN, 'note': 'gw'}])

    def test_protect_add_token(self):
        tab, status = self._tab(TOKEN)
        tab_rules.RulesTab._protect_add(tab)
        self.assertEqual(tab._edit['protect'], [{'net': TOKEN, 'note': ''}])


class _Hint:
    def __init__(self):
        self.packed = []

    def pack(self, **kw):
        self.packed.append(kw)

    def configure(self, **kw):
        pass


class TestHintLine(unittest.TestCase):
    def _win(self):
        win = NS(_masked=False, _mask_hint=_Hint(), _status=object())
        win.note_masked = sw.SecurityWindow.note_masked.__get__(win)
        return win

    def test_shown_once_for_a_masked_answer(self):
        win = self._win()
        with mock.patch.object(sw, 'sec_palette', lambda w: {}):
            win.note_masked({'bans': [{'key': '192.0.2.7'}]})        # counter-check: plain (local, TLS)
            self.assertEqual(win._mask_hint.packed, [])
            win.note_masked({'bans': [{'key': TOKEN}]})
            win.note_masked({'events': [{'ip': TOKEN}]})
        self.assertTrue(win._masked)
        self.assertEqual(len(win._mask_hint.packed), 1)
        self.assertIs(win._mask_hint.packed[0]['before'], win._status)

    def test_text_names_both_ways(self):
        for lang in range(11):
            text = model.STR_TABLE_SECURITY['sec_masked_hint'][lang]
            self.assertIn('***#', text)
            self.assertIn('TLS', text)
            self.assertEqual(model.STR_TABLE_SECURITY['sec_err_masked'][lang].count('{}'), 1)


if __name__ == '__main__':
    unittest.main()

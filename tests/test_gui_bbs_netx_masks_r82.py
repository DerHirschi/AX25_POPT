"""
KOORDINATION>BBS-263/264/265 4 in the masks a) and b): the NETX switches and wp_server / netx_tell_ip_links carry
the warning line (sharing, audited - no step-up); the WP group says WP goes only when entries changed (FBB /U); the
NETX group of a partner whose SID names no NETX software is shut with its note, a partner without a SID yet keeps it
open with the note that it works once the partner speaks NETX (bbs.netx_state over the settings link). The stored
values stay. Calls MD<n>xxx only. Needs xvfb.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from gui.bbs_gui.bbs_settings import netx_model as nm
from gui.bbs_gui.bbs_settings.bbs_link import Request
from tests.test_gui_bbs_netx_t1_r79 import _Tab


def texts_of(widget) -> list:
    out = []
    for child in widget.winfo_children():
        for opt in ('text', 'textvariable'):
            try:
                value = child.cget(opt)
            except Exception:       # noqa: BLE001 - a widget without it
                continue
            out.append(str(child.getvar(value)) if opt == 'textvariable' and str(value) else str(value))
        out += texts_of(child)
    return out


def state(**partner):
    return {'partners': [dict({'call': 'MD2BBS', 'capable': False, 'sid_known': False}, **partner)]}


class Capability(unittest.TestCase):
    def test_model(self):
        self.assertEqual(nm.capability(state(capable=True, sid_known=True), 'md2bbs'), nm.CAPABLE)
        self.assertEqual(nm.capability(state(sid_known=True), 'MD2BBS'), nm.NOT_CAPABLE)
        self.assertEqual(nm.capability(state(), 'MD2BBS'), nm.NO_SID)
        self.assertEqual(nm.capability(state(), 'MD9NEW'), nm.NO_SID)           # not saved yet
        for broken in (None, {}, {'partners': 'x'}, 'x'):
            self.assertIsNone(nm.capability(broken, 'MD2BBS'))


class NetxMask(_Tab):
    def answered(self, answer):
        req = Request()
        req.finish(True, '', answer)
        self.tab._link = mock.Mock(query_then=mock.Mock(return_value=req))
        return self.open()

    def test_warning_and_wp_line(self):
        dlg = self.open()
        texts = texts_of(dlg)
        self.assertIn(dlg._tr('bbs_share_warn'), texts)
        self.assertIn(dlg._tr('bbs_netx_wp_only_changed'), texts)

    def test_not_capable_shuts_the_group_keeps_the_values(self):
        self.cfg['fwd_bbs_cfg']['MD2BBS']['netx'] = True
        dlg = self.answered(state(sid_known=True))
        self.tab._link.query_then.assert_called_once_with('bbs.netx_state')
        self.assertTrue(dlg._chk_netx.instate(['disabled']))
        self.assertTrue(dlg._chk_routes.instate(['disabled']))
        self.assertEqual(str(dlg._netx_combo.cget('state')), 'disabled')
        self.assertEqual(dlg._cap_text.get(), dlg._tr('bbs_netx_not_capable'))
        self.assertTrue(dlg.form_now()['netx'])                              # the stored value stays

    def test_no_sid_stays_open_with_the_note(self):
        dlg = self.answered(state())
        self.assertFalse(dlg._chk_netx.instate(['disabled']))
        self.assertEqual(dlg._cap_text.get(), dlg._tr('bbs_netx_no_sid'))
        dlg._netx.set(True)
        dlg._netx_changed()
        self.assertFalse(dlg._chk_routes.instate(['disabled']))

    def test_capable_no_note(self):
        dlg = self.answered(state(capable=True, sid_known=True))
        self.assertFalse(dlg._chk_netx.instate(['disabled']))
        self.assertEqual(dlg._cap_text.get(), '')

    def test_busy_while_asked(self):
        """ P176: busy() is True until bbs.netx_state answered (also with an error), never without a link """
        req = Request()
        self.tab._link = mock.Mock(query_then=mock.Mock(return_value=req))
        dlg = self.open()
        self.assertTrue(dlg.busy())
        req.finish(True, '', state())
        for _ in range(50):
            dlg.update()
            if not dlg.busy():
                break
            dlg.after(20)
        self.assertFalse(dlg.busy())
        self.assertEqual(dlg._cap_text.get(), dlg._tr('bbs_netx_no_sid'))
        dlg.close()
        self.tab._link = None
        self.assertFalse(self.open().busy())                 # counter test: nothing asked, never busy

    def test_no_answer_nothing_shown(self):
        req = Request()
        req.finish(False, 'no core')
        self.tab._link = mock.Mock(query_then=mock.Mock(return_value=req))
        dlg = self.open()
        self.assertFalse(dlg._chk_netx.instate(['disabled']))
        self.assertEqual(dlg._cap_text.get(), '')


class BoxMask(unittest.TestCase):
    def test_warning_under_each_sharing_switch(self):
        import tkinter as tk
        from gui.bbs_gui.bbs_settings.guiBBS_BoxKeys import BBSBoxKeysDialog
        from test_bbs_settings_bs3 import _tk_root
        from fnc.str_fnc import get_strTab
        root = _tk_root()
        self.addCleanup(root.destroy)
        tab = tk.Frame(root)
        dlg = BBSBoxKeysDialog(tab, {}, lambda k: get_strTab(k, 0))
        texts = texts_of(dlg)
        self.assertEqual(texts.count(get_strTab('bbs_share_warn', 0)), 2)      # wp_server, netx_tell_ip_links
        dlg.close()


if __name__ == '__main__':
    unittest.main()

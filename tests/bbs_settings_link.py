"""
Test helper (KOORDINATION>BBS-116): a BbsLink for the BBS settings window and its dialogs without a core round -
each request runs the real facade function (bbs/bbs_ui_port_settings.py, userdb.*, mh.*) at once, in this thread,
on a fake core with the test's BBS (and user DB / MH list), and its answer goes once through the JSON wire form as
it would to the window. Arguments are checked by the facade's own argument rules.

    link = DirectLink(bbs)                  # bbs None: the BBS is off (requests end with BBS_OFF)
    win = BBSPartnerSettings(nb, SimpleNamespace(get_bbs_link=lambda: link, ...))
    mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Settings_Main.BbsLink', lambda _root: link)
link.asked: [(name, args)] of every request, in order. link.hold = True keeps requests open until link.release().
No Tk here.
"""
import json
from types import SimpleNamespace

import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.* of the settings window)
import UserDB.userdb_ui_port  # noqa: F401  (userdb.axip, userdb.bbs_pw_set)
import ax25.ax25_util.mh_ui_port  # noqa: F401  (mh.axip)
import bbs.bbs_ui_port_msg  # noqa: F401  (bbs.footer_info, R65 L7)
import core.ui_port.cfg_port  # noqa: F401  (cfg.get / cfg.set of the mail footer area, R65 L7)
from core.ui_port import COMMANDS, QUERIES
from core.ui_port.jobs import JobFailed
from gui.bbs_gui.bbs_settings.bbs_link import BbsLink, Request


class DirectLink(BbsLink):
    def __init__(self, bbs=None, userdb=None, mh=None):
        BbsLink.__init__(self, None)
        self.core = SimpleNamespace(get_bbs=lambda: bbs, get_userDB=lambda: userdb, get_mh=lambda: mh)
        self.asked = []
        self.hold = False
        self.held = []

    def _run(self, name: str, args: dict):
        entry = QUERIES.get(name) or COMMANDS[name]
        args = entry.check_args(dict(args))
        self.asked.append((name, dict(args)))
        out = entry.fnc(self.core, **args)
        return json.loads(json.dumps(out))

    def _ask_now(self, name: str, **args):
        try:
            return self._run(name, args)
        except (JobFailed, ValueError, AttributeError, TypeError):
            return None

    def _ask(self, name: str, req: Request, **args):
        if self.hold:                       # the core has not answered yet: release() answers
            self.held.append((name, args, req))
            return
        try:
            req.finish(True, '', self._run(name, args))
        except (JobFailed, ValueError) as ex:
            req.finish(False, str(ex))
        except Exception as ex:             # as the core's job runner: 'Type: text' in job_done.error
            req.finish(False, f"{type(ex).__name__}: {ex}")

    def release(self):
        """ answers the held requests (hold=True kept them open, as a core still working) """
        self.hold, held, self.held = False, self.held, []
        for name, args, req in held:
            self._ask(name, req, **args)


def open_settings_main(cls, root_win, bbs, userdb=None, mh=None):
    """ the BBS settings window (cls: BBSSettingsMain) with a DirectLink over bbs instead of the window's link to
        the core; the link is win.get_bbs_link() """
    from unittest import mock
    link = DirectLink(bbs, userdb=userdb, mh=mh)
    with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Settings_Main.BbsLink', lambda _root: link):
        return cls(root_win)

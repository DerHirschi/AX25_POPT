""" GUI-2>KOORDINATION-275 (PRIO 163): the BBS settings window and its dialogs ask through BbsLink, which looked a
name up in QUERIES / COMMANDS of its own process. The remote GUI loads no area module (S2), so bbs.themes_preview,
bbs.themes_parse and bbs.cfg_apply were unknown there: the themes dialog got no lists and could not save. Now a name
this process does not know goes the way the login offers it (NetClient.query_names / command_names): a query over
core_query_try (query_async: value or job), a command over the result path (job_done.result).
Over the real NetClient and GuiListener (loopback); the two names hidden from the asking (main) thread only, as in
the remote GUI process. Invented names. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import time
from types import SimpleNamespace
from unittest import mock

from core.ui_port import commands, queries
from gui.bbs_gui.bbs_settings.bbs_link import NO_CORE, BbsLink
from test_gui_net_client_r71 import ADMIN, Base

QUERY = 'zzbbs.themes_peek'
COMMAND = 'zzbbs.cfg_take'
HIDDEN = (QUERY, COMMAND)
PEEK = {'ok': True, 'themes': [{'id': 'SAT', 'count': 3}], 'free': []}


class HiddenInMain(dict):
    """ QUERIES / COMMANDS as the remote GUI process sees them: without the area names - the listener's threads see
        them """
    def _hidden(self, key):
        return key in HIDDEN and threading.current_thread() is threading.main_thread()

    def get(self, key, default=None):
        return default if self._hidden(key) else dict.get(self, key, default)

    def __getitem__(self, key):
        if self._hidden(key):
            raise KeyError(key)
        return dict.__getitem__(self, key)

    def __contains__(self, key):
        return not self._hidden(key) and dict.__contains__(self, key)


class Collector:
    """ the part of TkUiCollector the result path needs: result_waiters, filled by the asking client's job_done """
    def __init__(self):
        self.result_waiters = {}
        self.poll_client = None
        self._subs = set()

    def results_of(self, client):
        if id(client) not in self._subs:
            self._subs.add(id(client))
            client.subscribe(self._event)
        return True

    def _event(self, kind, fields):
        if kind == 'job_done':
            done = self.result_waiters.pop(fields.get('id'), None)
            if done is not None:
                done(bool(fields.get('ok')), str(fields.get('error') or ''), fields.get('result'))


class BbsLinkRemote(Base):
    def setUp(self):
        self.taken = []
        queries.query(QUERY, role='admin', local_only=True, args={'themes': (dict, {})})(
            lambda core, themes: dict(PEEK, asked=themes))
        commands.command(COMMAND, role='admin', slow=True, local_only=True, result=True, key='',
                         args={'cfg': dict})(lambda core, cfg: self.taken.append(cfg) or {'ok': True, 'errors': []})
        self.addCleanup(queries.QUERIES.pop, QUERY, None)
        self.addCleanup(commands.COMMANDS.pop, COMMAND, None)
        patches = [mock.patch.object(queries, 'QUERIES', HiddenInMain(queries.QUERIES)),
                   mock.patch.object(commands, 'COMMANDS', HiddenInMain(commands.COMMANDS))]
        super().setUp()
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.c, _, _ = self.logged_in(ADMIN)               # local_only: open to a network admin (N172)
        self.assertIn(QUERY, self.c.query_names)            # the login offers them ...
        self.assertIn(COMMAND, self.c.command_names)
        self.assertNotIn(QUERY, queries.QUERIES)            # ... this thread does not know them
        self.assertIsNone(commands.COMMANDS.get(COMMAND))
        self.owner = SimpleNamespace(ui_client=self.c, ui_collector=Collector())
        self.link = BbsLink(self.owner)

    def wait(self, req):
        end = time.monotonic() + 5
        while time.monotonic() < end and req.poll() is None:
            self.c.poll()
            time.sleep(0.01)
        return req.poll()

    def test_query_unknown_here_goes_over_the_login(self):
        res = self.wait(self.link.request(QUERY, themes={'default': 'SAT'}))
        self.assertEqual(res, ('ok', dict(PEEK, asked={'default': 'SAT'})))     # before: ('err', NO_CORE) at once

    def test_command_unknown_here_gives_its_result(self):
        res = self.wait(self.link.request(COMMAND, cfg={'bl_themes': {}}))
        self.assertEqual(res, ('ok', {'ok': True, 'errors': []}))
        self.assertEqual(self.taken, [{'bl_themes': {}}])

    def test_counter_check_a_name_the_login_does_not_offer(self):
        res = self.wait(self.link.request('zzbbs.not_there'))
        self.assertEqual(res[0], 'err')
        self.assertNotEqual(res, ('ok', None))
        self.assertTrue(res[1])
        self.assertIsInstance(NO_CORE, str)

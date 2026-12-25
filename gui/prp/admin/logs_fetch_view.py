"""
R56 step 2b (KOORDINATION>PRP-58): 'Logs holen' as the files tab sees it - the fetch runs in the core
(prp.logs_fetch, prp/prp_ui_port_files.py), this view reads its row of the snapshot prp.logs_fetches and sends
the user's answer (prp.logs_answer) and the stop (prp.logs_stop). Tk-free: the tab polls it (poll()).

The attributes are those of prpAdmin_logfetch.LogFetch the tab shows (state, active, dir, raw, wire, ratio,
masked, cut_lines, changed, truncated, done_files, started, error, progress()); files is the number of files,
name the one being fetched; job the window's view of the running request (ClientProxy).
"""
import itertools
import time

from core.ui_port.plain import thaw
from gui.guiMain.ui_access import core_call, core_call_then, snapshot

ST_LISTING, ST_CONFIRM, ST_FETCHING = 'listing', 'confirm', 'fetching'
ST_DONE, ST_FAILED, ST_STOPPED = 'done', 'failed', 'stopped'
ACTIVE = (ST_LISTING, ST_CONFIRM, ST_FETCHING)
_tokens = itertools.count(1)


class LogFetchView:
    def __init__(self, owner, client, station, folder, since=''):
        self._owner = owner
        self.client = client                # ClientProxy of the station (the running job, the rate)
        self._ids = {'ch_id': station.ch_id, 'uid': station.uid}
        self.token = f'L{next(_tokens)}t{int(time.time()) % 100000}'
        self.folder, self.since = folder, since
        self.state, self.error = ST_LISTING, ''
        self.dir, self.files, self.idx, self.name = '', 0, -1, ''
        self.have = self.total = self.raw = self.wire = self.masked = self.cut_lines = 0
        self.ratio = None
        self.changed, self.done_files, self.truncated = [], [], False
        self.started = time.time()
        self.asked = False                  # the answer to 'confirm' went out
        self._job_token = ''

    @property
    def active(self):
        return self.state in ACTIVE

    def progress(self):
        return min(self.have, self.total), self.total

    @property
    def job(self):
        if not self._job_token or self.client is None:
            return None
        for job in self.client.get_jobs():
            if job.token == self._job_token:
                return job
        return None

    def start(self) -> bool:
        def done(ok, error):
            if not ok and self.active:
                self.state, self.error = ST_FAILED, error or 'not started'
        return bool(core_call_then(self._owner, 'prp.logs_fetch', done, token=self.token, folder=self.folder,
                                   since=self.since, **self._ids))

    def poll(self) -> bool:
        """ the row of the snapshot; True if the state changed """
        rows = thaw(snapshot(self._owner, 'prp.logs_fetches') or {})
        row = rows.get(self.token) if isinstance(rows, dict) else None
        if not row:
            return False
        before = self.state
        if self.state != ST_STOPPED or not row.get('active'):        # a stop sent here wins until the core has it
            self.state = str(row.get('state') or self.state)
        for key in ('error', 'dir', 'files', 'idx', 'name', 'have', 'total', 'raw', 'wire', 'ratio', 'masked',
                    'cut_lines', 'changed', 'truncated', 'done_files', 'started'):
            if key in row:
                setattr(self, key, row[key])
        self._job_token = str(row.get('job_token') or '')
        return self.state != before

    def answer(self, go: bool):
        self.asked = True
        core_call(self._owner, 'prp.logs_answer', token=self.token, go=bool(go), **self._ids)

    def stop(self):
        if not self.active:
            return
        job = self.job
        if job is not None and not job.is_final:
            job.state, job.delivered = 'cancelled', True     # the core cancels it with the stop
        self.state = ST_STOPPED
        core_call(self._owner, 'prp.logs_stop', token=self.token, **self._ids)

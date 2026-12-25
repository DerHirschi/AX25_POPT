"""
R56 step 2a (KOORDINATION>PRP-58): the admin client of one PRP station as the window sees it through the facade
(prp/prp_ui_port_admin.py). The tabs, the channel strip and LogFetch keep the interface of PRPAdminClient (request,
cancel, poll, get_jobs, job_eta, link_rate, seconds_for, cached, update_cache, store_cache, tx_stats ...); the jobs
themselves run in the core.

    request()   sends prp.admin_request with a token of this window; the JobView it returns is updated in place
                from the snapshot prp.admin_jobs (state, progress, eta) - the tabs keep comparing it by identity
    poll()      Tk thread (window tasker): reads the snapshot; a job that became final gets its result (slow query
                prp.admin_result, masked for config / users / system info) and then its on_done, in the Tk thread
    cached()    a mirror of the core cache, filled when the station is opened (prp.cache_keys, prp.cache) and
                by every finished job with a cache key; update_cache / store_cache go to the core (prp.cache_put)

Tk-free (the Tk thread only calls it).
"""
import itertools
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.plain import thaw
from core.ui_port.streams import pack, unpack
from gui.guiMain.ui_access import (core_call, core_call_result, core_call_then, core_query, core_query_then,
                                   snapshot)

JOB_QUEUED, JOB_SENT, JOB_RECEIVING = 'queued', 'sent', 'receiving'
JOB_DONE, JOB_ERROR, JOB_CANCELLED = 'done', 'error', 'cancelled'
JOB_FINAL = (JOB_DONE, JOB_ERROR, JOB_CANCELLED)
KEEP_FINAL = 30                 # finished jobs the strip and get_jobs still show (as the core client)
RATE_MIN_BPS = 5.0
_tokens = itertools.count(1)


class JobView:
    _ids = itertools.count(1)

    def __init__(self, sub_op, args, label, cache_key, on_done, expect_bytes):
        self.id = next(self._ids)
        self.token = f'w{self.id}t{next(_tokens)}'
        self.sub_op = str(sub_op)
        self.args = dict(args or {})
        self.label = label or sub_op
        self.cache_key = cache_key
        self.on_done = on_done
        self.expect_bytes = int(expect_bytes or 0)
        self.state = JOB_QUEUED
        self.created = time.time()
        self.sent_at = self.done_at = 0.0
        self.rx_total = self.rx_bytes = 0
        self.result = None
        self.error = ''
        self.nack = self.v2 = self.unchanged = False
        self.eta = None
        self.delivered = False
        self.fetching = False

    @property
    def is_final(self):
        return self.state in JOB_FINAL

    @property
    def ok(self):
        return self.state == JOB_DONE and isinstance(self.result, dict) and self.result.get('status') == 'ok'

    def take(self, row: dict):
        for k in ('state', 'rx_total', 'rx_bytes', 'sent_at', 'nack', 'v2', 'unchanged', 'eta'):
            if k in row:
                setattr(self, k, row[k])
        if row.get('done_at'):
            self.done_at = row['done_at']
        if row.get('error'):
            self.error = row['error']


class ClientProxy:
    def __init__(self, owner, station, on_cache_loaded=None):
        self._owner = owner                 # the window's root: UiClient and collector
        self._station = station             # StationProxy (ch_id, uid, row)
        self._jobs = {}                     # local id -> JobView
        self._delivered = []                # delivered since the last poll()
        self._cache = {}                    # mirror: key -> {'ts', 'value', 'wire_bytes'}
        self._row = {}
        self._on_cache_loaded = on_cache_loaded
        self.admin_ok = station.row.get('admin_ok')
        self.remote_v2 = None
        self.run_cmd_ok = None
        self._load_cache()

    @property
    def station(self):
        return self._station

    # -- core rows
    def _client_row(self) -> dict:
        rows = thaw(snapshot(self._owner, 'prp.admin_jobs') or {})
        return rows.get(self._station.uid) or {}

    def _ids(self):
        return {'ch_id': self._station.ch_id, 'uid': self._station.uid}

    # -- jobs
    def request(self, sub_op, args=None, label='', cache_key=None, on_done=None, expect_bytes=None, use_hash=True):
        job = JobView(sub_op, args, label, cache_key, on_done, expect_bytes)
        self._jobs[job.id] = job
        if not self._station.is_handshake:
            self._finish(job, JOB_ERROR, 'no PRP handshake')
            return job
        if self.remote_too_old():
            from prp.prp_admin.prpAdmin_client import REMOTE_TOO_OLD
            self._finish(job, JOB_ERROR, REMOTE_TOO_OLD)
            return job

        def sent(ok, error, _job=job):
            if not ok and not _job.is_final:
                self._finish(_job, JOB_ERROR, error or 'send failed')
        if not core_call_then(self._owner, 'prp.admin_request', sent, token=job.token, sub_op=job.sub_op,
                              args=job.args, label=str(job.label),
                              cache_key=list(cache_key) if cache_key is not None else [],
                              expect_bytes=job.expect_bytes, use_hash=bool(use_hash), **self._ids()):
            self._finish(job, JOB_ERROR, 'send failed')
        return job

    def cancel(self, job_id: int):
        job = self._jobs.get(job_id)
        if job is None or job.is_final:
            return False
        core_call(self._owner, 'prp.admin_cancel', token=job.token, **self._ids())
        self._finish(job, JOB_CANCELLED)
        return True

    def _finish(self, job, state, error=''):
        if job.is_final and job.delivered:
            return
        job.state = state
        job.error = error or job.error
        job.done_at = job.done_at or time.time()
        self._deliver(job)

    def _deliver(self, job):
        if job.delivered:
            return
        job.delivered = True
        if job.ok and job.cache_key is not None and not job.unchanged:
            self._cache[job.cache_key] = {'ts': time.time(), 'value': job.result,
                                          'wire_bytes': int(job.rx_total or 0)}
        self._delivered.append(job)
        if callable(job.on_done):
            try:
                job.on_done(job)
            except Exception as ex:     # a tab callback must not stop the window tasker
                log_throttled(logger, logging.ERROR, ('prp_admin_proxy_done', job.sub_op),
                              f"PRP-Admin: on_done failed ({job.sub_op}): {ex!r}")
        self._trim()

    def _trim(self):
        final = sorted((j for j in self._jobs.values() if j.is_final and j.delivered), key=lambda j: j.id)
        for job in final[:-KEEP_FINAL]:
            self._jobs.pop(job.id, None)

    def _fetch_result(self, job, row):
        job.fetching = True

        def got(ok, error, result, _job=job, _row=dict(row)):
            _job.fetching = False
            if ok:
                _job.result = unpack(thaw(result)) if result is not None else None
            elif not _job.error:
                _job.error = error or 'no result'
            self._finish(_job, _row.get('state') if _row.get('state') in JOB_FINAL else JOB_ERROR)
        if not core_query_then(self._owner, 'prp.admin_result', got, token=job.token, **self._ids()):
            job.fetching = False            # refused (busy): the next poll asks again

    def poll(self):
        """ Tk thread: progress from the snapshot, results and on_done of the finished jobs; the jobs delivered
        since the last call """
        row = self._client_row()
        self._row = row
        client = row.get('client') or {}
        self.admin_ok = client.get('admin_ok', self.admin_ok)
        self.remote_v2 = client.get('remote_v2', self.remote_v2)
        self.run_cmd_ok = client.get('run_cmd_ok', self.run_cmd_ok)
        by_token = {r.get('token'): r for r in row.get('jobs') or () if r.get('token')}
        self._take_foreign(by_token)
        for job in list(self._jobs.values()):
            if job.delivered or job.fetching:
                continue
            r = by_token.get(job.token)
            if r is None:
                continue
            job.take(r)
            if r.get('is_final'):
                if r.get('has_result'):
                    self._fetch_result(job, r)
                else:
                    self._finish(job, r.get('state'), r.get('error', ''))
        out, self._delivered = self._delivered, []
        return out

    def _take_foreign(self, by_token):
        """ jobs of the core itself (the log fetch, prp.logs_fetch): shown in the channel strip and cancellable,
        their results stay in the core """
        mine = {j.token for j in self._jobs.values() if not getattr(j, 'foreign', False)}
        known = {j.token: j for j in self._jobs.values() if getattr(j, 'foreign', False)}
        for token, r in by_token.items():
            if token in mine:
                continue
            job = known.get(token)
            if job is None:
                if r.get('is_final'):
                    continue                # done before this window saw it
                job = JobView(r.get('sub_op', ''), {}, r.get('label', ''), None, None, 0)
                job.token, job.foreign = token, True
                self._jobs[job.id] = job
            job.take(r)
            if r.get('is_final') and not job.delivered:
                job.delivered = True
                self._trim()
        for token, job in known.items():
            if token not in by_token and not job.delivered:
                job.state, job.error, job.delivered = 'error', job.error or 'gone', True    # the core forgot it

    def link_closed(self):
        """ the station left the list: its open jobs end now (as PRPAdminClient.link_closed) """
        for job in list(self._jobs.values()):
            if not job.is_final:
                self._finish(job, JOB_ERROR, 'link closed')
        out, self._delivered = self._delivered, []
        return out

    def get_jobs(self, include_final=True):
        jobs = sorted(self._jobs.values(), key=lambda j: j.id)
        return [j for j in jobs if include_final or not j.is_final]

    def has_active_jobs(self):
        return any(not j.is_final for j in self._jobs.values())

    def job_eta(self, job):
        if job.is_final:
            return 0.0
        if job.state == JOB_RECEIVING and job.rx_total:
            return self.seconds_for(job.rx_total - job.rx_bytes)
        if job.eta is not None:
            return job.eta
        entry = self.cached(job.cache_key) if job.cache_key is not None else None
        if entry and entry.get('wire_bytes'):
            return self.seconds_for(entry['wire_bytes'])
        return None

    # -- link
    def link_rate(self):
        rate = (self._row.get('client') or {}).get('link_rate') or self._station.row.get('link_rate') or [0.0, False]
        return max(RATE_MIN_BPS, float(rate[0] or 0.0)), bool(rate[1])

    def seconds_for(self, nbytes: int):
        rate, _ = self.link_rate()
        return float(nbytes) / rate if nbytes else 0.0

    def tx_stats(self):
        return dict((self._row.get('client') or {}).get('tx_stats') or {})

    def remote_version(self):
        return self._station.row.get('remote_version')

    def remote_too_old(self) -> bool:
        return bool(self._station.row.get('remote_too_old'))

    def remote_stat_texts(self) -> bool:
        return bool((self._row.get('client') or {}).get('remote_stat_texts', True))

    # -- files
    def file_save(self, path, op, done, **args) -> int:
        """ prp.file_save (prp/prp_ui_port_files.py): the core writes a downloaded file; done(ok, error, result)
        in the Tk thread (None: no answer wanted). The job id, 0 if refused """
        return core_call_result(self._owner, 'prp.file_save', done or (lambda *_a: None), path=str(path), op=op,
                                **args, **self._ids())

    # -- cache
    def cached(self, key):
        entry = self._cache.get(key)
        return dict(entry) if entry else None

    def update_cache(self, key, value):
        if key in self._cache:
            self._cache[key]['value'] = value
            self._put(key, value, self._cache[key].get('wire_bytes'))

    def store_cache(self, key, value, wire_bytes=0):
        self._cache[key] = {'ts': time.time(), 'value': value, 'wire_bytes': int(wire_bytes or 0)}
        self._put(key, value, wire_bytes)

    def _put(self, key, value, wire_bytes):
        try:
            packed = pack(value)
        except TypeError as ex:     # not plain data: only the window's mirror has it (the core reads it again)
            log_throttled(logger, logging.WARNING, ('prp_admin_proxy_put', str(key)),
                          f"PRP-Admin: cache {key} not sent to the core ({ex})")
            return
        core_call(self._owner, 'prp.cache_put', cache_key=list(key), value=packed, wire_bytes=int(wire_bytes or 0),
                  **self._ids())

    def drop_cache(self, key=None):
        if key is None:
            self._cache.clear()
        else:
            self._cache.pop(key, None)

    def _load_cache(self):
        """ the core cache of the station (it lives with the link): one key after the other (slow queries) """
        keys = core_query(self._owner, 'prp.cache_keys', **self._ids()) or []
        todo = [tuple(k) for k in thaw(keys) if isinstance(k, list)]

        def next_key():
            while todo:
                key = todo.pop(0)

                def got(ok, _error, entry, _key=key):
                    if ok and entry:
                        entry = thaw(entry)
                        self._cache.setdefault(_key, {'ts': entry.get('ts', 0.0), 'value': unpack(entry.get('value')),
                                                      'wire_bytes': entry.get('wire_bytes', 0)})
                    next_key()
                if core_query_then(self._owner, 'prp.cache', got, cache_key=list(key), **self._ids()):
                    return
            if callable(self._on_cache_loaded):
                self._on_cache_loaded()
        next_key()

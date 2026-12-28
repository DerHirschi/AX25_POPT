"""
One background thread per routing window for everything that may block:
RoutingAdmin changes (save + reload, up to RoutingAdmin.RELOAD_WAIT), L4 connect,
route trace and ping start (they take the routing DB lock).

The Tk thread only calls submit() and poll(); callbacks run in the Tk thread
(poll() is called from the window's tasker()).
"""
import queue
import threading

from cfg.logger_config import logger


class AdminRunner:
    def __init__(self, name: str = 'RoutingGuiAdmin'):
        self._jobs = queue.Queue()
        self._done = queue.Queue()
        self._busy = 0
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    @property
    def busy(self) -> bool:
        return self._busy > 0

    def submit(self, fnc, *args, on_done=None, **kwargs):
        """Tk thread: run fnc(*args, **kwargs) in the runner thread.
        on_done(result, error) is called later in the Tk thread (error: Exception or None)."""
        self._busy += 1
        self._jobs.put((fnc, args, kwargs, on_done))

    def poll(self, limit: int = 20) -> bool:
        """Tk thread: deliver finished jobs. True if something was delivered."""
        delivered = False
        while limit:
            try:
                job, result, error = self._done.get_nowait()
            except queue.Empty:
                break
            on_done = job[3]
            limit -= 1
            delivered = True
            self._busy = max(0, self._busy - 1)
            if on_done is None:
                if error is not None:
                    logger.error(f'Routing GUI: {error}')
                continue
            try:
                on_done(result, error)
            except Exception as ex:
                logger.exception(f'Routing GUI callback error: {ex}')
        return delivered

    def stop(self):
        self._jobs.put(None)

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def _run(self):
        while True:
            job = self._jobs.get()
            if job is None:
                break
            fnc, args, kwargs, _on_done = job
            try:
                result, error = fnc(*args, **kwargs), None
            except Exception as ex:
                result, error = None, ex
                if type(ex).__name__ != 'AdminError':       # refused changes are no faults
                    logger.error(f'Routing GUI job {getattr(fnc, "__name__", fnc)} failed: {ex}', exc_info=ex)
            # the whole job goes back, this thread keeps nothing of it: the last reference to the window goes
            # in the Tk thread (Tk variables freed here: 'main thread is not in main loop', like the message center)
            self._done.put((job, result, error))
            job = fnc = args = kwargs = _on_done = result = error = None

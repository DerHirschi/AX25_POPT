"""
S2 facade of the notifications for the settings page (gui/settings/guiNotifySettings.py, CONFIG-95 F4).

    notify.report_preview   query, admin, slow (note, dist): (subject, text) of the monthly report of the previous
                            month from the running PoPT (core/notify/status_report.py) - the page builds nothing
                            itself. {ok, subject, text, cut, error}; error: 'no_job' (no report job running) or
                            'failed' (the reason is in the core's log), never an exception to the GUI.

admin and local_only: the report names ports, stations and numbers of this PoPT (DEV-Security, S3).
Tk-free, Python >= 3.8.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.queries import RESULT_MAX_BYTES, query

TEXT_MAX_BYTES = RESULT_MAX_BYTES - 8192        # room for the subject and the frame of the answer
SUBJECT_MAX = 200


def _cut(text: str, max_bytes: int) -> tuple:
    data = str(text).encode('utf-8')
    if len(data) <= max_bytes:
        return str(text), False
    return data[:max_bytes].decode('utf-8', errors='ignore'), True


@query('notify.report_preview', role='admin', slow=True, local_only=True,
       args={'note': (str, ''), 'dist': (str, '')})
def _report_preview(core, note, dist):
    """ the monthly report as it would be sent now, with the page's note and distributor """
    from cfg.notify_cfg import REPORT_DIST_MAX, REPORT_NOTE_MAX, clean_dist
    if len(note) > REPORT_NOTE_MAX:
        raise ValueError(f'note: at most {REPORT_NOTE_MAX} characters')
    if len(dist) > REPORT_DIST_MAX:
        raise ValueError(f'dist: at most {REPORT_DIST_MAX} characters')
    from core.notify import status_report
    job = status_report.current_job()
    if job is None:
        return {'ok': False, 'subject': '', 'text': '', 'cut': False, 'error': 'no_job'}
    try:
        subject, text = job.build(job.preview_period(), note=note, dist=clean_dist(dist))
    except Exception as ex:      # noqa: the page shows 'failed', the reason stays here
        log_throttled(logger, logging.WARNING, ('notify_report_preview', type(ex).__name__),
                      f"Notify: report preview failed: {type(ex).__name__}")   # the type only (SECURITY-296 KANN)
        return {'ok': False, 'subject': '', 'text': '', 'cut': False, 'error': 'failed'}
    text, cut = _cut(text, TEXT_MAX_BYTES)
    return {'ok': True, 'subject': str(subject)[:SUBJECT_MAX], 'text': text, 'cut': cut, 'error': ''}

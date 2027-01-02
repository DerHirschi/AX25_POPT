"""
R71 (KOORDINATION): the channel commands of the main window (chan.send, chan.disconnect, chan.disconnect_all,
chan.set_rnr, chan.linkholder, chan.cli_remote) with their refusal shown. The core refuses some of them only when
they run (SECURITY>CORE-86/88: below admin only own or incoming connections - a JobFailed in job_done), so a bare
core_call showed nothing. chan_call sends over core_call_then_try and writes a refusal as a system line into the
QSO of the channel: the text of the string table where commands.refusal_key knows the core's text
('rcon_chan_write_denied'), a local_only refusal below admin (the remote GUI's operator: chan.send, disconnect,
linkholder, cli_remote are refused before they run, no job_done) as 'rcon_chan_local_only', else the command and
the core's reason. No dialog: a key press may repeat it - the same line comes at most once per REPEAT_S and channel.
undo (the side frame's check boxes) runs on every refusal: the box shows the state of the core again. Without a
connection nothing new is shown (ui_access logs it, as before).
With its waiter the job_done reaches done here, not TkUiCollector._show_refusal (a68ed1a2f): one line, not two.

Tk-free apart from the main window's sysMsg_to_qso (Python >= 3.8).
"""
import time

from gui.guiMain import ui_access

REPEAT_S = 5.0
LOCAL_ONLY_KEY = 'rcon_chan_local_only'
_LAST = {}          # (ch_id, text) -> monotonic time it was shown
_LAST_MAX = 64


def refusal_text(name: str, error, lang: int) -> str:
    """ the line for a refusal of the command name: translated where the core's text is known """
    from core.ui_port.commands import refusal_key
    key = refusal_key(error)
    if not key and ui_access.LOCAL_ONLY in str(error or ''):
        key = LOCAL_ONLY_KEY
    if key:
        from fnc.str_fnc import get_strTab
        return f'*** {get_strTab(key, lang)}{_retry_text(error, lang)}'
    return f'*** {name}: {str(error or "").strip() or "refused"}'


def _retry_text(error, lang: int) -> str:
    """ PRIO 108 d (G3): the wait the send limit names - ' (in N s)', or that the text is too long for it """
    from core.ui_port.commands import retry_s_of
    wait = retry_s_of(error)
    if wait is None:
        return ''
    from fnc.str_fnc import get_strTab
    if wait < 0:
        return ' ' + get_strTab('rcon_chan_send_too_long', lang)
    return ' ' + get_strTab('rcon_chan_send_wait', lang).format(max(1, wait))


def _lang() -> int:
    try:
        from cfg.popt_config import POPT_CFG
        return int(POPT_CFG.get_guiCFG_language())
    except (ImportError, AttributeError, TypeError, ValueError):
        return 1


def _show(owner, name, ch_id, error, clock=time.monotonic):
    _say(owner, ch_id, lambda: refusal_text(name, error, _lang()), clock)


def show_line(owner, ch_id, text: str, clock=time.monotonic):
    """ PRIO 117: a line of the GUI's own into the QSO of ch_id (a text not sent), at most once per REPEAT_S """
    _say(owner, ch_id, lambda: text, clock)


def _say(owner, ch_id, line, clock):
    main = ui_access.main_of(owner)
    say = getattr(main, 'sysMsg_to_qso', None)
    if say is None:
        return
    if ch_id is None:
        ch_id = getattr(main, 'channel_index', 0)
    text = line()
    now = clock()
    seen = _LAST.get((ch_id, text))
    if seen is not None and now - seen < REPEAT_S:
        return
    if len(_LAST) >= _LAST_MAX:
        _LAST.pop(next(iter(_LAST)))
    _LAST[(ch_id, text)] = now
    say(text, ch_id)


def show_refusal(owner, name, ch_id, error):
    """ the refusal line of name in the QSO of ch_id (at most once per REPEAT_S), as chan_call shows it """
    _show(owner, name, ch_id, error)


def _undo(undo):
    if undo is not None:
        try:
            undo()
        except Exception as ex:     # noqa: BLE001 - a closed window: the box is gone, the refusal is shown anyway
            from cfg.logger_config import logger
            logger.debug(f'GUI: channel command undo failed: {ex!r}')


# P151 (DEV-Core): these go with uid / gen of the connection shown - the core refuses them once another
# connection holds the channel (twin repair, move, reconnect), the text never reaches the wrong station
CONN_BOUND = ('chan.send', 'chan.disconnect', 'chan.linkholder', 'chan.cli_remote',    # R78 F2: the last two
              'chan.set_encoding')                                                  # R83-1 B6


def chan_call(owner, name: str, /, undo=None, **args) -> int:
    """ core_call of a channel command, a refusal shown in the QSO of its channel (args ch_id, else the main
    window's channel); undo() on a refusal or when it was not sent. The job id, 0 if not sent """
    ch_id = args.get('ch_id')
    if ch_id is None:       # P151-7: the channel shown now, not the one shown when the answer comes
        ch_id = getattr(ui_access.main_of(owner), 'channel_index', 0)
    if name in CONN_BOUND and ch_id and 'uid' not in args:
        args.update(ui_access.conn_ref(owner, ch_id))

    def done(ok, error=''):
        if not ok:
            _undo(undo)
            if not ui_access.no_connection(error):
                _show(owner, name, ch_id, error)
    job, why = ui_access.core_call_then_try(owner, name, done, **args)
    if not job:
        _undo(undo)
        if not ui_access.no_connection(why):
            _show(owner, name, ch_id, why)
    return job

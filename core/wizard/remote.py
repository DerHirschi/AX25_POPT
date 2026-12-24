"""
S2 (Fern-GUI): the save of a wizard window goes through the core facade (core/wizard/wizard_ui_port.py).

    wizard.apply = remote_apply('bbs')          # in the *_app module of the window, ctx={'client': ..., 'lang': n}

The returned apply sends the command wizard.apply and gives one PendingResult; the window asks its poll until
the rows of the core are there and shows them instead (gui/wizard/tk_wizard._poll_result). Tk-free.
"""
import secrets
import time

from core.wizard.model import ApplyResult, PendingResult

WAIT_S = 120.0                  # longest save (backup, BBS reinit): then the window says so


def _results(rows, client=None, token='') -> list:
    """ rows [ok, key, [args], has_poll] -> ApplyResults; a poll asks the core (wizard.apply_poll) """
    out = []
    for i, row in enumerate(rows):
        ok, key, args = row[:3]
        poll = _poll(client, token, i) if (len(row) > 3 and row[3] and client is not None) else None
        out.append(ApplyResult(ok, key, tuple(args or ()), poll=poll))
    return out or [ApplyResult(False, 'wz_apply_error', ('?',))]


def _poll(client, token: str, index: int):
    def poll():
        try:
            answer = client.query('wizard.apply_poll', token=token, index=index)
        except TimeoutError:            # core busy: ask again
            return None
        return None if answer is None else (answer[0], answer[1], tuple(answer[2] or ()))
    return poll


def remote_apply(wizard_id: str):
    """ apply fnc(state, ctx) for Wizard.apply: ctx['client'] is the UiClient of the window """

    def apply(state, ctx=None):
        ctx = ctx or {}
        client = ctx.get('client')
        if client is None:
            return [ApplyResult(False, 'wz_apply_error', ('no connection to the core',))]
        token = secrets.token_hex(8)
        try:
            client.call('wizard.apply', wizard=wizard_id, state=dict(state), lang=int(ctx.get('lang', 0) or 0),
                        token=token)
        except Exception as ex:     # noqa: refused (role, arguments) - nothing was saved
            return [ApplyResult(False, 'wz_apply_error', (f'{type(ex).__name__}: {ex}',))]
        end = time.monotonic() + WAIT_S

        def poll():
            try:
                rows = client.query('wizard.apply_result', token=token)
            except TimeoutError:            # core busy (QueryTimeout): ask again
                rows = None
            except Exception as ex:         # noqa: the answer can not be read
                return _results([[False, 'wz_apply_error', [f'{type(ex).__name__}: {ex}']]])
            if rows is not None:
                return _results(rows, client, token)
            if time.monotonic() > end:
                return _results([[False, 'wz_apply_error', ['no answer from the core']]])
            return None
        return [PendingResult('wz_res_applying', poll)]
    return apply

"""
S1 U8 (R51, KOORDINATION; proposal CORE>KOORDINATION-218): the Tk main window collects the UI events of the core
itself. It subscribes in the Tk thread (name 'tk') and drains in every round of its tasker, before the core task -
the Tk adapter bridge of core/ui_port goes away (DEV-Core, U8b).

    collector = TkUiCollector(gui, events)      # in the Tk thread, before popt_core.set_gui(gui)
    collector.drain()                           # every tasker round (guiMain_Tasker._tasker_prio)
    collector.close()                           # when the window closes

Rules:
  * The handler runs only in the Tk thread (Subscription: owner = the subscribing thread; a drain from another
    thread is refused there).
  * Order: the bus keeps the order of one subscriber; nothing is reordered or merged here.
  * No window jerks: one drain takes at most DRAIN_BUDGET_S (the rest waits for the next round, the bus keeps it).
  * resync (events were lost): the window reads again what the core can tell - channel state, connect buttons, the
    DX alarm. Lost mail alarms and APRS packets cannot be read back: they show again with the next event.
  * APRS packs: rx_time may come as epoch seconds (plain data, U8d with DEV-APRS) or as datetime (today); the APRS
    windows get a datetime either way.
The mapping is the one of the former core/ui_port/tk_adapter.py (U0-U7), moved here (U8b removed it).
"""
import datetime
import logging
import tkinter as tk

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain.async_gate import AsyncGate
from gui.guiMain.slow_takt import SlowTakt
from gui.guiMain.ui_snap_versions import SnapVersions

_NO_GETTER = object()
NO_CONNECTION = 'no connection to the core'     # = core.ui_port.async_tickets.NO_CONNECTION (test): one text for
                                                # windows, from query_async (CORE-120) and from the waiters here

DRAIN_BUDGET_S = 0.02       # one round of the Tk tasker: at most this long in the handlers
DRAIN_MAX = 200

# alarm name -> (method when on, method when off)
ALARM_METHODS = {
    'dx':        ('dx_alarm', 'reset_dx_alarm'),
    'aprs_mail': ('set_aprsMail_alarm', 'reset_aprsMail_alarm'),
    'pms_mail':  ('pmsMail_alarm', 'reset_pmsMail_alarm'),
    'pms_fwd':   ('pmsFwd_alarm', 'reset_pmsFwd_alarm'),
    'tracer':    ('tracer_alarm', 'reset_tracer_alarm'),
    'diesel':    ('set_diesel', 'reset_diesel'),
    'bell':      ('set_noty_bell', 'reset_noty_bell_alarm'),
}
# aprs_tree 'tree' -> method of the APRS monitor window
APRS_TREE_METHODS = {'igate': 'igate_tree_update', 'digi': 'digi_tree_update'}
# channel_changed 'what' -> method
CHANNEL_METHODS = {'status': 'ch_status_update', 'buttons': 'conn_btn_update', 'channel': 'on_channel_status_change'}
# R73 (live: the Connect button stayed green after a local link): channel_changed may come before the core built the
# snapshot the window reads, and nothing came after it. A new version of these snapshots draws the window again;
# the methods only queue a GUI tasker task (one per round, duplicates dropped)
SNAPSHOT_METHODS = {'channels': ('conn_btn_update', 'ch_status_update')}
# every method of the main window the collector may call (test: they all exist on the window class)
WINDOW_METHODS = tuple(sorted({m for pair in ALARM_METHODS.values() for m in pair} | set(CHANNEL_METHODS.values()) |
                             {m for ms in SNAPSHOT_METHODS.values() for m in ms} | {
    'sysMsg_to_qso', 'sysMsg_to_monitor', 'resetHome_LivePath_plot', 'add_LivePath_plot', 'set_port_block_warning',
    'get_ais_mon_gui', 'update_aprs_msg_win', 'add_save_all_data_task', 'init_popt_remote',
    'remote_monitor_update_gui', 'prp_response_update', 'set_peer_ansi', 'text_variant_changed',
    'charset_auto'}))


STATS_READY_METHOD = 'stats_ready'     # a window with stats_ready(kind, provider) asks stats.cached again
BBS_CHANGED_METHOD = 'bbs_changed'     # S3.4b point 4: a window with bbs_changed(what) renews what it keeps
CMD_LOG_METHOD = 'cmd_log_row'         # PRIO 184 (rest c): a window with cmd_log_row(row, dropped) shows the command


def open_toplevels(root) -> list:
    """ every Toplevel below root, also one opened by another window (a graph of the WX window); only Toplevels
    are walked into, never the widgets of a window """
    found, todo = [], [root]
    while todo:
        children = getattr(todo.pop(), 'children', None)
        for child in list(children.values()) if isinstance(children, dict) else ():
            if isinstance(child, tk.Toplevel):
                found.append(child)
                todo.append(child)
    return found


def aprs_pack(pack) -> dict:
    """ a copy of an APRS pack for the windows: rx_time as datetime (epoch seconds since U8d, datetime before) """
    pack = dict(pack or {})
    rx_time = pack.get('rx_time')
    if isinstance(rx_time, (int, float)) and not isinstance(rx_time, bool):
        try:
            pack['rx_time'] = datetime.datetime.fromtimestamp(rx_time)
        except (OverflowError, OSError, ValueError):
            pack.pop('rx_time')             # the windows show no time instead of failing on the packet
    return pack


def refusal_text(key: str) -> str:
    """ the text of a refusal key (cfg/string_tab_remote) in the GUI's language """
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return str(get_strTab(key, POPT_CFG.get_guiCFG_language()) or '')


def _done_on_window(done, what: str, *args):
    """ GUI-2-177 Fund 1 (KOORDINATION>GUI-196): a window closed while its command or slow query ran - its done
    reaches destroyed widgets. That TclError is logged as debug and the other events of this round go on; any
    other exception stays as before """
    try:
        done(*args)
    except tk.TclError as ex:
        logger.debug(f'UI events: {what} for a closed window dropped ({ex})')


class TkUiCollector:

    def __init__(self, gui, events, name: str = 'tk'):
        self._gui = gui
        self._events = events
        self._unknown = set()
        self.resyncs = 0
        # S2 streams (order 3): what is new to read - the QSO and monitor windows take it (ui_streams_tk)
        self.qso_pending = set()            # channel ids with new QSO entries
        self.mon_pending = False
        self.streams_lost = False           # resync: read every stream again
        # job id -> done(ok, error): a window that must react to the result of its command (ui_access.core_call_then)
        self.job_waiters = {}
        # job id -> done(ok, error, result): slow queries (ui_access.core_query_then). Their result reaches only a
        # subscription of the asking client (KOORDINATION>CORE-94), so the collector keeps one of the client too
        self.result_waiters = {}
        # GUI-192: slow queries go out in one beat, as many at once as the core keeps for a client (slow_takt)
        self.slow_takt = SlowTakt(self.result_waiters)
        self.result_sub, self._result_client = None, None
        # S3.4a: the snapshot versions from the client's events (ui_access.snapshot asks the core only on a change)
        self.snap_versions = SnapVersions()
        # S3.4b: messages wait for the notify popup (event notify_waiting) - guiNotifyPopup.tasker asks only then
        self.notify_waiting = True          # at the start: ask once
        # S3.4c: the client whose query_async tickets the drain delivers (ui_access.core_query_async sets it)
        self.poll_client = None
        # R69 (KOORDINATION, Rueckfall-Auftrag): query_async staggered and sent again after a refusal - never the
        # old way in the Tk thread (async_gate; ui_access.core_query_async asks through it)
        self.async_gate = AsyncGate()
        # R67 (GUI-2 hunt): the client the open waiters belong to; another one (or none) ends them with one
        # done(False, NO_CONNECTION) each - a window waiting for its answer asks again instead of freezing
        now = self._client_now()
        self._seen_client = None if now is _NO_GETTER else now
        self.sub = events.subscribe(self.handle, name=name)

    # ------------------------------------------------------------ Tk thread
    def drain(self) -> int:
        n = self._check_client()
        if self.slow_takt is not None:
            self.slow_takt.pump()
        gate = self.async_gate
        if gate is not None:
            n += gate.pump()
        n += self._poll_async()
        if gate is not None:
            n += gate.pump()                # places the answers freed: the next waiting ones go out now
        rsub = self.result_sub
        if rsub is not None and rsub.has_work():
            n += rsub.drain(DRAIN_BUDGET_S, DRAIN_MAX)
        n += self.snap_versions.drain(DRAIN_BUDGET_S, DRAIN_MAX)
        sub = self.sub
        if sub is None or not sub.has_work():
            return n
        return n + sub.drain(DRAIN_BUDGET_S, DRAIN_MAX)

    def _check_client(self) -> int:
        """ Tk thread: the window's client changed (closed and made anew, or gone): everything still waiting for
        an answer of the old one ends now (lost_client). The number of waiters ended """
        client = self._client_now()
        if client is _NO_GETTER:
            return 0                    # a stand-in without ui_client: the client is not known here
        old, self._seen_client = self._seen_client, client
        if old is None or old is client:
            return 0
        return self.lost_client()

    def _client_now(self):
        """ the main window's UiClient now (its attribute ui_client, as ui_access.client_of finds it: only a real
        UiClient), None without; _NO_GETTER if the main window has no attribute ui_client at all (stand-ins) """
        if 'ui_client' not in getattr(self._gui, '__dict__', {}):
            return _NO_GETTER
        from gui.guiMain.ui_access import client_of
        return client_of(self._gui)

    def lost_client(self, text: str = NO_CONNECTION) -> int:
        """ Tk thread: every open slow query (beat and result waiters) and every command waiter ends with exactly
        one done(False, text[, None]); the old result subscription goes. A late job_done finds no waiter """
        n = len(self.job_waiters) + len(self.result_waiters)
        if self.slow_takt is not None:
            n += self.slow_takt.waiting
            self.slow_takt.fail_all(text)
        if self.async_gate is not None:
            n += self.async_gate.waiting + self.async_gate.out
            self.async_gate.fail_all(text)
        results = list(self.result_waiters.items())
        self.result_waiters.clear()
        jobs = list(self.job_waiters.items())
        self.job_waiters.clear()
        for _job, done in results:
            _done_on_window(done, 'no connection (slow query)', False, text, None)
        for _job, done in jobs:
            _done_on_window(done, 'no connection', False, text)
        self._drop_results()
        if n:
            logger.info(f'UI events: client changed, {n} open answers ended ({text})')
        return n

    def _poll_async(self) -> int:
        """ S3.4c: the due done calls of query_async (client.poll; each done runs here, in the Tk thread) """
        client = self.poll_client
        poll = getattr(client, 'poll', None) if client is not None else None
        if not callable(poll):
            return 0
        try:
            return int(poll() or 0)
        except (RuntimeError, OSError, EOFError) as ex:     # client closed / connection gone: its tickets end there
            log_throttled(logger, logging.WARNING, 'ui_events_tk_async', f'UI events: query_async poll ({ex})')
            self.poll_client = None
            return 0

    def results_of(self, client) -> bool:
        """ Tk thread: the subscription of this client for the results of its slow queries (job_done only, its own
        jobs only); made once per client, again for a new one. False if the client offers none """
        if self.result_sub is not None and self._result_client is client:
            return True
        if self._result_client is not None and self._result_client is not client:
            self.lost_client()          # R67: the old client's waiters end with done(False), not silently
        self._drop_results()
        subscribe = getattr(client, 'subscribe', None)
        if not callable(subscribe):
            return False
        try:
            self.result_sub = subscribe(self._result, kinds=('job_done',), name='tk-results')
        except (RuntimeError, OSError, EOFError) as ex:     # no bus / client closed / connection gone: no result
            log_throttled(logger, logging.WARNING, 'ui_events_tk_results', f'UI events: no result subscription ({ex})')
            self.result_sub = None
            return False
        self._result_client = client
        self._seen_client = client          # the waiters belong to this one from now on (not ended by drain)
        if self.slow_takt is not None:
            self.slow_takt.size_for(str(getattr(client, 'origin', '') or ''))
        return True

    def _drop_results(self):
        if self.slow_takt is not None:
            self.slow_takt.clear()          # the jobs of the old client never answer here
        sub, client = self.result_sub, self._result_client
        self.result_sub, self._result_client = None, None
        if sub is not None and client is not None:
            try:
                client.unsubscribe(sub)
            except (RuntimeError, AttributeError, OSError, EOFError):
                pass                        # closed meanwhile: nothing left to stop

    def _result(self, kind: str, fields: dict):
        """ the asking client's job_done: the waiting slow query gets ok, error and its result """
        if kind != 'job_done':
            return                          # resync: a lost result stays lost, its waiter is dropped by age
        done = self.result_waiters.pop(fields.get('id'), None)
        if done is not None:
            _done_on_window(done, 'job_done (slow query)', bool(fields.get('ok')), str(fields.get('error') or ''),
                            fields.get('result'))

    def close(self):
        self._drop_results()
        self.snap_versions.detach()
        sub, self.sub = self.sub, None
        if sub is not None:
            self._events.unsubscribe(sub)

    def handle(self, kind: str, fields: dict):
        fnc = getattr(self, '_ev_' + kind, None)
        if fnc is None:
            if kind not in self._unknown:
                self._unknown.add(kind)
                logger.warning(f"UI events: the Tk window has no handler for '{kind}', skipped")
            return
        fnc(fields)

    def _call(self, method: str, *args, **kwargs):
        fnc = getattr(self._gui, method, None)
        if callable(fnc):
            return fnc(*args, **kwargs)
        return None

    # ------------------------------------------------------------ kinds
    def _ev_alarm(self, f: dict):
        on_off = ALARM_METHODS.get(f.get('name'))
        if on_off is None:
            raise ValueError(f"unknown alarm {f.get('name')!r}")
        if not f.get('on'):
            self._call(on_off[1])
        elif f.get('name') == 'bell':
            self._call(on_off[0], f.get('ch_id'), f.get('text', ''))
        else:
            self._call(on_off[0])

    def _ev_sysmsg(self, f: dict):
        if f.get('target', 'monitor') == 'qso':
            self._call('sysMsg_to_qso', data=f.get('text', ''), ch_index=f.get('ch_id'))
        else:
            self._call('sysMsg_to_monitor', f.get('text', ''))

    def _ev_peer_ansi(self, f: dict):
        """ R82 (DEV-Core, cli_station_ident_login.md 2.5): the peer of a channel shows ANSI - the window switches
        that channel's ANSI display on (set_peer_ansi: DEV-GUI-2; the sysop may switch it off again) """
        self._call('set_peer_ansi', ch_id=f.get('ch_id'), uid=f.get('uid', ''), gen=f.get('gen'))

    def _ev_charset_auto(self, f: dict):
        """ GCV-55: the charset of a station was found from its text - a short note in the lower status bar """
        self._call('charset_auto', call=f.get('call', ''), enc=f.get('enc', ''))

    def _ev_channel_changed(self, f: dict):
        method = CHANNEL_METHODS.get(f.get('what'))
        if method is None:
            raise ValueError(f"unknown channel change {f.get('what')!r}")
        self._call(method)

    def _ev_livepath(self, f: dict):
        if f.get('reset'):
            self._call('resetHome_LivePath_plot', ch_id=f.get('ch_id'))
        else:
            self._call('add_LivePath_plot', node=f.get('node'), ch_id=f.get('ch_id'),
                       port_id=f.get('port_id'), path=list(f.get('path') or ()))

    def _ev_port_block_hit(self, f: dict):
        self._call('set_port_block_warning')

    def _aprs_mon(self, method: str, *args):
        """ the APRS monitor window; not open -> nothing to do """
        mon = self._call('get_ais_mon_gui')
        fnc = getattr(mon, method, None)
        if callable(fnc):
            fnc(*args)

    def _ev_aprs_monitor(self, f: dict):
        self._aprs_mon('pack_to_mon', aprs_pack(f.get('pack')))

    def _ev_aprs_tree(self, f: dict):
        method = APRS_TREE_METHODS.get(f.get('tree'))
        if method is None:
            raise ValueError(f"unknown APRS tree {f.get('tree')!r}")
        self._aprs_mon(method, aprs_pack(f.get('pack')))

    def _ev_aprs_tab(self, f: dict):
        if f.get('tab') == 'node':
            self._aprs_mon('update_node_tab', f.get('node'), f.get('obj'))
        elif f.get('tab') == 'igate':
            self._aprs_mon('update_igate_tab', f.get('call', ''))
        else:
            raise ValueError(f"unknown APRS tab {f.get('tab')!r}")

    def _ev_aprs_ais_changed(self, f: dict):
        self._aprs_mon('set_ais_obj')

    def _ev_aprs_msg(self, f: dict):
        self._call('update_aprs_msg_win', aprs_pack(f.get('pack')))

    def _ev_save_all(self, f: dict):
        """ U3: True from the window: its save task requests the config save after the GUI state. Else the save is
        requested here, exactly once """
        if self._call('add_save_all_data_task') is not True:
            # the window declined (quitting): the core decides whether the config is written now (CORE-64 b;
            # while close_popt runs its own save writes it, nothing twice)
            from gui.guiMain.ui_access import client_of, core_call
            if client_of(self._gui) is not None:
                core_call(self._gui, 'core.save_declined')
            else:
                # a window without UI client (its making failed): the save must not get lost - over core_boot, the
                # one place of the window with the live core (KOORDINATION>GUI-181)
                save = getattr(getattr(self._gui, 'core_boot', None), 'save_without_client', None)
                if callable(save):
                    save()
                else:
                    logger.error("UI events: no UI client and no core: the config save requested by the core is lost")

    def _ev_job_done(self, f: dict):
        """ the result of a command the window waits for (core_call_then); of the others only a known refusal of
        the core for this window's own client (the channel lock, commands.refusal_key) shows, translated """
        done = self.job_waiters.pop(f.get('id'), None)
        if done is not None:
            _done_on_window(done, 'job_done', bool(f.get('ok')), str(f.get('error') or ''))
        elif not f.get('ok'):
            self._show_refusal(f)

    def _show_refusal(self, f: dict):
        """ KOORDINATION>CORE-148 5: chan.send / disconnect / set_rnr ... go out with core_call (no waiter); the
        channel lock's refusal reaches the user in the monitor in the GUI's language - only for the own client
        (the local Tk collector also hears the jobs of remote clients) """
        try:
            from core.ui_port.commands import refusal_key
            key = refusal_key(f.get('error'))
            gui = getattr(self, '_gui', None)
            if not key or gui is None:
                return
            client = self._client_now()
            own = getattr(client, 'client_id', None) if client is not _NO_GETTER else None
            if not own or str(f.get('tag') or '') != str(own):
                return
            show = getattr(gui, 'sysMsg_to_monitor', None)
            text = refusal_text(key)
            if callable(show) and text:
                show(text)
        except Exception as ex:     # noqa: BLE001  a hint only: the command was refused either way
            logger.debug(f'UI events: refusal not shown: {ex!r}')

    def _ev_snapshot_changed(self, f: dict):
        """ S3.4a: the versions come over the client's own subscription (snap_versions), not this one. R73: what the
        window draws from a snapshot follows its new version too (SNAPSHOT_METHODS), not only channel_changed """
        for method in SNAPSHOT_METHODS.get(f.get('name'), ()):
            self._call(method)

    def _ev_client_state(self, f: dict):
        """ PRIO 137: the remote GUI's NetClient tells every subscriber its login state; the session
        (gui/remote_connect/session.py) and the snapshot versions (ui_snap_versions) follow it.
        GUI-2-176 (R83): a new login on the same client (relogin - the core may have started again) ends what still
        waits for an answer of the old login (slow-query waiters keyed by its job ids), reads the station's config
        again and draws the main window anew as after lost events (resync) """
        if f.get('state') != 'connected' or f.get('why') != 'relogin':
            return
        self.lost_client()
        mirror = getattr(self._gui, 'cfg_mirror', None)
        fnc = getattr(mirror, 'logged_in_again', None)
        if callable(fnc):
            fnc()
        self._ev_resync({'dropped': 0})

    def _ev_notify_waiting(self, f: dict):
        """ S3.4b: the core has messages for the popup window; the next GUI tasker round takes them """
        self.notify_waiting = True

    def _ev_cfg_changed(self, f: dict):
        """ S2: an area of the core's config changed - a remote GUI's mirror reads it again (PRIO 172 S1); locally
        the mirror sees the new version itself """
        mirror = getattr(self._gui, 'cfg_mirror', None)
        if getattr(mirror, 'remote', False) is True and isinstance(f.get('area'), str):
            try:
                version = int(f.get('version'))
            except (TypeError, ValueError):
                version = None
            mirror.on_cfg_changed(f['area'], version)

    def _ev_qso_new(self, f: dict):
        """ S2 (order 3): the QSO stream of a channel has new entries - the QSO window reads them in its round """
        try:
            self.qso_pending.add(int(f.get('ch_id')))
        except (TypeError, ValueError):
            self.streams_lost = True        # no usable channel: read all of them again

    def _ev_mon_new(self, f: dict):
        """ S2 (order 3): the monitor stream has new frames - the monitor reads them in its round """
        self.mon_pending = True

    def _ev_port_cfg_applied(self, f: dict):
        """ S2 (DEV-Core, CORE-65): result of port.apply_cfg/reinit/delete; the settings window reads it itself """
        return None

    def _ev_bbs_changed(self, f: dict):
        """ S2 (DEV-BBS): BBS snapshots are dirty; windows read bbs.* themselves. S3.4b point 4: an open window with
        bbs_changed(what) hears it (the BBS settings renew the kept bbs.partner_states) """
        self._to_windows(BBS_CHANGED_METHOD, str(f.get('what') or ''))

    def _ev_bbs_msg_saved(self, f: dict):
        """ S2 (DEV-BBS): answer to bbs.msg_save/msg_send for the window that sent it """
        return None

    def _ev_bbs_attach_changed(self, f: dict):
        """ S2 (DEV-BBS, PRIO 88): the attachment snapshots are dirty; windows read bbs.attach_* themselves """
        return None

    def _ev_boxmail_changed(self, f: dict):
        """ S2 (DEV-BBS, R62b): a box mail list of the core's hub changed; the box mail window reads boxmail.*
        itself """
        return None

    def _ev_station_dump_done(self, f: dict):
        """ S2 (DEV-Core): answer to station.dump; the station monitor shows the path itself """
        return None

    def _ev_stats_ready(self, f: dict):
        """ S2 (DEV-Statistik): a stats.cached refresh is done - every open window with stats_ready(kind, provider)
        hears it and asks again (first the WX window of DEV-APRS, KOORDINATION>GUI-171); the others ignore it """
        self._to_windows(STATS_READY_METHOD, str(f.get('kind') or ''), str(f.get('provider') or ''))

    def _ev_pre_changed(self, f: dict):
        """ A12 / PRIO 169 b: another GUI wrote a channel's pre-write text (pre.set) - the main window takes it, or
        shows a hint while its field has the focus (gui/guiMain/pre_share.py) """
        self._call('pre_changed', f.get('ch_id'), f.get('rev'), f.get('by') or '')

    def _ev_text_variant(self, f: dict):
        """ PRIO 184 (rest b1): the active station text variant changed (CLI, GUI, DX mode, AFK) - the combobox of
        the side frame's global tab asks text.variants again """
        self._call('text_variant_changed', str(f.get('call') or ''))

    def _ev_cmd_log(self, f: dict):
        """ PRIO 184 (rest c): a CLI command (core/cmdlog_ui_port) - the window 'Command log' shows it live """
        self._to_windows(CMD_LOG_METHOD, f.get('row'), f.get('dropped') or 0)

    def _to_windows(self, method: str, *args):
        """ every open window with the method hears the event """
        root = getattr(self._gui, 'main_win', None)
        for win in open_toplevels(root) if root is not None else ():
            fnc = getattr(win, method, None)
            if not callable(fnc):
                continue
            try:
                fnc(*args)
            except tk.TclError:
                pass                        # closed while the event was on its way: nothing to show

    def _ev_resync(self, f: dict):
        """ events were lost: read again what the core can tell """
        self.resyncs += 1
        self.streams_lost = True
        self.notify_waiting = True          # a lost notify_waiting: ask once
        self.mon_pending = True
        log_throttled(logger, logging.WARNING, 'tk_ui_resync',
                      f"UI events: {f.get('dropped', 0)} lost, the window reads the state again")
        self._call('ch_status_update')
        self._call('conn_btn_update')
        # S2 (KOORDINATION>GUI-182): the DX alarm from the snapshot core_state (CORE-103), not from the core's api
        from gui.guiMain.ui_access import snapshot
        state = snapshot(self._gui, 'core_state')
        if state is not None and 'dx_alarm' in state:
            self._ev_alarm({'name': 'dx', 'on': bool(state.get('dx_alarm'))})

    def _ev_prp(self, f: dict):
        kind, uid = f.get('kind'), f.get('uid')
        if kind == 'init':
            self._call('init_popt_remote', uid)
        elif kind == 'remote_mon':
            self._call('remote_monitor_update_gui', f.get('data'), uid)
        elif kind == 'response':
            self._call('prp_response_update', f.get('data'), uid)
        else:
            raise ValueError(f"unknown prp kind {kind!r}")

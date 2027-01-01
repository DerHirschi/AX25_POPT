import gc
import logging
import threading
import time

from cfg.constant import GUI_TASKER_NOT_BURN_DELAY, GUI_TASKER_Q_RUNTIME, GUI_TASKER_TIME_D_UNTIL_BURN, \
    GUI_TASKER_BURN_DELAY, CFG_logging_path
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from classes.CLbuffers import ListBuffer
from gui.guiMain import cfg_factory_tk
from gui.guiMain import incoming_mode
from gui.guiMain import sound_access
from gui.guiMain import tasker_profile
from gui.guiMain.ui_access import snapshot
from gui.guiMain.tk_gc import MainThreadGC
from gui import guiNotifyPopup


FIRST_PICTURE_S = 120.0         # GUI-255: the first slow redraw this long after the start is the first picture


class GuiTasker:
    def __init__(self, gui_root_cl):
        self._logTag = 'GUI-Tasker: '
        logger.debug(self._logTag + 'Init')
        # ================================
        self._gui_root     = gui_root_cl
        self._gui_main_win = gui_root_cl.main_win
        # S2 (GUI-177 B6): the core round and the core's end only over the window's core_boot (no core: None)
        self._core_boot    = getattr(gui_root_cl, 'core_boot', None)
        # ================================
        self._Alarm_Frame  = gui_root_cl.Alarm_Frame
        # ================================
        self.quit               = False
        self._init_state        = 0
        # ================================
        # GC
        self._thread_gc = ListBuffer()  # Thread Garbage colletor
        self._win_gc    = ListBuffer()  # ttk.Frame GC
        # PRIO 28: cyclic GC only here in the Tk thread (Tk objects must not be freed in a port thread);
        # switched on by the main window (start_tk_gc), not here: tests build taskers too
        self._tk_gc     = MainThreadGC()
        # ================================
        # GUI PARAM
        # self._parm_rx_beep_cooldown             = 2  # s
        # ================================
        # Tasker
        self._parm_non_prio_task_timer          = 0.25  # s
        self._parm_non_non_prio_task_timer      = 1  # s
        self._parm_non_non_non_prio_task_timer  = 5  # s
        self._non_prio_task_timer               = time.time()
        self._non_non_prio_task_timer           = time.time()
        self._non_non_non_prio_task_timer       = time.time()
        self._tasker_q_timer                    = time.time()
        self._win_gc_task_timer                 = time.time() + 1
        # ================================
        # Tasker Q
        self._get_tasker_q_can_run = lambda start_time, run_time: bool(run_time > time.time() - start_time)
        self._tasker_q      = ListBuffer()
        self._tasker_q_prio = ListBuffer()
        # ================================
        # 0.25 Sec Flip
        self._flip025 = True
        self._core_t_delta = 0.0    # s the core task took in this round (LOGS>GUI-8: no second overload warning)
        # opt-in profiling of slow loops (POPT_GUI_PROFILE, KOORDINATION>GUI-88)
        self._profiler = tasker_profile.make(CFG_logging_path, GUI_TASKER_TIME_D_UNTIL_BURN)
        # ================================
        # Main Loop
        #self._gui_main_win.after(GUI_TASKER_NOT_BURN_DELAY, self._tasker)
        # ================================

    # ================================
    def tasker(self):  # MAINLOOP
        """ PRIO 70 K1: the next round is planned whatever happens in this one. Before, the loop planned itself at
            the end of _tasker_loop(): one exception in any task ended it for good - and with it popt_core_task(),
            the core's main loop when PoPT runs with GUI. Errors are logged with traceback, throttled per task
            ('+n suppressed'), never swallowed. """
        delay = GUI_TASKER_NOT_BURN_DELAY
        try:
            if self._profiler is None:
                delay = self._tasker_loop()
            else:
                self._profiler.start()
                try:
                    delay = self._tasker_loop()
                finally:
                    self._profiler.stop(-1.0)       # no-op after the loop's own stop (R25A SOLL-5)
        except Exception as ex:
            self._report_exc('loop', ex)
        if delay is None:
            return                                  # quit done: no next round
        self._gui_main_win.after(delay, self.tasker)

    def _report_exc(self, name: str, ex: Exception):
        log_throttled(logger, logging.ERROR, f'gui_tasker_exc:{name}',
                      self._logTag + f"task {name} failed, the loop goes on: {ex!r}", exc_info=True, stacklevel=3)

    def _guarded(self, name: str, fnc, *args):
        """ fnc(*args); an exception is reported and counts as 'nothing done' (False).
            F6 (KOORDINATION>GUI-246): the time of each part is taken; the overload line names the part with the
            most own time (without its guarded sub parts), its path like '1_sec/qso_win' """
        names = self.__dict__.setdefault('_part_names', [])
        child = self.__dict__.setdefault('_part_child', [])
        names.append(name)
        child.append(0.0)
        t0 = time.monotonic()
        try:
            return fnc(*args)
        except Exception as ex:
            self._report_exc(name, ex)
            return False
        finally:
            took = time.monotonic() - t0
            own = took - child.pop()
            if child:
                child[-1] += took
            if own > getattr(self, '_slowest', (0.0, ''))[0]:
                self._slowest = (own, '/'.join(names))
            names.pop()

    def _tasker_loop(self):
        """ one round; returns the delay until the next one, None when quitting is done """
        timer_overall    = time.time()
        self._core_t_delta = 0.0
        self._slowest = (0.0, '')       # F6: (own s, path) of the slowest guarded part of this round
        redraw_s = 0.0                  # GUI-255: the round's own update_idletasks (Tk redraws)
        if not hasattr(self, '_t_started'):
            self._t_started = timer_overall
        self._guarded('win_gc', self._win_gc_tasker)
        self._guarded('tk_gc', self._tk_gc_tick)
        if not self.quit and hasattr(self._gui_root, 'check_stop_request'):
            self._guarded('stop_request', self._gui_root.check_stop_request)    # sets self.quit
        if self.quit:
            if self._tasker_quit():
                return None                         # tasker() stops the profiler
            self._tasker_queue(timer_overall)

        else:
            self._tasker_prio()                     # Port-Handler Tasker, ..., ... (guards each part itself)
            task_0_25     = self._tasker_025_sec()  # 0.25 & 0.5 Sec(flip flop)
            task_1_00     = self._guarded('1_sec', self._tasker_1_sec)    # 1.00 Sec
            update_needed = task_0_25 or task_1_00
            # Nur wenn vorherige Tasks nicht ausgeführt wurden
            if not update_needed:
                update_needed = self._guarded('5_sec', self._tasker_5_sec)    # 5.00 Sec

            # Tasker-Q
            tasker_q = self._tasker_queue(timer_overall)

            # Nur wenn vorherige Tasks ausgeführt wurden
            if update_needed or tasker_q:
                t_draw = time.time()
                self._guarded('update_idletasks', self._gui_main_win.update_idletasks)
                redraw_s = time.time() - t_draw

        t_delta      = time.time() - timer_overall
        if self._profiler is not None:
            self._profiler.stop(t_delta)
        if t_delta > GUI_TASKER_TIME_D_UNTIL_BURN:
            # LOGS>GUI-8: a WARNING only for an overload of the GUI itself; the core part alone over the limit
            # is the core tasker's warning already
            # (own throttle key per level: a DEBUG line must not swallow a real GUI overload, LOGS>GUI-9)
            # GUI-255 (Mac, Tk 9 aqua): the redraw share is named - windows opened between two rounds are drawn in
            # the round's update_idletasks; the first picture of the main window after the start is INFO only: the
            # first slow redraw within FIRST_PICTURE_S of the start (the window is drawn when the splash goes, rounds
            # before that draw nothing)
            redraw = redraw_s * 2 >= t_delta
            if getattr(self, '_core_t_delta', 0.0) > GUI_TASKER_TIME_D_UNTIL_BURN:
                level, key = logging.DEBUG, 'gui_tasker_overload_core'
            elif redraw and not getattr(self, '_first_picture_seen', False) and \
                    timer_overall - self._t_started < FIRST_PICTURE_S:
                self._first_picture_seen = True
                level, key = logging.INFO, 'gui_tasker_overload_first'
            else:
                level, key = logging.WARNING, 'gui_tasker_overload'
            slow_s, slow_name = self._slowest
            first = ', first picture after start' if level == logging.INFO else ''
            log_throttled(logger, level, key, self._logTag + f"overload, loop took {round(t_delta, 2)} s, "
                                                             f"slowest={slow_name or '-'} {round(slow_s, 2)} s, "
                                                             f"redraw={round(redraw_s, 2)} s{first}")
            return GUI_TASKER_BURN_DELAY
        return GUI_TASKER_NOT_BURN_DELAY

    def _tasker_quit(self):
        gui_only = bool(getattr(self._gui_root, '_gui_only_closing', False))     # R81: the core runs on
        if self._core_boot is not None and not gui_only and not self._core_boot.ended():
            return False
        #if self._tasker_q:
        #    logger.info('GUI: Still jobs in _tasker_q')
        #    return False
        th_name = []
        for gc_thread in self._thread_gc.buffer_get:
            if hasattr(gc_thread, 'is_alive'):
                if gc_thread.is_alive():
                    th_name.append(gc_thread.name)
        if th_name:
            log_throttled(logger, logging.INFO, 'gui_quit_wait',
                          self._logTag + f"closing, waiting for {len(th_name)} threads: {', '.join(th_name)}")
            if hasattr(self._gui_root, 'splash_line'):              # GUI-71, never raises
                self._gui_root.splash_line(
                    get_strTab('splash_threads', POPT_CFG.get_guiCFG_language()).format(len(th_name)))
            return False
        collector = getattr(self._gui_root, 'ui_collector', None)
        if collector is not None:
            collector.close()                       # S1 U8: no handler on a destroyed window
        close_client = getattr(self._gui_root, 'close_ui_client', None)
        if callable(close_client):
            close_client()                          # S2: the client id goes away with the window
        if gui_only and self._core_boot is not None:
            # PLAN-HEADLESS>GUI-19: the core lets go of the window before its Tk goes (no wake into a dead Tcl)
            self._guarded('hand_core_over', self._core_boot.hand_core_over)
        if gui_only:
            # R81: the process goes on - Tcl holds the callbacks of pending after() jobs (and with them the whole
            # window) as long as it lives; a full quit ends the process anyway
            self._guarded('after_cancel', self._cancel_pending_after)
            # live v.100: cycles of closed windows freed now, while Tk still answers in this thread
            self._guarded('gc_before_destroy', gc.collect)
        self._gui_main_win.quit()
        try:
            self._gui_main_win.destroy()
            logger.info(self._logTag + 'Closing GUI: Done')
        except Exception as ex:
            logger.warning(self._logTag + f"closing GUI: destroy failed: {ex!r}")
        if gui_only:
            self._guarded('tcl_commands', self._drop_tcl_commands)
        tk_gc = getattr(self, '_tk_gc', None)
        if tk_gc is not None:
            tk_gc.release()         # the Tk objects of the GUI are freed here, in the Tk thread
        return True


    def _drop_tcl_commands(self) -> int:
        """ R81 'close GUI only', after destroy(): Tcl keeps every Python callback still registered (variable
        traces, bindings of objects not destroyed) and with it the whole old window - the process goes on, so
        they are deleted here; tkinter names them '<id><name>'. -> how many """
        tk_app = self._gui_main_win.tk
        names = [n for n in tk_app.splitlist(tk_app.call('info', 'commands')) if n[:1].isdigit()]
        for name in names:
            try:
                tk_app.deletecommand(name)
            except Exception as ex:     # noqa: BLE001 - one gone meanwhile: the others still go
                logger.debug(self._logTag + f"deletecommand {name}: {ex!r}")
        # the variables' own list of them: their __del__ would delete them a second time (TclError)
        import gc
        import tkinter
        for obj in gc.get_objects():
            if isinstance(obj, tkinter.Variable) and getattr(obj, '_tk', None) is tk_app:
                obj._tclCommands = None
        return len(names)

    def _cancel_pending_after(self) -> int:
        """ R81 'close GUI only': every pending after() job of the Tk interpreter cancelled; -> how many.
        Only the Tcl job goes, not its Python command: that belongs to the widget that scheduled it and is deleted
        by its destroy() (or _drop_tcl_commands). root.after_cancel deleted it here, the widget's destroy() then
        failed on it ("can't delete Tcl command"), Tk.destroy stopped half way and the root stayed alive
        (R82 only_close: the timer of the P182 GPIO side tab) """
        win = self._gui_main_win
        jobs = win.tk.splitlist(win.tk.call('after', 'info'))
        for job in jobs:
            try:
                win.tk.call('after', 'cancel', job)
            except Exception as ex:     # noqa: BLE001 - one job gone meanwhile: the others still go
                logger.debug(self._logTag + f"after_cancel {job}: {ex!r}")
        return len(jobs)

    def _tasker_queue(self, start_time: time.time):
        if self._tasker_q_prio.is_empty and self._tasker_q.is_empty:
            return False
        # The budget counts from the start of the round. When the timed tasks of the round already used it up
        # (loaded host, Pi, big monitor), the queues did not move at all and could starve for many rounds
        # (smoke 'v3 prio70 k1': a queued task not run after 600 ms). Each queue runs at least one task a round.
        # ===== PRIO
        first = True
        while (not self._tasker_q_prio.is_empty and
               (first or self._get_tasker_q_can_run(start_time, GUI_TASKER_Q_RUNTIME))):
            first = False
            task, arg = self._tasker_q_prio.buffer_read
            if callable(task):
                self._run_queued(task, arg)

        if self.quit:
            return True

        # ===== Non Prio
        first = True
        while (not self._tasker_q.is_empty and
               (first or self._get_tasker_q_can_run(start_time, GUI_TASKER_Q_RUNTIME))):
            first = False
            task, arg = self._tasker_q.buffer_read
            if callable(task):
                self._run_queued(task, arg)
        return True

    def _run_queued(self, task, arg):
        name = getattr(task, '__qualname__', None) or type(task).__name__
        if arg is None:
            self._guarded(name, task)
        else:
            self._guarded(name, task, arg)

    def _tasker_prio(self):
        """ Prio Tasks every Irritation """
        tasker_ret = False
        # S1 U8 (R51): the UI events of the core first (published by other threads since the last round), in order,
        # within a small time budget (the rest waits for the next round: no window jerk)
        collector = getattr(self._gui_root, 'ui_collector', None)
        if collector is not None:
            tasker_ret = bool(self._guarded('ui_events', collector.drain))
        """ PoPT-Core Tasker """
        if self._core_boot is not None:
            timer = time.time()
            self._guarded('popt_core_task', self._core_boot.core_round)     # a GUI error never stops the core
            t_delta = time.time() - timer
            self._core_t_delta = t_delta
            if t_delta > GUI_TASKER_TIME_D_UNTIL_BURN:
                # LOGS>GUI-8 (U3 r40): the core tasker already warns about this round itself
                log_throttled(logger, logging.DEBUG, 'ph_tasker_overload',
                              f"PH-Tasker: overload, core task took {round(t_delta, 2)} s")

        """ Toplevel Win Tasker """
        task        = self._guarded('toplevel_prio', self._gui_root.toplevel_manager.tasker_prio)
        tasker_ret  = task or tasker_ret
        task_01     = self._guarded('monitor', self._monitor_task)
        tasker_ret  = tasker_ret or task_01
        return tasker_ret

    def _tasker_025_sec(self):
        """ 0.25 Sec """
        if time.time() > self._non_prio_task_timer:
            self._non_prio_task_timer = time.time() + self._parm_non_prio_task_timer
            #####################
            task_02 = self._guarded('qso_win', self._gui_root.qso_frame.update_qso_win)
            task_03 = self._guarded('side_frame', self._SideFrame_tasker)
            task_04 = self._guarded('status_bar', self._gui_root.AX25StatusBar.update_status_bar)
            """ Toplevel Win Tasker """
            task_05 = self._guarded('toplevel_025', self._gui_root.toplevel_manager.tasker_025_sec)
            """ Alarm Icon Frame Tasker """
            task_06 = self._guarded('alarm_icon', self._AlarmIcon_tasker)
            ret = (task_02 or
                   task_03 or
                   task_04 or
                   task_05 or
                   task_06
                   )

            #if self._flip025:
            #    task_05_01 = self._AlarmIcon_tasker05()
            #    ret = task_05_01 or ret
            #####################
            self._flip025 = not self._flip025
            return ret
        return False

    def _tasker_1_sec(self):
        """ 1 Sec """
        if time.time() > self._non_non_prio_task_timer:
            #####################
            self.add_tasker_q(self._gui_root.ConnStatusBar.update_stat_info_conn_timer)
            if hasattr(self._gui_root.ConnStatusBar, 'update_next'):
                self.add_tasker_q(self._gui_root.ConnStatusBar.update_next)      # PRIO 69 S4e
            share = getattr(self._gui_root, 'pre_share', None)
            if share is not None:
                self.add_tasker_q(share.tick)       # A12 / PRIO 169 b: the pre-write text 2 s after the last key
            self.add_tasker_q(self._gui_root.update_ft_info)
            self.add_tasker_q(self._check_port_blocking_task)
            self.add_tasker_q(self._gui_root.chBtn_frame.tasker)
            """ Toplevel Win Tasker """
            self.add_tasker_q(self._gui_root.toplevel_manager.tasker_1_sec)
            # APRS - MSG Spooler
            self.add_tasker_q(self._gui_root.toplevel_manager.update_aprs_spooler_task)
            # Notification popups (core/notify target 'popup' -> gui/guiNotifyPopup.py)
            # R62b: the main window object - its client asks notify.popup_take, the popup opens on main_win
            self.add_tasker_q(guiNotifyPopup.tasker, self._gui_root)
            # GUI-281: an area the remote GUI showed with factory values came - the windows draw again or hold it
            self.add_tasker_q(cfg_factory_tk.tasker, self._gui_root)

            sound = sound_access.state(self._gui_root)      # R63 S2: snapshot sound.state of the core
            if sound['sound_on']:
                self.add_tasker_q(self._gui_root.rx_beep_sound)
                if sound['speech_on']:
                    self.add_tasker_q(self._gui_root.check_sprech_ch_buf)

            #####################
            self._non_non_prio_task_timer = time.time() + self._parm_non_non_prio_task_timer
            return True
        return False

    def _tasker_5_sec(self):
        """ 5 Sec """
        if time.time() > self._non_non_non_prio_task_timer:
            if self._init_state < 2:
                self._init_state += 1
                if self._init_state == 2:
                    self.add_tasker_q(self._gui_root.reset_diesel_task)

            #####################
            self.add_tasker_q(self._gui_root.BwPlot.update_bw_mon)
            """ Toplevel Win Tasker """
            self.add_tasker_q(self._gui_root.toplevel_manager.tasker_5_sec)
            #####################
            self._non_non_non_prio_task_timer = time.time() + self._parm_non_non_non_prio_task_timer
            return True
        return False

    # END TASKER
    ######################################################################
    def add_tasker_q(self, fnc, arg=None, prio=True):
        if prio:
            if (fnc, None) in self._tasker_q_prio.buffer_get:
                return
            self._tasker_q_prio.buffer_write(
                (fnc, arg)
            )
        else:
            if (fnc, None) in self._tasker_q.buffer_get:
                return
            self._tasker_q.buffer_write(
                (fnc, arg)
            )

    def start_tk_gc(self) -> bool:
        """ PRIO 28 (main window, in the Tk thread): cyclic GC from now on only in this loop (gui/guiMain/tk_gc.py);
            the __del__ of Tk objects only in this thread, also after "close GUI only" (gui/guiMain/tk_del_guard.py) """
        from gui.guiMain import tk_del_guard
        tk_del_guard.install(getattr(self._gui_main_win, 'tk', None))
        return self._tk_gc.install()

    def _tk_gc_tick(self):
        tk_gc = getattr(self, '_tk_gc', None)
        return tk_gc.tick() if tk_gc is not None else False

    def add_thread_gc(self, thread: threading.Thread):
        self._thread_gc.buffer_write(thread)

    def add_win_gc(self, trash_win):
        self._win_gc.buffer_write(trash_win)

    def _win_gc_tasker(self):
        if time.time() < self._win_gc_task_timer:
            return
        # Set the timer first, so a failing window cannot make the GC run in every round
        self._win_gc_task_timer = time.time() + 1
        for trash_win in self._win_gc.buffer_get:
            # Each window on its own: a broken closed window must not stop the ones after it
            self._guarded(f'win_gc:{type(trash_win).__name__}', self._win_gc_one, trash_win)

    def _win_gc_one(self, trash_win):
        if getattr(trash_win, 'is_destroyed', False) and hasattr(trash_win, 'all_dead'):
            if trash_win.all_dead():
                self._win_gc.buffer_remove(trash_win)
                return
        if hasattr(trash_win, 'tasker'):
            trash_win.tasker()

    ######################################################################
    def _AlarmIcon_tasker(self):
        if not hasattr(self._Alarm_Frame, 'statusbar_tasker'):
            return False
        self._Alarm_Frame.statusbar_tasker()
        return True


    def _SideFrame_tasker(self):
        if self._flip025:
            return (
                self._gui_root.tabbed_sideFrame.tasker() or
                self._gui_root.tabbed_sideFrame.on_ch_stat_change()
            )

        return (
            self._gui_root.tabbed_sideFrame2.tasker() or
            self._gui_root.tabbed_sideFrame2.on_ch_stat_change()
        )

    def _check_port_blocking_task(self):
        """ the icon follows the stored incoming mode of the security center (R43) and a moment's hold of the
            ports without one (start until the release, --start-blocked, closing) """
        # S2: snapshot core_state (glb_port_blocking: 0 off, 1 ignore, 2 reject, 3 reject with text)
        try:
            port_state = int((snapshot(self._gui_root, 'core_state') or {}).get('glb_port_blocking', 0) or 0)
        except (TypeError, ValueError):
            port_state = 0
        mode = incoming_mode.current_mode(self._gui_root)
        self._Alarm_Frame.set_PortBlocking(set_on=incoming_mode.icon_on(mode, port_state), mode=mode)

    def check_port_blocking(self):
        """ at once after a change in the menu / switch (the tasker round would show it a second later) """
        self._check_port_blocking_task()

    ######################################################################
    def _monitor_state(self, reader):
        """ A12 (GUI-2-178): a monitor locked for this login (remote operator / viewer) or open again - the window
            says it once (monitor line, side tab, station monitors); entries the core's ring dropped: one line """
        locked = str(getattr(reader, 'mon_locked', '') or '')
        if locked != getattr(self, '_mon_locked_shown', ''):
            self._mon_locked_shown = locked
            fnc = getattr(self._gui_root, 'monitor_locked', None)
            if callable(fnc):
                self._guarded('monitor_locked', fnc, bool(locked))
        lost = int(getattr(reader, 'mon_lost', 0) or 0)
        if lost > 0:
            reader.mon_lost = 0
            fnc = getattr(self._gui_root, 'monitor_lost', None)
            if callable(fnc):
                self._guarded('monitor_lost', fnc, lost)

    def _monitor_task(self):
        # S2: the monitor stream of the UI client (ui_streams_tk), read when the core said mon_new
        reader = getattr(self._gui_root, 'ui_streams', None)
        mon_buff = reader.monitor_confs() if reader is not None else []
        if reader is not None:
            GuiTasker._monitor_state(self, reader)
        if not mon_buff:
            return False
        # PRIO 65 D4: station monitor windows get the raw frames (before port switches and main filter)
        tm = getattr(self._gui_root, 'toplevel_manager', None)
        if tm is not None and tm.station_monitors:
            self._guarded('station_monitors', tm.feed_station_monitors, mon_buff)
        new_mon_buff = []
        mon_filter = getattr(self._gui_root, 'mon_filter', None)
        for axframe_conf in mon_buff:
            port_id = axframe_conf.get('port', -1)

            self._gui_root.mon_tree_frame.mon_pack_buff.append(dict(axframe_conf))
            if port_id not in self._gui_root.mon_port_on_vars:
                make = getattr(self._gui_root, 'mon_port_on_var', None)
                if not (callable(make) and isinstance(port_id, int) and port_id >= 0):
                    logger.error(self._logTag +
                        f"_monitor_task: port_id ({port_id}) not in mon_port_on_vars({self._gui_root.mon_port_on_vars.keys()})")
                    continue
                make(port_id)       # a port set up or opened after the start
            if not self._gui_root.mon_port_on_vars[port_id].get():
                continue
            if mon_filter is not None and not mon_filter.match(axframe_conf):   # G4: text and table
                continue
            new_mon_buff.append(axframe_conf)

        # user 22.12. (GUI-103): monitor paused - held in order, shown on resume; nothing is dropped
        freeze = getattr(self._gui_root, 'mon_freeze', None)
        if freeze is not None and freeze.frozen:
            # PRIO 111: the frames are in the history (mon_pack_buff) - the pause only counts them
            if freeze.hold(len(new_mon_buff), self._gui_root.monFrame.count_mon_lines(new_mon_buff),
                           raw=len(mon_buff)):
                self._gui_root.set_mon_frozen(False, reason='full')        # a limit reached: resume, with a hint
            return True
        """ Monitor Tree """
        self._gui_root.monitor_tree_update(new_mon_buff)
        """ Monitor """
        self.add_tasker_q(self._gui_root.monFrame.monitor_q_task,
                           new_mon_buff,
                           False)
        return True

    ######################################################################
    # Q-Tasks
    ######################################################################



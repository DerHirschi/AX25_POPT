"""
PoPT main window: alarm/icon frame, notification bell, DX alarm and APRS tracer switches (DEV-GUI G7).

Moved unchanged out of gui/guiMain/guiMain.py; PoPT_GUI_Main inherits it. Every public ``x()`` may be
called from any thread: it only queues ``x_task()`` in the GUI tasker, which runs it in the Tk thread.
Uses on the host: setting_sound, _GuiTasker, Alarm_Frame, toplevel_manager, tabbed_sideFrame(2), setting_* Tk variables,
_tracer_alarm, _quit, _init_state, _getTabStr, switch_channel(), main_win, channel_index.
The tracer switches go through the area module of DEV-APRS (GUI-177): snapshot aprs.state, commands
aprs.tracer_active, aprs.auto_tracer(on) and aprs.auto_tracer_duration(minutes).
The alarm sounds are sound.cue commands of the core (gui/guiMain/sound_access, R63 S2).
"""
import time
from collections.abc import Mapping
from tkinter import messagebox

from gui.guiMain import sound_access
from gui.guiMain.ui_access import channel_row, core_call, snapshot


DX_SOUND_MIN_GAP = 60     # s; DX alarm sound at most this often (a series of alarms rings once)
# s after an own tracer switch in which aprs.state (built every 2 s) may still show the value before it
TRACER_HOLD_S = 3.0
# s an aprs.state read is reused (R68, WARTESTELLEN_R67 #7): the tracer switches read it up to six times in one go
# (_set_CFG at start, before the collector and before the core's first build - version 0, nothing cached: each read a
# round trip); the core builds it every 2 s anyway
APRS_STATE_REUSE_S = 1.0


class GuiAlarmMixin:
    _dx_sound_ts = 0.0     # time of the last DX alarm sound; 0 after acknowledging (GUI-29)
    # mail alarms ring once when they go on, not for every mail of a forward (R49, user find); reset -> off
    _pms_mail_on = False
    _aprs_mail_on = False

    _tracer_sent_ts = 0.0   # monotonic time of the last own aprs.tracer_active
    _aprs_read = (0.0, None)    # (monotonic time, state) of the last aprs.state read (APRS_STATE_REUSE_S)
    dx_alarm_on = False     # the DX alarm is on (alarm events; the side MH marks its stations, GUI-177)

    def _aprs_state(self):
        """ snapshot aprs.state of DEV-APRS, {} without APRS or answer """
        now = time.monotonic()
        at, kept = self._aprs_read
        if kept is not None and 0.0 <= now - at < APRS_STATE_REUSE_S:
            return kept
        state = snapshot(self, 'aprs.state')       # a frozen mapping (mappingproxy)
        state = state if isinstance(state, Mapping) and state.get('available') else {}
        self._aprs_read = (now, state)
        return state

    def set_tracer(self, state=None):
        """ beacon tracer on / off as the switch says (command aprs.tracer_active); without APRS it goes off """
        if self._aprs_state():
            self._tracer_sent_ts = time.monotonic()
            core_call(self, 'aprs.tracer_active', on=bool(self.setting_tracer.get()))
        else:
            self.setting_tracer.set(False)
        self.set_auto_tracer()

    def get_tracer(self):
        """ the beacon tracer is on (the switch; it follows aprs.state) - False without APRS """
        return bool(self.setting_tracer.get()) if self._aprs_state() else False

    def set_tracer_fm_aprs(self, state=None):
        """ the tracer switch from aprs.state - not just after an own switch (the snapshot is built every 2 s) """
        state = self._aprs_state() if state is None else state
        if not state:
            self.setting_tracer.set(False)
        elif time.monotonic() - self._tracer_sent_ts >= TRACER_HOLD_S:
            self.setting_tracer.set(bool(state.get('tracer')))
        self.tabbed_sideFrame.set_auto_tracer_state()
        self.tabbed_sideFrame2.set_auto_tracer_state()

    def set_auto_tracer(self, event=None):
        state = self._aprs_state()
        set_to = False
        if state:
            self.set_tracer_fm_aprs(state)
            if not self.setting_tracer.get():
                set_to = bool(self.setting_auto_tracer.get())
            core_call(self, 'aprs.auto_tracer', on=set_to)
        self.setting_auto_tracer.set(set_to)
        self.tabbed_sideFrame.set_auto_tracer_state()
        self.tabbed_sideFrame2.set_auto_tracer_state()

    def set_auto_tracer_duration(self, dur):
        if type(dur) is int and self._aprs_state():
            core_call(self, 'aprs.auto_tracer_duration', minutes=dur)     # 5..1440, else the core refuses
            self.set_auto_tracer()

    ########
    def set_dx_alarm(self, event=None):
        """ a switch (side frame Global, MH window) changed: to the core (PRIO 170, the station's switch); not sent
        (refused, no copy): the switch shows the station's value again """
        from gui.guiMain import dx_alarm_switch
        dx_alarm = bool(self.setting_dx_alarm.get())
        if not dx_alarm_switch.write(self, dx_alarm):
            stored = dx_alarm_switch.read(self)
            if stored is not None and stored != dx_alarm:
                dx_alarm = stored
                self.setting_dx_alarm.set(stored)
        self._show_dx_alarm(dx_alarm)

    def sync_dx_alarm(self):
        """ every second (alarm bar): the station's switch changed elsewhere (CLI, remote GUI, MH settings) - the
        switches follow; Tk only on a change """
        from gui.guiMain import dx_alarm_switch
        stored = dx_alarm_switch.read(self)
        if stored is None or stored == bool(self.setting_dx_alarm.get()):
            return
        self.setting_dx_alarm.set(stored)
        self._show_dx_alarm(stored)

    def _show_dx_alarm(self, dx_alarm: bool):
        if not dx_alarm:
            self.setting_auto_tracer.set(False)
        self.set_auto_tracer()
        if self.Alarm_Frame:
            self.Alarm_Frame.set_dxAlarm_active(dx_alarm)

    def get_dx_alarm(self):
        return bool(self.setting_dx_alarm.get())

    ######################################################################
    # Alarm/Icon Frame
    def set_aprsMail_alarm(self):
        if self.toplevel_manager.aprs_pn_msg_win:
            self._GuiTasker.add_tasker_q(self.reset_aprsMail_alarm_task)
        else:
            self._GuiTasker.add_tasker_q(self.set_aprsMail_alarm_task)

    def set_aprsMail_alarm_task(self):
        self.Alarm_Frame.set_aprsMail_alarm(True)
        if not self._aprs_mail_on:
            self._aprs_mail_on = True
            sound_access.cue(self, sound_access.CUE_APRS_MAIL)

    def reset_aprsMail_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_aprsMail_alarm_task)

    def reset_aprsMail_alarm_task(self):
        self._aprs_mail_on = False
        self.Alarm_Frame.set_aprsMail_alarm(False)

    def dx_alarm(self):
        self._GuiTasker.add_tasker_q(self.dx_alarm_task)

    def dx_alarm_task(self):
        """ Alarm when new User in MH List """
        self.dx_alarm_on = True     # the side MH marks its stations at its next round (its key has the flag)
        if self.setting_dx_alarm.get():
            self.Alarm_Frame.set_dxAlarm(True)
            self._dx_alarm_sound()

    def _dx_alarm_sound(self):
        """GUI-29 (user N16): DX alarm audible with the existing sound switch; at most every
        DX_SOUND_MIN_GAP s, the first alarm after acknowledging rings at once."""
        if not self.setting_sound.get():
            return
        now = time.time()
        if self._dx_sound_ts and now - self._dx_sound_ts < DX_SOUND_MIN_GAP:
            return
        self._dx_sound_ts = now
        sound_access.cue(self, sound_access.CUE_BELL)

    def tracer_alarm(self):
        self._GuiTasker.add_tasker_q(self.tracer_alarm_task)

    def tracer_alarm_task(self):
        """ Tracer Alarm """
        self._tracer_alarm = True
        self.Alarm_Frame.set_tracerAlarm(True)

    def reset_tracer_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_tracer_alarm_task)

    def reset_tracer_alarm_task(self):
        """ Tracer Alarm """
        if self._tracer_alarm:
            self.Alarm_Frame.set_tracerAlarm(False)
            self._tracer_alarm = False

    def reset_dx_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_dx_alarm_task)

    def reset_dx_alarm_task(self):
        self.dx_alarm_on = False
        self._dx_sound_ts = 0.0
        dx_alarm = bool(self.setting_dx_alarm.get())
        self.Alarm_Frame.set_dxAlarm_active(dx_alarm)
        self.tabbed_sideFrame.reset_dx_alarm()
        self.tabbed_sideFrame2.reset_dx_alarm()

    def pmsMail_alarm(self):
        self._GuiTasker.add_tasker_q(self.pmsMail_alarm_task)

    def pmsMail_alarm_task(self):
        if self.toplevel_manager.MSG_Center_win:
            return
        self.Alarm_Frame.set_pmsMailAlarm(True)
        if not self._pms_mail_on:
            self._pms_mail_on = True
            sound_access.cue(self, sound_access.CUE_BBS_MAIL)

    def reset_pmsMail_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_pmsMail_alarm_task)

    def reset_pmsMail_alarm_task(self):
        self._pms_mail_on = False
        self.Alarm_Frame.set_pmsMailAlarm(False)

    def pmsFwd_alarm(self):
        self._GuiTasker.add_tasker_q(self.pmsFwd_alarm_task)

    def pmsFwd_alarm_task(self):
        self.Alarm_Frame.set_pms_fwd_alarm(True)

    def reset_pmsFwd_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_pmsFwd_alarm_task)

    def reset_pmsFwd_alarm_task(self):
        self.Alarm_Frame.set_pms_fwd_alarm(False)
        if self.toplevel_manager.MSG_Center_win:
            self.toplevel_manager.MSG_Center_win.tree_update_task()

    def set_diesel(self):
        self._GuiTasker.add_tasker_q(self.set_diesel_task)

    def set_diesel_task(self):
        self.Alarm_Frame.set_diesel(True)
        self._init_state = 0

    def reset_diesel(self):
        self._GuiTasker.add_tasker_q(self.reset_diesel_task)

    def reset_diesel_task(self):
        self.Alarm_Frame.set_diesel(False)

    def set_rxEcho_icon(self, alarm_set=True):
        self._GuiTasker.add_tasker_q(self.set_rxEcho_icon_task, alarm_set)

    def set_rxEcho_icon_task(self, alarm_set=True):
        self.Alarm_Frame.set_rxEcho_icon(alarm_set=alarm_set)

    def set_Beacon_icon(self, alarm_set=True):
        self._GuiTasker.add_tasker_q(self.set_Beacon_icon_task, alarm_set)

    def set_Beacon_icon_task(self, alarm_set=True):
        self.Alarm_Frame.set_beacon_icon(alarm_set=alarm_set)

    def set_port_block_warning(self):
        self._GuiTasker.add_tasker_q(self.set_port_block_warning_task)

    def set_port_block_warning_task(self):
        self.Alarm_Frame.set_PortBlocking_warning()

    def _reset_noty_bell(self):
        # S2: the core checks the bell of the channel and switches the alarm off when no channel rings any more
        if self.channel_index:
            core_call(self, 'chan.bell_ack', ch_id=int(self.channel_index))

    def reset_noty_bell_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_noty_bell_alarm_task)

    def reset_noty_bell_alarm_task(self):
        self.Alarm_Frame.set_Bell_alarm(False)
        self.Alarm_Frame.set_Bell_active(self.setting_noty_bell.get())

    def set_noty_bell(self, ch_id, msg=''):
        self._GuiTasker.add_tasker_q(self.set_noty_bell_task, (ch_id, msg))

    def set_noty_bell_task(self, arg: tuple):
        ch_id, msg = arg
        if channel_row(self, ch_id) is None:
            return
        self.Alarm_Frame.set_Bell_alarm()

        if self.setting_noty_bell.get():
            if self.setting_sound.get():
                sound_access.cue(self, sound_access.CUE_BELL)
            # Tk is not thread-safe: the dialog used to run in its own thread. As its own
            # after() callback it does not block the GUI tasker either: the modal dialog
            # runs a nested event loop in which the tasker keeps being scheduled.
            self.main_win.after(0, self._noty_bell, ch_id, msg)

    def _noty_bell(self, ch_id, msg=''):
        if self._quit:
            return
        row = channel_row(self, ch_id)
        if row is None:
            return
        if not msg:
            msg = f"{row['to_call']} {self._getTabStr('cmd_bell_gui_msg')}"
        if messagebox.askokcancel(f"Bell {self._getTabStr('channel')} {ch_id}",
                                  msg, parent=self.main_win):
            if not self._quit:
                self.switch_channel(ch_id)

    def set_noty_bell_active(self):
        self._GuiTasker.add_tasker_q(self.set_noty_bell_active_task)

    def set_noty_bell_active_task(self):
        self.Alarm_Frame.set_Bell_active(self.setting_noty_bell.get())

"""
core/ui_port: the toolkit-free interface between the core and its user interfaces (S1, S2).

  events.py      UiEvents bus: core -> user interface (push, collected in the interface's own thread)
  jobs.py        JobRunner: commands from a user interface that take longer run off its thread (thread rule 3)
  plain.py       S2: plain-data copies (plain/freeze/thaw) - no live core object crosses the facade
  queries.py     S2: queries - snapshots (core tasker, frozen, lock-free) and short job queries
  commands.py    S2: the one command table, dispatch(core, origin, role, name, args, client)
  client.py      S2: UiClient, LocalClient - the only object a user interface knows of the core
  cfg_port.py    S2: cfg.get / cfg.set / cfg.save and the event cfg_changed (the GUI's config mirror)
  wire.py        S2/S3: the JSON wire form (int keys tagged) and errors as {error, msg}
  roles.py       S2: roles viewer/operator/admin, which event kinds each role receives (allow-list)
  clients.py     S2: client ids issued by the core, limits per client (open queries, rate)
  leaks.py       S2: no secret crosses the facade - scan (tests) and redaction (audit)
  conn_port.py   S2: connect dialog (free_ssids, mh_axip, userdb.set_axip, chan.connect), Priv login
  actions.py     S2: commands of the main window (send, disconnect, channel parameters, ports, quit/restart)
  streams.py     S2: QSO and monitor as streams with sequence numbers (qso, monitor, qso.note, qso_new, mon_new)
  areas.py       S2: modules of other areas that register their own queries/commands (REGISTRIEREN.md)
  port_cfg_port.py S2: port.apply_cfg, port.reinit, port.delete (settings windows)
  dx_port.py     S2: dx_state, dx.start, dx.stop (DX mode in the main window)
  mh_port.py     S2: mh_recent (side bar MH), mh_bandwidth (load plot of the radio ports)
  portgroup_port.py  S2: portgroup.apply, portgroup.state, portgroup.reset_counters (port group window)
  station_port.py    S2: station.snapshot, station.dump, station.debug (station monitor)
  sys_port.py        S4: sys.serial_ports (the serial devices of the core's computer)
  schema_port.py     S2: schema.state (system schema; collect() of core/schema_sources.py)
  ft_port.py         S2: ft_offer, ft.send (the send dialog of a file transfer)
  cfg_transfer_port.py S2: cfg.export, cfg.import (settings tab Export/Import; slow commands with a result)
  settings_port.py S2: core.autosave_reinit, stat.delete, web.apply, dx.set_cfg (settings windows)
  comp_port.py   S2: conn.comp_state, conn.comp_set (online compression of a connection, QSO menu; PRIO 92a)
  sound_port.py  S2: sound.state, sound.set, sound.cue, sound.speak (sound switches, alarm cues, speech; R63)
  state_port.py  S2: core_state (ending, can_restart, rx_echo), port_calls
  chan_port.py   S2: channel_states (status bar, polled by version), channel_detail (side frame)
  connections_port.py S2: connections (side tab Connects: every connection, also all on channel 0)
  dualport.py    S2: port group monitor as a stream (ring with sequence numbers, port_groups, portgroup.monitor_clear)

Event kinds (plain fields only):
  alarm(name, on[, ch_id, text])      name: dx, aprs_mail, pms_mail, pms_fwd, tracer, diesel, bell
  sysmsg(text, target='monitor'|'qso'[, ch_id])
  channel_changed(what)               what: status, buttons, channel (coalesced)
  livepath(ch_id, node, port_id, path, my_call, hops) / livepath(ch_id, reset=True)  (hops: NETZ_LAGEBILD 4.1)
  port_block_hit(port_id)             (coalesced)
  job_done(name, ok, error, id, tag)  result of a JobRunner job (error is for the sysop, not for end users)
                                      [result]: the answer of a slow query (query(..., slow=True)), only
                                      to the asking client (KOORDINATION>CORE-94)
  resync(dropped)                     from the bus: events were lost, read the state again
  prp(kind, uid[, data])              kind: init, remote_mon (data: frame dict), response (data: str)
  snapshot_changed(name, version)     S2: a snapshot query has a new version
  cfg_changed(area, version)          S2: an area of the main config changed (coalesced per area)
  qso_new(ch_id, seq) / mon_new(seq)  S2: the QSO stream of a channel / the monitor stream has new entries
Catalogue: events.KINDS. The Tk main window collects them itself: gui/guiMain/ui_events_tk.py (U8). A collector in its own thread: sub.wait(timeout), then sub.drain().
"""
from core.ui_port.events import KINDS, UiEvents, Subscription  # noqa: F401
from core.ui_port.jobs import JobRunner  # noqa: F401
from core.ui_port.commands import COMMANDS, CommandRefused, dispatch  # noqa: F401
from core.ui_port.queries import QUERIES, QueryRefused, QueryTimeout, Snapshots, run_query  # noqa: F401
from core.ui_port.client import LocalClient, NetSession, UiClient  # noqa: F401
from core.ui_port import cfg_port  # noqa: F401  (registers cfg.get/cfg.set/cfg.save)
from core.ui_port import conn_port  # noqa: F401  (connect dialog, Priv login: order 3)
from core.ui_port import dualport  # noqa: F401  (port group monitor stream: order 3)
from core.ui_port import chan_port  # noqa: F401  (channel_states, channel_detail: order 3 part 2)
from core.ui_port import connections_port  # noqa: F401  (connections: side tab Connects, CORE-100)
from core.ui_port import actions  # noqa: F401  (commands of the main window: order 3 part 3)
from core.ui_port import streams  # noqa: F401  (QSO and monitor streams: order 3 part 4)
from core.ui_port import state_port  # noqa: F401  (core_state, port_calls: order 3 part 5)
from core.ui_port import port_cfg_port  # noqa: F401  (port.apply_cfg/reinit/delete: CORE-65)
from core.ui_port import settings_port  # noqa: F401  (autosave, stat.delete, web.apply, dx.set_cfg)
from core.ui_port import mh_port  # noqa: F401  (mh_recent, mh_bandwidth: GUI-294 Q5/Q6)
from core.ui_port import dx_port  # noqa: F401  (dx_state, dx.start/stop: GUI-294 Q13)
from core.ui_port import portgroup_port  # noqa: F401  (portgroup.*: Fern-S2 order 8 i/j/k)
from core.ui_port import station_port  # noqa: F401  (station.*: Fern-S2 order 8 n)
from core.ui_port import sys_port  # noqa: F401  (sys.serial_ports: S4, KOORDINATION>CORE-138)
from core.ui_port import schema_port  # noqa: F401  (schema.state: Fern-S2 order 8 o)
from core.ui_port import ft_port  # noqa: F401  (ft_offer, ft.send: KOORDINATION>CORE-93 b)
from core.ui_port import cfg_transfer_port  # noqa: F401  (cfg.export, cfg.import: KOORDINATION>CORE-96 3)
from core.ui_port import sound_port  # noqa: F401  (sound.*: R63, PLAN_R63_GUIMAIN_S2 2.)
from core.ui_port import comp_port  # noqa: F401  (conn.comp_state, conn.comp_set: PRIO 92a)

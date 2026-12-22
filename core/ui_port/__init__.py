"""
core/ui_port: the toolkit-free interface between the core and its user interfaces (S1).

  events.py      UiEvents bus: core -> user interface (push, collected in the interface's own thread)
  tk_adapter.py  serves today's Tk main window from the events
  jobs.py        JobRunner: commands from a user interface that take longer run off its thread (thread rule 3)

Event kinds (plain fields only):
  alarm(name, on[, ch_id, text])      name: dx, aprs_mail, pms_mail, pms_fwd, tracer, diesel, bell
  sysmsg(text, target='monitor'|'qso'[, ch_id])
  channel_changed(what)               what: status, buttons, channel (coalesced)
  livepath(ch_id, node, port_id, path) / livepath(ch_id, reset=True)
  port_block_hit(port_id)             (coalesced)
  job_done(name, ok, error, id, tag)  result of a JobRunner job (error is for the sysop, not for end users)
  resync(dropped)                     from the bus: events were lost, read the state again
  prp(kind, uid[, data])              kind: init, remote_mon (data: frame dict), response (data: str)
Catalogue: events.KINDS. A collector in its own thread: sub.wait(timeout), then sub.drain().
"""
from core.ui_port.events import KINDS, UiEvents, Subscription  # noqa: F401
from core.ui_port.tk_adapter import TkAdapter  # noqa: F401
from core.ui_port.jobs import JobRunner  # noqa: F401

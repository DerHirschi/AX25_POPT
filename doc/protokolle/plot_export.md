# Timed plot export: scheduler task type `PLOT` (PRIO 184 rest e)

As built R83 on `feat/gui-r83-p184-plot`, DEV-GUI. DEV-Scheduler is paused, so DEV-GUI builds the scheduler part;
DEV-Core reviews it (CORE>GUI-62). Code: `cfg/plot_export_cfg.py`, `core/plot_export.py`,
`schedule/popt_sched_tasker.py` (type PLOT). Tests: `tests/test_plot_export_p184.py`.

## Kurzfassung (Deutsch)

Eine Scheduler-Aufgabe *Plot-Export* zeichnet nach Zeitplan einen Plot ohne Tk und legt ihn als PNG oder SVG
unter `data/plots/<Name>/` ab, auch kopflos.

- Plot-Arten:
  - Port-Statistik: Bytes je Port;
  - MH-Routen eines Ports;
  - BBS-Forward-Pfade.
- Zeitraum: Tag, Woche oder Monat zurück.
- Von jeder Aufgabe bleiben nur die neuesten `keep` Dateien (1–100, Vorgabe 14), wegen der SD-Karten. Fremde
  Dateien im Ordner bleiben.
- matplotlib wird erst beim ersten Lauf geladen. Fehlt es (Core-only-Install), meldet der Lauf „matplotlib fehlt“
  in der Planer-Historie, und PoPT läuft weiter.
- Ab Werk gibt es keine Aufgabe.

## 1. Config `plot_export_cfg`

`{'tasks': [task, ...]}`, at most 20 tasks, normalized by `normalize_plot_export_cfg`. Each name appears once;
case is ignored and the first one wins.

| key | values | meaning |
|---|---|---|
| `task_typ` | `PLOT` | scheduler type |
| `name` | `[A-Za-z0-9_-]{1,24}` | folder and file name, never a path |
| `kind` | `port_stat`, `mh_paths`, `fwd_paths` | statistics provider `ports` (metric `bytes`), MH list of `port_id`, statistics provider `bbs_routes` (paths cleaned as the route audit; a path with the own box or the BBS flag `loop` is hidden, as there; confirmed by DEV-BBS BBS>GUI-71) |
| `period` | `day`, `week`, `month` | 1, 7 or 30 days back from the run |
| `port_id` | -1..99 | -1 = all ports (`port_stat`) or the first port with MH data (`mh_paths`) |
| `fmt` | `png`, `svg` | 1200 x 600 px |
| `keep` | 1..100 (14) | newest own files kept |
| `on` | bool | only tasks that are on are scheduled |
| `scheduler_cfg` | as every scheduler task, `repeat_min` at least 60 | default: once a day; never every minute in an hour or day window (CORE>GUI-63, SD cards) |

- It is an area of the config mirror (`get_plot_export_cfg` / `set_plot_export_cfg`, version key
  `plot_export_cfg`).
- It is exported with the section `general`.
- The GUI saves it with `cfg.set`, so a remote admin can save it too (N172).
- A change rebuilds the PLOT tasks (`POPT_CFG.add_change_listener`).

## 2. A run

The steps:

1. **Scheduler round (core thread).** `PoPTSchedule_Tasker._start_plot_task` gathers the data with
   `plot_export.collect` as plain lists and dicts. The statistics hub, the MH list and the BBS are never read from
   another thread.
2. **Hand-over to the worker.** The data goes to `PlotWorker`: one daemon thread for every task, one job at a
   time. While a job runs, the start is skipped with `plot_busy`.
3. **Drawing (worker).** `Figure` and `backend_agg.FigureCanvasAgg` are imported on the first job; there is no
   pyplot and no `matplotlib.use`, so the GUI's TkAgg stays untouched. The file is written through a temp file
   and `os.replace`, inside `data/plots` (`path_fnc.inside`). The figure is cleared afterwards. Then `prune`
   keeps the newest `keep` files whose names match `<name>_<yyyymmdd-HHMM>[-n].(png|svg)`, and only those. A file gone meanwhile (a second instance, the user) is skipped; a prune error leaves the run ok.
4. **Results.** The worker never raises. The scheduler round takes the results (`take_results`) and reports a
   failure into the planner's history with `planner.report(eid, error, reason)`. The start itself is recorded
   like any task.
5. **Core stop.** The `plot export` step detaches the listener and joins the worker, waiting at most 10 s.

Planner entries:

| item | value |
|---|---|
| kind | `PLOT` |
| eid | `plot:<name>` |
| title | `PLOT <name> (<kind>, <period>)` |

Reasons (texts `pl_rs_*`):

| reason | result | meaning |
|---|---|---|
| `plot_busy` | skipped | another plot still runs |
| `no_data` | skipped | no data in the period |
| `no_matplotlib` | error | matplotlib or networkx is missing |
| `write` | error | the file could not be written |
| `draw` | error | the drawing failed |

"Run now" is the planner's `sched.trigger`; there is no new facade name.

## 3. Build

`tools/exe_hiddenimports.EXTRA_HIDDEN` names `matplotlib.backends.backend_agg`. The template
`tools/exe/popt_auto_py_to_exe.json` is written again.

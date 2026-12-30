# Command log facade: `cmdlog.page`, event `cmd_log` (PRIO 184 rest c)

As built R83 on `feat/gui-r83-p184-cmdlog` (DEV-GUI, review DEV-Core CORE>GUI-61).
Code: `core/ui_port/cmdlog_port.py`. Window: `gui/cmdlog/` (menu Settings > Command log).
Tests: `tests/test_cmdlog_port_p184.py`, `tests/test_gui_cmdlog_p184.py`.

## Kurzfassung (Deutsch)

Das Fenster „Befehls-Log“ zeigt jeden CLI-Befehl, den PoPT angenommen hat: Knoten, BBS, Converse und die
anderen CLIs. Jede Zeile hat Zeit, Port, Kanal, Call, CLI, Befehl, die maskierten Argumente, das Ergebnis und
das Sysop-Flag.

- **Rechte:** Nur Admins dürfen es öffnen, lokal und im Fern-GUI. Rolle `admin` mit `local_only`, wie das
  Telnet-Zugangslog.
- **Quellen:** die Befehle seit dem Start (ein Ring im Speicher, live über das Event `cmd_log`) oder die Datei
  `cmd<yymmdd>.log` eines früheren Tages, von hinten gelesen.
- **Filter:** „nur BBS“ (CLI `BOX`), Ergebnis und Text.
- **Ändert nichts:** Das Format der Datei gehört DEV-Logs. Die Fassade liest es nur.

## 1. Query `cmdlog.page`

Query, role `admin`, `local_only=True` (a remote admin may, viewer/operator never), `slow=True`.

| Argument | Type | Default | Meaning |
|---|---|---|---|
| `day` | str | `''` | `''` = the ring since this start; `yymmdd` = the file `data/logs/cmd<yymmdd>.log` |
| `before` | float | `0.0` | ring: only rows older than this time stamp (the next page) |
| `pos` | int | `0` | file: read before this byte offset (`0` = from its end; the next page) |
| `limit` | int | `200` | 1..500 rows |
| `res` | str | `''` | only `ok`, `denied`, `unknown` or `ambiguous` |
| `cli` | str | `''` | only this CLI (case ignored, ≤ 16 chars); `BOX` = the filter "only BBS" |
| `text` | str | `''` | part of own call, peer, command or arguments (case ignored, ≤ 64 chars) |

Answer: `{rows: [row, ...], more: bool, before: float, pos: int, days: ['yymmdd', ...]}`.

- `rows` come newest first.
- `more` means older rows exist. Ask again with `before` for the ring or `pos` for a file.
- `days` lists the command log files there, newest first.

Row: `{t, port, ch, own, peer, cli, cmd, args, res, sysop, ip}`.

- `port` is `-1` when unknown; `ch` is `None` when unknown.
- `args` comes exactly as `cli/cli_cmd_log.py` masked it (`CliCmd.log_args`). It is never the raw words, and
  unknown commands carry no arguments.
- `ip` is masked (`cfg.log_helpers.mask_host`), and `''` in rows from a file, because the file line has no IP.

Refused with `ValueError` (the facade answers with its error), before any file is touched:

- `day` that is not empty and not exactly 6 digits; the file name is built by the core (`cmd` + day + `.log` in
  the logs folder), never taken from the input. A path that leaves the logs folder (symlink) is refused
  (`fnc.path_fnc.inside`).
- `limit` outside 1..500, unknown `res`, `cli` > 16 or `text` > 64 characters, negative `before` / `pos`.
- Wrong types are refused by the facade's argument check (`Command.check_args`).

A file is read from its end in blocks of 64 KiB, at most 4 MiB per query. When the budget ends first, `more` is
true and `pos` names where the next page goes on. A line the module does not know is left out, never raised. A
missing file gives no rows.

## 2. Event `cmd_log`

Fields `row` (as above) and `dropped`. Role `admin` (`core/ui_port/roles.KIND_ROLE`).

- At most 20 events a second. Rows beyond that are counted, and the next event carries the count in `dropped`,
  so the window shows a gap (“n left out live – Reload shows them”). The ring keeps every row.
- The listener (`cli_cmd_log.add_listener`) never raises. A failure is logged at most once a minute and never
  stops a command.
- The core attaches the listener at its start (`PoPTCore._init_parts`) and removes it at its end.

## 3. Ring

The ring holds the newest 2000 rows since this start, in memory only. A restart starts it empty; older commands
are in the files.

## 4. Rights inventory and P176

- `tests/rights_facade_inventory.py`: `'cmdlog.page': 'Q:admin:admin'`.
- `tests/gui_compare/iface_args.py`: `'cmdlog.page': {}`.
- `tests/gui_compare/windows.py`: menu id `cmd_log` -> `window:cmd_log`.
- `gui/guiMain/guiMain_ToplevelManager.WINDOW_NEEDS`: `cmd_log` -> `cmdlog.page`. A remote viewer or operator
  gets the message “needs admin” instead of an empty window.

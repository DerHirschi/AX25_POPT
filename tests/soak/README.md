# tests/soak – long runs, not part of the normal run

This folder has no `__init__.py`: `unittest discover` (and every `suite.sh discover -p '*x*'` group) never looks
into it. Each file here runs minutes to hours and is started only by name (TESTWACHE-112/113: the group
`-p '*telnet*'` took the two Telnet soaks along and ran > 72 min until the caller's time limit stopped it).

| File | What | Start |
|---|---|---|
| `soak_telnet_r42.py` | Telnet port soak, real port thread, many clients (~62 min) | `suite.sh tests.soak.soak_telnet_r42` (ws) |
| `soak_telnet_login_r42.py` | Telnet login soak (~10 min) | `suite.sh tests.soak.soak_telnet_login_r42` |
| `gui_longrun.py` | GUI long-run measurement (PRIO 28), not a unit test | `touch tests/soak/.run`, then `suite.sh tests.test_soak_gui_longrun` |
| `kiss_direwolf_longrun.py` | KISS/Direwolf long run (R42 U2c) | by hand, see its header |
| `measure_side_qso_r70.py` | side frames + QSO window leak/load measurement (PRIO 28, R70), a script with `sys.argv` at import, not a unit test (moved from `tests/`: `discover -p '*qso*.py'` loaded it, ValueError) | `suite.sh tests.test_gui_side_qso_leak_r70` |

Durations: `SOAK_MINUTES` / `SOAK_LOGIN_MINUTES` only for a local run - `suite.sh` passes only `POPT_FUNK_*` to the
test hosts, so a remote run uses the defaults.

New long runs go here, not into `tests/` with a name a group pattern can match.

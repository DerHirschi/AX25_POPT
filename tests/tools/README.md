# tests/tools – helper scripts of tests, not tests

This folder has no `__init__.py`: `unittest discover` (and every `suite.sh discover -p '*x*'` group) never looks
into it. The scripts here read `sys.argv` when they are loaded and are started by a test as a subprocess; loaded
as a test module by a group pattern they fail (KOORDINATION>TESTWACHE-184: `-p '*qso*.py'` loaded such a script,
ValueError). `tests/test_tw_helper_scripts_no_argv_r82.py` keeps new ones out of `tests/`.

| File | Started by |
|---|---|
| `two_instance_agent.py` | `tests/test_ax25_disc_two_instances_tw.py` |
| `wizard_e2e_run.py` | `tests/test_wizard_e2e_headless.py` |
| `aprs_r69_e2e_run.py` (imports `wizard_e2e_run` from here) | `tests/test_aprs_r69_port0.py` (TestEndToEnd) |

Long runs (minutes to hours) go to `tests/soak` instead.

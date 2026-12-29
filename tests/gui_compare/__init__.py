"""
PRIO 176 (user 29.12., KOORDINATION>TESTWACHE-125): every window once in the local GUI and once in the real remote
GUI, on the same test core, the contents compared. Two processes, like at the station:

    station.py  process A: a real PoPTCore with fixed test data (seed.py) and its local main window, plus the real
                gui listener on loopback (test accounts: tests/test_gui_net_api_r66) - opens WINDOWS locally
    remote.py   process B: the real remote GUI (gui/remote_connect/remote_start.run_remote, no core and none of the
                area modules in this process) over a NetClient as admin, through a line with LINE_DELAY_S each way
                (line.py) - opens the same WINDOWS
    drive.py    the steps in both: open, settle, take the content (snap.py), close; per window Tk callback errors,
                WARNING/ERROR log lines and Tk rounds over SLOW_S
    windows.py  the windows and how to open them (gui/gui_modules.OWNER, GUI-2>TESTWACHE-4)

tests/test_gui_compare_p176.py starts both, compares and prints the table window x {same, diff, error, slow}.
Calls MD<n>xxx, loopback only, ports from the system (0) or 10093+n.
"""

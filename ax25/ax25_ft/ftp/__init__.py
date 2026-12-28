"""
PoPT FTP server over IP over AX.25 / NET/ROM (PRIO 145, doc/protokolle/ftp_ipoax25.md, DEV-FileTransfer).

ftp_view     the virtual tree: / (file area), /PRIVAT/ (own private folder), /UPLOAD/ (own quarantine folder)
ftp_limits   the hourly byte budgets (call, anonymous, total) and the fetches per hour
ftp_auth     the one-time code login (RFC 6238), replay store and brake; who may log in over radio
ftp_session  the command state machine of one control connection (no sockets)
ftp_server   the second listener on the NET/ROM IP, the passive data ports, one thread per session

Tk-free (Python >= 3.8), standard library only.
"""

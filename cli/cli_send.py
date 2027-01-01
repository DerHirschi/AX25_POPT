"""
CLI output to the other station (SECURITY>CLI-21, AX25-36): an AX25Conn gets from_cli=True,
so a CLI answer (ECHO C BOX, a converse line, ...) never sets a connect or leave expectation.
Only classes with the marker SEND_FROM_CLI take the parameter; L4, Telnet, local and converse
links have other signatures and are called as before.
"""


# R83-1 C10 (KOORDINATION>CORE-354): a Telnet client echoes the typed line with its CR LF itself - the next output of
# the CLI must not begin with one more line break there (one empty line too many after Enter). The CLI sets the mark
# on the connection when an input line ended with CR / LF on a Telnet port (DefaultCLI.cli_exec); the first output
# after it loses ONE leading CR, every output clears the mark. AX.25 links never get the mark.
FRESH_LINE = 'telnet_fresh_line'


def send_cli(conn, data, **kwargs):
    """ conn.send_data(data, **kwargs), with from_cli=True where the class takes it """
    if getattr(conn, FRESH_LINE, False) is True:
        setattr(conn, FRESH_LINE, False)
        if isinstance(data, (bytes, bytearray)) and data[:1] == b'\r':
            data = bytes(data[1:])
            if not data:
                return True
    if getattr(type(conn), 'SEND_FROM_CLI', False) is True:
        kwargs['from_cli'] = True
    return conn.send_data(data, **kwargs)

"""
CLI output to the other station (SECURITY>CLI-21, AX25-36): an AX25Conn gets from_cli=True,
so a CLI answer (ECHO C BOX, a converse line, ...) never sets a connect or leave expectation.
Only classes with the marker SEND_FROM_CLI take the parameter; L4, Telnet, local and converse
links have other signatures and are called as before.
"""


def send_cli(conn, data, **kwargs):
    """ conn.send_data(data, **kwargs), with from_cli=True where the class takes it """
    if getattr(type(conn), 'SEND_FROM_CLI', False) is True:
        kwargs['from_cli'] = True
    return conn.send_data(data, **kwargs)

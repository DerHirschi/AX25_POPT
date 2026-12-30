"""
The station ID '{sw-id-version-flags}' split into its fields (doc/protokolle/cli_station_ident_login.md 2.1).
Pure helper: standard library only, no state (cli.cliStationIdent offers it on; fnc.ansi_strip reads the A with it).
Python >= 3.8.
"""


def split_ident(inner: str):
    """ '{...}' without the braces -> (sw-id, version, flags): flags are the last field, the version the one before,
        the name is the rest (it may hold a '-': PoPT-Conv). Fewer than three fields -> None """
    parts = inner.rsplit('-', 2)
    if len(parts) < 3 or not parts[0]:
        return None
    return parts[0], parts[1], parts[2]

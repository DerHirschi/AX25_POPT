"""
SQL exceptions. They do not log themselves (log guide): the place that handles them writes one
line, str(exception) carries the reason.
"""


class SQLConnectionError(Exception):
    def __init__(self, er=''):
        super().__init__(er)


class SQLSyntaxError(Exception):
    def __init__(self, er=''):
        super().__init__(er)


class SQLIntegrityError(SQLSyntaxError):
    """ Constraint violated (UNIQUE, PRIMARY KEY, NOT NULL). Subclass of SQLSyntaxError: old handlers still match. """


class SQLDataError(SQLSyntaxError):
    """ Value does not fit the column or cannot be bound. """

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

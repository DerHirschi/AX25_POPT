""" Converse (conversd, Ping-Pong like TNN): Tk-free core.

engine.ConverseEngine holds users and channels; frontends (cli/cliConv.py) feed it
input lines and hand it a sink for the output. No Tk, no GUI imports here.
"""
from converse.engine import ConverseEngine

__all__ = ['ConverseEngine']

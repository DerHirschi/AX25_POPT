"""
PoPT without GUI (server, 24/7). Same as: python3 PoPT.py --nogui

Entry point for the console build (PoPT-Core.exe); it does not need tkinter.
Stop with Ctrl+C or SIGTERM (Windows: Ctrl+C, Ctrl+Break, closing the console):
data is saved and the ports are closed. A second stop request exits at once.
"""
import sys

from PoPT import main_guarded

if __name__ == '__main__':
    # main_guarded: exit guard, safe console streams and the restart (request_restart) like PoPT.py
    sys.exit(main_guarded(nogui=True))

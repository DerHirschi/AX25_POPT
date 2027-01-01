"""
P4 (exe build, Cleanup part 3): the frozen exe (auto-py-to-exe / PyInstaller) works in the folder of its own
program file. The paths of PoPT ('data/', 'cfg' files) are relative to the working folder; a start from a
desktop link or another folder used another one - a new, empty data folder, or nothing could be written.

Runs before the first cfg import (PoPT.py, at the very top), so: standard library only, no logger yet.
A script start (python PoPT.py) is unchanged.
"""
import os
import sys

TEXT = ('PoPT kann seinen Programmordner nicht benutzen:\n{folder}\n\n{reason}\n\n'
        'PoPT braucht dort Schreibrechte (Ordner data/). Bitte PoPT in einen Ordner mit Schreibrechten '
        'kopieren, z. B. in den eigenen Benutzerordner.\n\n'
        '---\n\n'
        'PoPT cannot use its program folder:\n{folder}\n\n{reason}\n\n'
        'PoPT needs write access there (folder data/). Please copy PoPT to a folder you can write to, '
        'e.g. your own user folder.')


def exe_folder(frozen=None, executable=None) -> str:
    """ folder of the frozen exe, '' for a script start """
    frozen = getattr(sys, 'frozen', False) if frozen is None else frozen
    if not frozen:
        return ''
    return os.path.dirname(os.path.abspath(executable or sys.executable))


def enter_exe_folder(frozen=None, executable=None, chdir=os.chdir) -> str:
    """ Frozen exe: change into its folder and check that it can be written. Returns '' when fine (or a
    script start), else the message for the user (both languages: the config with the language is not
    loaded yet). """
    folder = exe_folder(frozen, executable)
    if not folder:
        return ''
    try:
        chdir(folder)
    except OSError as ex:
        return TEXT.format(folder=folder, reason=f'{type(ex).__name__}: {ex}')
    probe = os.path.join(folder, f'.popt_write_test_{os.getpid()}')
    try:
        with open(probe, 'w', encoding='utf-8') as f:
            f.write('x')
        os.remove(probe)
    except OSError as ex:
        return TEXT.format(folder=folder, reason=f'{type(ex).__name__}: {ex}')
    return ''


def show_and_exit(text: str, code: int = 2):
    """ The message on stderr and in a message box (a desktop start has no console), then end """
    try:
        print(text, file=sys.stderr)
    except Exception:       # noqa: a windowed exe may have no stderr
        pass
    try:
        import tkinter
        from tkinter import messagebox
        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror('PoPT', text, parent=root)
        root.update_idletasks()     # R83 Mac: an event round before destroy (Tk 9 aqua, showRootWindow)
        root.destroy()
    except Exception:       # noqa: no display: stderr is all there is
        pass
    sys.exit(code)

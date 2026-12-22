"""
by Grok3 AI
KOORDINATION>GUI-92 round 1: tk_popup closes the menu itself, so the menu no longer binds <Button-1>/<FocusOut>
on the window (its unbind removed every other binding of these events there), no longer disables the menu bar,
and binds with add='+' (Button-3; on macOS Button-2 and Ctrl+click). Plain Cut/Copy/Paste menus for fields
without a menu of their own come from gui/gui_classes/guiCL_text_menu.py.
PRIO 67: being phased out. Plain Cut/Copy/Paste menus are not needed (the class menu above does it); menus with
entries of their own use gui/gui_classes/guiCL_object_menu.ObjectMenu. Left: BBS, UserDB, station and beacon
settings (stage 2, their owners).
"""
import tkinter as tk


class ContextMenu:
    def __init__(self, widget):
        self._widget = widget
        self._root = widget.winfo_toplevel()
        self._menu = tk.Menu(widget, tearoff=0)
        self.is_menu_active = False  # True while the menu is shown
        self._bind_context_menu()

    def add_item(self, label, command):
        """Fügt ein Menüelement hinzu"""
        self._menu.add_command(label=label, command=lambda: [command(), self._cleanup()])

    def add_check(self, label, variable, command, accelerator=''):
        """Adds a check entry bound to a Tk variable (e.g. the menu bar on/off, GUI-31)"""
        self._menu.add_checkbutton(label=label, variable=variable, accelerator=accelerator,
                                   command=lambda: [command(), self._cleanup()])

    def add_separator(self):
        """Fügt einen Separator hinzu"""
        self._menu.add_separator()

    def add_submenu(self, label):
        """Fügt ein Untermenü hinzu und gibt das Untermenü-Objekt zurück"""
        submenu = tk.Menu(self._menu, tearoff=0)
        self._menu.add_cascade(label=label, menu=submenu)
        return submenu

    def _show(self, event):
        """Zeigt das Kontextmenü an der Mausposition"""
        self.is_menu_active = True
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        except tk.TclError:
            self._cleanup()
        finally:
            try:
                self._menu.grab_release()
            except tk.TclError:
                pass
        return 'break'

    def _cleanup(self):
        """ the menu is closed """
        self.is_menu_active = False

    def _bind_context_menu(self):
        """Bindet das Rechtsklick-Event an das Widget"""
        if self._widget.tk.call('tk', 'windowingsystem') == 'aqua':
            seqs = ('<Button-2>', '<Control-Button-1>')
        else:
            seqs = ('<Button-3>',)
        for seq in seqs:
            self._widget.bind(seq, self._show, add='+')

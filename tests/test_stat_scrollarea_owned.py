"""CLEANUP>R39 (B-0369 pattern): the statistics ScrollArea is built anew on every view change; its wheel
bindings must not leave a Tcl command (holding the area with all panels) behind when it is destroyed."""
import tkinter as tk
import unittest


class TestScrollAreaOwned(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def commands(self) -> int:
        return len(self.root.tk.splitlist(self.root.tk.call('info', 'commands')))

    def test_no_command_left_after_destroy(self):
        from gui.plots.statistic.window import ScrollArea
        area = ScrollArea(self.root)
        area.destroy()
        self.root.update()
        before = self.commands()
        for _ in range(5):
            area = ScrollArea(self.root)
            area.pack()
            self.root.update()
            tag = area._tag
            self.assertTrue(self.root.bind_class(tag, '<Button-4>'))
            area.destroy()
            self.root.update()
            self.assertFalse(self.root.bind_class(tag, '<Button-4>'), 'binding removed with the area')
        self.assertLessEqual(self.commands(), before)


if __name__ == '__main__':
    unittest.main()

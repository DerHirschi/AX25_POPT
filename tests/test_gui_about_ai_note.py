"""About window: note on the use of AI tools (user decision 2026-12-21), in every language, no model or product name."""
import re
import tkinter as tk
import unittest

from cfg.string_tab import STR_TABLE


class TestAboutAiNote(unittest.TestCase):
    def test_text_in_every_language(self):
        texts = STR_TABLE['about_ai_note']
        self.assertEqual(len(texts), len(STR_TABLE['rt_chk_constatus']))
        self.assertTrue(all(t.strip() for t in texts))
        self.assertEqual(texts[1], 'Substantially reworked and extended with the help of AI tools '
                                   '(not fully AI-generated). Logo: AI-generated.')

    def test_no_model_or_product_name(self):
        names = re.compile(r'claude|anthropic|openai|chatgpt|gpt|gemini|copilot|llama|mistral|midjourney|'
                           r'dall-e|stable diffusion', re.I)
        for text in STR_TABLE['about_ai_note']:
            self.assertIsNone(names.search(text), text)

    def test_shown_in_the_about_window(self):
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        root.withdraw()
        try:
            from gui.guiAbout import About

            class Main:                     # the GUI main class only lends its Tk root here
                main_win = root
            win = About(Main())
            win.update_idletasks()
            texts = []

            def walk(widget):
                for child in widget.winfo_children():
                    try:
                        texts.append(str(child.cget('text')))
                    except tk.TclError:
                        pass
                    walk(child)
            walk(win)
            self.assertTrue(any(t in STR_TABLE['about_ai_note'] for t in texts))
            self.assertGreaterEqual(win.winfo_height() or 640, win.winfo_reqheight())
            win.destroy_win()
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()

"""Gap audit R78 B6: the tabs "Mail-Server" / "Mail-Zugang" (POP3, NNTP, SMTP) are shipped in 11 languages: every
mailsrv_* / mailacc_* text has its row in _TR_BBS (NL .. ESP) and no longer falls back to English; the fields of
every language are those of English (a translation never drops or adds a placeholder) and line breaks / CR stay."""
import string
import unittest

import cli  # noqa: F401
from cfg import string_tab_bbs as sb

LANGS = ('NL', 'FR', 'CZ', 'PL', 'PT', 'IT', 'RU', 'UA', 'ESP')


def keys():
    return sorted(k for k in sb._DE_EN if k.startswith(('mailsrv_', 'mailacc_')))


def fields(text: str) -> list:
    return sorted(name for _lit, name, _spec, _conv in string.Formatter().parse(text) if name is not None)


class MailSrvLangs(unittest.TestCase):
    def test_every_key_translated(self):
        self.assertGreaterEqual(len(keys()), 117)
        self.assertEqual([k for k in keys() if k not in sb._TR_BBS], [])
        for key in keys():
            with self.subTest(key):
                row = sb._TR_BBS[key]
                self.assertEqual(len(row), len(LANGS))
                self.assertTrue(all(isinstance(t, str) and t.strip() for t in row))
                self.assertEqual(sb.STR_TABLE_BBS[key][2:], tuple(row))

    def test_not_english_everywhere(self):
        """ a row is a translation: most of the 9 texts differ from English (POP3 / NNTP labels may stay) """
        english_rows = [k for k in keys() if sum(t == sb._DE_EN[k][1] for t in sb._TR_BBS[k]) == len(LANGS)]
        self.assertLessEqual(len(english_rows), 8, english_rows)

    def test_same_fields_and_breaks(self):
        for key in keys():
            en = sb._DE_EN[key][1]
            for lang, text in zip(LANGS, sb._TR_BBS[key]):
                with self.subTest(key=key, lang=lang):
                    self.assertEqual(fields(text), fields(en))
                    self.assertEqual((text.count('\r'), text.count('\n')), (en.count('\r'), en.count('\n')))

    def test_labels_stay_short(self):
        """ the labels sit in a tight form (fit test at +10 % fonts): at most the English length + 6 """
        for key in keys():
            en = sb._DE_EN[key][1]
            if '_tip_' in key or len(en) > 24 or not en.endswith(':'):
                continue
            for lang, text in zip(LANGS, sb._TR_BBS[key]):
                with self.subTest(key=key, lang=lang):
                    self.assertLessEqual(len(text), len(en) + 6, text)


if __name__ == '__main__':
    unittest.main()

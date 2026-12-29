""" WEB-151 / CORE>WEB-19: AsyncTickets.rebind_job - a slow query asked again after its result transfer was gone
moves its ticket to the new job; the old job hits no ticket any more. """
import unittest

from core.ui_port.async_tickets import AsyncTickets


class TestRebind(unittest.TestCase):
    def book(self):
        book = AsyncTickets(8)
        got = []
        ticket = book.new('zz.q', lambda ok, error, value: got.append((ok, error, value)))
        book.bind_job(ticket, 7)
        return book, ticket, got

    def test_rebind(self):
        book, ticket, got = self.book()
        self.assertTrue(book.rebind_job(ticket, 7, 9))
        self.assertTrue(book.answer_job(9, True, '', 'v'))
        book.poll()
        self.assertEqual(got, [(True, '', 'v')])

    def test_wrong_old_id(self):
        book, ticket, _ = self.book()
        self.assertFalse(book.rebind_job(ticket, 8, 9))
        self.assertFalse(book.answer_job(9, True))                 # nothing changed
        self.assertTrue(book.answer_job(7, True))

    def test_new_id_taken(self):
        book, ticket, _ = self.book()
        other = book.new('zz.other', lambda *a: None)
        book.bind_job(other, 9)
        self.assertFalse(book.rebind_job(ticket, 7, 9))
        self.assertTrue(book.answer_job(7, True))                  # still on its old job

    def test_old_job_hits_nothing_after_rebind(self):
        book, ticket, got = self.book()
        self.assertTrue(book.rebind_job(ticket, 7, 9))
        self.assertFalse(book.answer_job(7, False, 'late'))        # P151-6: an old id never answers it
        book.poll()
        self.assertEqual(got, [])

    def test_unknown_ticket(self):
        book, _, _ = self.book()
        self.assertFalse(book.rebind_job(999, 7, 9))


if __name__ == '__main__':
    unittest.main()

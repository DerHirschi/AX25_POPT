"""
R59 (KOORDINATION>USERDB-77/78): UserDB.UserDBmain makes the User-DB of the process at its first use, no longer at
the import. A test module that wants it made in the root folder of the test copy (not later in a test's temp dir:
all PoPT paths are relative) imports this module - as the import of UserDBmain did before.
"""
import UserDB.UserDBmain

USER_DB = UserDB.UserDBmain.get_user_db()

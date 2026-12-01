from closing.assemble import assemble_entries
from closing.coverage import verify_coverage
from closing.history import store_closing
from reading.actuals import read_session_actuals
from reading.sessions import get_session


def seal_closing(db, session):
    get_session(db, session)
    receipts = read_session_actuals(db, session)
    verified = verify_coverage(db, session, receipts)
    return store_closing(db, session, assemble_entries(verified))

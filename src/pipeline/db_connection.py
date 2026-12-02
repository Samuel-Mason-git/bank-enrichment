"""Whether a long-lived database connection is still usable, for the three
places that keep one: the server, the pipeline and dashboard, and the agent."""
import psycopg
from psycopg.pq import TransactionStatus


def has_dropped(con: psycopg.Connection) -> bool:
    """True if the connection is gone and must be made again.

    closed and broken alone only say so after a query has failed on it. When
    the database shuts down, its goodbye is already waiting unread on the
    socket, so read what's there first. That asks the server nothing, so it
    costs no round trip. It can't see a network that went silent without a
    goodbye: that still shows only when a query fails."""
    if con.closed or con.broken:
        return True
    # In use by another thread: not ours to read from, and its query will tell.
    if not con.lock.acquire(blocking=False):
        return False
    try:
        # Mid-transaction, a new connection would lose the work so far.
        if con.pgconn.transaction_status == TransactionStatus.IDLE:
            # Twice: the first may read only the server's parting message, the
            # second then finds the end of the stream.
            con.pgconn.consume_input()
            con.pgconn.consume_input()
    except psycopg.OperationalError:
        return True
    finally:
        con.lock.release()
    return con.closed or con.broken

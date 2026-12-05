"""Where LangGraph keeps its state.

With DATABASE_URL set, conversations and pending imports are checkpointed to
PostgreSQL and survive restarts. Without it they live in memory. A URL that is
set but unreachable is an error: silently falling back would lose data.
"""
import os
from typing import Callable

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

CONNECT_TIMEOUT_SECONDS = 10


def open_checkpointer(url: str | None = None) -> tuple[BaseCheckpointSaver, Callable[[], None]]:
    """Return (checkpointer, close). `url` defaults to the DATABASE_URL variable."""
    url = os.getenv("DATABASE_URL", "") if url is None else url
    if not url.strip():
        return InMemorySaver(), lambda: None

    # Imported here so the app runs without the Postgres packages in memory mode.
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    # An unencoded "@" in the password makes part of it look like the host name,
    # which the driver would then write to the log. Refuse before connecting.
    if url.count("@") > 1:
        raise RuntimeError("DATABASE_URL has more than one '@'. Write '@' in the password as %40.")

    pool = ConnectionPool(
        url.strip(),
        min_size=1,
        max_size=10,
        # prepare_threshold=0 as in PostgresSaver.from_conn_string
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": 0},
        check=ConnectionPool.check_connection,  # replace connections the server dropped
        open=False,
    )
    try:
        pool.open(wait=True, timeout=CONNECT_TIMEOUT_SECONDS)
        saver = PostgresSaver(pool)
        saver.setup()  # creates or migrates the checkpoint tables; safe to repeat
    except Exception as e:
        pool.close()
        # The URL holds a password, so it is not included in the message.
        raise RuntimeError(
            "DATABASE_URL is set but PostgreSQL could not be initialised. "
            "Check the server and the URL, or remove DATABASE_URL to use in-memory state."
        ) from e
    return saver, pool.close

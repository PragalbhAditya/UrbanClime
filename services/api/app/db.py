from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """One transaction per request: committed when the route returns, rolled back when it raises.

    A route that waits for something outside calls db.commit() first, which hands the connection back."""
    with SessionLocal() as session:
        yield session
        session.commit()


# scope="function" commits before the response is sent, so a failed commit can't be reported as success.
Db = Annotated[Session, Depends(get_db, scope="function")]

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.db import engine
from tests.conftest import recreate_database


def test_migrations_go_down_and_up_and_match_the_models(database):
    """Runs in this worker's own database, and leaves it migrated for the tests that follow."""
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    engine.dispose()
    tables = set(inspect(engine).get_table_names()) - {"alembic_version", "spatial_ref_sys"}
    assert tables == set()

    recreate_database()
    engine.dispose()
    command.upgrade(config, "head")
    command.check(config)  # raises if the models and migrations differ
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT PostGIS_Version()")).startswith("3.")

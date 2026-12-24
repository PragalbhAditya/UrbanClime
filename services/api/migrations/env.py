from alembic import context

from app.db import engine
from app.geometry import Geometry
from app.models import Base

engine.dialect.ischema_names["geometry"] = Geometry  # so a changed geometry column is noticed


def ours(object, name, type_, reflected, compare_to) -> bool:
    """Leave PostGIS's own tables alone."""
    return not (type_ == "table" and reflected and compare_to is None and name == "spatial_ref_sys")


with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, include_object=ours)
    with context.begin_transaction():
        context.run_migrations()

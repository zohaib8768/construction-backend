import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from app.accounts import models as accounts  # noqa: F401
from app.agent import models as agent  # noqa: F401
from app.assistant import models as assistant  # noqa: F401
from app.audit import models as audit  # noqa: F401
from app.core.config import get_settings
from app.core.db import Base
from app.design import models as design  # noqa: F401
from app.estimating import models as estimating  # noqa: F401
from app.models import ifc_models as ifc  # noqa: F401
from app.models import models as assets  # noqa: F401
from app.models import revision_models as revisions  # noqa: F401
from app.projects import models as projects  # noqa: F401
from app.quantities import models as quantities  # noqa: F401
from app.reports import revision_models as reviews  # noqa: F401
from app.scenarios import models as scenarios  # noqa: F401
from app.scheduling import models as scheduling  # noqa: F401
from app.sitetwin import models as sitetwin  # noqa: F401
from app.sitetwin import registration_models as site_registrations  # noqa: F401

config = context.config
target_metadata = Base.metadata


def run_migrations(connection):
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def online():
    engine = create_async_engine(get_settings().database_url)
    async with engine.connect() as connection:
        await connection.run_sync(run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(
        url=get_settings().database_url, target_metadata=target_metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(online())

from sqlalchemy import create_engine, pool

import gorumi.accounts  # noqa: F401
import gorumi.product_models  # noqa: F401
from alembic import context
from gorumi.config import Settings
from gorumi.database import Base

config = context.config
url = Settings().database_url
if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()

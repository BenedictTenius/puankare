from alembic import context

from src.services import identity  # noqa: F401 — register ORM tables
from src.services.accounts import models as accounts  # noqa: F401 — register ORM tables
from src.services.billing import models as billing  # noqa: F401
from src.services.campaigns import models as campaigns  # noqa: F401
from src.services.delivery import models as delivery  # noqa: F401
from src.services.database import Base, engine
from src.services.decisions import models as decisions  # noqa: F401
from src.services.events import models as events  # noqa: F401 — register ORM tables
from src.services.finance import models as finance  # noqa: F401
from src.services.integrations import models as integrations  # noqa: F401
from src.services.knowledge import models as knowledge  # noqa: F401

target_metadata = Base.metadata

with engine().connect() as connection:
    context.configure(
        connection=connection, target_metadata=target_metadata, compare_type=True
    )
    with context.begin_transaction():
        context.run_migrations()

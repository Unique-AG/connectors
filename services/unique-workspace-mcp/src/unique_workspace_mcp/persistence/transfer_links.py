from datetime import datetime

from sqlalchemy import DateTime
from sqlalchemy import LargeBinary
from sqlalchemy import Text
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from unique_workspace_mcp.persistence.models import Base


class TransferLinkRow(Base):
    """An unused transfer link. It takes the link itself to read `sealed`."""

    __tablename__: str = "transfer_links"

    key_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    sealed: Mapped[bytes] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class ServiceCategory:
    id: UUID
    name: str
    requires_jewelry_metrics: bool
    created_at: datetime

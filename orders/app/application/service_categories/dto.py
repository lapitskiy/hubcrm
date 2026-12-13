from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CreateServiceCategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    requires_jewelry_metrics: bool = False


class UpdateServiceCategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    requires_jewelry_metrics: bool = False


class ServiceCategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    requires_jewelry_metrics: bool
    created_at: datetime

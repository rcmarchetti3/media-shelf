import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field

# Trimmed, and blank means none
TheaterName = Annotated[
    str | None, Field(max_length=200), AfterValidator(lambda v: (v or "").strip() or None)
]


class CollectionItemCreate(BaseModel):
    media_type: str = Field(pattern="^(vinyl|book|show|movie|documentary|audiobook|game)$")
    external_id: str | None = None  # Optional for manually added items
    title: str = Field(max_length=500)
    image_url: str | None = None
    metadata: dict = Field(default_factory=dict)
    rating: int | None = Field(None, ge=1, le=5)
    status: str | None = None
    notes: str | None = None
    tags: list[str] = Field(default_factory=list)
    is_favorite: bool = False
    seen_in_theaters: bool = False
    theater: TheaterName = None
    finished_at: datetime | None = None


class CollectionItemUpdate(BaseModel):
    image_url: str | None = None
    metadata: dict | None = None
    rating: int | None = Field(None, ge=1, le=5)
    status: str | None = None
    notes: str | None = None
    tags: list[str] | None = None
    is_favorite: bool | None = None
    seen_in_theaters: bool = False  # only applied when sent
    theater: TheaterName = None
    finished_at: datetime | None = None


class CollectionItemResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    media_type: str
    external_id: str | None
    title: str
    image_url: str | None
    metadata: dict = Field(validation_alias="metadata_")
    rating: int | None
    status: str | None
    notes: str | None
    tags: list[str]
    is_favorite: bool
    seen_in_theaters: bool
    theater: str | None = None
    added_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None
    added_by_name: str | None = None
    # Vinyl only; filled in by the item detail endpoint
    last_played_at: datetime | None = None
    play_count: int = 0

    model_config = {"from_attributes": True, "populate_by_name": True}


class CollectionListResponse(BaseModel):
    items: list[CollectionItemResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class CollectionStatsResponse(BaseModel):
    total: int
    vinyl: int = 0
    book: int = 0
    movie: int = 0
    show: int = 0
    documentary: int = 0
    audiobook: int = 0
    game: int = 0

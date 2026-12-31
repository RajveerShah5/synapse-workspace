"""Read-side contract. A page is the transaction and recovery boundary."""

from dataclasses import dataclass
from typing import Annotated, Literal, Protocol

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    StringConstraints,
    model_validator,
)

Name = Annotated[str, StringConstraints(strict=True, min_length=1)]


class Content(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    author: Name
    title: Name
    body: Name


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    event_id: Name
    changed_at: AwareDatetime
    external_id: Name
    operation: Literal["create", "edit", "access", "delete"]
    content: Content | None = None
    readers: tuple[Name, ...] | None = None
    key: Name | None = None
    location: Name | None = None
    case_name: Name | None = None

    @model_validator(mode="after")
    def validate_operation(self):
        if (self.content is not None) != (self.operation in ("create", "edit")):
            raise ValueError(
                "Expected a complete content snapshot only on create or edit"
            )
        if (self.readers is not None) != (self.operation in ("create", "access")):
            raise ValueError("Expected a complete grant set only on create or access")
        if self.readers and len(set(self.readers)) != len(self.readers):
            raise ValueError("Duplicate grant")
        if self.operation == "create" and not (
            self.key and self.location and self.case_name
        ):
            raise ValueError("Missing creation metadata")
        return self


@dataclass(frozen=True)
class Cursor:
    position: int = 0
    prefix_hash: str = ""


@dataclass(frozen=True)
class Page:
    changes: tuple[Change, ...]
    end: Cursor
    more: bool


class Connector(Protocol):
    org: str
    provider: str

    def page(self, cursor: Cursor, limit: int) -> Page: ...

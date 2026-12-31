"""Evidence-local extractions. Nothing here reads the case label or evaluation files."""

import re
from datetime import UTC, datetime
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, computed_field


class Fact(BaseModel):
    subject: str
    predicate: str
    object: str
    kind: Literal["verified", "inferred", "uncertain"] = "inferred"
    confidence: float = 0.85
    field: str = "body"
    start: int
    end: int
    valid_from: str | None = None
    valid_to: str | None = None

    @computed_field
    @property
    def canonical(self) -> str:
        return canonical(self.predicate, self.object)


# Small curated alias directory. A query can only resolve names mentioned in visible records.
ALIASES = {
    "Acme": ("Acme", "Acme Corp", "Acme Corporation"),
    "Lumen": ("Lumen", "Lumen Labs"),
    "Beacon": ("Beacon",),
}
ISSUE = re.compile(
    r"(?:#|\b(?:issue|ticket)[ \t]+(?:no\.?[ \t]+)?)(\d{1,12})\b(?![-./,]\d)",
    re.IGNORECASE,
)
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
MONTH_NUMBERS = {
    alias.lower(): i for i, name in enumerate(MONTHS, 1) for alias in (name, name[:3])
}
MONTH = "(?:" + "|".join(MONTH_NUMBERS) + ")"
TRANSFER = re.compile(
    rf"([A-Z][\w-]*) took ownership from ([A-Z][\w-]*) on ((?i:{MONTH}) \d{{1,2}})\b"
)


def canonical(predicate, value):
    cleaned = " ".join(value.split())
    if predicate == "references" and (match := ISSUE.fullmatch(cleaned)):
        return "#" + match[1]
    if predicate == "mentions customer":
        for name, aliases in ALIASES.items():
            if any(alias.casefold() == cleaned.casefold() for alias in aliases):
                return name
    return cleaned


def date_in(value: str, year: int) -> str | None:
    iso = re.search(r"\b20[0-9]{2}-[0-9]{2}-[0-9]{2}\b", value)
    if iso:
        try:
            return datetime.fromisoformat(iso[0]).date().isoformat()
        except ValueError:
            return None
    match = re.search(
        rf"\b({MONTH})\.? (\d{{1,2}})(?:,? (20\d\d))?\b", value, re.IGNORECASE
    )
    if match:
        try:
            return (
                datetime(
                    int(match[3] or year),
                    MONTH_NUMBERS[match[1].lower()],
                    int(match[2]),
                    tzinfo=UTC,
                )
                .date()
                .isoformat()
            )
        except ValueError:
            return None
    return None


def extract(
    provider: str, external_id: str, body: str, author: str, when: datetime
) -> list[dict]:
    facts = []
    doc = f"{provider}/{external_id}"

    def add(predicate, obj, span, **kwargs):
        facts.append(
            Fact(
                subject=doc,
                predicate=predicate,
                object=obj,
                start=span[0],
                end=span[1],
                **kwargs,
            ).model_dump(exclude={"canonical"})
        )

    add(
        "authored by",
        author,
        (0, len(author)),
        field="author",
        kind="verified",
        confidence=1,
    )
    if provider == "github":
        add(
            "tracks",
            "#" + external_id.split("/")[-1],
            (0, len(external_id)),
            field="external_id",
            kind="verified",
            confidence=1,
        )
    for match in ISSUE.finditer(body):
        if match.start() and re.match(r"\w", body[match.start() - 1]):
            continue
        # Preserve the exact quoted span. Resolve its normalized number only
        # when looking up the relationship, never as a workflow permission.
        add(
            "references",
            match[0],
            match.span(),
            confidence=0.98 if match[0].startswith("#") else 0.9,
        )
    for customer, aliases in ALIASES.items():
        match = re.search(
            r"\b(?:"
            + "|".join(map(re.escape, sorted(aliases, key=len, reverse=True)))
            + r")\b",
            body,
            re.IGNORECASE,
        )
        if match:
            add("mentions customer", customer, match.span())
    for match in re.finditer(r"(?m)^Customer: ([A-Za-z0-9 -]+)$", body):
        add("mentions customer", match[1].strip(), match.span(1))
    for match in re.finditer(r"(?m)^(Assignee|Team|Status): ([^\n]{1,70})$", body):
        label = {"Assignee": "assigned to", "Team": "owned by", "Status": "status"}[
            match[1]
        ]
        add(label, match[2], match.span(), confidence=0.95)
    for match in re.finditer(r"(?m)^Project: ([^\n]{1,70})$", body):
        add("part of", match[1].strip(), match.span(1))
    for match in re.finditer(r"(?m)^Depends on: (#[0-9]{1,12})$", body):
        add("depends on", match[1], match.span())
    # Dated decisions in one source form a sequence. Other sources can disagree.
    decisions = []
    for match in re.finditer(
        r"(?m)^Decision (20[0-9]{2}-[0-9]{2}-[0-9]{2}): ([^\n]{1,400})$", body
    ):
        stamp = date_in(match[1], when.year)
        if stamp:
            decisions.append((stamp, match))
    decisions.sort(key=lambda item: item[0])
    dates = sorted({d for d, _ in decisions})
    ends = dict(pairwise(dates))
    for date, match in decisions:
        add("decided", match[2], match.span(), valid_from=date, valid_to=ends.get(date))
    transfers = []
    for match in TRANSFER.finditer(body):
        stamp = date_in(match[3], when.astimezone(UTC).year)
        if stamp:
            transfers.append((stamp, match))
    transfers.sort(key=lambda item: item[0])
    if transfers:
        facts = [
            f
            for f in facts
            if f["predicate"] != "owned by" or f["object"] != transfers[-1][1][1]
        ]
    for i, (date, match) in enumerate(transfers):
        if not i or transfers[i - 1][1][1] != match[2]:
            add(
                "owned by",
                match[2],
                match.span(),
                valid_to=date,
                valid_from=transfers[i - 1][0] if i else None,
            )
        end = (
            transfers[i + 1][0]
            if i + 1 < len(transfers) and transfers[i + 1][1][2] == match[1]
            else None
        )
        add("owned by", match[1], match.span(), valid_from=date, valid_to=end)
    for match in re.finditer(r"(?i)\b(Salesforce|webhook[s]?|CSV)\b", body):
        add("mentions service", match[0].lower().removesuffix("s"), match.span())
        break
    for match in re.finditer(
        r"(?i)[^.!?\n]*(?:looks similar|unconfirmed|may be|could be)[^.!?\n]*", body
    ):
        add(
            "uncertain cause",
            match[0].strip(),
            match.span(),
            kind="uncertain",
            confidence=0.45,
        )
    return facts


def active(fact: dict, as_of: str | None) -> bool:
    if not as_of:
        return not fact["valid_to"]
    return (not fact["valid_from"] or fact["valid_from"] <= as_of) and (
        not fact["valid_to"] or as_of < fact["valid_to"]
    )

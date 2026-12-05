from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    field_validator,
)

Key = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$"
    ),
]
Title = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=240, pattern=r"^[^\x00]+$"
    ),
]
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00]+$"
    ),
]
Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")]
VersionKey = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$"
    ),
]
Excerpt = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=4000, pattern=r"^[^\x00]+$"
    ),
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Scope(Input):
    product_refs: list[Key] = Field(default_factory=list, max_length=30)
    plan_refs: list[Key] = Field(default_factory=list, max_length=30)
    versions: list[Key] = Field(default_factory=list, max_length=30)
    modes: list[Key] = Field(default_factory=list, max_length=30)

    @field_validator("*")
    @classmethod
    def normalize(cls, items):
        return sorted(set(items))


class SourceInput(Input):
    key: Code
    name: Name


class FeatureInput(Input):
    key: Key
    name: Name
    terms: list[Key] = Field(min_length=1, max_length=30)

    @field_validator("terms")
    @classmethod
    def normalize(cls, terms):
        return sorted({term.casefold() for term in terms})


class VersionInput(Input):
    key: VersionKey
    title: Title
    body: Annotated[
        str, StringConstraints(min_length=1, max_length=160000, pattern=r"^[^\x00]+$")
    ]
    source_published_at: AwareDatetime
    source_url: HttpUrl | None = None
    default_scope: Scope = Field(default_factory=Scope)

    @field_validator("body")
    @classmethod
    def paragraphs_exist(cls, body):
        if not body.strip():
            raise ValueError("Пустой документ.")
        return body.replace("\r\n", "\n").replace("\r", "\n")

    @field_validator("source_url")
    @classmethod
    def source_link(cls, url):
        if url and (url.username or url.password):
            raise ValueError("Укажите ссылку без данных доступа.")
        return url


class DocumentInput(Input):
    source_id: UUID
    external_id: Key
    version: VersionInput


class Activate(Input):
    expected_active_id: UUID | None


class Candidate(Input):
    draft_id: UUID
    fragment_no: int = Field(ge=1)
    feature_ref: Key
    text: Excerpt


class Publish(Input):
    text: Excerpt
    scope: Scope
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None


class Selection(Input):
    fact_ids: list[UUID] = Field(min_length=1, max_length=50)

    @field_validator("fact_ids")
    @classmethod
    def unique(cls, items):
        return sorted(set(items))


class SaveDraft(Selection):
    draft_id: UUID


class ReviewDraft(Selection):
    base_revision: int = Field(ge=1)


class SourceView(SourceInput):
    id: UUID


class SourcePage(BaseModel):
    items: list[SourceView]
    total: int


class FeaturePage(BaseModel):
    items: list[FeatureInput]
    total: int


class VersionView(BaseModel):
    id: UUID
    document_id: UUID
    key: str
    ordinal: int
    title: str
    source_url: str | None
    source_published_at: datetime
    imported_at: datetime
    activated_at: datetime | None
    ended_at: datetime | None
    end_reason: str | None
    default_scope: Scope


class FactView(BaseModel):
    id: UUID
    version_id: UUID
    fragment_no: int
    feature_ref: str
    candidate_text: str
    approved_text: str | None
    scope: Scope
    valid_from: datetime
    valid_until: datetime | None
    approved_at: datetime | None
    approved_by: UUID | None
    withdrawn_at: datetime | None
    withdrawal_reason: str | None


class FragmentView(BaseModel):
    number: int
    text: str


class VersionDetail(VersionView):
    total_facts: int
    fragments: list[FragmentView]
    facts: list[FactView]


class DocumentRow(BaseModel):
    id: UUID
    source_id: UUID
    source_name: str
    external_id: str
    title: str
    version_count: int
    latest_version_id: UUID
    active_version_id: UUID | None
    withdrawn_at: datetime | None


class DocumentPage(BaseModel):
    items: list[DocumentRow]
    total: int


class DocumentDetail(DocumentRow):
    versions: list[VersionView]


class UsageProof(BaseModel):
    event_id: UUID
    source: str
    external_id: str
    occurred_at: datetime
    result: str


class ScopeProof(BaseModel):
    kind: Literal["environment", "subscription", "order"]
    reference: str
    product_ref: str
    plan_ref: str | None = None
    product_version: str | None = None
    mode: str | None = None
    event_ids: list[UUID]


class Evidence(BaseModel):
    fact_id: UUID
    text: str
    feature_ref: str
    usage: UsageProof
    scope: Scope
    scope_proof: ScopeProof | None
    valid_from: datetime
    valid_until: datetime | None
    approved_at: datetime
    document_id: UUID
    document_title: str
    version_id: UUID
    version_key: str
    source_name: str
    source_url: str | None
    source_published_at: datetime
    fragment_no: int
    fragment_text: str


class EvidencePage(BaseModel):
    as_of: datetime
    known_at: datetime
    items: list[Evidence]
    total: int


class DraftRow(BaseModel):
    id: UUID
    account_id: UUID
    account_name: str
    revision: int
    status: Literal["prepared", "needs_review", "sent"]
    review_reason: str | None
    linked_revision: int | None = None


class MessageFact(BaseModel):
    """The whitelisted text-generation input for a currently valid draft."""

    fact_id: UUID
    statement: str
    feature_ref: str
    usage_result: str
    used_at: datetime
    scope: Scope
    valid_until: datetime | None


class DraftView(DraftRow):
    viewed_revision: int
    captured_at: datetime
    message_facts: list[MessageFact]
    items: list[Evidence]


class DraftPage(BaseModel):
    items: list[DraftRow]
    total: int


def scope_matches(scope: Scope, proof) -> bool:
    return all(
        not allowed or value in allowed
        for allowed, value in (
            (scope.product_refs, proof.product_ref),
            (scope.plan_refs, proof.plan_ref),
            (scope.versions, proof.product_version),
            (scope.modes, proof.mode),
        )
    )

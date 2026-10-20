"""The provider-independent AI Gateway contract (RM-080).

Callers build an ``AIRequest`` and receive an ``AIResult``: either ``AISucceeded`` with a
validated, advisory output and its provenance, or ``AIUnavailable`` with a stable reason.
The gateway never raises provider failures to its caller, so optional intelligence cannot
break a core workflow.

Outputs are candidates for a person to review. No schema has a field for an academic,
integrity, authorization or publication conclusion, and unknown fields are rejected.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, Protocol, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

AITask = Literal[
    "extract_semantic_metadata",
    "summarize_document",
    "classify_research_area",
    "analyse_section",
    "explain_related_work",
    "summarize_version_changes",
    "generate_faculty_insight",
    # RM-106: how a submission's passage and a matched passage from another project relate.
    "explain_similarity_match",
    # RM-118, ADR-020: a signed-in person's question about using ResearchMAP, answered
    # from the user guide's sections only.
    "answer_guide_question",
    # RM-119, ADR-020: an examiner's question about one thesis version, answered from the
    # passages retrieved for it.
    "answer_thesis_question",
]
AI_TASKS: tuple[AITask, ...] = get_args(AITask)

# What an input is, for the egress policy. Research document content is denied external
# egress unless the provider, task and data class are explicitly approved.
DataClass = Literal["public_record", "internal_metadata", "research_content", "personal_data"]
DATA_CLASSES: tuple[DataClass, ...] = get_args(DataClass)

ProviderLocality = Literal["local", "external"]

UnavailableReason = Literal[
    "disabled",
    "egress_denied",
    "circuit_open",
    "timeout",
    "provider_unavailable",
    "invalid_output",
]

MAX_INPUTS = 50
MAX_INPUT_CHARACTERS = 50_000
MAX_REPLY_CHARACTERS = 64 * 1024

# A stable reference to the source an input came from, such as
# ``submission_version:<uuid>/chunk:3``. It is recorded as provenance, never its text.
SourceReference = Annotated[
    str, StringConstraints(min_length=3, max_length=200, pattern=r"^[a-z_]+:[A-Za-z0-9._:/#-]+$")
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class AIInput(_Strict):
    reference: SourceReference
    data_class: DataClass
    text: Annotated[str, StringConstraints(min_length=1, max_length=MAX_INPUT_CHARACTERS)]


class AIRequest(_Strict):
    task: AITask
    # Why the call is made, recorded with the result as policy evidence.
    purpose: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    inputs: Annotated[tuple[AIInput, ...], Field(min_length=1, max_length=MAX_INPUTS)]

    @model_validator(mode="after")
    def _unique_references(self) -> Self:
        references = [item.reference for item in self.inputs]
        if len(set(references)) != len(references):
            raise ValueError("input references must be unique")
        return self


# Structured outputs. Confidence is a descriptive label, never a score: no AI score is a
# workflow signal until it has been evaluated on an institutional test set.

Confidence = Literal["explicit", "inferred", "uncertain"]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4000, strip_whitespace=True)]
Label = Annotated[str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)]
Citations = Annotated[tuple[SourceReference, ...], Field(min_length=1, max_length=MAX_INPUTS)]


class Finding(_Strict):
    statement: Text
    source_references: Citations


class MetadataCandidate(_Strict):
    field: Literal["title", "abstract", "keywords"]
    outcome: Literal["found", "not_found"]
    value: Text | None
    confidence: Confidence
    source_references: Annotated[tuple[SourceReference, ...], Field(max_length=MAX_INPUTS)]

    @model_validator(mode="after")
    def _outcome_matches_value(self) -> Self:
        if self.outcome == "found" and (self.value is None or not self.source_references):
            raise ValueError("a found candidate needs a value and its source")
        if self.outcome == "not_found" and (self.value is not None or self.source_references):
            raise ValueError("a not-found candidate has no value or source")
        return self


class LabelCandidate(_Strict):
    label: Label
    confidence: Confidence
    source_references: Citations


class ExtractSemanticMetadataOutput(_Strict):
    candidates: Annotated[tuple[MetadataCandidate, ...], Field(min_length=1, max_length=3)]


class SummarizeDocumentOutput(_Strict):
    summary: Text
    source_references: Citations


class ClassifyResearchAreaOutput(_Strict):
    candidates: Annotated[tuple[LabelCandidate, ...], Field(min_length=1, max_length=10)]


class AnalyseSectionOutput(_Strict):
    findings: Annotated[tuple[Finding, ...], Field(min_length=1, max_length=20)]


class ExplainRelatedWorkOutput(_Strict):
    explanation: Text
    source_references: Citations


class ExplainSimilarityMatchOutput(_Strict):
    explanation: Text
    source_references: Citations


class SummarizeVersionChangesOutput(_Strict):
    summary: Text
    source_references: Citations


class GenerateFacultyInsightOutput(_Strict):
    findings: Annotated[tuple[Finding, ...], Field(min_length=1, max_length=20)]


class AnswerGuideQuestionOutput(_Strict):
    # answer: the guide answers it; not_covered: it doesn't; about_account: the question
    # is about the person's own records, which the assistant cannot see.
    kind: Literal["answer", "not_covered", "about_account"]
    answer: Text
    source_references: Annotated[tuple[SourceReference, ...], Field(max_length=10)]

    @model_validator(mode="after")
    def _answers_cite_the_guide(self) -> Self:
        if self.kind == "answer" and not self.source_references:
            raise ValueError("an answer must cite the guide sections it uses")
        return self


class ThesisStatement(_Strict):
    statement: Text
    # The passages that support it; none means the statement is unsupported.
    source_references: Annotated[tuple[SourceReference, ...], Field(max_length=MAX_INPUTS)]


class AnswerThesisQuestionOutput(_Strict):
    # answer: the passages answer it; not_found: they don't; declined: the question asks
    # for a judgement (a grade, pass or fail), which is the examiner's to make.
    kind: Literal["answer", "not_found", "declined"]
    statements: Annotated[tuple[ThesisStatement, ...], Field(max_length=8)]

    @model_validator(mode="after")
    def _answers_cite_passages(self) -> Self:
        if self.kind == "answer" and not any(item.source_references for item in self.statements):
            raise ValueError("an answer must cite at least one passage")
        return self


@dataclass(frozen=True, slots=True)
class OutputSchema:
    model: type[_Strict]
    version: int

    @property
    def name(self) -> str:
        return self.model.__name__


OUTPUT_SCHEMAS: Mapping[AITask, OutputSchema] = {
    "extract_semantic_metadata": OutputSchema(ExtractSemanticMetadataOutput, 1),
    "summarize_document": OutputSchema(SummarizeDocumentOutput, 1),
    "classify_research_area": OutputSchema(ClassifyResearchAreaOutput, 1),
    "analyse_section": OutputSchema(AnalyseSectionOutput, 1),
    "explain_related_work": OutputSchema(ExplainRelatedWorkOutput, 1),
    "summarize_version_changes": OutputSchema(SummarizeVersionChangesOutput, 1),
    "generate_faculty_insight": OutputSchema(GenerateFacultyInsightOutput, 1),
    "explain_similarity_match": OutputSchema(ExplainSimilarityMatchOutput, 1),
    "answer_guide_question": OutputSchema(AnswerGuideQuestionOutput, 1),
    "answer_thesis_question": OutputSchema(AnswerThesisQuestionOutput, 1),
}


# Results


@dataclass(frozen=True, slots=True)
class InputProvenance:
    reference: str
    data_class: DataClass
    # Digest of the text actually sent, after any redaction. The text itself is not kept.
    sent_sha256: str
    redactions: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class CallProvenance:
    """What a permitted provider call was, recorded whether or not it succeeded.

    Policy §4 requires provider, model/service version, policy version, source
    references, purpose, time and result for every permitted call. The result is the
    enclosing ``AISucceeded`` or ``AIUnavailable``. When no reply arrived, ``model`` and
    ``model_revision`` are the ones the provider is configured to serve.
    """

    task: AITask
    purpose: str
    provider: str
    provider_locality: ProviderLocality
    adapter_version: str
    model: str
    model_revision: str
    prompt_template_id: str
    prompt_template_version: int
    prompt_template_sha256: str
    configuration: Mapping[str, float | int]
    configuration_sha256: str
    policy_version: str
    egress: Literal["institutional", "approved_external"]
    inputs: tuple[InputProvenance, ...]
    output_schema: str
    output_schema_version: int
    attempts: int
    requested_at: datetime
    completed_at: datetime


@dataclass(frozen=True, slots=True)
class AIProvenance(CallProvenance):
    """A successful call, with the digest of the output it was accepted with."""

    output_sha256: str


@dataclass(frozen=True, slots=True)
class AISucceeded:
    task: AITask
    # Advisory: a candidate for human review, never an authoritative value.
    output: BaseModel
    provenance: AIProvenance
    status: Literal["succeeded"] = "succeeded"


@dataclass(frozen=True, slots=True)
class AIUnavailable:
    task: AITask
    reason: UnavailableReason
    provider: str | None
    policy_version: str
    attempts: int
    occurred_at: datetime
    # Present when the provider was contacted (timeout, provider_unavailable,
    # invalid_output). ``None`` when no call was made: disabled, egress_denied or
    # circuit_open.
    provenance: CallProvenance | None = None
    status: Literal["unavailable"] = "unavailable"


AIResult = AISucceeded | AIUnavailable


# The provider port. Adapters translate this call to one provider's API.


@dataclass(frozen=True, slots=True)
class ProviderInput:
    reference: str
    text: str


@dataclass(frozen=True, slots=True)
class ProviderCall:
    task: AITask
    instructions: str
    inputs: tuple[ProviderInput, ...]
    output_schema: Mapping[str, Any]
    temperature: float
    max_output_tokens: int


@dataclass(frozen=True, slots=True)
class ProviderReply:
    content: str
    model: str
    model_revision: str


ProviderFailureCause = Literal["http_status", "oversized_reply", "malformed_reply", "empty_reply"]


class AIProviderError(Exception):
    """A classified provider failure. Provider error text is intentionally discarded.

    Adapters may add a fixed cause code and the HTTP status so operators can tell a quota
    limit or rejected credential from an outage; neither can carry provider or secret text.
    """

    def __init__(
        self,
        kind: Literal["timeout", "unavailable"],
        cause: ProviderFailureCause | None = None,
        *,
        http_status: int | None = None,
    ) -> None:
        super().__init__(kind)
        self.kind = kind
        self.cause = cause
        self.http_status = http_status


class AIProvider(Protocol):
    name: str
    locality: ProviderLocality
    adapter_version: str
    model: str
    model_revision: str

    def complete(self, call: ProviderCall, timeout_seconds: float) -> ProviderReply: ...

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from wisepen_mcp.domain.entities.base import ApiModel


class QuestionnaireType(str, Enum):
    QUESTIONNAIRE = "QUESTIONNAIRE"
    EXAM = "EXAM"


class QuestionnaireColumnBase(ApiModel):
    column_id: str | None = None
    name: str
    description: str | None = None
    answer_explanation: str | None = None
    required: bool | None = None
    default_value: Any = None


class TextQuestionnaireColumn(QuestionnaireColumnBase):
    type: Literal["TEXT"]
    min_length: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=0)


class ChoiceOption(ApiModel):
    index: int | None = None
    option_id: str | None = None
    is_image: bool | None = None
    content: str | None = None
    other: bool | None = None


class ChoiceQuestionnaireColumn(QuestionnaireColumnBase):
    type: Literal["CHOICE"]
    options: list[ChoiceOption] = Field(min_length=1)
    multiple: bool
    min_selections: int | None = Field(default=None, ge=1)
    max_selections: int | None = Field(default=None, ge=1)


class NumberQuestionnaireColumn(QuestionnaireColumnBase):
    type: Literal["NUMBER"]
    min: float | None = None
    max: float | None = None
    scale: int | None = Field(default=None, ge=0)


class DateTimeQuestionnaireColumn(QuestionnaireColumnBase):
    type: Literal["DATETIME"]
    min: str | None = None
    max: str | None = None


class BooleanQuestionnaireColumn(QuestionnaireColumnBase):
    type: Literal["BOOLEAN"]
    true_label: str | None = None
    false_label: str | None = None


class ResourceQuestionnaireColumn(QuestionnaireColumnBase):
    type: Literal["RESOURCE"]
    allowed_resource_types: list[str] | None = None
    max_resources: int | None = Field(default=None, ge=1)


QuestionnaireColumn = Annotated[
    TextQuestionnaireColumn
    | ChoiceQuestionnaireColumn
    | NumberQuestionnaireColumn
    | DateTimeQuestionnaireColumn
    | BooleanQuestionnaireColumn
    | ResourceQuestionnaireColumn,
    Field(discriminator="type"),
]


class QuestionnairePageItem(ApiModel):
    index: int | None = None
    column_id: str
    hidden: bool | None = None


class QuestionnairePage(ApiModel):
    index: int | None = None
    title: str | None = None
    description: str | None = None
    restart_question_numbering: bool | None = None
    items: list[QuestionnairePageItem]


class QuestionnaireSubmissionPolicy(ApiModel):
    anonymous: bool | None = None
    max_submissions_per_user: int | None = None
    draft_allowed: bool | None = None
    editable_after_submit: bool | None = None
    show_answers_after_submit: bool | None = None
    start_time: str | None = None
    end_time: str | None = None

    @model_validator(mode="after")
    def validate_answer_visibility(self) -> "QuestionnaireSubmissionPolicy":
        if self.show_answers_after_submit and (
            self.max_submissions_per_user is None or self.max_submissions_per_user <= 0
        ):
            raise ValueError("maxSubmissionsPerUser must be a positive integer when showAnswersAfterSubmit is true")
        return self


class QuestionnaireDefinition(ApiModel):
    questionnaire_type: QuestionnaireType
    description: str | None = None
    columns: list[QuestionnaireColumn] = Field(default_factory=list)
    pages: list[QuestionnairePage] = Field(default_factory=list)
    completion_message: str | None = None
    submission_policy: QuestionnaireSubmissionPolicy | None = None


class QuestionnaireVersionInfo(QuestionnaireDefinition):
    version: int


class QuestionnaireInfo(ApiModel):
    resource_info: dict[str, Any]
    questionnaire_version_info: QuestionnaireVersionInfo
    authors_display: dict[str, Any] | None = None


class QuestionnaireCreateRequest(ApiModel):
    title: str
    description: str | None = None
    mount_target_tag_id: str | None = None
    type: QuestionnaireType


class QuestionnaireColumnSaveRequest(ApiModel):
    resource_id: str
    version: int
    column: QuestionnaireColumn


class QuestionnairePagesUpdateRequest(ApiModel):
    resource_id: str
    version: int
    pages: list[QuestionnairePage]


class QuestionnaireDraftSettingsUpdateRequest(ApiModel):
    resource_id: str
    version: int
    submission_policy: QuestionnaireSubmissionPolicy
    description: str | None = None
    completion_message: str | None = None


__all__ = [
    "BooleanQuestionnaireColumn",
    "ChoiceOption",
    "ChoiceQuestionnaireColumn",
    "DateTimeQuestionnaireColumn",
    "NumberQuestionnaireColumn",
    "QuestionnaireColumn",
    "QuestionnaireColumnSaveRequest",
    "QuestionnaireCreateRequest",
    "QuestionnaireDefinition",
    "QuestionnaireDraftSettingsUpdateRequest",
    "QuestionnaireInfo",
    "QuestionnairePage",
    "QuestionnairePageItem",
    "QuestionnairePagesUpdateRequest",
    "QuestionnaireSubmissionPolicy",
    "QuestionnaireType",
    "QuestionnaireVersionInfo",
    "ResourceQuestionnaireColumn",
    "TextQuestionnaireColumn",
]

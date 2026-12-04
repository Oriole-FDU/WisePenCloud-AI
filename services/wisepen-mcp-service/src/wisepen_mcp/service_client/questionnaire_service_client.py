from __future__ import annotations

from common.core.exceptions import RpcError
from common.http.rpc_client import RpcClient
from pydantic import TypeAdapter, ValidationError

from wisepen_mcp.domain.entities import (
    QuestionnaireColumn,
    QuestionnaireColumnSaveRequest,
    QuestionnaireCreateRequest,
    QuestionnaireDraftSettingsUpdateRequest,
    QuestionnaireInfo,
    QuestionnairePage,
    QuestionnairePagesUpdateRequest,
)


_QUESTIONNAIRE_SERVICE_NAME = "wisepen-questionnaire-service"
_CREATE_QUESTIONNAIRE_PATH = "/questionnaire/createQuestionnaire"
_GET_QUESTIONNAIRE_PATH = "/questionnaire/getQuestionnaire"
_GET_QUESTIONNAIRE_DRAFT_PATH = "/questionnaire/getQuestionnaireDraft"
_CREATE_QUESTIONNAIRE_COLUMN_PATH = "/questionnaire/createQuestionnaireColumn"
_UPDATE_QUESTIONNAIRE_COLUMN_PATH = "/questionnaire/updateQuestionnaireColumn"
_UPDATE_QUESTIONNAIRE_PAGES_PATH = "/questionnaire/updateQuestionnairePages"
_UPDATE_QUESTIONNAIRE_SUBMISSION_POLICY_PATH = "/questionnaire/updateQuestionnaireSubmissionPolicy"
_PUBLISH_QUESTIONNAIRE_VERSION_PATH = "/questionnaire/publishQuestionnaireVersion"

_COLUMN_ADAPTER = TypeAdapter(QuestionnaireColumn)
_PAGES_ADAPTER = TypeAdapter(list[QuestionnairePage])


class QuestionnaireClient:
    def __init__(
        self,
        rpc: RpcClient,
        *,
        service_name: str = _QUESTIONNAIRE_SERVICE_NAME,
    ) -> None:
        self._rpc = rpc
        self._service_name = service_name

    async def create_questionnaire(self, request: QuestionnaireCreateRequest) -> str:
        data = await self._rpc.post(
            self._service_name,
            _CREATE_QUESTIONNAIRE_PATH,
            json=request.model_dump(by_alias=True, exclude_none=True),
        )
        if not isinstance(data, str) or not data.strip():
            raise self._unexpected_payload(_CREATE_QUESTIONNAIRE_PATH, data)
        return data.strip()

    async def get_questionnaire(self, resource_id: str, version: int | None = None) -> QuestionnaireInfo:
        params: dict[str, str | int] = {"resourceId": resource_id}
        if version is not None:
            params["version"] = version
        data = await self._rpc.get(
            self._service_name,
            _GET_QUESTIONNAIRE_PATH,
            params=params,
        )
        return self._validate_info(_GET_QUESTIONNAIRE_PATH, data)

    async def get_questionnaire_draft(self, resource_id: str) -> QuestionnaireInfo:
        data = await self._rpc.get(
            self._service_name,
            _GET_QUESTIONNAIRE_DRAFT_PATH,
            params={"resourceId": resource_id},
        )
        return self._validate_info(_GET_QUESTIONNAIRE_DRAFT_PATH, data)

    async def create_questionnaire_column(self, request: QuestionnaireColumnSaveRequest) -> QuestionnaireColumn:
        data = await self._rpc.post(
            self._service_name,
            _CREATE_QUESTIONNAIRE_COLUMN_PATH,
            json=request.model_dump(by_alias=True, exclude_none=True),
        )
        return self._validate_column(_CREATE_QUESTIONNAIRE_COLUMN_PATH, data)

    async def update_questionnaire_column(self, request: QuestionnaireColumnSaveRequest) -> QuestionnaireColumn:
        data = await self._rpc.post(
            self._service_name,
            _UPDATE_QUESTIONNAIRE_COLUMN_PATH,
            json=request.model_dump(by_alias=True, exclude_none=True),
        )
        return self._validate_column(_UPDATE_QUESTIONNAIRE_COLUMN_PATH, data)

    async def update_questionnaire_submission_policy(
        self,
        request: QuestionnaireDraftSettingsUpdateRequest,
    ) -> None:
        await self._rpc.post(
            self._service_name,
            _UPDATE_QUESTIONNAIRE_SUBMISSION_POLICY_PATH,
            json=request.model_dump(by_alias=True, exclude_none=True),
        )

    async def publish_questionnaire_version(self, resource_id: str, draft_version: int) -> None:
        await self._rpc.post(
            self._service_name,
            _PUBLISH_QUESTIONNAIRE_VERSION_PATH,
            params={"resourceId": resource_id, "draftVersion": draft_version},
        )

    async def update_questionnaire_pages(self, request: QuestionnairePagesUpdateRequest) -> list[QuestionnairePage]:
        data = await self._rpc.post(
            self._service_name,
            _UPDATE_QUESTIONNAIRE_PAGES_PATH,
            json=request.model_dump(by_alias=True, exclude_none=True),
        )
        try:
            return _PAGES_ADAPTER.validate_python(data)
        except ValidationError as exc:
            raise self._unexpected_payload(_UPDATE_QUESTIONNAIRE_PAGES_PATH, data, exc) from exc

    def _validate_info(self, path: str, data: object) -> QuestionnaireInfo:
        try:
            return QuestionnaireInfo.model_validate(data)
        except ValidationError as exc:
            raise self._unexpected_payload(path, data, exc) from exc

    def _validate_column(self, path: str, data: object) -> QuestionnaireColumn:
        try:
            return _COLUMN_ADAPTER.validate_python(data)
        except ValidationError as exc:
            raise self._unexpected_payload(path, data, exc) from exc

    def _unexpected_payload(self, path: str, data: object, cause: Exception | None = None) -> RpcError:
        return RpcError(
            service_name=self._service_name,
            path=path,
            msg=f"unexpected data payload: {data!r}",
            cause=cause,
        )


__all__ = ["QuestionnaireClient"]

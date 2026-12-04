from common.core.domain import IErrorCode


class McpErrorCode(IErrorCode):
    # Skill
    SKILL_INFO_INVALID = (41001, "Skill 信息不合法")
    SKILL_ASSET_INVALID = (41002, "Skill 资产不合法")
    SKILL_NOT_FOUND = (41003, "Skill 不存在")
    SKILL_ASSET_UPLOAD_FAILED = (41004, "Skill 资产上传失败")

    # Agent
    AGENT_INFO_INVALID = (42001, "Agent 信息不合法")
    AGENT_SPEC_INVALID = (42002, "Agent 配置不合法")
    AGENT_NOT_FOUND = (42003, "Agent 不存在")

    # 笔记资产
    NOTE_AI_REQUEST_INVALID = (43001, "Note AI 请求不合法")

    # 文档资产
    DOCUMENT_REQUEST_INVALID = (44001, "Document 请求不合法")

    # 媒体资产
    MEDIA_REQUEST_INVALID = (45001, "Media 请求不合法")
    MEDIA_RESPONSE_INVALID = (45002, "Media 返回数据不合法")

    # 用户
    USER_REQUEST_INVALID = (46001, "User 请求不合法")
    GROUP_REQUEST_INVALID = (46002, "Group 请求不合法")

    # 资源
    RESOURCE_REQUEST_INVALID = (47003, "Resource 请求不合法")
    CLOUD_DISK_REQUEST_INVALID = (47004, "Cloud disk 请求不合法")

    # 搜索
    WEB_SEARCH_INVALID = (48001, "Web Search 参数不合法")
    WEB_SEARCH_CONFIG_MISSING = (48002, "Web Search 配置缺失")
    WEB_SEARCH_CREDENTIAL_INVALID = (48003, "Web Search 凭证不可用")
    WEB_SEARCH_FAILED = (48004, "Web Search 请求失败")
    WEB_SEARCH_UNAVAILABLE = (48005, "Web Search 服务不可用")
    WEB_SEARCH_EMPTY_RESULT = (48006, "Web Search 没有结果")

    # 媒体处理
    MEDIA_PROCESS_REQUEST_FAILED = (49001, "媒体处理请求失败")
    MEDIA_PROCESS_RESPONSE_INVALID = (49002, "媒体处理返回数据不合法")

    # 问卷
    QUESTIONNAIRE_REQUEST_INVALID = (50001, "Questionnaire 请求不合法")

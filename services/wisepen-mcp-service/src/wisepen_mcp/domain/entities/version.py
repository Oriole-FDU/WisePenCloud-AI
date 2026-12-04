from enum import Enum


class VersionStatus(str, Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"


__all__ = ["VersionStatus"]

"""Modelos de domínio do diagnóstico."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Category(StrEnum):
    TEST_ASSERTION = "test_assertion"
    IMPORT_ERROR = "import_error"
    DEPENDENCY = "dependency"
    LINT = "lint"
    TYPE_ERROR = "type_error"
    CONFIG = "config"
    SYNTAX_ERROR = "syntax_error"


class FileRef(BaseModel):
    path: str
    line_start: int | None = None
    line_end: int | None = None


class Evidence(BaseModel):
    source: Literal["log", "diff"]
    quote: str
    line: int | None = None


class Diagnosis(BaseModel):
    category: Category
    root_cause: str
    suspected_files: list[FileRef]
    evidence: list[Evidence] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    needs_human: bool

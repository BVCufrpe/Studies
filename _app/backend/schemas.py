"""Schemas Pydantic v2 para validação de entrada da API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class AttemptInput(BaseModel):
    """Resultado individual de uma questão respondida na sessão."""

    question_id: str = Field(..., min_length=1, max_length=100)
    topic: str = Field(..., min_length=1, max_length=160)
    difficulty: Literal["facil", "media", "dificil"]
    is_correct: bool
    used_tip: bool = False


class SessionCreateRequest(BaseModel):
    """Payload enviado pelo frontend ao finalizar um deck."""

    deck_path: str = Field(..., min_length=3, max_length=300, description="Ex.: linux_and_bash/semana1/historia")
    duration_seconds: int = Field(default=0, ge=0, le=86400)
    attempts: list[AttemptInput] = Field(..., min_length=1)

    @field_validator("deck_path")
    @classmethod
    def validate_deck_path(cls, value: str) -> str:
        cleaned = value.strip().strip("/")
        parts = cleaned.split("/")
        if len(parts) != 3 or any(not p or ".." in p or p.startswith(".") for p in parts):
            raise ValueError("deck_path deve seguir o formato 'materia/semana/submodulo'.")
        return cleaned

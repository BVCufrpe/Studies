"""Algoritmo de Revisão Espaçada (SM-2 adaptado para questionários).

No Anki clássico, o usuário escolhe manualmente uma nota (Again/Hard/Good/Easy).
Aqui, derivamos a qualidade `q` (1..5) automaticamente da taxa de acerto
(`accuracy`, de 0 a 100) obtida ao finalizar o deck.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


def utc_now() -> datetime:
    """Retorna o timestamp atual em UTC com timezone explícito."""
    return datetime.now(timezone.utc)


def _parse_iso(ts: str) -> datetime:
    """Converte string ISO-8601 em datetime timezone-aware (UTC)."""
    parsed = datetime.fromisoformat(ts)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _accuracy_to_quality(accuracy: float) -> int:
    """Mapeia a taxa de acerto (0..100) para a qualidade SM-2 (1..5)."""
    if accuracy < 50:
        return 1
    if accuracy < 65:
        return 2
    if accuracy < 80:
        return 3
    if accuracy < 95:
        return 4
    return 5


def calculate_srs_update(
    prev_repetitions: int,
    prev_interval: float,
    prev_ease: float,
    accuracy: float,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Calcula o novo estado SM-2 de um deck após uma sessão concluída."""
    current = now or utc_now()
    q = _accuracy_to_quality(accuracy)

    if q < 3:
        # Desempenho abaixo de 65%: reinicia o ciclo e recomenda revisar amanhã.
        repetitions = 0
        interval_days = 1.0
    else:
        repetitions = prev_repetitions + 1
        if repetitions == 1:
            interval_days = 2.0 if q == 5 else 1.0
        elif repetitions == 2:
            if q == 3:
                interval_days = 3.0
            elif q == 4:
                interval_days = 4.0
            else:
                interval_days = 6.0
        else:
            interval_days = round(max(1.0, prev_interval * prev_ease), 1)

    # Fórmula clássica do SM-2 para o Fator de Facilidade (EF), mínimo 1.3.
    new_ease = prev_ease + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    ease_factor = max(1.3, round(new_ease, 2))

    next_review = current + timedelta(days=interval_days)

    return {
        "repetitions": repetitions,
        "interval_days": interval_days,
        "ease_factor": ease_factor,
        "last_accuracy": round(accuracy, 1),
        "last_reviewed_at": current.isoformat(),
        "next_review_at": next_review.isoformat(),
        "quality": q,
    }


def enrich_srs_status(
    srs_row: dict[str, Any] | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Enriquece uma linha de `srs_state` com status amigável para a UI."""
    current = now or utc_now()

    if not srs_row:
        return {
            "status": "new",
            "days_since_review": None,
            "days_until_due": None,
            "last_reviewed_at": None,
            "next_review_at": None,
            "interval_days": 0.0,
            "ease_factor": 2.5,
            "last_accuracy": None,
            "repetitions": 0,
        }

    last_dt = _parse_iso(srs_row["last_reviewed_at"])
    next_dt = _parse_iso(srs_row["next_review_at"])

    # Compara por dia civil em UTC para alinhar com lembretes "Hoje / Atrasado".
    days_since_review = max(0, (current.date() - last_dt.date()).days)
    days_until_due = (next_dt.date() - current.date()).days

    if days_until_due < 0:
        status = "overdue"
    elif days_until_due == 0:
        status = "due_today"
    else:
        status = "scheduled"

    return {
        "status": status,
        "days_since_review": days_since_review,
        "days_until_due": days_until_due,
        "last_reviewed_at": srs_row["last_reviewed_at"],
        "next_review_at": srs_row["next_review_at"],
        "interval_days": srs_row["interval_days"],
        "ease_factor": srs_row["ease_factor"],
        "last_accuracy": srs_row["last_accuracy"],
        "repetitions": srs_row["repetitions"],
    }

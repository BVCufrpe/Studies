"""Aplicação principal FastAPI da plataforma de estudos.

Rotas da API:
- GET  /api/tree                            -> árvore de matérias/semanas/decks não vazios + status SRS
- GET  /api/decks/{subject}/{week}/{deck}   -> conteúdo completo de um deck HTML + questões
- POST /api/sessions                        -> grava sessão concluída, tentativas e atualiza SRS
- GET  /api/stats?period=week|month|all     -> métricas por período, dificuldade, assunto e lembretes

Arquivos estáticos e SPA:
- /static/*  -> arquivos em _app/frontend/ (CSS e JS)
- /*         -> fallback SPA devolvendo index.html para suportar F5 em rotas profundas
"""

from __future__ import annotations

from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.database import APP_DIR, get_connection, init_db
from backend.scanner import (
    humanize_slug,
    parse_deck_file,
    resolve_deck_file,
    scan_repository,
)
from backend.schemas import SessionCreateRequest
from backend.srs import calculate_srs_update, enrich_srs_status, utc_now

FRONTEND_DIR = APP_DIR / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Garante que o banco SQLite e suas tabelas existam ao subir o servidor."""
    init_db()
    yield


app = FastAPI(
    title="Estudos — Active Recall & SRS",
    description="API local para indexação de decks HTML, estatísticas e revisão espaçada.",
    version="1.0.0",
    lifespan=lifespan,
)


def _load_srs_map() -> dict[str, dict[str, Any]]:
    """Carrega todo o estado SRS atual indexado por `deck_path`."""
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM srs_state").fetchall()
        return {row["deck_path"]: dict(row) for row in rows}
    finally:
        conn.close()


def _load_session_counts() -> dict[str, int]:
    """Retorna quantas vezes cada deck já foi concluído."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT deck_path, COUNT(*) AS cnt
            FROM quiz_sessions
            GROUP BY deck_path
            """
        ).fetchall()
        return {row["deck_path"]: int(row["cnt"]) for row in rows}
    finally:
        conn.close()


@app.get("/api/tree")
def get_tree() -> dict[str, Any]:
    """Retorna a árvore dinâmica de matérias, semanas e decks não vazios."""
    srs_map = _load_srs_map()
    session_counts = _load_session_counts()
    subjects = scan_repository(srs_map=srs_map, session_counts=session_counts)

    return {
        "subjects": subjects,
        "summary": {
            "subjects_count": len(subjects),
            "decks_count": sum(s["decks_count"] for s in subjects),
            "total_questions": sum(s["total_questions"] for s in subjects),
            "due_count": sum(s["due_count"] for s in subjects),
        },
    }


@app.get("/api/decks/{subject}/{week}/{deck}")
def get_deck(subject: str, week: str, deck: str) -> dict[str, Any]:
    """Carrega um deck específico do disco com metadados e status SRS."""
    file_path = resolve_deck_file(subject, week, deck)
    if file_path is None:
        raise HTTPException(status_code=404, detail="Deck não encontrado.")

    parsed = parse_deck_file(file_path)
    if parsed is None:
        raise HTTPException(status_code=422, detail="Arquivo HTML não possui questões válidas.")

    deck_path = f"{subject}/{week}/{deck}"
    conn = get_connection()
    try:
        srs_row = conn.execute("SELECT * FROM srs_state WHERE deck_path = ?", (deck_path,)).fetchone()
        count_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM quiz_sessions WHERE deck_path = ?",
            (deck_path,),
        ).fetchone()
    finally:
        conn.close()

    return {
        "deck_path": deck_path,
        "subject_slug": subject,
        "subject_title": humanize_slug(subject),
        "week_slug": week,
        "week_title": humanize_slug(week),
        "deck_slug": deck,
        "title": parsed["title"],
        "description": parsed["description"],
        "total_questions": len(parsed["questions"]),
        "sessions_count": int(count_row["cnt"]) if count_row else 0,
        "srs": enrich_srs_status(dict(srs_row) if srs_row else None),
        "questions": parsed["questions"],
    }


@app.post("/api/sessions", status_code=201)
def create_session(payload: SessionCreateRequest) -> dict[str, Any]:
    """Registra uma sessão concluída, cada tentativa e recalcula o agendamento SRS."""
    subject_slug, week_slug, deck_slug = payload.deck_path.split("/")

    # Valida que o deck realmente existe no repositório
    if resolve_deck_file(subject_slug, week_slug, deck_slug) is None:
        raise HTTPException(status_code=404, detail="Deck informado não existe no repositório.")

    total = len(payload.attempts)
    correct = sum(1 for a in payload.attempts if a.is_correct)
    wrong = total - correct
    accuracy = round((correct / total) * 100.0, 1)

    now = utc_now()
    now_iso = now.isoformat()

    # Quebras instantâneas por assunto e dificuldade para o relatório da sessão
    by_topic_acc: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "correct": 0, "wrong": 0})
    by_diff_acc: dict[str, dict[str, int]] = {
        "facil": {"total": 0, "correct": 0, "wrong": 0},
        "media": {"total": 0, "correct": 0, "wrong": 0},
        "dificil": {"total": 0, "correct": 0, "wrong": 0},
    }

    for attempt in payload.attempts:
        t_bucket = by_topic_acc[attempt.topic]
        t_bucket["total"] += 1
        d_bucket = by_diff_acc[attempt.difficulty]
        d_bucket["total"] += 1
        if attempt.is_correct:
            t_bucket["correct"] += 1
            d_bucket["correct"] += 1
        else:
            t_bucket["wrong"] += 1
            d_bucket["wrong"] += 1

    conn = get_connection()
    try:
        cur = conn.execute(
            """
            INSERT INTO quiz_sessions (
                deck_path, subject_slug, week_slug, deck_slug,
                total_questions, correct_count, wrong_count, accuracy,
                duration_seconds, completed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.deck_path,
                subject_slug,
                week_slug,
                deck_slug,
                total,
                correct,
                wrong,
                accuracy,
                payload.duration_seconds,
                now_iso,
            ),
        )
        session_id = int(cur.lastrowid)

        # Inserção em lote das tentativas individuais
        conn.executemany(
            """
            INSERT INTO question_attempts (
                session_id, deck_path, question_id, topic,
                difficulty, is_correct, used_tip, answered_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    session_id,
                    payload.deck_path,
                    a.question_id,
                    a.topic,
                    a.difficulty,
                    1 if a.is_correct else 0,
                    1 if a.used_tip else 0,
                    now_iso,
                )
                for a in payload.attempts
            ],
        )

        # Lê estado SRS anterior (se houver) e atualiza usando SM-2 adaptado
        prev_srs = conn.execute(
            "SELECT * FROM srs_state WHERE deck_path = ?",
            (payload.deck_path,),
        ).fetchone()

        if prev_srs:
            updated_srs = calculate_srs_update(
                prev_repetitions=int(prev_srs["repetitions"]),
                prev_interval=float(prev_srs["interval_days"]),
                prev_ease=float(prev_srs["ease_factor"]),
                accuracy=accuracy,
                now=now,
            )
        else:
            updated_srs = calculate_srs_update(
                prev_repetitions=0,
                prev_interval=0.0,
                prev_ease=2.5,
                accuracy=accuracy,
                now=now,
            )

        conn.execute(
            """
            INSERT INTO srs_state (
                deck_path, repetitions, interval_days, ease_factor,
                last_accuracy, last_reviewed_at, next_review_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(deck_path) DO UPDATE SET
                repetitions = excluded.repetitions,
                interval_days = excluded.interval_days,
                ease_factor = excluded.ease_factor,
                last_accuracy = excluded.last_accuracy,
                last_reviewed_at = excluded.last_reviewed_at,
                next_review_at = excluded.next_review_at
            """,
            (
                payload.deck_path,
                updated_srs["repetitions"],
                updated_srs["interval_days"],
                updated_srs["ease_factor"],
                updated_srs["last_accuracy"],
                updated_srs["last_reviewed_at"],
                updated_srs["next_review_at"],
            ),
        )

        conn.commit()
    finally:
        conn.close()

    by_topic_list = [
        {
            "topic": topic,
            **stats,
            "accuracy": round((stats["correct"] / stats["total"]) * 100.0, 1) if stats["total"] else 0.0,
        }
        for topic, stats in sorted(by_topic_acc.items(), key=lambda kv: kv[0].lower())
    ]

    by_difficulty_list = [
        {
            "difficulty": diff,
            **by_diff_acc[diff],
            "accuracy": round((by_diff_acc[diff]["correct"] / by_diff_acc[diff]["total"]) * 100.0, 1)
            if by_diff_acc[diff]["total"]
            else 0.0,
        }
        for diff in ("facil", "media", "dificil")
    ]

    return {
        "session_id": session_id,
        "deck_path": payload.deck_path,
        "total_questions": total,
        "correct_count": correct,
        "wrong_count": wrong,
        "accuracy": accuracy,
        "duration_seconds": payload.duration_seconds,
        "completed_at": now_iso,
        "srs": enrich_srs_status(updated_srs, now=now),
        "by_topic": by_topic_list,
        "by_difficulty": by_difficulty_list,
    }


@app.get("/api/stats")
def get_stats(period: Literal["week", "month", "all"] = Query(default="week")) -> dict[str, Any]:
    """Retorna estatísticas agregadas por semana/mês/total, dificuldade, assunto e lembretes SRS."""
    now = utc_now()
    cutoff_iso: str | None = None
    if period == "week":
        cutoff_iso = (now - timedelta(days=7)).isoformat()
    elif period == "month":
        cutoff_iso = (now - timedelta(days=30)).isoformat()

    conn = get_connection()
    try:
        if cutoff_iso:
            session_summary_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS sessions_count,
                    COALESCE(SUM(total_questions), 0) AS questions_answered,
                    COALESCE(SUM(correct_count), 0) AS correct_count,
                    COALESCE(SUM(wrong_count), 0) AS wrong_count
                FROM quiz_sessions
                WHERE completed_at >= ?
                """,
                (cutoff_iso,),
            ).fetchone()

            diff_rows = conn.execute(
                """
                SELECT
                    difficulty,
                    COUNT(*) AS total,
                    SUM(is_correct) AS correct,
                    SUM(used_tip) AS tips_used
                FROM question_attempts
                WHERE answered_at >= ?
                GROUP BY difficulty
                """,
                (cutoff_iso,),
            ).fetchall()

            topic_rows = conn.execute(
                """
                SELECT
                    topic,
                    COUNT(*) AS total,
                    SUM(is_correct) AS correct,
                    SUM(used_tip) AS tips_used
                FROM question_attempts
                WHERE answered_at >= ?
                GROUP BY topic
                """,
                (cutoff_iso,),
            ).fetchall()

            timeline_rows = conn.execute(
                """
                SELECT
                    SUBSTR(completed_at, 1, 10) AS day,
                    COUNT(*) AS sessions,
                    SUM(total_questions) AS total,
                    SUM(correct_count) AS correct
                FROM quiz_sessions
                WHERE completed_at >= ?
                GROUP BY day
                ORDER BY day ASC
                """,
                (cutoff_iso,),
            ).fetchall()
        else:
            session_summary_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS sessions_count,
                    COALESCE(SUM(total_questions), 0) AS questions_answered,
                    COALESCE(SUM(correct_count), 0) AS correct_count,
                    COALESCE(SUM(wrong_count), 0) AS wrong_count
                FROM quiz_sessions
                """
            ).fetchone()

            diff_rows = conn.execute(
                """
                SELECT
                    difficulty,
                    COUNT(*) AS total,
                    SUM(is_correct) AS correct,
                    SUM(used_tip) AS tips_used
                FROM question_attempts
                GROUP BY difficulty
                """
            ).fetchall()

            topic_rows = conn.execute(
                """
                SELECT
                    topic,
                    COUNT(*) AS total,
                    SUM(is_correct) AS correct,
                    SUM(used_tip) AS tips_used
                FROM question_attempts
                GROUP BY topic
                """
            ).fetchall()

            timeline_rows = conn.execute(
                """
                SELECT
                    SUBSTR(completed_at, 1, 10) AS day,
                    COUNT(*) AS sessions,
                    SUM(total_questions) AS total,
                    SUM(correct_count) AS correct
                FROM quiz_sessions
                GROUP BY day
                ORDER BY day ASC
                """
            ).fetchall()

        srs_rows = conn.execute("SELECT * FROM srs_state").fetchall()
        session_count_rows = conn.execute(
            "SELECT deck_path, COUNT(*) AS cnt FROM quiz_sessions GROUP BY deck_path"
        ).fetchall()
    finally:
        conn.close()

    q_answered = int(session_summary_row["questions_answered"])
    q_correct = int(session_summary_row["correct_count"])
    q_wrong = int(session_summary_row["wrong_count"])

    diff_map = {row["difficulty"]: dict(row) for row in diff_rows}
    by_difficulty = []
    for diff in ("facil", "media", "dificil"):
        item = diff_map.get(diff)
        total = int(item["total"]) if item else 0
        correct = int(item["correct"]) if item else 0
        wrong = total - correct
        tips_used = int(item["tips_used"]) if item else 0
        by_difficulty.append(
            {
                "difficulty": diff,
                "total": total,
                "correct": correct,
                "wrong": wrong,
                "tips_used": tips_used,
                "accuracy": round((correct / total) * 100.0, 1) if total else 0.0,
            }
        )

    by_topic = []
    for row in topic_rows:
        total = int(row["total"])
        correct = int(row["correct"])
        wrong = total - correct
        by_topic.append(
            {
                "topic": row["topic"],
                "total": total,
                "correct": correct,
                "wrong": wrong,
                "tips_used": int(row["tips_used"]),
                "accuracy": round((correct / total) * 100.0, 1) if total else 0.0,
            }
        )
    # Ordena dos tópicos com menor taxa de acerto para os melhores (destaca pontos fracos)
    by_topic.sort(key=lambda item: (item["accuracy"], -item["total"], item["topic"].lower()))

    timeline = [
        {
            "day": row["day"],
            "sessions": int(row["sessions"]),
            "total": int(row["total"]),
            "correct": int(row["correct"]),
            "accuracy": round((int(row["correct"]) / int(row["total"])) * 100.0, 1) if row["total"] else 0.0,
        }
        for row in timeline_rows
    ]

    srs_map = {row["deck_path"]: dict(row) for row in srs_rows}
    session_counts = {row["deck_path"]: int(row["cnt"]) for row in session_count_rows}
    subjects = scan_repository(srs_map=srs_map, session_counts=session_counts)

    # Lista plana de lembretes SRS para todos os decks descobertos
    status_priority = {"overdue": 0, "due_today": 1, "new": 2, "scheduled": 3}
    reminders = []
    for subject in subjects:
        for week in subject["weeks"]:
            for deck in week["decks"]:
                reminders.append(
                    {
                        "deck_path": deck["deck_path"],
                        "route": deck["route"],
                        "title": deck["title"],
                        "subject_title": deck["subject_title"],
                        "week_title": deck["week_title"],
                        "total_questions": deck["total_questions"],
                        "sessions_count": deck["sessions_count"],
                        "srs": deck["srs"],
                    }
                )
    reminders.sort(
        key=lambda r: (
            status_priority.get(r["srs"]["status"], 9),
            r["srs"]["days_until_due"] if r["srs"]["days_until_due"] is not None else 9999,
            r["title"].lower(),
        )
    )

    return {
        "period": period,
        "summary": {
            "sessions_count": int(session_summary_row["sessions_count"]),
            "questions_answered": q_answered,
            "correct_count": q_correct,
            "wrong_count": q_wrong,
            "accuracy": round((q_correct / q_answered) * 100.0, 1) if q_answered else 0.0,
        },
        "by_difficulty": by_difficulty,
        "by_topic": by_topic,
        "timeline": timeline,
        "reminders": reminders,
    }


# Monta os arquivos estáticos (CSS / JS) com prefixo absoluto /static
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    """Rota catch-all da SPA: garante que recarregar qualquer rota funcione."""
    if full_path.startswith("api/") or full_path == "api":
        raise HTTPException(status_code=404, detail="Endpoint da API não encontrado.")
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend ainda não construído.")
    return FileResponse(str(index_file))

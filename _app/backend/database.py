"""Camada de persistência SQLite local (_app/data/reviews.db).

Responsabilidades:
- Definir o caminho do banco (permitindo override via variável de ambiente
  ESTUDOS_DB_PATH para testes isolados sem sujar os dados reais do usuário).
- Criar o schema inicial de forma idempotente (CREATE TABLE IF NOT EXISTS).
- Fornecer conexões com RowFactory (acesso por nome de coluna), chaves
  estrangeiras habilitadas e modo WAL para leituras/escritas seguras.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

# Diretório base de _app/
APP_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = APP_DIR / "data" / "reviews.db"


def get_db_path() -> Path:
    """Retorna o caminho efetivo do arquivo SQLite."""
    override = os.environ.get("ESTUDOS_DB_PATH")
    if override:
        return Path(override)
    return DEFAULT_DB_PATH


def get_connection() -> sqlite3.Connection:
    """Abre uma conexão SQLite configurada com boas práticas."""
    db_path = get_db_path()
    # Garante que a pasta _app/data/ exista antes de criar/abrir o arquivo .db
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    # Permite acessar colunas como dicionário: row["deck_path"]
    conn.row_factory = sqlite3.Row
    # Ativa integridade referencial (ON DELETE CASCADE em question_attempts)
    conn.execute("PRAGMA foreign_keys = ON;")
    # WAL melhora concorrência e durabilidade em apps locais
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db() -> None:
    """Inicializa todas as tabelas e índices se ainda não existirem."""
    conn = get_connection()
    try:
        conn.executescript(
            """
            -- Cada linha representa uma tentativa completa de um deck (submódulo).
            CREATE TABLE IF NOT EXISTS quiz_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                deck_path TEXT NOT NULL,
                subject_slug TEXT NOT NULL,
                week_slug TEXT NOT NULL,
                deck_slug TEXT NOT NULL,
                total_questions INTEGER NOT NULL,
                correct_count INTEGER NOT NULL,
                wrong_count INTEGER NOT NULL,
                accuracy REAL NOT NULL,
                duration_seconds INTEGER NOT NULL DEFAULT 0,
                completed_at TEXT NOT NULL
            );

            -- Registro granular de cada questão respondida na sessão.
            -- Alimenta relatórios por assunto, por dificuldade e uso de dicas.
            CREATE TABLE IF NOT EXISTS question_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                deck_path TEXT NOT NULL,
                question_id TEXT NOT NULL,
                topic TEXT NOT NULL,
                difficulty TEXT NOT NULL CHECK(difficulty IN ('facil', 'media', 'dificil')),
                is_correct INTEGER NOT NULL CHECK(is_correct IN (0, 1)),
                used_tip INTEGER NOT NULL DEFAULT 0 CHECK(used_tip IN (0, 1)),
                answered_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES quiz_sessions(id) ON DELETE CASCADE
            );

            -- Estado atual do algoritmo de Revisão Espaçada (SM-2) por deck.
            CREATE TABLE IF NOT EXISTS srs_state (
                deck_path TEXT PRIMARY KEY,
                repetitions INTEGER NOT NULL DEFAULT 0,
                interval_days REAL NOT NULL DEFAULT 0,
                ease_factor REAL NOT NULL DEFAULT 2.5,
                last_accuracy REAL NOT NULL DEFAULT 0,
                last_reviewed_at TEXT NOT NULL,
                next_review_at TEXT NOT NULL
            );

            -- Índices para acelerar filtros semanais/mensais e agregações.
            CREATE INDEX IF NOT EXISTS idx_sessions_completed_at
                ON quiz_sessions(completed_at);
            CREATE INDEX IF NOT EXISTS idx_sessions_deck_path
                ON quiz_sessions(deck_path);
            CREATE INDEX IF NOT EXISTS idx_attempts_session_id
                ON question_attempts(session_id);
            CREATE INDEX IF NOT EXISTS idx_attempts_answered_at
                ON question_attempts(answered_at);
            CREATE INDEX IF NOT EXISTS idx_attempts_topic
                ON question_attempts(topic);
            CREATE INDEX IF NOT EXISTS idx_attempts_difficulty
                ON question_attempts(difficulty);
            """
        )
        conn.commit()
    finally:
        conn.close()

"""Scanner automático de diretórios e parser de arquivos HTML de questões.

Responsabilidades:
- Varredura dinâmica da raiz `/home/bvc/Documents/estudos`, ignorando pastas
  ocultas/sistema (`.git`, `_app`, `node_modules`, etc.).
- Ocultação automática de semanas ou matérias vazias (sem `.html` válido).
- Parser HTML usando apenas a biblioteca padrão (`html.parser`), preservando
  tags internas úteis como `<code>` dentro do enunciado, alternativas e dicas.
"""

from __future__ import annotations

import html
import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from backend.srs import enrich_srs_status

# Raiz do monorepo de estudos (pai de _app/)
REPO_ROOT = Path(__file__).resolve().parent.parent.parent

IGNORED_DIRS = {
    "_app",
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
}

DIFFICULTY_MAP = {
    "facil": "facil",
    "easy": "facil",
    "media": "media",
    "medio": "media",
    "medium": "media",
    "dificil": "dificil",
    "hard": "dificil",
}

# Palavras de ligação que ficam em minúsculo ao humanizar nomes de pastas
LOWERCASE_CONNECTORS = {"and", "of", "de", "da", "do", "das", "dos", "e", "em", "for"}

# Elementos HTML vazios (sem tag de fechamento)
VOID_TAGS = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "source", "wbr"}


def normalize_difficulty(raw: str | None) -> str:
    """Normaliza dificuldade para 'facil', 'media' ou 'dificil'."""
    if not raw:
        return "media"
    # Remove acentos (ex.: "fácil" -> "facil", "média" -> "media")
    cleaned = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    cleaned = cleaned.strip().lower()
    return DIFFICULTY_MAP.get(cleaned, "media")


def natural_sort_key(text: str) -> list[int | str]:
    """Ordena 'semana2' antes de 'semana10'."""
    parts = re.split(r"(\d+)", text.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def humanize_slug(slug: str) -> str:
    """Transforma slugs de pastas/arquivos em títulos legíveis.

    Exemplos:
    - "linux_and_bash" -> "Linux and Bash"
    - "AED"            -> "AED" (preserva siglas em maiúsculo)
    - "semana1"        -> "Semana 1"
    - "geral"          -> "Geral"
    """
    if slug.isupper() and "_" not in slug and "-" not in slug:
        return slug

    # Separa letras e números ("semana1" -> "semana 1")
    spaced = re.sub(r"([a-zA-Z])(\d+)", r"\1 \2", slug)
    tokens = [t for t in re.split(r"[_\-\s]+", spaced) if t]
    result: list[str] = []
    for idx, token in enumerate(tokens):
        if token.isupper() and len(token) >= 2:
            result.append(token)
        elif idx > 0 and token.lower() in LOWERCASE_CONNECTORS:
            result.append(token.lower())
        else:
            result.append(token.capitalize())
    return " ".join(result) if result else slug


def _has_class(attrs_dict: dict[str, str | None], class_name: str) -> bool:
    raw = attrs_dict.get("class") or ""
    return class_name in raw.split()


def _format_start_tag(tag: str, attrs: list[tuple[str, str | None]]) -> str:
    if not attrs:
        return f"<{tag}>"
    attr_parts = []
    for k, v in attrs:
        if v is None:
            attr_parts.append(k)
        else:
            escaped = html.escape(v, quote=True)
            attr_parts.append(f'{k}="{escaped}"')
    return f"<{tag} {' '.join(attr_parts)}>"


class QuizHTMLParser(HTMLParser):
    """Parser estruturado para extrair decks no formato <section id="quiz-deck">."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.found_quiz_deck = False
        self.deck_title = ""
        self.deck_description = ""
        self.html_title = ""
        self.meta_description = ""
        self.questions: list[dict[str, Any]] = []

        # Estado de captura de <title>
        self._in_title = False
        self._title_buf: list[str] = []

        # Estado da questão atual (<article class="question-card">)
        self._current_question: dict[str, Any] | None = None
        self._article_depth = 0

        # Estado da seção interna capturada no card (prompt/tip/explanation/option)
        self._capture_kind: str | None = None  # "prompt" | "tip" | "explanation" | "option"
        self._capture_depth = 0
        self._capture_buf: list[str] = []
        self._current_option_meta: dict[str, Any] | None = None

        self._in_options_list = False
        self._options_list_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {k: v for k, v in attrs}

        # Fallback de metadados no <head>
        if tag == "title" and self._current_question is None:
            self._in_title = True
            self._title_buf = []
            return

        if tag == "meta" and (attrs_dict.get("name") or "").lower() == "description":
            self.meta_description = (attrs_dict.get("content") or "").strip()
            return

        # Metadados principais do deck
        if tag == "section" and attrs_dict.get("id") == "quiz-deck":
            self.found_quiz_deck = True
            self.deck_title = (attrs_dict.get("data-title") or "").strip()
            self.deck_description = (attrs_dict.get("data-description") or "").strip()
            return

        # Início de um card de questão
        if tag == "article" and _has_class(attrs_dict, "question-card") and self._current_question is None:
            fallback_id = f"q{len(self.questions) + 1}"
            self._current_question = {
                "id": (attrs_dict.get("data-id") or fallback_id).strip(),
                "topic": (attrs_dict.get("data-topic") or "Geral").strip(),
                "difficulty": normalize_difficulty(attrs_dict.get("data-difficulty")),
                "prompt": "",
                "options": [],
                "tip": "",
                "explanation": "",
            }
            self._article_depth = 1
            return

        if self._current_question is None:
            return

        # Acompanha profundidade dentro do <article>
        if tag == "article":
            self._article_depth += 1

        # Se já estamos capturando HTML interno (ex.: <code> dentro de .prompt),
        # preserva a tag literalmente no buffer.
        if self._capture_kind is not None:
            self._capture_buf.append(_format_start_tag(tag, attrs))
            if tag not in VOID_TAGS:
                self._capture_depth += 1
            return

        # Detecta blocos diretos dentro do question-card
        if _has_class(attrs_dict, "prompt"):
            self._start_capture("prompt")
        elif _has_class(attrs_dict, "tip"):
            self._start_capture("tip")
        elif _has_class(attrs_dict, "explanation"):
            self._start_capture("explanation")
        elif tag in ("ul", "ol") and _has_class(attrs_dict, "options"):
            self._in_options_list = True
            self._options_list_depth = 1
        elif self._in_options_list and tag in ("ul", "ol"):
            self._options_list_depth += 1
        elif self._in_options_list and tag == "li":
            is_correct = (attrs_dict.get("data-correct") or "").strip().lower() == "true"
            label = (attrs_dict.get("data-option") or "").strip()
            self._current_option_meta = {"label": label, "is_correct": is_correct}
            self._start_capture("option")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._capture_kind is not None:
            self._capture_buf.append(_format_start_tag(tag, attrs))
        elif tag == "meta":
            attrs_dict = {k: v for k, v in attrs}
            if (attrs_dict.get("name") or "").lower() == "description":
                self.meta_description = (attrs_dict.get("content") or "").strip()

    def handle_endtag(self, tag: str) -> None:
        if self._in_title and tag == "title":
            self._in_title = False
            self.html_title = html.unescape("".join(self._title_buf)).strip()
            return

        if self._current_question is None:
            return

        # Fecha buffer de captura (prompt, tip, explanation ou option)
        if self._capture_kind is not None:
            if tag not in VOID_TAGS:
                self._capture_depth -= 1
            if self._capture_depth <= 0:
                content = "".join(self._capture_buf).strip()
                if self._capture_kind == "option" and self._current_option_meta is not None:
                    self._current_question["options"].append(
                        {
                            "id": self._current_option_meta["label"] or f"opt_{len(self._current_question['options']) + 1}",
                            "text": content,
                            "is_correct": self._current_option_meta["is_correct"],
                        }
                    )
                    self._current_option_meta = None
                else:
                    self._current_question[self._capture_kind] = content
                self._capture_kind = None
                self._capture_buf = []
                self._capture_depth = 0
            else:
                self._capture_buf.append(f"</{tag}>")
            return

        if self._in_options_list and tag in ("ul", "ol"):
            self._options_list_depth -= 1
            if self._options_list_depth <= 0:
                self._in_options_list = False
            return

        if tag == "article":
            self._article_depth -= 1
            if self._article_depth <= 0:
                # Só adiciona o card se tiver enunciado e alternativas
                if self._current_question["prompt"] and self._current_question["options"]:
                    self.questions.append(self._current_question)
                self._current_question = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_buf.append(data)
        elif self._capture_kind is not None:
            self._capture_buf.append(data)

    def handle_entityref(self, name: str) -> None:
        ref = f"&{name};"
        if self._in_title:
            self._title_buf.append(ref)
        elif self._capture_kind is not None:
            self._capture_buf.append(ref)

    def handle_charref(self, name: str) -> None:
        ref = f"&#{name};"
        if self._in_title:
            self._title_buf.append(ref)
        elif self._capture_kind is not None:
            self._capture_buf.append(ref)

    def _start_capture(self, kind: str) -> None:
        self._capture_kind = kind
        self._capture_depth = 1
        self._capture_buf = []


def parse_deck_file(file_path: Path) -> dict[str, Any] | None:
    """Lê e interpreta um arquivo `.html`. Retorna None se não for um deck válido."""
    try:
        raw = file_path.read_text(encoding="utf-8")
    except OSError:
        return None

    parser = QuizHTMLParser()
    parser.feed(raw)
    parser.close()

    if not parser.found_quiz_deck and not parser.questions:
        return None
    if not parser.questions:
        return None

    title = parser.deck_title or parser.html_title or humanize_slug(file_path.stem)
    description = parser.deck_description or parser.meta_description

    return {
        "title": title,
        "description": description,
        "questions": parser.questions,
    }


def _is_ignored_dir(path: Path) -> bool:
    name = path.name
    return name in IGNORED_DIRS or name.startswith(".") or name.startswith("_")


def resolve_deck_file(subject_slug: str, week_slug: str, deck_slug: str) -> Path | None:
    """Resolve com segurança o caminho real de um deck evitando path traversal."""
    # Rejeita slugs com separadores de diretório ou referências relativas
    for part in (subject_slug, week_slug, deck_slug):
        if not part or "/" in part or "\\" in part or ".." in part or part.startswith(".") or part.startswith("_"):
            return None

    if week_slug == "geral":
        candidate = (REPO_ROOT / subject_slug / f"{deck_slug}.html").resolve()
    else:
        candidate = (REPO_ROOT / subject_slug / week_slug / f"{deck_slug}.html").resolve()

    try:
        candidate.relative_to(REPO_ROOT.resolve())
    except ValueError:
        return None

    if candidate.is_file():
        return candidate
    return None


def _build_deck_summary(
    subject_slug: str,
    week_slug: str,
    html_file: Path,
    srs_map: dict[str, dict[str, Any]],
    session_counts: dict[str, int],
) -> dict[str, Any] | None:
    parsed = parse_deck_file(html_file)
    if parsed is None:
        return None

    deck_slug = html_file.stem
    deck_path = f"{subject_slug}/{week_slug}/{deck_slug}"
    questions = parsed["questions"]

    # Contagens por assunto e por dificuldade para preview nos cards
    topics: dict[str, int] = {}
    difficulties = {"facil": 0, "media": 0, "dificil": 0}
    for q in questions:
        topic = q["topic"]
        topics[topic] = topics.get(topic, 0) + 1
        diff = q["difficulty"]
        difficulties[diff] = difficulties.get(diff, 0) + 1

    srs_info = enrich_srs_status(srs_map.get(deck_path))

    return {
        "slug": deck_slug,
        "deck_path": deck_path,
        "route": f"/{deck_path}",
        "title": parsed["title"],
        "description": parsed["description"],
        "subject_slug": subject_slug,
        "subject_title": humanize_slug(subject_slug),
        "week_slug": week_slug,
        "week_title": humanize_slug(week_slug),
        "total_questions": len(questions),
        "topics": list(topics.keys()),
        "difficulty_counts": difficulties,
        "sessions_count": session_counts.get(deck_path, 0),
        "srs": srs_info,
    }


def scan_repository(
    srs_map: dict[str, dict[str, Any]] | None = None,
    session_counts: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Varre `/home/bvc/Documents/estudos` e retorna apenas matérias/semanas não vazias."""
    srs_lookup = srs_map or {}
    counts_lookup = session_counts or {}
    subjects: list[dict[str, Any]] = []

    if not REPO_ROOT.exists():
        return subjects

    subject_dirs = sorted(
        (p for p in REPO_ROOT.iterdir() if p.is_dir() and not _is_ignored_dir(p)),
        key=lambda p: natural_sort_key(p.name),
    )

    for subject_dir in subject_dirs:
        subject_slug = subject_dir.name
        weeks: list[dict[str, Any]] = []

        # 1) HTMLs colocados diretamente na raiz da matéria -> agrupados em "geral"
        direct_decks: list[dict[str, Any]] = []
        for html_file in sorted(subject_dir.glob("*.html"), key=lambda p: natural_sort_key(p.name)):
            if html_file.name.startswith(".") or html_file.name.startswith("_"):
                continue
            summary = _build_deck_summary(subject_slug, "geral", html_file, srs_lookup, counts_lookup)
            if summary:
                direct_decks.append(summary)

        if direct_decks:
            weeks.append(
                {
                    "slug": "geral",
                    "title": "Geral",
                    "route": f"/{subject_slug}/geral",
                    "decks_count": len(direct_decks),
                    "total_questions": sum(d["total_questions"] for d in direct_decks),
                    "due_count": sum(1 for d in direct_decks if d["srs"]["status"] in ("overdue", "due_today")),
                    "decks": direct_decks,
                }
            )

        # 2) Subdiretórios de semana/módulo (ex.: semana1, semana2...)
        sub_dirs = sorted(
            (p for p in subject_dir.iterdir() if p.is_dir() and not _is_ignored_dir(p)),
            key=lambda p: natural_sort_key(p.name),
        )

        for week_dir in sub_dirs:
            week_slug = week_dir.name
            week_decks: list[dict[str, Any]] = []
            for html_file in sorted(week_dir.glob("*.html"), key=lambda p: natural_sort_key(p.name)):
                if html_file.name.startswith("."):
                    continue
                summary = _build_deck_summary(subject_slug, week_slug, html_file, srs_lookup, counts_lookup)
                if summary:
                    week_decks.append(summary)

            # Só inclui semanas que tenham pelo menos 1 deck .html válido
            if week_decks:
                weeks.append(
                    {
                        "slug": week_slug,
                        "title": humanize_slug(week_slug),
                        "route": f"/{subject_slug}/{week_slug}",
                        "decks_count": len(week_decks),
                        "total_questions": sum(d["total_questions"] for d in week_decks),
                        "due_count": sum(1 for d in week_decks if d["srs"]["status"] in ("overdue", "due_today")),
                        "decks": week_decks,
                    }
                )

        # Só inclui matérias que tenham pelo menos 1 semana não vazia
        if weeks:
            subjects.append(
                {
                    "slug": subject_slug,
                    "title": humanize_slug(subject_slug),
                    "route": f"/{subject_slug}",
                    "weeks_count": len(weeks),
                    "decks_count": sum(w["decks_count"] for w in weeks),
                    "total_questions": sum(w["total_questions"] for w in weeks),
                    "due_count": sum(w["due_count"] for w in weeks),
                    "weeks": weeks,
                }
            )

    return subjects

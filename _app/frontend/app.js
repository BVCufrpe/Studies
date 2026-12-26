/* ==========================================================================
   Estudos — Active Recall & SRS Frontend SPA (Vanilla JS, History API)
   ========================================================================== */

(() => {
  const appEl = document.getElementById("app");
  const LETTERS = ["A", "B", "C", "D", "E", "F"];

  const DIFF_LABELS = {
    facil: "Fácil",
    media: "Média",
    dificil: "Difícil",
  };

  const STATUS_LABELS = {
    overdue: "Revisão atrasada",
    due_today: "Revisar hoje",
    new: "Novo",
    scheduled: "Em dia",
  };

  // Estado global leve para o período de estatísticas e sessão ativa do quiz
  let currentStatsPeriod = "week";
  let activeQuiz = null;

  // ------------------------------------------------------------------------
  // Utilitários
  // ------------------------------------------------------------------------

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  /** Fisher-Yates Shuffle: retorna nova cópia embaralhada de forma uniforme. */
  function shuffle(array) {
    const copy = array.slice();
    for (let i = copy.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    return copy;
  }

  function formatDaysSince(srs) {
    if (!srs || srs.days_since_review === null || srs.days_since_review === undefined) {
      return "Ainda não revisado";
    }
    if (srs.days_since_review === 0) {
      return "Revisado hoje";
    }
    if (srs.days_since_review === 1) {
      return "Última revisão há 1 dia";
    }
    return `Última revisão há ${srs.days_since_review} dias`;
  }

  function formatNextDue(srs) {
    if (!srs || srs.status === "new") return "Primeira revisão livre";
    if (srs.days_until_due < 0) {
      const d = Math.abs(srs.days_until_due);
      return d === 1 ? "Atrasado há 1 dia" : `Atrasado há ${d} dias`;
    }
    if (srs.days_until_due === 0) return "Vence hoje";
    if (srs.days_until_due === 1) return "Próxima em 1 dia";
    return `Próxima em ${srs.days_until_due} dias`;
  }

  function formatDayShort(isoDate) {
    if (!isoDate || isoDate.length < 10) return isoDate;
    const [, m, d] = isoDate.split("-");
    return `${d}/${m}`;
  }

  async function apiGet(url) {
    const res = await fetch(url);
    if (!res.ok) {
      let msg = `Erro HTTP ${res.status}`;
      try {
        const body = await res.json();
        if (body.detail) msg = body.detail;
      } catch (_) {}
      throw new Error(msg);
    }
    return res.json();
  }

  async function apiPost(url, data) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    if (!res.ok) {
      let msg = `Erro HTTP ${res.status}`;
      try {
        const body = await res.json();
        if (body.detail) msg = body.detail;
      } catch (_) {}
      throw new Error(msg);
    }
    return res.json();
  }

  // ------------------------------------------------------------------------
  // Roteador SPA (History API)
  // ------------------------------------------------------------------------

  function navigate(path, replace = false) {
    if (replace) {
      window.history.replaceState({}, "", path);
    } else {
      window.history.pushState({}, "", path);
    }
    route();
  }

  // Delegação global para links internos [data-nav]
  document.addEventListener("click", (e) => {
    const link = e.target.closest("[data-nav]");
    if (!link) return;
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(link.getAttribute("data-nav"));
  });

  window.addEventListener("popstate", () => route());

  function parseRoute(pathname) {
    const clean = decodeURIComponent(pathname).replace(/\/+$/, "");
    if (!clean || clean === "") return { view: "home" };
    const parts = clean.split("/").filter(Boolean);
    if (parts.length === 1) return { view: "subject", subject: parts[0] };
    if (parts.length === 2) return { view: "week", subject: parts[0], week: parts[1] };
    if (parts.length >= 3) return { view: "deck", subject: parts[0], week: parts[1], deck: parts[2] };
    return { view: "home" };
  }

  async function route() {
    const info = parseRoute(window.location.pathname);
    try {
      if (info.view === "home") {
        await renderHome();
      } else if (info.view === "subject") {
        await renderSubject(info.subject);
      } else if (info.view === "week") {
        await renderWeek(info.subject, info.week);
      } else if (info.view === "deck") {
        await renderDeck(info.subject, info.week, info.deck);
      }
    } catch (err) {
      appEl.innerHTML = `
        <div class="error-state">
          <h2>Não foi possível carregar esta página</h2>
          <p>${escapeHtml(err.message)}</p>
          <button class="btn btn-primary" data-nav="/">Voltar para o início</button>
        </div>
      `;
    }
  }

  // ------------------------------------------------------------------------
  // SVG Donut / Pie Chart (trata 0% e 100% sem falhas trigonométricas)
  // ------------------------------------------------------------------------

  function renderPieChartSvg(correct, wrong) {
    const total = correct + wrong;
    const pct = total > 0 ? Math.round((correct / total) * 100) : 0;
    const size = 190;
    const stroke = 26;
    const radius = (size - stroke) / 2;
    const circumference = 2 * Math.PI * radius;
    const correctLen = total > 0 ? (correct / total) * circumference : 0;
    const wrongLen = total > 0 ? circumference - correctLen : 0;

    return `
      <div class="donut-wrap">
        <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="Gráfico de acertos e erros: ${pct}% de acerto">
          <circle cx="${size / 2}" cy="${size / 2}" r="${radius}" fill="none" stroke="#263144" stroke-width="${stroke}"></circle>
          ${wrongLen > 0 ? `
            <circle cx="${size / 2}" cy="${size / 2}" r="${radius}" fill="none"
              stroke="#ef4444" stroke-width="${stroke}"
              stroke-dasharray="${wrongLen} ${circumference}"
              stroke-dashoffset="${-correctLen}"
              transform="rotate(-90 ${size / 2} ${size / 2})"></circle>
          ` : ""}
          ${correctLen > 0 ? `
            <circle cx="${size / 2}" cy="${size / 2}" r="${radius}" fill="none"
              stroke="#22c55e" stroke-width="${stroke}"
              stroke-dasharray="${correctLen} ${circumference}"
              stroke-dashoffset="0"
              transform="rotate(-90 ${size / 2} ${size / 2})"></circle>
          ` : ""}
          <text x="50%" y="48%" dominant-baseline="middle" text-anchor="middle" fill="#e8eef7" font-size="30" font-weight="800">${pct}%</text>
          <text x="50%" y="62%" dominant-baseline="middle" text-anchor="middle" fill="#98a6bb" font-size="12" font-weight="600">aproveitamento</text>
        </svg>
        <div class="donut-legend">
          <span><i class="legend-dot" style="background:#22c55e"></i>Acertos (${correct})</span>
          <span><i class="legend-dot" style="background:#ef4444"></i>Erros (${wrong})</span>
        </div>
      </div>
    `;
  }

  function renderDifficultyBarRows(items) {
    if (!items || !items.length) {
      return `<p class="section-meta">Sem tentativas registradas neste período.</p>`;
    }
    return items
      .map((item) => {
        const label = DIFF_LABELS[item.difficulty] || item.difficulty;
        const total = item.total || 0;
        const cPct = total ? (item.correct / total) * 100 : 0;
        const wPct = total ? (item.wrong / total) * 100 : 0;
        return `
          <div class="bar-row">
            <div class="bar-row-head">
              <span class="bar-row-label">
                <span class="badge badge-diff-${escapeHtml(item.difficulty)}">${escapeHtml(label)}</span>
              </span>
              <span class="bar-row-nums">${total ? `${item.correct}/${total} (${item.accuracy}%)` : "Sem dados"}</span>
            </div>
            <div class="bar-track" aria-hidden="true">
              <div class="bar-fill-correct" style="width:${cPct}%"></div>
              <div class="bar-fill-wrong" style="width:${wPct}%"></div>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderTopicBarRows(items) {
    if (!items || !items.length) {
      return `<p class="section-meta">Finalize um deck para ver seu desempenho por assunto.</p>`;
    }
    return items
      .map((item) => {
        const total = item.total || 0;
        const cPct = total ? (item.correct / total) * 100 : 0;
        const wPct = total ? (item.wrong / total) * 100 : 0;
        return `
          <div class="bar-row">
            <div class="bar-row-head">
              <span class="bar-row-label">${escapeHtml(item.topic)}</span>
              <span class="bar-row-nums">${item.correct} ✓ · ${item.wrong} ✗ (${item.accuracy}%)</span>
            </div>
            <div class="bar-track" aria-hidden="true">
              <div class="bar-fill-correct" style="width:${cPct}%"></div>
              <div class="bar-fill-wrong" style="width:${wPct}%"></div>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderTimeline(timeline) {
    if (!timeline || !timeline.length) {
      return `<p class="section-meta">Nenhuma sessão registrada neste período ainda.</p>`;
    }
    const maxVal = Math.max(...timeline.map((t) => t.total), 1);
    return `
      <div class="timeline-grid">
        ${timeline
          .map((t) => {
            const h = Math.max(8, Math.round((t.total / maxVal) * 72));
            return `
              <div class="timeline-col" title="${escapeHtml(formatDayShort(t.day))}: ${t.correct}/${t.total} (${t.accuracy}%)">
                <span class="timeline-val">${t.accuracy}%</span>
                <div class="timeline-bar" style="height:${h}px"></div>
                <span class="timeline-label">${escapeHtml(formatDayShort(t.day))}</span>
              </div>
            `;
          })
          .join("")}
      </div>
    `;
  }

  // ------------------------------------------------------------------------
  // View: Home (/)
  // ------------------------------------------------------------------------

  async function renderHome() {
    appEl.innerHTML = `<div class="loading-state">Indexando matérias e estatísticas...</div>`;
    const [tree, stats] = await Promise.all([
      apiGet("/api/tree"),
      apiGet(`/api/stats?period=${currentStatsPeriod}`),
    ]);

    const subjects = tree.subjects || [];
    const reminders = stats.reminders || [];

    const subjectsHtml = subjects.length
      ? `<div class="card-grid">
          ${subjects
            .map((sub) => {
              const dueBadge =
                sub.due_count > 0
                  ? `<span class="badge badge-status-overdue">${sub.due_count} p/ revisar</span>`
                  : `<span class="badge badge-status-scheduled">${sub.total_questions} questões</span>`;
              return `
                <article class="nav-card" data-nav="${escapeHtml(sub.route)}" tabindex="0" role="link">
                  <div>
                    <div class="nav-card-top">
                      <h3 class="nav-card-title">${escapeHtml(sub.title)}</h3>
                      ${dueBadge}
                    </div>
                    <p class="nav-card-desc">
                      ${sub.weeks_count} ${sub.weeks_count === 1 ? "semana/módulo" : "semanas/módulos"} · ${sub.decks_count} ${sub.decks_count === 1 ? "deck" : "decks"}
                    </p>
                  </div>
                  <div class="nav-card-meta">
                    <span>Abrir matéria →</span>
                  </div>
                </article>
              `;
            })
            .join("")}
        </div>`
      : `<div class="empty-state">
          <p>Nenhuma matéria com arquivos <code>.html</code> de questões foi encontrada ainda.</p>
          <p>Adicione um arquivo <code>.html</code> dentro de uma subpasta (ex.: <code>linux_and_bash/semana1/historia.html</code>) e recarregue.</p>
        </div>`;

    const remindersHtml = reminders.length
      ? `<div class="reminder-list">
          ${reminders
            .slice(0, 6)
            .map((r) => {
              const status = r.srs.status;
              return `
                <div class="reminder-item status-${escapeHtml(status)}">
                  <div class="reminder-info">
                    <div class="reminder-title">${escapeHtml(r.title)}</div>
                    <div class="reminder-meta">
                      ${escapeHtml(r.subject_title)} · ${escapeHtml(r.week_title)} · ${formatDaysSince(r.srs)} · ${formatNextDue(r.srs)}
                    </div>
                  </div>
                  <div class="reminder-actions">
                    <span class="badge badge-status-${escapeHtml(status)}">${escapeHtml(STATUS_LABELS[status] || status)}</span>
                    <a href="${escapeHtml(r.route)}" data-nav="${escapeHtml(r.route)}" class="btn btn-primary btn-sm">
                      ${status === "new" ? "Iniciar" : "Revisar agora"}
                    </a>
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>`
      : `<div class="empty-state">Sem decks indexados para revisão.</div>`;

    const s = stats.summary;
    appEl.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">Painel de Revisão Ativa</h1>
          <p class="page-subtitle">Pastas não vazias são indexadas automaticamente a partir da raiz do repositório.</p>
        </div>
      </div>

      <section class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Matérias Ativas</div>
          <div class="kpi-value kpi-blue">${tree.summary.subjects_count}</div>
          <div class="kpi-sub">${tree.summary.decks_count} deck(s) · ${tree.summary.total_questions} questões</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Sessões (${currentStatsPeriod === "week" ? "7d" : currentStatsPeriod === "month" ? "30d" : "Total"})</div>
          <div class="kpi-value">${s.sessions_count}</div>
          <div class="kpi-sub">${s.questions_answered} questões respondidas</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Aproveitamento</div>
          <div class="kpi-value ${s.accuracy >= 80 ? "kpi-green" : s.questions_answered ? "kpi-amber" : ""}">${s.questions_answered ? `${s.accuracy}%` : "—"}</div>
          <div class="kpi-sub">${s.correct_count} acertos · ${s.wrong_count} erros</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Para Revisar Hoje</div>
          <div class="kpi-value ${tree.summary.due_count > 0 ? "kpi-red" : "kpi-green"}">${tree.summary.due_count}</div>
          <div class="kpi-sub">com base em repetição espaçada</div>
        </div>
      </section>

      <section class="section">
        <div class="section-header">
          <h2 class="section-title">Matérias Disponíveis</h2>
          <span class="section-meta">Pastas vazias (sem <code>.html</code>) permanecem ocultas</span>
        </div>
        ${subjectsHtml}
      </section>

      <section class="section">
        <div class="section-header">
          <h2 class="section-title">Lembretes de Revisão Espaçada (SRS)</h2>
          <span class="section-meta">Ordenado por urgência</span>
        </div>
        ${remindersHtml}
      </section>

      <section class="section">
        <div class="section-header">
          <h2 class="section-title">Estatísticas Locais</h2>
          <div class="segmented" role="tablist" aria-label="Período das estatísticas">
            <button data-period="week" class="${currentStatsPeriod === "week" ? "active" : ""}">Últimos 7 dias</button>
            <button data-period="month" class="${currentStatsPeriod === "month" ? "active" : ""}">Últimos 30 dias</button>
            <button data-period="all" class="${currentStatsPeriod === "all" ? "active" : ""}">Todo período</button>
          </div>
        </div>

        <div class="stats-two-col">
          <div class="panel-card">
            <h3 class="section-title" style="margin-bottom:0.85rem;">Desempenho por Dificuldade</h3>
            ${renderDifficultyBarRows(stats.by_difficulty)}
          </div>
          <div class="panel-card">
            <h3 class="section-title" style="margin-bottom:0.85rem;">Evolução no Período</h3>
            ${renderTimeline(stats.timeline)}
          </div>
        </div>

        <div class="panel-card" style="margin-top:1rem;">
          <h3 class="section-title" style="margin-bottom:0.85rem;">Desempenho por Assunto</h3>
          ${renderTopicBarRows(stats.by_topic)}
        </div>
      </section>
    `;

    appEl.querySelectorAll("[data-period]").forEach((btn) => {
      btn.addEventListener("click", () => {
        currentStatsPeriod = btn.getAttribute("data-period");
        renderHome();
      });
    });
  }

  // ------------------------------------------------------------------------
  // View: Matéria (/:subject)
  // ------------------------------------------------------------------------

  async function renderSubject(subjectSlug) {
    appEl.innerHTML = `<div class="loading-state">Carregando semanas da matéria...</div>`;
    const tree = await apiGet("/api/tree");
    const subject = (tree.subjects || []).find((s) => s.slug === subjectSlug);
    if (!subject) {
      throw new Error(`Matéria "${subjectSlug}" não encontrada ou sem arquivos HTML válidos.`);
    }

    const weeksHtml = subject.weeks
      .map((w) => {
        const deckChips = w.decks
          .map(
            (d) => `
              <a href="${escapeHtml(d.route)}" data-nav="${escapeHtml(d.route)}" class="deck-chip-btn">
                <span>${escapeHtml(d.title)}</span>
                <span class="badge badge-status-${escapeHtml(d.srs.status)}">${d.total_questions}q</span>
              </a>
            `
          )
          .join("");

        return `
          <article class="nav-card" data-nav="${escapeHtml(w.route)}">
            <div>
              <div class="nav-card-top">
                <h3 class="nav-card-title">${escapeHtml(w.title)}</h3>
                ${
                  w.due_count > 0
                    ? `<span class="badge badge-status-overdue">${w.due_count} p/ revisar</span>`
                    : `<span class="badge badge-topic">${w.total_questions} questões</span>`
                }
              </div>
              <p class="nav-card-desc">${w.decks_count} ${w.decks_count === 1 ? "submódulo" : "submódulos"} com revisão ativa</p>
              <div class="deck-chips" style="margin-top:0.85rem;">${deckChips}</div>
            </div>
            <div class="nav-card-meta">
              <span>Ver ${escapeHtml(w.title)} →</span>
            </div>
          </article>
        `;
      })
      .join("");

    appEl.innerHTML = `
      <div class="breadcrumb">
        <a href="/" data-nav="/">Início</a>
        <span class="breadcrumb-sep">/</span>
        <span>${escapeHtml(subject.title)}</span>
      </div>
      <div class="page-header">
        <div>
          <h1 class="page-title">${escapeHtml(subject.title)}</h1>
          <p class="page-subtitle">${subject.weeks_count} semana(s)/módulo(s) com conteúdo · ${subject.total_questions} questões no total.</p>
        </div>
        <a href="/" data-nav="/" class="btn">← Voltar</a>
      </div>
      <div class="card-grid">${weeksHtml}</div>
    `;
  }

  // ------------------------------------------------------------------------
  // View: Semana / Módulo (/:subject/:week)
  // ------------------------------------------------------------------------

  async function renderWeek(subjectSlug, weekSlug) {
    appEl.innerHTML = `<div class="loading-state">Carregando submódulos...</div>`;
    const tree = await apiGet("/api/tree");
    const subject = (tree.subjects || []).find((s) => s.slug === subjectSlug);
    if (!subject) throw new Error(`Matéria "${subjectSlug}" não encontrada.`);
    const week = (subject.weeks || []).find((w) => w.slug === weekSlug);
    if (!week) throw new Error(`Módulo "${weekSlug}" não encontrado ou vazio.`);

    const decksHtml = week.decks
      .map((d) => {
        const dc = d.difficulty_counts || {};
        return `
          <article class="nav-card" data-nav="${escapeHtml(d.route)}">
            <div>
              <div class="nav-card-top">
                <h3 class="nav-card-title">${escapeHtml(d.title)}</h3>
                <span class="badge badge-status-${escapeHtml(d.srs.status)}">${escapeHtml(STATUS_LABELS[d.srs.status] || d.srs.status)}</span>
              </div>
              <p class="nav-card-desc">${escapeHtml(d.description || "Bateria de questões para revisão ativa.")}</p>
              <div class="quiz-tags" style="margin-top:0.85rem;">
                <span class="badge badge-diff-facil">${dc.facil || 0} fáceis</span>
                <span class="badge badge-diff-media">${dc.media || 0} médias</span>
                <span class="badge badge-diff-dificil">${dc.dificil || 0} difíceis</span>
              </div>
            </div>
            <div class="nav-card-meta">
              <span>${d.total_questions} questões · ${formatDaysSince(d.srs)}</span>
            </div>
          </article>
        `;
      })
      .join("");

    appEl.innerHTML = `
      <div class="breadcrumb">
        <a href="/" data-nav="/">Início</a>
        <span class="breadcrumb-sep">/</span>
        <a href="${escapeHtml(subject.route)}" data-nav="${escapeHtml(subject.route)}">${escapeHtml(subject.title)}</a>
        <span class="breadcrumb-sep">/</span>
        <span>${escapeHtml(week.title)}</span>
      </div>
      <div class="page-header">
        <div>
          <h1 class="page-title">${escapeHtml(week.title)}</h1>
          <p class="page-subtitle">Selecione um submódulo para iniciar a fila aleatória de questões.</p>
        </div>
        <a href="${escapeHtml(subject.route)}" data-nav="${escapeHtml(subject.route)}" class="btn">← Voltar</a>
      </div>
      <div class="card-grid">${decksHtml}</div>
    `;
  }

  // ------------------------------------------------------------------------
  // View: Quiz Deck em Fila (/:subject/:week/:deck)
  // ------------------------------------------------------------------------

  async function renderDeck(subjectSlug, weekSlug, deckSlug) {
    appEl.innerHTML = `<div class="loading-state">Preparando fila aleatória de questões...</div>`;
    const deck = await apiGet(`/api/decks/${encodeURIComponent(subjectSlug)}/${encodeURIComponent(weekSlug)}/${encodeURIComponent(deckSlug)}`);
    startQuizSession(deck, deck.questions, false);
  }

  function startQuizSession(deckMeta, sourceQuestions, isPracticeOnly) {
    // Embaralha a ordem das questões E a ordem das alternativas de cada questão
    const prepared = shuffle(sourceQuestions).map((q) => ({
      ...q,
      shuffledOptions: shuffle(q.options),
    }));

    activeQuiz = {
      deck: deckMeta,
      questions: prepared,
      isPracticeOnly,
      currentIndex: 0,
      // answers[q.id] = { selectedIndex, isCorrect, usedTip }
      answers: {},
      // tipOpen[q.id] = boolean
      tipOpen: {},
      // tipUsed[q.id] = boolean (memoriza se o usuário abriu a dica antes de responder)
      tipUsed: {},
      startedAt: Date.now(),
      submittedResult: null,
      submitting: false,
    };

    renderQuizQuestion();
  }

  function renderQuizQuestion() {
    const qState = activeQuiz;
    const total = qState.questions.length;
    const idx = qState.currentIndex;
    const q = qState.questions[idx];
    const ans = qState.answers[q.id];
    const isAnswered = Boolean(ans);
    const tipVisible = Boolean(qState.tipOpen[q.id]);
    const answeredCount = Object.keys(qState.answers).length;
    const allAnswered = answeredCount === total;
    const progressPct = Math.round((answeredCount / total) * 100);

    const dotsHtml = qState.questions
      .map((item, i) => {
        const a = qState.answers[item.id];
        const cls = [
          "quiz-dot",
          i === idx ? "current" : "",
          a ? (a.isCorrect ? "answered-correct" : "answered-wrong") : "",
        ]
          .filter(Boolean)
          .join(" ");
        return `<button class="${cls}" data-jump="${i}" title="Ir para questão ${i + 1}"></button>`;
      })
      .join("");

    const optionsHtml = q.shuffledOptions
      .map((opt, optIdx) => {
        const classes = ["option-btn"];
        if (isAnswered) {
          if (opt.is_correct) {
            classes.push("correct");
          } else if (ans.selectedIndex === optIdx) {
            classes.push("wrong");
          } else {
            classes.push("dimmed");
          }
        }
        return `
          <li>
            <button type="button" class="${classes.join(" ")}" data-opt-idx="${optIdx}" ${isAnswered ? "disabled" : ""}>
              <span class="option-letter">${LETTERS[optIdx] || optIdx + 1}</span>
              <span class="option-text">${opt.text}</span>
            </button>
          </li>
        `;
      })
      .join("");

    const lightbulbSvg = `
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M9 18h6"></path>
        <path d="M10 22h4"></path>
        <path d="M15.09 14c.18-.98.65-1.74 1.41-2.5A4.65 4.65 0 0 0 18 8 6 6 0 0 0 6 8c0 1 .23 2.23 1.5 3.5A4.61 4.61 0 0 1 8.91 14"></path>
      </svg>
    `;

    const d = qState.deck;
    const isLast = idx === total - 1;

    appEl.innerHTML = `
      <div class="quiz-shell">
        <div class="breadcrumb">
          <a href="/" data-nav="/">Início</a>
          <span class="breadcrumb-sep">/</span>
          <a href="/${escapeHtml(d.subject_slug)}" data-nav="/${escapeHtml(d.subject_slug)}">${escapeHtml(d.subject_title)}</a>
          <span class="breadcrumb-sep">/</span>
          <a href="/${escapeHtml(d.subject_slug)}/${escapeHtml(d.week_slug)}" data-nav="/${escapeHtml(d.subject_slug)}/${escapeHtml(d.week_slug)}">${escapeHtml(d.week_title)}</a>
          <span class="breadcrumb-sep">/</span>
          <span>${escapeHtml(d.title)}</span>
        </div>

        ${
          qState.isPracticeOnly
            ? `<div class="practice-banner">
                <span>Modo reforço: refazendo apenas as questões que você errou (não altera o agendamento SRS do deck completo).</span>
                <button class="btn btn-sm" id="btn-restart-full">Reiniciar deck completo</button>
              </div>`
            : ""
        }

        <div class="quiz-progress-wrap">
          <div class="quiz-progress-meta">
            <span><strong>Questão ${idx + 1}</strong> de ${total}</span>
            <span>${answeredCount}/${total} respondidas (${progressPct}%)</span>
          </div>
          <div class="quiz-progress-track">
            <div class="quiz-progress-fill" style="width:${progressPct}%"></div>
          </div>
        </div>

        <section class="quiz-box">
          <div class="quiz-card-header">
            <div class="quiz-tags">
              <span class="badge badge-topic">${escapeHtml(q.topic)}</span>
              <span class="badge badge-diff-${escapeHtml(q.difficulty)}">${escapeHtml(DIFF_LABELS[q.difficulty] || q.difficulty)}</span>
            </div>
            ${
              q.tip
                ? `<button type="button" id="btn-tip" class="btn btn-tip ${tipVisible ? "active" : ""}">
                    ${lightbulbSvg}
                    <span>${tipVisible ? "Ocultar dica" : "Dica"}</span>
                  </button>`
                : ""
            }
          </div>

          <div class="quiz-prompt">${q.prompt}</div>

          ${
            tipVisible && q.tip
              ? `<div class="tip-box"><strong>Dica:</strong> ${q.tip}</div>`
              : ""
          }

          <ul class="options-list">${optionsHtml}</ul>

          ${
            isAnswered
              ? `<div class="explanation-box ${ans.isCorrect ? "is-correct" : "is-wrong"}">
                  <div class="explanation-title">${ans.isCorrect ? "Resposta correta!" : "Resposta incorreta."}</div>
                  <div>${q.explanation || ""}</div>
                </div>`
              : ""
          }

          <div class="quiz-footer">
            <button type="button" id="btn-prev" class="btn" ${idx === 0 ? "disabled" : ""}>← Previous</button>
            <div style="display:flex;gap:0.5rem;align-items:center;">
              ${
                allAnswered
                  ? `<button type="button" id="btn-finish" class="btn btn-primary" ${qState.submitting ? "disabled" : ""}>
                      ${qState.submitting ? "Salvando..." : "Finalizar e Ver Relatório →"}
                    </button>`
                  : `<button type="button" id="btn-next" class="btn btn-primary" ${isLast ? "disabled" : ""}>Next →</button>`
              }
            </div>
          </div>
        </section>

        <div class="quiz-dots" aria-label="Navegação rápida entre questões">${dotsHtml}</div>
      </div>
    `;

    // Listeners
    const tipBtn = document.getElementById("btn-tip");
    if (tipBtn) {
      tipBtn.addEventListener("click", () => {
        const nextOpen = !qState.tipOpen[q.id];
        qState.tipOpen[q.id] = nextOpen;
        if (nextOpen && !isAnswered) {
          qState.tipUsed[q.id] = true;
        }
        renderQuizQuestion();
      });
    }

    const restartFullBtn = document.getElementById("btn-restart-full");
    if (restartFullBtn) {
      restartFullBtn.addEventListener("click", () => startQuizSession(d, d.questions, false));
    }

    appEl.querySelectorAll("[data-opt-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (qState.answers[q.id]) return;
        const selectedIndex = Number(btn.getAttribute("data-opt-idx"));
        const chosenOpt = q.shuffledOptions[selectedIndex];
        qState.answers[q.id] = {
          selectedIndex,
          isCorrect: Boolean(chosenOpt && chosenOpt.is_correct),
          usedTip: Boolean(qState.tipUsed[q.id]),
        };
        renderQuizQuestion();
      });
    });

    const prevBtn = document.getElementById("btn-prev");
    if (prevBtn) {
      prevBtn.addEventListener("click", () => {
        if (qState.currentIndex > 0) {
          qState.currentIndex -= 1;
          renderQuizQuestion();
        }
      });
    }

    const nextBtn = document.getElementById("btn-next");
    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        if (qState.currentIndex < total - 1) {
          qState.currentIndex += 1;
          renderQuizQuestion();
        }
      });
    }

    const finishBtn = document.getElementById("btn-finish");
    if (finishBtn) {
      finishBtn.addEventListener("click", () => finishQuizSession());
    }

    appEl.querySelectorAll("[data-jump]").forEach((dot) => {
      dot.addEventListener("click", () => {
        qState.currentIndex = Number(dot.getAttribute("data-jump"));
        renderQuizQuestion();
      });
    });
  }

  function computeLocalReport(qState) {
    const topicMap = new Map();
    const diffMap = {
      facil: { difficulty: "facil", total: 0, correct: 0, wrong: 0 },
      media: { difficulty: "media", total: 0, correct: 0, wrong: 0 },
      dificil: { difficulty: "dificil", total: 0, correct: 0, wrong: 0 },
    };
    let correct = 0;
    let wrong = 0;
    const wrongQuestions = [];

    for (const q of qState.questions) {
      const a = qState.answers[q.id];
      const ok = Boolean(a && a.isCorrect);
      if (ok) correct += 1;
      else {
        wrong += 1;
        wrongQuestions.push(q);
      }

      if (!topicMap.has(q.topic)) {
        topicMap.set(q.topic, { topic: q.topic, total: 0, correct: 0, wrong: 0 });
      }
      const tb = topicMap.get(q.topic);
      tb.total += 1;
      if (ok) tb.correct += 1;
      else tb.wrong += 1;

      const db = diffMap[q.difficulty] || diffMap.media;
      db.total += 1;
      if (ok) db.correct += 1;
      else db.wrong += 1;
    }

    const total = qState.questions.length;
    const byTopic = Array.from(topicMap.values())
      .map((t) => ({
        ...t,
        accuracy: t.total ? Math.round((t.correct / t.total) * 1000) / 10 : 0,
      }))
      .sort((a, b) => a.accuracy - b.accuracy || a.topic.localeCompare(b.topic));

    const byDifficulty = ["facil", "media", "dificil"].map((k) => {
      const item = diffMap[k];
      return {
        ...item,
        accuracy: item.total ? Math.round((item.correct / item.total) * 1000) / 10 : 0,
      };
    });

    return {
      total_questions: total,
      correct_count: correct,
      wrong_count: wrong,
      accuracy: total ? Math.round((correct / total) * 1000) / 10 : 0,
      by_topic: byTopic,
      by_difficulty: byDifficulty,
      wrongQuestions,
    };
  }

  async function finishQuizSession() {
    const qState = activeQuiz;
    if (qState.submitting) return;

    const local = computeLocalReport(qState);

    // No modo reforço (somente erros), não sobrescreve o agendamento SRS completo
    if (qState.isPracticeOnly) {
      renderReportView(local, null, null);
      return;
    }

    qState.submitting = true;
    renderQuizQuestion();

    const durationSeconds = Math.max(0, Math.round((Date.now() - qState.startedAt) / 1000));
    const attempts = qState.questions.map((q) => {
      const a = qState.answers[q.id];
      return {
        question_id: q.id,
        topic: q.topic,
        difficulty: q.difficulty,
        is_correct: Boolean(a && a.isCorrect),
        used_tip: Boolean(a && a.usedTip),
      };
    });

    try {
      const saved = await apiPost("/api/sessions", {
        deck_path: qState.deck.deck_path,
        duration_seconds: durationSeconds,
        attempts,
      });
      renderReportView(local, saved.srs, null);
    } catch (err) {
      renderReportView(local, null, `Não foi possível salvar no banco local: ${err.message}`);
    } finally {
      qState.submitting = false;
    }
  }

  function renderReportView(report, srs, saveError) {
    const d = activeQuiz.deck;
    const topicRowsHtml = report.by_topic
      .map(
        (t) => `
          <tr>
            <td><strong>${escapeHtml(t.topic)}</strong></td>
            <td class="num-col kpi-green">${t.correct}</td>
            <td class="num-col kpi-red">${t.wrong}</td>
            <td class="num-col">${t.accuracy}%</td>
          </tr>
        `
      )
      .join("");

    const srsText = srs
      ? `Próxima revisão em <strong>${srs.interval_days} ${srs.interval_days === 1 ? "dia" : "dias"}</strong> (fator ${srs.ease_factor})`
      : activeQuiz.isPracticeOnly
      ? "Modo reforço — agendamento SRS mantido"
      : saveError
      ? escapeHtml(saveError)
      : "—";

    appEl.innerHTML = `
      <div class="quiz-shell">
        <div class="breadcrumb">
          <a href="/" data-nav="/">Início</a>
          <span class="breadcrumb-sep">/</span>
          <a href="/${escapeHtml(d.subject_slug)}" data-nav="/${escapeHtml(d.subject_slug)}">${escapeHtml(d.subject_title)}</a>
          <span class="breadcrumb-sep">/</span>
          <a href="/${escapeHtml(d.subject_slug)}/${escapeHtml(d.week_slug)}" data-nav="/${escapeHtml(d.subject_slug)}/${escapeHtml(d.week_slug)}">${escapeHtml(d.week_title)}</a>
          <span class="breadcrumb-sep">/</span>
          <span>Relatório — ${escapeHtml(d.title)}</span>
        </div>

        <div class="page-header">
          <div>
            <h1 class="page-title">Relatório da Sessão</h1>
            <p class="page-subtitle">${escapeHtml(d.title)} · ${srsText}</p>
          </div>
        </div>

        <section class="panel-card report-hero">
          ${renderPieChartSvg(report.correct_count, report.wrong_count)}
          <div class="kpi-grid" style="width:100%;">
            <div class="kpi-card">
              <div class="kpi-label">Acertos / Total</div>
              <div class="kpi-value kpi-green">${report.correct_count}/${report.total_questions}</div>
              <div class="kpi-sub">${report.accuracy}% de precisão</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-label">Erros / Total</div>
              <div class="kpi-value kpi-red">${report.wrong_count}/${report.total_questions}</div>
              <div class="kpi-sub">${report.wrong_count ? "ótimos pontos para revisar" : "gabaritou!"}</div>
            </div>
            ${
              srs
                ? `<div class="kpi-card">
                    <div class="kpi-label">Revisão Espaçada</div>
                    <div class="kpi-value kpi-blue">+${srs.interval_days}d</div>
                    <div class="kpi-sub">repetição #${srs.repetitions}</div>
                  </div>`
                : ""
            }
          </div>
        </section>

        <section class="stats-two-col">
          <div class="panel-card">
            <h3 class="section-title" style="margin-bottom:0.85rem;">Desempenho por Dificuldade</h3>
            ${renderDifficultyBarRows(report.by_difficulty)}
          </div>
          <div class="panel-card">
            <h3 class="section-title" style="margin-bottom:0.85rem;">Acertos e Erros por Assunto</h3>
            <table class="report-table">
              <thead>
                <tr>
                  <th>Assunto</th>
                  <th class="num-col">Acertos</th>
                  <th class="num-col">Erros</th>
                  <th class="num-col">%</th>
                </tr>
              </thead>
              <tbody>${topicRowsHtml}</tbody>
            </table>
          </div>
        </section>

        <div class="report-actions">
          ${
            report.wrongQuestions.length > 0
              ? `<button type="button" id="btn-retry-wrong" class="btn btn-danger-soft">
                  Refazer apenas as ${report.wrongQuestions.length} que errei
                </button>`
              : ""
          }
          <button type="button" id="btn-retry-all" class="btn btn-primary">Nova tentativa (embaralhar tudo)</button>
          <a href="/${escapeHtml(d.subject_slug)}/${escapeHtml(d.week_slug)}" data-nav="/${escapeHtml(d.subject_slug)}/${escapeHtml(d.week_slug)}" class="btn">Voltar para ${escapeHtml(d.week_title)}</a>
          <a href="/" data-nav="/" class="btn">Ir para o Painel</a>
        </div>
      </div>
    `;

    const retryWrongBtn = document.getElementById("btn-retry-wrong");
    if (retryWrongBtn) {
      retryWrongBtn.addEventListener("click", () => {
        startQuizSession(d, report.wrongQuestions, true);
      });
    }

    const retryAllBtn = document.getElementById("btn-retry-all");
    if (retryAllBtn) {
      retryAllBtn.addEventListener("click", () => {
        startQuizSession(d, d.questions, false);
      });
    }
  }

  // Inicialização
  route();
})();

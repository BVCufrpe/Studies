# Estudos — Repositório & Plataforma de Revisão Ativa

Monorepo de estudos pessoais com uma plataforma local de **Active Recall + Revisão Espaçada (SRS estilo Anki)** integrada diretamente à árvore de diretórios.

Enquanto você organiza seus scripts, códigos, resumos e listas dentro das pastas de cada matéria (`linux_and_bash/`, `AED/`, etc.), a plataforma em `_app/` **varre automaticamente** os diretórios não vazios contendo arquivos `.html` de questões, cria as rotas/cards dinamicamente e acompanha seu desempenho em um banco SQLite local.

---

## Como rodar localmente

O projeto usa **Python 3 + FastAPI + SQLite nativo** no backend e HTML/CSS/JS puro (zero CDN, funciona offline) no frontend.

### Forma rápida (recomendada)

```bash
chmod +x _app/run.sh   # apenas na primeira vez, se necessário
./_app/run.sh
```

O script cria o ambiente virtual `_app/.venv`, instala as dependências de `_app/requirements.txt` (na primeira execução) e sobe o servidor em:

- **Interface Web:** `http://127.0.0.1:8000`
- **Docs interativos da API (Swagger):** `http://127.0.0.1:8000/docs`

### Instalação manual

```bash
cd _app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

---

## Banco de dados local (`reviews.db`)

Cada pessoa que clonar ou testar este repositório possui seu **próprio banco de dados individual**.

- O arquivo `_app/data/reviews.db` está no `.gitignore` para não misturar estatísticas pessoais no Git.
- **Você não precisa rodar migrations manualmente:** na primeira inicialização do backend (evento `lifespan` do FastAPI), o módulo `_app/backend/database.py` cria automaticamente a pasta `_app/data/`, o arquivo `reviews.db` e todas as tabelas necessárias (`quiz_sessions`, `question_attempts` e `srs_state`).
- Se quiser zerar seu histórico e recomeçar do zero, basta parar o servidor, apagar `_app/data/reviews.db` e iniciar novamente.

---

## Estrutura e indexação automática

```text
estudos/
├── _app/
│   ├── backend/          # API FastAPI, scanner de HTML, cálculo SRS e SQLite
│   ├── frontend/         # SPA (roteamento, quiz em fila, gráficos SVG e dashboard)
│   ├── data/             # reviews.db (individual, ignorado no Git)
│   ├── requirements.txt
│   └── run.sh
├── linux_and_bash/
│   └── semana1/
│       └── historia.html # Indexado em /linux_and_bash/semana1/historia
└── AED/                  # Pastas sem .html válido não aparecem na Home
```

### Regras do auto-discovery

1. Pastas iniciadas com `.` ou `_` (como `.git` e `_app`) e pastas técnicas (`node_modules`, `__pycache__`) são ignoradas.
2. Uma **matéria** (ex.: `linux_and_bash`) só aparece na Home (`/`) se tiver pelo menos **1 arquivo `.html` de questões válido** em sua subárvore.
3. Uma **semana/módulo** (ex.: `semana1`) só aparece se contiver pelo menos **1 `.html` válido**.
4. Arquivos `.html` colocados diretamente na raiz da matéria (sem pasta de semana) são agrupados automaticamente em `geral` (`Geral`).
5. Seus scripts `.sh`, códigos C/Python e anotações `.md` podem conviver na mesma pasta sem nenhum conflito.

---

## Formato de um arquivo `.html` de questões

Todo deck deve conter uma tag `<section id="quiz-deck" ...>` com um ou mais cards `<article class="question-card" ...>`:

```html
<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8">
  <title>Título do Submódulo</title>
  <meta name="description" content="Resumo curto do conteúdo revisado.">
</head>
<body>
  <section id="quiz-deck"
           data-title="Título do Submódulo"
           data-description="Resumo curto do conteúdo revisado.">

    <article class="question-card"
             data-id="q1"
             data-topic="Grande Área / Assunto"
             data-difficulty="facil">
      <div class="prompt">Enunciado da questão (suporta HTML como <code>comando</code>).</div>
      <ul class="options">
        <li data-option="A">Alternativa incorreta 1</li>
        <li data-option="B" data-correct="true">Alternativa correta</li>
        <li data-option="C">Alternativa incorreta 2</li>
        <li data-option="D">Alternativa incorreta 3</li>
      </ul>
      <div class="tip">Dica exibida ao clicar no botão de lâmpada.</div>
      <div class="explanation">Explicação mostrada após responder a questão.</div>
    </article>

  </section>
</body>
</html>
```

### Atributos importantes

- `data-id`: identificador único da questão dentro do deck (ex.: `q1`, `q2`).
- `data-topic`: usado para agrupar **acertos e erros por assunto** no relatório final e nas estatísticas semanais/mensais.
- `data-difficulty`: aceita `facil`, `media` ou `dificil` (também normaliza acentos como `fácil`, `média`, `difícil`).
- `data-correct="true"`: marca a alternativa correta (as alternativas e as questões são sempre embaralhadas a cada sessão).

---

## Revisão Espaçada (SRS)

Ao concluir um deck, o backend aplica um algoritmo **SM-2 adaptado** baseado na taxa de acerto da sessão (`accuracy`):

| Taxa de acerto | Qualidade (`q`) | Próxima revisão |
| :--- | :---: | :--- |
| `< 50%` | 1 | Reinicia repetições → `+1 dia` |
| `50% – 64%` | 2 | Reinicia repetições → `+1 dia` |
| `65% – 79%` | 3 | `1d → 3d → intervalo × ease` |
| `80% – 94%` | 4 | `1d → 4d → intervalo × ease` |
| `≥ 95%` | 5 | `2d → 6d → intervalo × ease` |

Na Home (`/`), a seção de **Lembretes de Revisão** destaca os submódulos atrasados, para hoje ou novos, indicando há quantos dias foi a última revisão.

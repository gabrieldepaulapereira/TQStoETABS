# DESKTOP_ARCHITECTURE.md — Arquitetura proposta (aplicação desktop Windows)

> Proposta de arquitetura para evoluir o TQStoETABS a um software desktop profissional. Pré-requisito:
> [PROJECT_AUDIT.md](PROJECT_AUDIT.md). Plano/cronograma: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).
>
> **Nota sobre o nome do arquivo.** O Master Prompt pede um entregável `ARCHITECTURE.md`, mas o repositório
> já tem um `ARCHITECTURE.md` valioso (engenharia reversa dos formatos + decisões). Para não destruí-lo,
> esta proposta está em `DESKTOP_ARCHITECTURE.md`. **Decisão D-ARCH** no plano: manter os dois (recomendado)
> ou renomear o antigo e reusar o nome. Nada será renomeado sem sua aprovação.

---

## 0. DECISÃO REVISADA (2026-12-12) — stack = Walls Design, NÃO PySide6

> **Esta seção supera a recomendação da §2.** O texto original (Alternativa A / PySide6 recomendada) fica
> abaixo, intacto, para rastreabilidade do raciocínio — mas **não é mais a decisão vigente**.

**Decisão do dono do projeto:** a UI/UX usa **o mesmo stack do Walls Design (TS Design)**, o outro produto do
escritório. Mapeei esse stack a partir de `C:\Users\Gabriel Pereira\.claude\projects\WallsDesign`:

- **Frontend:** React 19 + TypeScript + Vite + Tailwind v4 + `zustand` (estado) + `plotly.js` (gráficos) +
  `lucide-react` (ícones). Fonte **Barlow**; tema claro/escuro por tokens CSS (`data-theme`).
- **Casca desktop:** **Tauri 2** (Rust) — janela nativa, instalador NSIS, plugins `dialog`/`fs`/`opener`.
- **Motor:** o pacote Python (`tqs2etabs`) exposto por um **sidecar FastAPI/uvicorn** (`engine/`), com um
  `JobManager` (pools de thread/processo + eventos de progresso por **WebSocket**), empacotado com PyInstaller
  num `Tqs2EtabsEngine.exe` embutido no bundle do Tauri. A casca Rust sobe o motor em `127.0.0.1:porta`
  aleatória, com **token de sessão**, e o encerra ao sair (watchdog por `--parent-pid` + Job Object).

**Por que isto supera a análise da §2.** O contra da Alternativa B era "três toolchains + IPC + empacotamento
híbrido". Esse custo **já foi pago e resolvido** no Walls Design: há um blueprint provado em produção
(`engine/`, `desktop/`, `tools/build_desktop.py`) que resolve exatamente o mesmo problema (app de engenharia
Python → desktop). Reusá-lo significa **consistência entre os dois produtos do escritório** (mesmos padrões de
código, design system, componentes, build), menor risco e manutenção unificada — benefícios que pesam mais que
a fronteira de processo. A latência de serialização é mitigada como no Walls Design: cálculo pesado vira *job*
no pool de processos, com progresso ao vivo; o modelo trafega como JSON só nas transições de etapa, não a cada
interação.

**O que muda em relação ao resto deste documento e do plano.** Onde se lê PySide6/QGraphicsView/QSS/VTK/
SQLite, leia o equivalente do stack web: 2D em **SVG/Canvas (React)**; 3D (quando chegar) em **three.js**;
design system em **Tailwind + tokens CSS**; persistência de opções do app em JSON no `%LOCALAPPDATA%` (padrão
do Walls Design), não SQLite. O **princípio diretor (§1) não muda**: o motor continua intacto e é a única fonte
de verdade. As decisões **D-STACK, D-UIKIT, D-3D, D-PROJFMT, D-PACK** no plano ficam resolvidas por esta
revisão; **D-ARCH, D-STREAMLIT, D-FIDELIDADE, D-VALID, D-NOME** seguem como estavam.

---

## 1. Princípio diretor

**O motor de engenharia não muda e continua sendo a única fonte de verdade.** A auditoria mostrou um núcleo
Python puro, imutável, auditado e já desacoplado de UI (≈7 550 linhas, 113 testes). A nova aplicação é uma
**casca de produto** em volta dele: interface, visualização, persistência, integração ETABS e validação —
tudo **aditivo**, consumindo os casos de uso que já existem (`scan_building`, `normalize`,
`convert_building_definition`) pelos `progress=` que já estão lá.

Consequência arquitetural: a decisão de stack deve **minimizar a fronteira entre a UI e o motor**. Toda
fronteira (processo, linguagem, serialização) é custo de latência, de bug e de manutenção sobre um modelo que
pode ter milhares de elementos.

---

## 2. Decisão de stack — avaliação das alternativas

### Alternativa A — Python + PySide6 (Qt for Python) **[RECOMENDADA]**
Um só processo, um só runtime. A UI importa o pacote `tqs2etabs` diretamente; o futuro COM (`comtypes`) roda
no mesmo processo.

| Critério | Avaliação |
|---|---|
| Fronteira UI↔motor | **nenhuma** — chamada de função direta, objetos passados por referência (sem serializar milhares de elementos) |
| Visualização 2D | **QGraphicsView/QGraphicsScene** — acelerado, seleção/pan/zoom/hit-testing nativos |
| Visualização 3D | **PyVista/VTK** embutido (`QtInteractor`) — padrão de engenharia (picking, cortes, transparência, grandes malhas) |
| Integração ETABS COM | **nativa, no mesmo processo** — sem ponte |
| Distribuição offline / 1 executável | PyInstaller/Nuitka empacotam Python+Qt+VTK num `.exe` |
| Manutenção (dev solo Python) | **uma linguagem**; sem Node/Rust |
| UI "premium" | QSS (tema escuro/claro de alta qualidade) + animações Qt; menos trivial que CSS web, mas suficiente e já usado por softwares de engenharia |
| Risco | empacotar VTK+Qt exige um *spike* cedo (mitigável) |

### Alternativa B — React + TypeScript + Tauri + backend Python (sidecar)
UI web moderna (three.js para 3D), shell Tauri (bundle pequeno), motor Python como processo separado.

| Critério | Avaliação |
|---|---|
| Fronteira UI↔motor | **processo separado + IPC** (stdio/HTTP/websocket): serializar o modelo a cada interação; latência e complexidade reais em modelos grandes |
| UI "premium" | **melhor do mercado** (CSS/animações/three.js) |
| Distribuição | Tauri pequeno, mas **empacotar o runtime Python + PyInstaller do sidecar dentro do Tauri é trabalhoso**; "offline" vira um localhost disfarçado de servidor |
| Integração COM | continua em Python (no sidecar) — ok, mas atrás da ponte |
| Manutenção (dev solo) | **três toolchains** (Node + Rust + Python); maior superfície |
| Risco | IPC + empacotamento híbrido + versionamento de contrato front/back |

### Veredito
**Alternativa A (PySide6).** O fator decisivo é a **ausência de fronteira de processo** sobre um motor Python
que já é a fonte de verdade e que precisará conversar com o ETABS por COM (Python). A Alternativa B entrega a
UI mais bonita, mas paga com IPC, empacotamento híbrido e dupla/tripla toolchain — custo alto para um produto
mantido por um desenvolvedor Python, com modelos potencialmente grandes passando pela ponte a cada seleção.

**Dentro do Qt:** usar **Qt Widgets + QSS** para as telas densas de engenharia (tabelas, formulários,
viewers), com **QML/Qt Quick opcional** só para superfícies de vitrine (dashboard, splash, transições) se
quisermos animação mais rica. (Decisão **D-UIKIT** no plano.)

> Se a prioridade de UI "disruptiva" pesar mais que o custo de integração, a Alternativa B fica como plano B
> documentado — mas **não é a recomendação técnica**.

---

## 3. Arquitetura modular alvo

Mantém a separação que o Master Prompt pede, mapeada sobre o que já existe (★ = já implementado e preservado;
＋ = novo/aditivo):

```
┌─────────────────────────────────────────────────────────────────────┐
│ Desktop UI  (PySide6)                                             ＋  │
│  Dashboard · Sidebar de etapas · Workspace · Viewers 2D/3D ·          │
│  Painel de propriedades · Dashboard de auditoria · Export             │
└───────────────┬───────────────────────────────────────────────┬──────┘
                │ sinais/slots Qt                                 │
┌───────────────▼─────────────┐              ┌────────────────────▼──────┐
│ App Services (orquestração) │              │ Visualization Engine    ＋ │
│  ＋ TaskRunner (QThread/pool)│              │  2D (QGraphicsView),       │
│  ＋ ProjectManager (.t2e)    │              │  3D (PyVista/VTK),         │
│  ＋ AppSettings (SQLite)     │              │  seleção sincronizada,     │
│  ★ application/ (casos de uso)│             │  consome dados neutros     │
└───────┬─────────────────────┘              └───────────┬────────────────┘
        │                                                 │ dados de geometria neutros
┌───────▼─────────────────────────────────────────────────▼────────────┐
│ Core Engine (★ intacto)                                                │
│  importers/tqs  ·  geometry_engine  ·  exporters/etabs  ·  domain      │
│  ＋ viz/plan_data (extração neutra)  ＋ assembled_building (3D)         │
└───────┬───────────────────────────────────────────────────────────────┘
        │
┌───────▼───────────────┐   ┌────────────────────────┐   ┌───────────────┐
│ ETABS Engine        ＋ │   │ Validation Engine    ＋ │   │ Config Mgr  ★＋│
│  E2K (★) + COM (＋,    │   │  auditoria (★) +        │   │  TOML (★) +   │
│  opcional, isolado)    │   │  comparação c/ modelo   │   │  templates +  │
│                        │   │  de referência (＋)     │   │  versão (＋)  │
└────────────────────────┘   └────────────────────────┘   └───────────────┘
```

Correspondência com os módulos pedidos no Master Prompt (§4.1):

| Módulo pedido | Onde fica |
|---|---|
| Core Engine | `importers/tqs` ★ |
| Geometry Engine | `geometry_engine` ★ |
| ETABS Engine | `exporters/etabs` ★ + `etabs/com` ＋ |
| Visualization Engine | `viz/` ＋ (dados neutros em `src/`; render na UI) |
| Validation Engine | `geometry_engine/validation` + `exporters/etabs/verify` ★ + `validation/reference` ＋ |
| Configuration Manager | `domain/config` ★ + templates ＋ |
| Project Manager | `app/project` ＋ (`.t2e`) + `app/settings` ＋ (SQLite) |
| Desktop UI | `ui/` ＋ (PySide6) |

### Estrutura de pastas proposta (apenas adiciona; não move o que existe sem aprovação)
```
TQStoETABS/
├── src/tqs2etabs/            ★ motor (intacto)
│   ├── viz/                  ＋ plan_data.py (extração neutra), assembled_building.py
│   ├── exporters/etabs/com/  ＋ detect.py, importer.py, readback.py (opcional)
│   └── validation/reference/ ＋ compare.py (equivalência com modelo de referência)
├── app/
│   ├── streamlit_app.py      ★ mantido durante a migração (decisão D-STREAMLIT)
│   └── desktop/              ＋ NOVA aplicação PySide6
│       ├── main.py, theme/ (QSS dark+light), widgets/, views/ (dashboard, import,
│       │   diagnostics, building, materials, etabs, viewer2d, viewer3d, audit, export),
│       ├── services/ (task_runner, project, settings), models/ (Qt item models)
├── tests/                    ★ + testes de equivalência, robustez, persistência
├── packaging/                ＋ pyinstaller/nuitka specs, ícone, splash, installer
└── docs/                     ★ ARCHITECTURE.md + PROJECT_AUDIT.md + este + IMPLEMENTATION_PLAN.md
```

---

## 4. Requisitos arquiteturais (como são atendidos)

- **Motor independente da UI** — já é; a UI só importa casos de uso e dataclasses.
- **Nada congela a interface** — `TaskRunner` roda `scan_building`/`convert_building_definition` em
  `QThread`/`QThreadPool` (ou `ProcessPoolExecutor` para conversões pesadas); `progress(fração, texto)` →
  sinal Qt → barra de progresso. O modelo é imutável, então passar entre threads é seguro.
- **Comunicação estruturada entre módulos** — sinais/slots Qt na UI; chamadas de função puras no núcleo.
- **Sem dependências circulares** — mantidas as dependências só-para-dentro da auditoria.
- **Logs centralizados + erros amigáveis** — `logging` para arquivo técnico; casos de uso levantam exceções
  **tipadas** (ex.: `TqsImportError`, `ConversionError`) que a UI traduz em mensagem contextualizada
  (substitui o `st.exception`).
- **Tipagem e validação** — dataclasses frozen + `Config._build` já rejeita chave desconhecida; acrescentar
  versão ao `.t2e` e ao TOML.
- **Rastreabilidade TQS→convertido** — já garantida por `Provenance`/`ChangeRecord`; a UI a expõe no painel
  de propriedades e no antes/depois.
- **Evolução independente** — regras do motor são funções puras plugadas no `pipeline`; a UI evolui sem tocar
  no motor.

---

## 5. Visualização (Visualization Engine)

- **Dados neutros primeiro.** Extrair para `src/tqs2etabs/viz/plan_data.py` o que hoje está em
  `app/plan_view.py` (contornos de laje, meio de viga, tabelas de elementos), **sem plotly/pandas**,
  devolvendo estruturas simples (pontos, polígonos, rótulos, ids TQS). Assim 2D e 3D partilham a mesma fonte.
- **2D (QGraphicsView):** itens por elemento (pilar/parede/viga/laje/nó/eixo/cota), pan/zoom/ajustar,
  seleção múltipla, filtros de visibilidade, hover com propriedades, navegação entre pavimentos.
- **3D (PyVista/VTK):** `assembled_building` monta stories × geometria 2D (altura de cada story da tabela de
  pisos). Órbita/pan/zoom, ocultar categorias, transparência, cortes por pavimento, isolamento, picking.
- **Seleção sincronizada 2D↔3D↔tabela:** cada item carrega o `id` TQS e o `source` de conversão; selecionar
  em qualquer vista destaca nas outras e abre o **painel de propriedades** (id, tipo, pavimento, coordenadas,
  seção, material, nós, **origem TQS** via `Provenance` e **transformações** via `ChangeRecord`, e a
  correspondência no E2K via `node_to_point`/nome do objeto).

---

## 6. ETABS Engine (E2K sempre; COM opcional)

- **E2K é o caminho principal e independente do ETABS** — como já é.
- **COM (`comtypes`) atrás de interface**, em `exporters/etabs/com/`: detectar instalação/versão, abrir o
  ETABS, importar o `.e2k`, consultar propriedades e registrar problemas de importação. **Nunca** é
  dependência para gerar o E2K. Conforme sua indicação, **a validação da parte ETABS será feita pelo
  desktop** — o fluxo é: gerar E2K → (opcional) importar no ETABS via COM → ler de volta e comparar.

---

## 7. Validação com modelos de referência (Validation Engine)

Implementa a Seção 11 do Master Prompt (hoje ausente):
- Ler um `.e2k` **feito à mão** no escritório (amplia `e2k_reader`), montar a mesma descrição neutra.
- Comparar **equivalência estrutural** (não igualdade textual): geometria, nós, conectividade, comprimentos,
  orientações, seções, materiais, espessuras, diafragmas, modificadores, restrições — classificando cada
  diferença (equivalente / tolerável / não tolerável) com justificativa e tolerância **documentada**.
- Biblioteca progressiva de casos (simples → complexos) como testes de regressão de equivalência.

---

## 8. Persistência (Project Manager)

- **`.t2e` = container zip** com `manifest.json` (versão do formato), `building_definition.json` (já
  serializável), `config.toml`, modelos normalizados em cache (via `model_to_json` + novo leitor), cópias dos
  arquivos TQS de origem (rastreabilidade; **os originais nunca são alterados**), resultados de auditoria e
  histórico de operações. Abrir/fechar sem reprocessar.
- **SQLite** só no nível do app: projetos recentes, preferências (tema), estado de janela. (Decisão
  **D-PROJFMT**.)
- **Versionamento** do formato desde o v1.

---

## 9. Distribuição

- **PyInstaller primeiro** (maduro com PySide6; VTK exige ajuste de hooks/data) — *spike* na Fase 1 para
  provar o empacotamento com Qt+VTK num `.exe` único, ícone e splash. **Nuitka** avaliado depois por
  tamanho/velocidade. (Decisão **D-PACK**.)
- Offline total; sem Python/instalação manual; Windows 10/11 a validar em ambiente limpo.
- Arquitetura preparada para atualização automática no futuro (não no MVP).

---

## 10. O que esta arquitetura explicitamente **não** faz

- Não reescreve o motor (regra 1 do Master Prompt).
- Não acopla motor à UI (regra 9).
- Não torna o COM obrigatório.
- Não inventa dados para preencher telas (regra 3): toda visualização vem do motor; onde um dado não existe
  (ex.: fck de viga/laje sem RESEST2), a UI mostra a origem (default/estimado), nunca como medição real.
- Não faz correção geométrica silenciosa (regra 7): toda transformação continua em `ChangeRecord` e é
  mostrada no antes/depois.

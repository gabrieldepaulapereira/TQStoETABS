# IMPLEMENTATION_PLAN.md — Plano de execução, testes e decisões

> Pré-requisitos: [PROJECT_AUDIT.md](PROJECT_AUDIT.md) e [DESKTOP_ARCHITECTURE.md](DESKTOP_ARCHITECTURE.md).
> **Nada de implementação começa antes da sua aprovação da arquitetura e deste plano** (Master Prompt §16, §20).
> O cronograma usa **marcos relativos** (dev solo); cada fase termina com uma demonstração, testes e um
> relatório do que foi feito / problemas / próximo passo.

---

## 0. DECISÃO REVISADA (2026-12-12) — stack = Walls Design

> O stack foi definido pelo dono do projeto como **o mesmo do Walls Design (TS Design)**. Ver
> [DESKTOP_ARCHITECTURE.md §0](DESKTOP_ARCHITECTURE.md). Isto resolve **D-STACK/D-UIKIT/D-3D/D-PROJFMT/D-PACK**:
>
> - **Frontend:** React 19 + TypeScript + Vite + Tailwind v4 + zustand + plotly + lucide (fonte Barlow, tema
>   claro/escuro por tokens CSS). **Casca:** Tauri 2 (Rust, instalador NSIS).
> - **Motor:** `tqs2etabs` exposto por sidecar **FastAPI/uvicorn** (`engine/`) com `JobManager`
>   (pools thread/processo + progresso por WebSocket), empacotado com PyInstaller (`Tqs2EtabsEngine.exe`).
> - **2D** em SVG/Canvas; **3D** (depois) em three.js; opções do app em JSON no `%LOCALAPPDATA%`.
>
> Abaixo, onde o texto disser PySide6/QThread/QSS/VTK/SQLite, leia o equivalente web. O **motor permanece
> intacto** — princípio inalterado.

---

## 1. Estratégia de migração (resumo)

- **Motor preservado e intacto**; tudo novo é **aditivo**.
- **UI desktop (React + Tauri, sidecar Python) construída ao lado**, consumindo os casos de uso existentes
  (`scan_building`, `normalize`, `convert_building_definition`) pelo `engine/` FastAPI.
- **Streamlit mantido vivo** durante a migração como rede de segurança e opção de nuvem (até decidir o
  contrário — D-STREAMLIT); retirado só quando o desktop cobrir o fluxo.
- **Refatorações só aditivas** (extrair `viz/plan_data`, criar `assembled_building`, persistência, COM,
  comparação com referência). Qualquer mudança no motor passa por teste de equivalência antes/depois.
- **Em paralelo e desde cedo:** dois *spikes* de risco — (a) empacotamento PyInstaller+Qt+VTK; (b) leitura de
  um modelo ETABS de referência via COM — porque definem viabilidade de distribuição e de validação.

---

## 2. Fases e entregáveis

### Fase 0 — Auditoria e arquitetura  **(esta entrega)**
- Entregáveis: `PROJECT_AUDIT.md`, `DESKTOP_ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md`.
- **Pare aqui para aprovação.** Não inicio a reescrita antes do seu aval.

### Fase 1 — Fundação da aplicação
- **Motor sidecar** `engine/` (FastAPI/uvicorn + `JobManager` com pools de thread/processo e progresso por
  WebSocket): rotas `/health`, `/settings`, `/scan`, `/analyze`, job `/jobs/convert`; token de sessão; CORS
  só local. Espelha o padrão `engine/` do Walls Design.
- **App desktop** `desktop/` (React 19 + TS + Vite + Tailwind v4 + zustand): design system (tokens
  claro/escuro, Barlow, componentes `.card/.btn/.field/.seg`); shell (sidebar por etapas do fluxo
  TQS→ETABS + topbar + barra de status do motor); Dashboard (novo/abrir/recentes); cliente do motor
  (`api/engine.ts`: resolve porta+token via Tauri, REST `/api/v1` + WS, `runJob`); estado + persistência
  `.t2e` (abrir/salvar via `@tauri-apps/plugin-fs` + `-dialog`).
- **Casca Tauri** `desktop/src-tauri/` (Rust): sobe o sidecar, entrega porta+token à tela, encerra ao sair.
- **Spike de empacotamento** `tools/build_desktop.py` (PyInstaller → `Tqs2EtabsEngine.exe` + `tauri build`
  NSIS).
- Testes: `python -m engine.main` sobe e responde `/health`; `/scan` no TESTE lista os 7 pisos; `tsc` +
  `vite build` do frontend sem erros.
- Demo: app abre, conecta no motor, varre a pasta TESTE e lista o edifício; alterna tema; abre/salva `.t2e`.

### Fase 2 — Migração do motor para a UI
- Ligar `scan_building`/`normalize`/`convert_building_definition` à UI via `TaskRunner`; exceções tipadas +
  mensagens contextualizadas (fim do `st.exception`); extrair `viz/plan_data` (sem plotly/pandas).
- **Regra:** nenhuma mudança de comportamento do motor. Testes de equivalência garantem E2K idêntico ao da
  CLI para os fixtures.
- Testes: equivalência UI × CLI (mesmo E2K/relatório); testes de `viz/plan_data`.
- Demo: varrer o TESTE pela UI e gerar o mesmo E2K que a CLI.

### Fase 3 — Fluxo de conversão (telas)
- Importação (seleção de pasta, diagnóstico interativo de arquivos ausentes/incompatíveis); Diagnóstico
  (dados reais do motor: edifício, pisos, cotas, PD, materiais, contagens); Edifício (pisos/cotas/PD/níveis
  paramétricos — reusar `application/levels`); Configurações ETABS por categorias (General, Materials, Frame/
  Area Sections, Stiffness Modifiers, Diaphragms, Load Patterns/Cases/Combinations, Modeling Rules, Export);
  **templates** (criar/editar/duplicar/reutilizar; edição global e individual com override); Exportação
  (destino, resumo, tela de conclusão, abrir pasta).
- Testes: edição de pisos/materiais reflete no E2K; persistência das configurações no `.t2e`.
- Demo: fluxo completo TQS→E2K pela UI, com template do escritório.

### Fase 4 — Visualização
- 2D (QGraphicsView): pilares/vigas/lajes/paredes/nós/eixos/cotas, pan/zoom/filtros/seleção/propriedades.
- 3D (PyVista/VTK): `assembled_building`, órbita, categorias, transparência, cortes por pavimento,
  isolamento, picking.
- Seleção sincronizada 2D↔3D↔tabela; painel de propriedades (origem TQS + transformações + correspondência E2K).
- Testes: `assembled_building` (geometria por story); extração de propriedades; picking lógico.
- Demo: inspecionar o edifício em 2D e 3D, selecionar um pilar e ver sua origem e transformações.

### Fase 5 — Auditoria e validação
- Dashboard de auditoria (4 níveis: Critical/Error/Warning/Info; por pavimento/categoria; clicar → navegar
  até o elemento na vista); antes/depois (geometria original × normalizada × exportada, a partir dos
  snapshots do pipeline); biblioteca de modelos de referência + comparação de **equivalência estrutural**
  (não textual) com classificação e tolerâncias documentadas.
- Testes: equivalência contra 1º modelo de referência; regressão (mudança de regra → reexecuta casos
  afetados).
- Demo: comparar modelo gerado × modelo feito à mão, com diferenças classificadas.

### Fase 6 — Integração ETABS (COM) — *validação pelo desktop*
- `exporters/etabs/com/`: detectar/abrir ETABS, importar o `.e2k`, ler de volta (joints/frames/areas,
  coordenadas, seções), registrar problemas; readback comparado ao modelo. Opcional e isolado.
- Conforme sua indicação, **a parte ETABS será validada pelo desktop**: o fluxo gera o E2K e o desktop o
  confere no ETABS (COM) e contra os modelos de referência (Fase 5).
- Testes: readback contra o E2K gerado (onde houver ETABS); mocks onde não houver.
- Demo: gerar → importar no ETABS → relatório de verificação.

### Fase 7 — Distribuição
- Otimização; empacotamento final (PyInstaller, e Nuitka se valer a pena); executável com ícone/splash;
  teste em ambiente limpo (Win 10/11); documentação do usuário; preparar atualização automática (futuro).
- Entregável: instalador/executável + guia.

---

## 3. Plano de testes

| Camada | O que testar | Como |
|---|---|---|
| Parser LDF/LST | continuações, qualificadores, reconstrução de pilares, variantes (status, R sem ANG, G sem LAMINAS) | unit + **novas fixtures sintéticas** e property-tests de robustez |
| Motor geométrico | clustering, alinhamento, extensão, cantos, lajes, grids, conectividade | unit (ampliar) + snapshots |
| Normalização | Δcomprimento/área dentro da tolerância; auditoria registra toda mudança | unit + cruzamento LDF×LST |
| Exportação E2K | golden file + releitura; **modo sem timestamp** para diff estável | unit (ampliar) |
| **Equivalência (novo)** | modelo gerado × modelo de referência feito à mão | integração; tolerâncias **documentadas**, nunca inventadas |
| **Robustez (novo)** | LDFs com variantes/tokens desconhecidos não derrubam nem geram modelo errado silencioso | property/fuzz |
| Persistência | `.t2e` salva/abre sem reprocessar; versão do formato | unit |
| COM (onde houver ETABS) | detecção, importação, readback | integração + mocks |
| UI | serviços e modelos (não pixels); fluxo equivalente à CLI | unit dos serviços + e2e leve |

Regras (Master Prompt §15): preservar os 113 testes; **não** apagar teste que falha para a suíte passar;
testes de regressão com arquivos reais respeitando confidencialidade; comparar resultado antes/depois a cada
mudança de motor.

---

## 4. Riscos e mitigações (do PROJECT_AUDIT §9, acionáveis)

| Risco | Fase que mitiga |
|---|---|
| E2K só validado contra si mesmo (R1) | 5 (referência) + 6 (COM) — **prioridade** |
| DFS ignorado / NEEDS_REVIEW (R2) | depende de **D-FIDELIDADE** (decisão de engenharia do escritório) |
| Modificadores/diafragmas/combos só via template (R3) | 3 (regras no motor) + 5 (equivalência confirma) |
| Cargas parciais (R4) | 3/5 — roadmap de cargas; relatório explicita o não exportado |
| Empacotamento Qt+VTK (R-PACK) | spike na Fase 1 |
| Determinismo/timestamp (R7) | Fase 2 (modo sem timestamp) |

---

## 5. Decisões que precisam da sua aprovação

| # | Decisão | Recomendação | Alternativas |
|---|---|---|---|
| **D-STACK** | Stack da aplicação | **PySide6 (Python, 1 processo)** | React+Tauri+sidecar Python |
| **D-UIKIT** | Dentro do Qt | **Widgets + QSS**, QML só em vitrine | QML/Qt Quick pleno |
| **D-3D** | Engine 3D | **PyVista/VTK embutido** | Qt3D/QtQuick3D; three.js em QWebEngine |
| **D-PROJFMT** | Formato de projeto | **`.t2e` zip (json+toml+cache) + SQLite p/ app** | SQLite puro; JSON puro |
| **D-PACK** | Empacotamento | **PyInstaller 1º, Nuitka depois** | Nuitka direto |
| **D-ARCH** | Nome do doc de arquitetura | **manter `ARCHITECTURE.md` + `DESKTOP_ARCHITECTURE.md`** | renomear o antigo e reusar `ARCHITECTURE.md` |
| **D-STREAMLIT** | Destino do app Streamlit | **manter durante a migração** | aposentar já; manter como opção de nuvem permanente |
| **D-FIDELIDADE** | Escopo de fidelidade de engenharia (decisão do escritório, não técnica) | tratar como roadmap priorizado | quais entram no MVP: `DFS`/offsets · diafragmas e modificadores sem template · cargas DIP/ARE/alvenaria · vigas inclinadas · pilar-frame |
| **D-VALID** | Fluxo de validação ETABS | **desktop importa via COM + compara com modelo de referência** (conforme sua indicação) | só comparação de arquivos; só readback |
| **D-NOME** | Nome/identidade do produto | definir (provisório: "TQS → ETABS") | — |

**D-FIDELIDADE** é a mais importante para a confiabilidade (R2–R4) e é **sua decisão de engenharia**: define
o que o produto promete reproduzir da metodologia do escritório. Sugiro resolvê-la com 1–2 modelos de
referência em mãos, o que naturalmente orienta as Fases 3 e 5.

---

## 6. Próximo passo

Aguardo sua **aprovação da arquitetura (D-STACK/D-UIKIT/D-3D) e do plano**, e as respostas às decisões acima
— sobretudo **D-FIDELIDADE** e **D-VALID**. Com isso, inicio a **Fase 1** (fundação + design system +
persistência + spike de empacotamento). Não começo a reescrita antes disso.

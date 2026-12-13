# STATUS / HANDOFF — Tqs2Etabs Desktop

> Ponto único de retomada do projeto (inclusive em outra máquina/conta). Resume **onde estamos**, **as
> decisões já tomadas** e **o plano daqui pra frente**. Detalhe completo em:
> [PROJECT_AUDIT.md](PROJECT_AUDIT.md) · [DESKTOP_ARCHITECTURE.md](DESKTOP_ARCHITECTURE.md) ·
> [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Última atualização: **2026-12-13**.

## 1. Onde estamos

- **Fase 0 (auditoria + arquitetura):** concluída e aprovada. Os três documentos acima estão prontos; a
  recomendação de stack foi **revisada** (ver §2).
- **Fase 1 (fundação):** **construída e verificada.** Criados:
  - `engine/` — motor sidecar FastAPI sobre o `tqs2etabs` (intacto): rotas `/health`, `/settings`, `/scan`,
    `/analyze`, job `/jobs/convert` (progresso por WebSocket), token de sessão, CORS só local.
  - `desktop/` — app Tauri + React 19 + TypeScript + Vite + Tailwind v4 + zustand: shell (sidebar por etapas,
    topbar, barra de status), design system (tokens claro/escuro, fonte Barlow), páginas Dashboard / Importar /
    Modelo / Exportar / Opções / Ajuda, cliente do motor (`src/api/engine.ts`), persistência `.t2e`.
  - `desktop/src-tauri/` — casca Rust que sobe o sidecar, entrega porta+token à tela e o encerra ao sair.
  - `tools/build_desktop.py` + `tools/motor_entry.py` — empacotamento (PyInstaller + Tauri NSIS).
  - Deps do motor em `pyproject.toml`, extra `[desktop]`.
- **Verificado:**
  - Motor sobe (`ENGINE_READY`), serve `/health`; `/scan` na pasta `tests/fixtures/TESTE` → 4 plantas, 7
    pisos, 0 erros; `/jobs/convert` gera o E2K completo (8 stories, 60 pontos, 93 frames, 16 piers) sem erros.
  - Frontend passa `tsc` + `vite build`.
  - App roda via `pnpm tauri dev` (janela abre, motor conecta).
  - **Motor congelado** (`Tqs2EtabsEngine.exe`, ~45 MB) roda standalone: `ENGINE_READY` + `/health` + `/scan`
    OK — PyInstaller embute FastAPI/uvicorn/websockets + `tqs2etabs` + `config/` corretamente.
  - Instalador NSIS: **spike em andamento** (`python tools/build_desktop.py --app`).
- **Fase 4 (validacao no ETABS via COM): construida e rodada em modelos reais** (2026-12-12). Ver
  [ETABS_VALIDATION.md](ETABS_VALIDATION.md) e [OFFICE_ETABS_PATTERNS.md](OFFICE_ETABS_PATTERNS.md).
  - `exporters/etabs/com/` (sessao propria e oculta, nunca se conecta a ETABS aberto; leitor COM ->
    `EtabsSnapshot`), `validation/` (releitura `ETB-*`, comparacao com referencia `REF-*`, perfil de modelagem,
    relatorio md), `application/validate_etabs.py`, CLI `validate-etabs` / `etabs-snapshot` / `compare-snapshots`,
    motor `GET /etabs/status` + job `POST /jobs/validate_etabs` (thread STA), `comtypes` no extra `[desktop]`.
  - Nucleo intacto. 123 testes + 1 integracao opcional (`TQS2ETABS_ETABS_TESTS=1`).
  - TESTE importado no ETABS 23.3.1: releitura identica (0 erros).
  - 8 pares TQS x ETABS (GPA, GPB, MAR, NT, MD, NF, NEX, MHK) + 12 exemplos: 28 leituras no ETABS.
    **MHK fecha**: paredes 2816 x 2814 m, vigas 6441 x 6449 m, lajes 25072 x 25046 m², piers 99,7%.
  - **Achados no conversor (propostas, nada aplicado):**
    1. `absorb_offset_slabs` perde lajes. GPB: L1 de 464 m² absorvida na L102 de 2 m² gera poligono de -78 m²,
       perda de ~386 m² por pavimento tipo.
    2. NF: 0 paredes exportadas **sem nenhum aviso**.
    3. Poligonos de laje invalidos (vertices duplicados / auto-intersecao) que o ETABS recusa: GPA L3/L4, MAR L8/L11.
    4. Vigas de comprimento zero que o ETABS cria sem secao (NF, 18).
    5. Cota do TQS != base + soma dos PD (NT/NF 1–3 cm; MAR com pavimento "101 PAV" a 334 m).
    6. Pavimento `0-Fundacao` com PD 0: paredes de fundacao nao criadas.
    7. Nomes de pavimento em PT (regra do escritorio: `N-ABREV` em ingles).
    8. Pier por pilar, nao por perna.
    9. Apoio 111111 (escritorio: 111000 ou molas).

## 2. Decisões já tomadas

- **Stack = Walls Design (TS Design)**, não PySide6 (decisão do dono). Tauri 2 (Rust) + React 19 + TS + Vite +
  Tailwind v4 + zustand + lucide (fonte Barlow); motor Python como **sidecar FastAPI/uvicorn** empacotado por
  PyInstaller (`Tqs2EtabsEngine.exe`) + instalador NSIS. Blueprint copiado do Walls Design. (DESKTOP_ARCHITECTURE §0)
- **Motor intacto:** nenhuma regra de engenharia muda; tudo é **aditivo**. O `src/tqs2etabs` continua a única
  fonte de verdade (puro, auditado, 113 testes).
- **Fidelidade do escritório:** o modelo ETABS **não usa DFS nem offset de viga — tudo alinhado pelo eixo**
  (bate com `policy.ignore_vertical_offsets = true`). As demais regras de fidelidade serão calibradas com os
  **modelos ETABS/E2K de referência** que o dono enviará.
- **Fontes de dados:** `LDF` = geometria completa (cm); `LST` = cotas/pé-direito dos pisos + avisos do TQS +
  quantidades para validação cruzada; **DXF descartado**.
- **Validação (risco principal R1):** hoje o E2K só é validado contra si mesmo. A validação real no ETABS
  (via COM + comparação com modelos de referência) **será feita na conta que tem o ETABS** (ver §4).
- **Persistência:** projeto em `.t2e` (JSON por ora; pode evoluir para zip). Opções do app em
  `%LOCALAPPDATA%\Tqs2Etabs\settings.json`. Separador decimal do E2K segue o locale (pt-BR = vírgula).
- **D-ARCH:** o documento novo é `DESKTOP_ARCHITECTURE.md` para preservar o `ARCHITECTURE.md` antigo (eng.
  reversa dos formatos). Nada foi renomeado.
- Decisões em aberto no plano: **D-STREAMLIT** (quando aposentar o Streamlit), **D-FIDELIDADE** (regras finas),
  **D-VALID** (protocolo de validação ETABS), **D-NOME** (nome comercial do produto).

## 3. Plano daqui pra frente

Resumo (detalhe em [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)):

- **Fase 2 — Migração do motor para a UI:** ligar o fluxo completo às telas; **vista 2D em planta** (SVG/Canvas,
  a partir de um endpoint de geometria do motor); testes de equivalência UI × CLI (mesmo E2K); mensagens de erro
  tipadas.
- **Fase 3 — Fluxo de conversão (telas):** importação com diagnóstico de arquivos ausentes; edição de pisos/
  cotas/PD/níveis; **configurações do ETABS por categorias** (materiais, seções, modificadores de rigidez,
  diafragmas, casos/combinações, regras de modelagem); **sistema de templates** do escritório; exportação.
- **Fase 4 — Validação e confiança:** integração **ETABS via COM**; comparação do E2K gerado contra modelos de
  referência; relatório de fidelidade. (fecha o risco R1)
- **Fase 5 — Visualização 3D** (three.js), **Fase 6 — polimento/UX**, **Fase 7 — distribuição** (instalador
  assinado, auto-update), conforme o plano.

## 4. Divisão de trabalho entre contas / máquinas

- **Máquina com Rust + Node (compila/empacota):** frontend React/TS, casca Tauri, instalador NSIS, qualquer
  verificação `tsc`/`vite build`/`cargo`.
- **Máquina só com Python (sem pnpm/cargo):** motor (`engine/`, endpoints), lógica do núcleo, **validação ETABS
  via COM**, documentação, testes Python (`pytest`). Dá para rodar o motor e exercitar as rotas sem o front.

## 5. Como rodar

```bash
# Núcleo + testes (qualquer máquina)
pip install -e ".[dev]"
pytest

# Só o motor (qualquer máquina com Python)
pip install -e ".[desktop]"          # fastapi, uvicorn, websockets
set PYTHONPATH=src                    # Windows (bash: export PYTHONPATH=src)
python -m engine.main --port 8765 --token ""   # depois: http://127.0.0.1:8765/api/v1/health

# App desktop completo (precisa de Node+pnpm e Rust)
cd desktop && pnpm install && pnpm tauri dev

# Gerar o instalador (precisa de Node+pnpm, Rust e pyinstaller)
python tools/build_desktop.py        # --motor só o exe; --app só o instalador
```

- **Calibracao com o criterio do escritorio (2026-12-13):** ortogonalizacao, paredes poligonais, lajes com bico,
  diagonais de pavimento rigido, cargas (DIP/ARE/alvenaria/DM/FACADE/LIVE x RLIVE), diafragma SRD, modificadores,
  articulacoes (parede-parede) e limite de viga-parede. Tabela em OFFICE_ETABS_PATTERNS.md (secao 2026-12-13).
  160 testes. Validacao no ETABS 23.3.1: ver relatorio da noite (scratchpad `reports_v5`).

- 2026-12-13: cargas nomeadas do TQS (TABCAR.DAT) lidas; alvenaria leve conservada na média; laje com bico corrige até 2 vértices. Contexto completo em docs/CONTEXTO_2026-12-13.md.

## 6. Próximos passos imediatos

- **(Fase 4, decisao do dono)** autorizar as correcoes do nucleo listadas em §1 (cada uma com teste de equivalencia);
  definir regras de pier por perna / abertura / LB / outrigger; fechar o template do escritorio (diafragma SRD,
  modificadores, massa, P-Delta, modal, sequencia, combinacoes) a partir de OFFICE_ETABS_PATTERNS.md.
- MAXI e PLACA ficaram fora: sem LST de planta (gerar no TQS).

- **(conta com ETABS)** implementar a validação via COM e o endpoint de geometria do modelo (dados reais para
  a vista 2D); enviar modelos ETABS/E2K de referência para calibrar a fidelidade.
- **(conta com Rust+Node)** vista 2D `PlanView` (SVG) verificada; telas de template/configuração ETABS.

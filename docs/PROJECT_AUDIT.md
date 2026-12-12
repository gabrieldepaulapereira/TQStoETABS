# PROJECT_AUDIT.md — Auditoria da aplicação atual (Fase 0)

> Auditoria do repositório **TQStoETABS** feita **antes** de qualquer alteração, como base para a
> evolução a software desktop. Nenhuma linha do motor foi modificada nesta fase.
> Documentos complementares: [DESKTOP_ARCHITECTURE.md](DESKTOP_ARCHITECTURE.md) (arquitetura proposta)
> e [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) (plano e cronograma).
>
> Método: leitura integral de `src/tqs2etabs/` (≈7 550 linhas), `app/` (845 linhas), `config/`, `docs/`
> e `tests/`; execução da suíte (`113 passed`, Python 3.13). As afirmações numéricas vêm do código lido;
> as de engenharia estrutural estão marcadas quando são juízo e não fato verificado no repositório.

---

## 1. Arquitetura atual

Camadas com dependência **apenas para dentro** (a UI conhece a aplicação; a aplicação conhece domínio,
importadores, motor e exportador; o domínio não conhece ninguém). Isso já é a separação que o Master
Prompt pede — e é o ativo mais valioso do projeto.

```
app/  (Streamlit + plotly)          ← ÚNICA camada acoplada a framework de UI
  │   streamlit_app.py, plan_view.py
  ▼
src/tqs2etabs/
  application/     casos de uso: analyze · normalize · export · building · comparison ·
  │                cross_validation · levels · tqs_warnings   (orquestram; sem regra geométrica)
  ├── importers/tqs/   ldf/(parser, builder, document) · lst/(parser, document) · building · common
  ├── geometry_engine/ pipeline + regras puras (modelo→StepResult): column_axes · normalization ·
  │                    alignment · beam_wall_overlap · slabs · connectivity · grids · validation · multi_story
  ├── exporters/etabs/ mapping · description · e2k_writer · e2k_template · e2k_reader · verify · template
  └── domain/          model · elements · geometry · diagnostics · config · building · materials  (puro, sem I/O)
```

Características técnicas confirmadas no código:

- **Núcleo 100% Python stdlib.** `pyproject.toml` → `dependencies = []`; apenas `pytest` em `[dev]`. O app
  acrescenta `streamlit`, `pandas`, `plotly` (`requirements.txt`). O motor **não importa nada de Streamlit**.
- **Imutabilidade.** Todo o modelo são `@dataclass(frozen=True, slots=True)`; transformações via
  `dataclasses.replace`. Facilita threads, snapshots e cache.
- **Funções puras no motor.** Cada regra é `(model, config) -> StepResult`; o `pipeline.run_engine` encadeia
  e guarda o snapshot de entrada de cada passo (`EngineResult.snapshots`). Determinístico.
- **Rastreabilidade embutida.** `Provenance` em cada elemento (id TQS + valores originais em cm),
  `Diagnostic(level, code, message, source, refs, action, location)` e `ChangeRecord(before, after, reason,
  rule, step, tolerance)`. O relatório de auditoria é gerado a partir disso (BEFORE/AFTER/REASON).
- **Configuração explícita.** `config/default.toml` → `Config` (dataclasses `Tolerances`, `ModelingPolicy`,
  `GridNaming`, `EtabsOptions`), passada por parâmetro. Sem estado global.
- **Progresso já instrumentado.** `scan_building(..., progress=cb)` e `convert_building_definition(..., progress=cb)`
  recebem `callback(fração, texto)` — pronto para ligar a uma barra de progresso de outra UI.

---

## 2. Mapa dos módulos

| Módulo | Responsabilidade | Linhas | Depende de | Acoplado ao Streamlit? |
|---|---|---:|---|:---:|
| `domain/model.py` | `StructuralModel` (agregado imutável) + consultas | 60 | domain | não |
| `domain/elements.py` | `Node, Column, Beam, Slab, Story, Material, GridLine, Load*`, enums de papel/apoio | 280 | geometry | não |
| `domain/geometry.py` | `Point`, polígonos, área/centroide, ponto-em-polígono, retângulo local | 126 | — | não |
| `domain/diagnostics.py` | `Diagnostic`, `ChangeRecord`, `DiagnosticCollector` | 88 | — | não |
| `domain/config.py` | `Tolerances/ModelingPolicy/GridNaming/EtabsOptions/Config` + loader TOML | 120 | tomllib | não |
| `domain/building.py` | `PlanDefinition, PisoDefinition, ConcreteClass, BuildingDefinition` | 60 | diagnostics | não |
| `domain/materials.py` | fontes de E (CONCRETO.DAT / Prudêncio / NBR 6118) | 45 | — | não |
| `importers/tqs/common.py` | leitura latin-1, junção de continuações `-`, tokenizador, pares `x,y` | 95 | — | não |
| `importers/tqs/ldf/parser.py` | LDF → `LdfDocument` (bruto, cm), tolerante a token desconhecido | 515 | common, document | não |
| `importers/tqs/ldf/builder.py` | `LdfDocument(+LST) → StructuralModel` (cm→m, pilar R, papéis de nó) | 343 | domain, lst | não |
| `importers/tqs/lst/parser.py` | LST → pisos, avisos, quantitativos, fck diferenciado | 132 | common, document | não |
| `importers/tqs/building.py` | varre a pasta do edifício, RESEST2, CONCRETO.DAT → `BuildingDefinition` | 209 | ldf, lst, domain | não |
| `geometry_engine/pipeline.py` | ordem das regras, snapshots, acúmulo de deslocamentos | 88 | regras | não |
| `geometry_engine/*` (regras) | eixos, normalização, alinhamento, lajes, conectividade, grids, validação | ~1 900 | domain | não |
| `exporters/etabs/mapping.py` | `StructuralModel(s) → EtabsDescription` (política pilar/parede, seções, materiais, pontos, grids, template) | 496 | description, template | não |
| `exporters/etabs/description.py` | descrição neutra do modelo ETABS (`E*` dataclasses, `counts()`) | 199 | — | não |
| `exporters/etabs/e2k_writer.py` | `EtabsDescription → texto .e2k` (ordem de seções do ETABS) | 201 | e2k_template, template | não |
| `exporters/etabs/e2k_template.py` | blocos verbatim do ETABS (materiais STEEL/rebar, CONCRETESECTION, SECTION_ORDER) | 133 | — | não |
| `exporters/etabs/template.py` | lê `.e2k` do escritório, resolve casos/combos/estágios para este modelo | 386 | diagnostics | não |
| `exporters/etabs/e2k_reader.py` | releitura mínima do `.e2k` gerado | 91 | — | não |
| `exporters/etabs/verify.py` | validação pós-exportação (descrição × .e2k relido) | 119 | description, e2k_reader | não |
| `application/*` | analyze/normalize/export/building + relatórios + comparação + níveis | ~850 | tudo acima | não |
| `cli.py` | CLI `analyze/normalize/export/building` | 124 | application | não |
| **`app/streamlit_app.py`** | UI web: origem, pisos, materiais, regras, geração, downloads | 693 | application, domain, plan_view | **sim** |
| **`app/plan_view.py`** | desenho plotly da planta + tabelas de elementos (pandas) | 152 | domain, plotly, pandas | **sim (plotly/pandas)** |

**Conclusão do mapa:** ~7 550 linhas reutilizáveis **sem alteração**; ~845 linhas de UI a reescrever. A
fronteira é limpa: nenhuma regra de engenharia vive dentro do app.

---

## 3. Funcionalidades existentes (auditoria funcional)

Para cada uma: o que faz · onde · entrada → saída · dependências · limitações · cobertura de teste.

### 3.1. Leitura LDF (`ldf/parser.py` + `builder.py`)
- **Faz:** tokeniza o LDF (comentários `$`, continuação `-`, pares `x,y`, strings), lê blocos
  `GEOMETRIA/DIMENSOES/CARGAS/TSECOES/TMATERIAIS`; reconstrói pilares `R` (fórmula origem = nó − R(ang)·BASE),
  `G` (polígono global), `PSU`, `LAMINAS`; classifica papéis dos nós; infere a viga de cada bordo de laje.
- **Entrada→saída:** caminho `.LDF` → `LdfDocument` (bruto, cm) → `StructuralModel` (m).
- **Depende:** LST opcional (cota/pé-direito); `config.policy` (decisão pilar→parede).
- **Limitações:** token desconhecido vira WARNING + atributo bruto, **nunca modelado**; variantes não vistas
  (pilar circular/inclinado, viga curva) não têm reconstrução. `ANG` omitido assume 0.
- **Testes:** `test_ldf_parser.py`, `test_builder.py`, `test_common.py` (fortes: continuações, qualificadores,
  reconstrução de P1/P2/P4…).

### 3.2. Leitura LST (`lst/parser.py`)
- **Faz:** acha por título "Definição de Pisos" (cota/pé-direito — **única fonte**), avisos `***nnn AVISO`
  (deduplicados), quantitativos (áreas/volumes/comprimentos para validação cruzada), fck diferenciado.
- **Limitações:** regexes dependentes da versão do TQS; seção ausente → WARNING, nunca erro. Colunas
  `/L /B /H` e demais só parcialmente lidas.
- **Testes:** `test_lst_parser.py`.

### 3.3. Validação cruzada LDF × LST (`application/cross_validation.py`)
- **Faz:** compara áreas de pilares/lajes e volumes de vigas do LDF com os do LST (tolerância relativa 2%).
- **Limitação:** pega **erro de parser**, não desvio de modelagem pós-normalização.
- **Testes:** via `test_analyze.py`.

### 3.4. Motor geométrico (`geometry_engine/`)
- **Faz (ordem do pipeline):** `derive_column_axes → normalize_coordinates → snap_beams_transverse →
  extend_beam_ends → snap_beams_to_wall_ends → trim_beams_over_walls → snap_slab_vertices_to_column_axes →
  absorb_offset_slabs → simplify_slab_outlines → merge_nodes → generate_grids → validate_model`.
  Clustering 5 mm, arredondamento a 1 cm, alinhamento viga×pilar, cantos de núcleo no cruzamento dos eixos,
  rebaixos absorvidos, reentrâncias → aberturas, grids pelos eixos.
- **Saída:** `StructuralModel` normalizado + `EngineResult` (snapshots + `StepResult` por passo com stats e
  diagnósticos) → relatório BEFORE/AFTER/REASON.
- **Limitações (relevantes para engenharia):** `DFS` (desnível de vigas e lajes) **ignorado** por decisão
  (tudo no nível do piso); vigas nunca inclinadas; sem offsets/insertion points. Correções agressivas
  (deslocamento rígido de cadeias de vigas, absorção/simplificação de lajes, remoção de toco) — todas
  auditadas, mas a validação não julga intenção estrutural.
- **Testes:** `test_engine.py` (clustering, alinhamento, extensão, grids, conectividade).

### 3.5. Geração E2K (`exporters/etabs/`)
- **Faz:** `EtabsMapper` acumula plantas → `EtabsDescription`; `e2k_writer` escreve o texto na ordem de
  seções do ETABS (todas as 47 seções, vazias com cabeçalho). Pilar `L/B>3`/poligonal → painel(is) shell por
  linha média (pier com o nome TQS); senão frame; viga por trecho; laje shell-thin; escada membrane;
  grids; restrições na base; origem no canto inferior esquerdo; eixos nos extremos.
- **Template do escritório:** `template.py` reaproveita materiais, seções (com modificadores), diafragmas,
  casos, combinações; estágios de construção sequencial refeitos sobre os pavimentos; load pattern citado e
  não definido criado vazio.
- **Limitações:** ver §4 (confiabilidade) — é onde estão os maiores riscos.
- **Testes:** `test_etabs_export.py`, `test_template.py`, `test_export.py` (golden + releitura).

### 3.6. Validação pós-exportação (`verify.py`)
- **Faz:** relê o `.e2k` gerado com `e2k_reader` e confere contagens, coordenadas (±0,5 mm), conectividade,
  seções, piers, grids, stories, patterns do template.
- **Limitação crítica:** confere o arquivo **contra si mesmo** (escritor × leitor próprios). **Não** há
  prova de que o ETABS importa, nem de validade estrutural. Ver §4.1.
- **Testes:** via `test_export.py`.

### 3.7. Edifício completo (`application/building.py` + `importers/tqs/building.py`)
- **Faz:** varre a pasta (uma subpasta por planta), detecta a fundação (pilares `NAS`, sem vigas/lajes),
  lê RESEST2.TXT (fck por piso/elemento) e CONCRETO.DAT (E), alinha eixos entre pavimentos, gera um `.e2k`
  com todos os stories (`SIMILARTO` para pisos repetidos).
- **Testes:** `test_building.py` (TESTE: 8 stories).

### 3.8. Interface web (`app/streamlit_app.py` + `plan_view.py`)
- **Faz:** origem (pasta no navegador / caminho local / zip), revisão de pisos com níveis paramétricos,
  materiais (E por fonte), regras de modelagem, geração, downloads (.e2k + relatório), prévia 2D (plotly)
  e tabelas de elementos.
- **Limitações:** só 2D; sem seleção sincronizada; sem painel de propriedades por clique; sem persistência;
  erros crus (`st.exception`) ao usuário; cheia de hacks de Streamlit (ver §6).
- **Testes:** `test_plan_view.py` (extração de dados; não testa UI).

### 3.9. CLI (`cli.py`)
- **Faz:** `analyze/normalize/export/building` com `--report`, `--json`, `--template`, `--config`.
- **Preservar:** continua útil para automação e testes de regressão headless.

---

## 4. Auditoria de confiabilidade (visão crítica)

Ordenada por impacto na confiança do modelo gerado. **R1 e R2 são os riscos estruturais centrais.**

### R1 — A exportação valida-se contra si mesma; não há prova de equivalência no ETABS
`verify.py` relê o `.e2k` com o leitor do próprio projeto e compara com a `EtabsDescription`. Isso garante
*coerência escritor↔leitor*, **não** que o ETABS importa o arquivo nem que o modelo é estruturalmente
consistente. O próprio README marca "falta conferir a importação no ETABS" e "COM pendente". A Seção 11 do
Master Prompt (validação contra modelos de referência feitos à mão) está **praticamente não implementada**:
não há leitura de um modelo de referência, nem comparação de equivalência, nem verificação modal/estática.
→ **É a maior lacuna.** (O usuário indicou que a parte ETABS será validada pelo desktop — confirma que esta
frente é a prioridade de engenharia do novo produto.)

### R2 — Base empírica estreita + itens NEEDS_REVIEW que afetam o resultado
Toda a engenharia reversa do formato repousa sobre **um** edifício de referência (NORTH TOWER) e **um** de
teste (TESTE). Itens ainda marcados NEEDS_REVIEW no `ARCHITECTURE.md` e no código: `PSU` (lance superior),
sinal de `DFS`, `ARE/ARD` (rótulas), `GRE`, `FURADO` em P6, `LARM`, orientação de pilar-frame
(`etabs_column_angle`). **Decisão 18.5 ignora `DFS`** — todas as vigas/lajes vão para o nível do piso: para
edifícios com vigas de transição, rebaixos estruturais ou rampas isso **muda o modelo estrutural** (hoje
achatado, ainda que registrado). `is_inclined`/`z` por nó são "futuro".

### R3 — Rigidez (modificadores) e diafragmas dependem do template
O motor **não** aplica modificadores de rigidez (seção fissurada) nem atribui diafragmas por conta própria —
ambos só vêm do `.e2k` de referência, casados por nome de seção. **Sem template, o E2K sai sem modificadores,
sem diafragma, sem combinações, sem mass source e sem P-Delta** — insuficiente para uma análise real. A
"metodologia do escritório" está, hoje, codificada *no template*, não no motor (bom para reaproveitar, frágil
se o template não existir ou não casar nomes).

### R4 — Modelo de cargas parcial
Só `ADI` (área de laje) e `DIS` (distribuída de viga) são exportadas. `DIP` (parcial/linear entre nós de
carga, inclusive paredes/alvenaria) e `ARE` (sub-região) são **descartadas** com nota. Caso 1 (total) vira
`SDL` quando não há casos 3/4. Para edifícios com muita alvenaria sobre laje/viga, a carga fica incompleta.

### R5 — Correções geométricas podem produzir modelo que "valida" mas diverge da intenção
As transformações (snap à ponta da parede com deslocamento rígido de cadeias, absorção de rebaixos,
simplificação de contorno, remoção de toco) são todas **auditadas** (ótimo), mas `validate_model` só checa
integridade geométrica (fechamento, zero-length, conectividade, Δcomprimento). "Ponta não alcançada" é INFO,
não erro — uma viga pode terminar no alinhamento do pilar "no ar". Não há verificação de que a intenção
estrutural foi preservada (isso exige R1: comparação com modelo de referência).

### R6 — Robustez a variantes de LDF é "não quebrar", não "modelar"
Token/elemento desconhecido → WARNING + bruto. Isso evita crash, mas pilar circular/inclinado, viga curva,
novos qualificadores simplesmente **não aparecem corretamente** no modelo. O corpus de teste são 2 edifícios;
não há fuzz/property-test sobre variações do formato.

### R7 — Determinismo quebrado por timestamps na saída
O `.e2k` começa com `$ File ... saved <datetime>` e o `$ LOG` tem `generated ... at <datetime>`. Saídas iguais
diferem byte a byte entre execuções → prejudica golden-diff/reprodutibilidade. Fácil de resolver (modo "sem
timestamp" para teste).

### R8 — Pilar-frame pouco validado
Pilar poligonal modelado como frame cai numa **seção quadrada equivalente** (`EXP-W-POLY-FRAME`) — aproximação
grosseira. `etabs_column_angle` (D=B, B=L, ângulo mod 180) veio de "feedback da importação" e **não há
pilar-frame no 25-Tipo**, logo nunca foi validado sobre dado real.

### R9 — Erros técnicos crus ao usuário
O app faz `st.exception(exc)` (traceback) em falha de varredura/geração — exatamente o que o Master Prompt
proíbe no produto. (Aceitável em ferramenta de dev; precisa de tratamento contextualizado no desktop.)

### R10 — Cobertura de teste tem buracos onde mais importa
113 testes, fortes em parser/motor/E2K golden. **Faltam:** testes de readback via COM (não implementado),
testes de equivalência com modelo de referência (Seção 11), fixtures além de 2 edifícios, testes de robustez
do parser a variantes. A suíte passar **não** cobre a validade estrutural do resultado.

### Pontos fortes de confiabilidade (preservar)
- Imutabilidade + funções puras + snapshots ⇒ determinismo e auditabilidade reais.
- `Provenance`/`ChangeRecord`/`Diagnostic` ⇒ rastreabilidade TQS→convertido ponta a ponta.
- Validação cruzada LDF×LST pega erro grosseiro de parser cedo.
- Parser tolerante nunca derruba o processo.
- Releitura do E2K garante coerência interna do escritor.

---

## 5. Dependências críticas

| Dependência | Onde | Risco | Observação |
|---|---|---|---|
| Python ≥ 3.12 | `pyproject`, `tomllib` | baixo | núcleo stdlib; portável |
| Streamlit | `app/` | — | **a substituir**; não é dependência do motor |
| pandas, plotly | `app/plan_view.py` | — | só UI; lógica de extração é reaproveitável, o render não |
| Formato LDF/LST do TQS Formas | importadores | **alto** | engenharia reversa; dependente de versão |
| `.e2k` de referência (template) | `template.py` | **alto** | metodologia do escritório vive aqui |
| ETABS COM (`comtypes`/`ETABSv1.dll`) | — | **alto** | **ainda não implementado**; futura validação |
| Nenhum banco/serviço externo | — | — | roda 100% offline (bom para o produto) |

---

## 6. Acoplamento ao Streamlit (o que **não** é reutilizável)

Tudo isolado em `app/`. A reescrever por completo na UI desktop:

- `_reload_package_if_stale()` — hack para recarregar o pacote após `git push` na nuvem. **Descartar.**
- `windows_folder_dialog()` — tkinter em subprocesso (contorna a thread do Streamlit). **Descartar** (Qt tem
  diálogo nativo).
- `browser_folder_picker` (`components/folder_picker/index.html`) — componente web `webkitdirectory` que
  compacta e envia arquivos. **Descartar** (no desktop há acesso direto ao disco).
- `@st.cache_resource`, `st.session_state`, `st.rerun`, `st.data_editor`, `st.plotly_chart` — todo o modelo de
  estado/reatividade. **Substituir** por estado de aplicação Qt + modelo/vista.
- CSS premium inline e `plan_view` em plotly — a **lógica de extração de geometria** (`_slab_polygon`,
  `_beam_mid`, `element_tables`) é reaproveitável; o **render plotly não**.

Reutilizável como está: **todo `src/tqs2etabs/`**. A UI nova consome `scan_building`, `normalize`,
`convert_building_definition`, `BuildingDefinition`/`Config` (dataclasses), com os `progress=` já existentes.

---

## 7. O que preservar (não reescrever sem justificativa técnica)

1. **Todo o `domain/`** — modelo imutável, geometria, diagnósticos, config.
2. **Todos os importadores** (LDF/LST/building) — a engenharia reversa é o núcleo de valor.
3. **Todo o `geometry_engine/`** — pipeline de regras puras auditadas.
4. **Todo o `exporters/etabs/`** — mapeamento, escritor E2K, template, verify.
5. **A camada `application/`** e o **CLI** — orquestração e automação/testes headless.
6. **A suíte de testes** (113) — ampliar, nunca apagar teste que falha para "passar".
7. **O sistema Diagnostic/ChangeRecord/Provenance** — é a base da transparência exigida.
8. **`config/default.toml`** como fonte única de tolerâncias/políticas.

---

## 8. O que precisa ser refatorado (aditivo, sem tocar no motor)

1. **Extrair a lógica de extração de geometria** de `app/plan_view.py` para um módulo do pacote
   (`viz/` ou `application/plan_data.py`), sem plotly/pandas, devolvendo estruturas neutras que qualquer
   renderizador (Qt 2D, 3D) consuma. (Move código de apresentação para onde é reutilizável.)
2. **Criar um modelo geométrico montado do edifício** para o 3D: hoje `StructuralModel` é por planta e a
   montagem multi-pavimento só existe dentro do `EtabsMapper`. Um novo `AssembledBuilding` (stories × geometria
   2D por planta, lido da `BuildingDefinition` + modelos normalizados) alimenta o 3D sem alterar o existente.
3. **Persistência de projeto** (`.t2e`): `BuildingDefinition` já é serializável e existe `model_to_json`;
   falta um **leitor** e um container de projeto versionado. (Módulo novo.)
4. **Integração ETABS COM** — módulo novo, opcional, isolado atrás de interface (a geração E2K não pode
   depender dele).
5. **Comparação com modelo de referência** (Seção 11) — módulo novo: ler `.e2k` de referência e comparar
   equivalência estrutural (reaproveita `e2k_reader`, amplia).
6. **Saída E2K determinística** — opção sem timestamp para golden-diff.
7. **Superfície de erros estruturada** — substituir `st.exception` por erros contextualizados (concern de UI,
   mas exige que os casos de uso levantem exceções tipadas em vez de vazar `Exception` crua).

---

## 9. Riscos técnicos (consolidado)

| # | Risco | Severidade | Mitigação proposta |
|---|---|---|---|
| R1 | E2K só validado contra si mesmo; sem equivalência no ETABS | **crítica** | COM readback + biblioteca de modelos de referência (Fases 5–6) |
| R2 | Base empírica estreita + NEEDS_REVIEW (DFS ignorado etc.) | **alta** | ampliar corpus; tornar DFS/offsets configurável; decisões de engenharia explícitas |
| R3 | Modificadores/diafragmas/combos só via template | **alta** | regras do escritório no motor (não só no template); fallback sem template |
| R4 | Cargas parciais (sem DIP/ARE/alvenaria) | média | roadmap de cargas; deixar claro no relatório o que não foi exportado |
| R5 | Correções geométricas sem checagem de intenção | média | comparação visual antes/depois + equivalência (R1) |
| R6 | Variantes de LDF não modeladas | média | fixtures sintéticas + property-tests; catálogo de variantes |
| R7 | Timestamps quebram reprodutibilidade | baixa | modo sem timestamp |
| R8 | Pilar-frame pouco validado | média | validar com modelo de referência que tenha pilar-frame |
| R9 | Erros crus ao usuário | média (produto) | exceções tipadas + UI contextualizada |
| R10 | Buracos de teste onde mais importa | alta | testes de equivalência e de robustez |
| — | Empacotamento PyInstaller/Nuitka com VTK/Qt | média | spike de empacotamento cedo (Fase 1) |

---

## 10. Recomendações de arquitetura (resumo; detalhe em DESKTOP_ARCHITECTURE.md)

1. **Manter Python ponta a ponta** e o motor **intacto** como fonte única de verdade. O maior valor do
   repositório é a engenharia reversa + o pipeline auditado; migrar de linguagem jogaria isso fora.
2. **UI desktop em PySide6 (Qt for Python)** — um só processo, engine importado direto (sem IPC), COM nativo
   no mesmo runtime, empacotável em um executável. (Comparação com React/Tauri+sidecar em
   DESKTOP_ARCHITECTURE.md §2; a favor do Qt: elimina a fronteira de processo e a dupla toolchain.)
3. **2D em QGraphicsView**, **3D em PyVista/VTK embutido no Qt** (picking, cortes, grandes modelos),
   com seleção sincronizada 2D↔3D↔tabela.
4. **Motor em worker (QThread/pool)** com os `progress=` ligados a sinais Qt — UI nunca congela.
5. **Projeto `.t2e`** = container (zip) com manifest versionado + `building_definition.json` + `config.toml`
   + modelos normalizados em cache + cópias dos arquivos TQS + resultados de auditoria; **SQLite** só para o
   nível do app (projetos recentes, preferências).
6. **COM e comparação com referência** como módulos novos, opcionais, atrás de interface — nunca dependência
   da geração E2K.
7. **Preservar CLI e testes**; adicionar testes de equivalência e de robustez; saída E2K determinística.

> As decisões que dependem da sua aprovação (stack de UI, engine 3D, formato de projeto, escopo de fidelidade
> de engenharia, nome do doc de arquitetura, destino do app Streamlit) estão listadas no fim de
> [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

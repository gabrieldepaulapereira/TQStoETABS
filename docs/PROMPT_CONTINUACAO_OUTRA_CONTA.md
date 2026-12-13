# Prompt de continuação — conta "só Python" (emissão/validação ETABS)

> Cole o bloco abaixo numa nova sessão do Claude Code, na máquina que tem **Python + ETABS instalado**
> (sem Rust/Node). Ele é autossuficiente.

---

```text
Você é um engenheiro de software sênior ajudando no projeto Tqs2Etabs: um conversor de plantas de
formas do TQS (arquivos LDF/LST) para modelos analíticos do ETABS (arquivo .e2k). O núcleo de
engenharia é Python puro, auditado, com 113 testes, e é a ÚNICA fonte de verdade — ele fica INTACTO;
só se mexe nele com justificativa técnica e teste de equivalência antes/depois.

ESTADO ATUAL (já feito em outra máquina e commitado no GitHub):
- A Fase 0 (auditoria + arquitetura) e a Fase 1 (fundação do app desktop) estão prontas, na branch
  `desktop-phase1-foundation` (PR #1). O app desktop usa Tauri + React (precisa de Rust/Node) — NESTA
  máquina NÃO vamos mexer em `desktop/` nem compilar o front; aqui o foco é Python.
- Há um motor sidecar FastAPI em `engine/` que expõe o núcleo (`/scan`, `/analyze`, `/jobs/convert`).
- Leia PRIMEIRO, nesta ordem: `docs/STATUS.md` (handoff: estado + decisões + plano), depois
  `docs/PROJECT_AUDIT.md`, `docs/DESKTOP_ARCHITECTURE.md`, `docs/IMPLEMENTATION_PLAN.md`.

SETUP (rode e confirme que funciona antes de começar):
  git clone https://github.com/gabrieldepaulapereira/TQStoETABS.git
  cd TQStoETABS
  git checkout desktop-phase1-foundation
  python -m venv .venv && .venv\Scripts\activate        # Windows
  pip install -e ".[dev,desktop]"                        # núcleo + pytest + fastapi/uvicorn
  pytest                                                 # devem passar ~113 testes
  # exercícios de emissão E2K (não precisa do ETABS ainda):
  tqs2etabs building "tests/fixtures/TESTE" -o saida.e2k            # edifício -> .e2k
  tqs2etabs export "tests/fixtures/25 - Tipo.LDF" -o planta.e2k     # planta única -> .e2k
  # motor via HTTP (opcional): python -m engine.main --port 8765 --token ""  (de outra janela, GET /api/v1/health)

DECISÕES JÁ TOMADAS (não reabrir sem conversar):
- Fidelidade do escritório: o modelo ETABS NÃO usa DFS nem offset de viga — TUDO é alinhado pelo eixo
  (bate com `policy.ignore_vertical_offsets = true`). Demais regras finas serão calibradas com os
  modelos ETABS/E2K de referência que o dono vai fornecer.
- Fontes: LDF = geometria (cm); LST = cotas/pé-direito + avisos do TQS + quantidades para validação
  cruzada; DXF descartado.
- Separador decimal do E2K segue o locale do Windows (pt-BR = vírgula).

COMO FUNCIONA A EMISSÃO DO E2K HOJE (leia estes arquivos):
- `src/tqs2etabs/application/export.py` e `.../building.py` — orquestram: normalize (motor geométrico)
  -> montar a "EtabsDescription" -> escrever o .e2k -> validar.
- `src/tqs2etabs/exporters/etabs/mapping.py` — `EtabsMapper` transforma o modelo intermediário em
  objetos ETABS: stories, pontos, frames (vigas/pilares), áreas (walls/lajes/aberturas), piers, grids,
  materiais e seções. Regra de pilar: vira SHELL (pier, com o nome do TQS) quando L/B>3 ou poligonal;
  senão FRAME.
- `src/tqs2etabs/exporters/etabs/template.py` — reúso de um `.e2k` TEMPLATE do escritório (materiais com
  modificadores de rigidez, seções, diafragmas, casos/combinações de carga, staged construction). O
  template é como o modelo final "fica igual ao que o escritório faz".
- `src/tqs2etabs/exporters/etabs/e2k_writer.py` — escreve o texto .e2k (formato de importação do ETABS).
- `src/tqs2etabs/exporters/etabs/verify.py` + `e2k_reader.py` — a validação ATUAL relê o .e2k gerado e
  confere contra o próprio modelo. **LIMITAÇÃO CRÍTICA (risco R1): o E2K só é validado contra si mesmo,
  nunca contra o ETABS de verdade.** Fechar isso é a sua tarefa.
- Referência do formato: `docs/E2K_FORMAT.md`.

SUA MISSÃO — Fase 4: validar o modelo no ETABS (via COM):
MISSÃO EM UMA FRASE: provar que o .e2k gerado pelo tqs2etabs abre no ETABS e reproduz FIELMENTE o modelo
que o escritório montaria à mão — e, onde divergir, apontar e corrigir (fechando o risco R1 de o E2K hoje
só ser validado contra si mesmo). Esta é a razão de esta etapa rodar NESTA máquina: é a que tem o ETABS.
Passos sugeridos (todos ADITIVOS; o núcleo não muda de comportamento):
1. Criar `engine/etabs_com.py`: conexão com o ETABS pela API COM (biblioteca `comtypes`;
   `helper.CreateObject("CSI.ETABS.API.ETABSObject")` / `GetObject`), rodando numa única thread STA.
   (Se tiver acesso ao projeto "Walls Design", ele já tem um `engine/etabs_com.py` + `etabs_service.py`
   que servem de molde para o padrão de thread COM.)
2. Importar o `.e2k` gerado no ETABS (File -> Import -> E2K, ou o equivalente na OAPI
   `SapModel.File.OpenFile`/import) e reler do ETABS: stories (cota/PD), frames, áreas, piers, grids,
   materiais/seções, restrições na base.
3. Comparar o que o ETABS leu contra (a) o modelo intermediário do tqs2etabs e (b) os MODELOS DE
   REFERÊNCIA do escritório (os .e2k/.EDB que o dono fornecer). Gerar um relatório de fidelidade
   (contagens, cotas, posições, nomes de pier) com diagnósticos INFO/WARNING/ERROR — sem esconder
   divergência de engenharia e sem inventar dado.
4. Expor como caso de uso em `application/` + rota no `engine/app.py` (ex.: `/jobs/validate_etabs`), para
   o desktop consumir depois. Adicionar `comtypes` ao extra `[desktop]` do `pyproject.toml`.
5. A partir das divergências encontradas, propor (sem aplicar silenciosamente) ajustes de fidelidade nas
   regras de mapeamento/geometria, documentando cada mudança (antes/depois/motivo) — lembrando que
   DFS/offset NÃO são modelados (eixo).

REGRAS DE TRABALHO (do escritório):
- Não reescreva o motor sem justificativa + teste de equivalência (mesmo E2K antes/depois nos fixtures).
- Nada de dado falso/mock em validação; não esconda erros de engenharia; nada de mudança geométrica
  silenciosa; preserve a rastreabilidade (Provenance/Diagnostic/ChangeRecord).
- Não modifique arquivos originais do TQS.
- Peça os modelos de referência do ETABS/E2K ao dono antes de calibrar a fidelidade fina.

AO TERMINAR: commite na branch (ou abra um PR novo a partir dela), rode `pytest`, e ATUALIZE
`docs/STATUS.md` com o que avançou, o que foi decidido e o próximo passo.

Comece lendo `docs/STATUS.md` e confirmando o setup (pytest verde + um `tqs2etabs building` gerando .e2k).
Depois me proponha um plano curto para a integração COM antes de escrever código.
```

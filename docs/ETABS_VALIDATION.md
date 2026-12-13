# Validacao no ETABS (Fase 4) — releitura via COM e comparacao com modelos de referencia

Fecha o risco **R1** do `PROJECT_AUDIT.md` (o E2K so era validado contra si mesmo). Tudo e **aditivo**: nenhuma
regra do nucleo mudou.

## O que faz

```
pasta TQS ──convert_building──► .e2k ──ETABS (COM, instancia propria e oculta)──► EtabsSnapshot (gerado)
                                                                                       │
modelo do escritorio (.e2k/.$et/.EDB) ──mesmo ETABS──► EtabsSnapshot (referencia) ─────┤
                                                                                       ▼
                             compare_readback (gerado x o que o tqs2etabs quis escrever)   -> ETB-*
                             compare_reference (gerado x referencia, por geometria)        -> REF-*
                             modeling_profile (como cada modelo foi montado)
```

- **Os dois lados passam pelo ETABS e pelo mesmo leitor.** Coordenadas 3D, pavimentos "similar to", pontos com
  DZ etc. sao resolvidos pelo proprio ETABS, nao por uma reinterpretacao nossa do texto do .e2k.
- `compare_readback`: casa cada objeto por (rotulo, pavimento) e confere pavimentos (cota/PD/similar), grids,
  secao/pontos/cota de cada barra, tipo/secao/pier/vertices de cada area, piers, restricoes, materiais (E) e
  secoes (dimensoes/espessura/material). Tolerancia 1 mm.
- `compare_reference`: equivalencia **estrutural**, nao textual (nomes e malha diferem entre os modelos):
  pavimentos por cota (2 cm); PD (5 mm); translacao em planta estimada pela mediana dos centroides dos piers de
  mesmo nome (ou eixos de mesmo rotulo, ou canto inferior esquerdo — o metodo e o residuo vao no relatorio);
  paredes e vigas como **comprimento unico em planta** (trechos colineares fundidos: independe da subdivisao dos
  paineis); pier gerado <-> pier(s) da referencia por sobreposicao em planta; lajes por area; pilares-frame por
  posicao (10 cm), incluindo "frame num lado, shell no outro". Toda divergencia vira WARNING; nada e corrigido.
- `modeling_profile`: paineis por pier e pavimento, subdivisao vertical, tipo de casca de paredes/lajes, ponto de
  insercao de vigas/lajes, liberacoes, diafragmas, modificadores por tipo de elemento, restricoes, materiais.

## Seguranca do trabalho do usuario

- **Nunca** se conecta a um ETABS aberto (sem `GetObject`): `cHelper.CreateObject(<ETABS.exe>)` cria sempre um
  processo novo, que e ocultado (`Hide`) e fechado sem salvar (`ApplicationExit(False)`) mesmo em erro.
- Todo arquivo e **copiado** para uma pasta temporaria antes do `OpenFile`; os arquivos laterais do ETABS
  (`.$et`, `.LOG`, `.ebk`) nascem la, nunca na pasta do modelo.
- Somente leitura: o leitor usa `Get*`, `GetAll*` e `DatabaseTables.GetTableForDisplayArray`.

## Como usar

```bash
pip install -e ".[dev,desktop]"          # inclui comtypes (Windows)

# gera, importa no ETABS e confere; com referencia, compara tambem
tqs2etabs validate-etabs "<pasta do edificio TQS>" -o modelo.e2k --reference "<modelo do escritorio>.EDB" \
    --report validacao.md --snapshots snaps/

# so ler um modelo no ETABS (para cache) e comparar depois sem abrir o ETABS
tqs2etabs etabs-snapshot "<modelo>.EDB" -o ref.json
tqs2etabs compare-snapshots gerado.json ref.json --report comparacao.md
```

Motor (desktop): `GET /api/v1/etabs/status` (ETABS/comtypes disponiveis) e `POST /api/v1/jobs/validate_etabs`
`{"folder": ..., "reference": ..., "output": ...}` — job com progresso pelo WebSocket; o resultado traz os
diagnosticos e `report_md`. O COM roda numa unica thread STA (`engine/etabs_com.py`).

ETABS usado: o mais novo em `C:\Program Files\Computers and Structures\ETABS <n>\` (ou `TQS2ETABS_ETABS_EXE`).
Tempo tipico: ~20 s para subir o ETABS + 5–25 s por modelo aberto + ~3 s de leitura.

## Testes

- `tests/unit/test_etabs_validation.py` (sem ETABS): snapshot ideal derivado da descricao (0 erros) e perturbado
  (coordenada, secao, area faltando, cota, pier perdido, restricao) — cada perturbacao e detectada; modelos
  sinteticos com malha diferente e translacao (equivalentes) e com secao/PD/parede divergentes (detectados).
- `tests/integration/test_etabs_com.py`: importa o TESTE num ETABS real e exige releitura identica. So roda com
  `TQS2ETABS_ETABS_TESTS=1` (para o `pytest` comum nao abrir o ETABS).

## Limitacoes conhecidas

- A comparacao com a referencia mede **geometria e propriedades**, nao resposta estrutural (modal/esforcos).
- Pares TQS x ETABS de revisoes diferentes geram divergencias legitimas: o relatorio nao distingue "revisao" de
  "regra do conversor" — isso e leitura de engenharia.
- Alinhamento em planta assume que nao ha rotacao entre os modelos.

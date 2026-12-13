# Pasta de edifício do TQS — o que o `tqs2etabs building` lê

Varredura feita sobre `Desktop\TESTE\TESTE` (286 arquivos). Só os arquivos abaixo são usados; os demais foram
inspecionados e descartados (binários ou irrelevantes para o modelo analítico).

## Arquivos usados (fonte única: EDIFICIO.DAT/BDE — desde 2026-12-13)

Nenhum `<planta>.LDF`/`.LST` do TQS é lido. O EDIFICIO.DAT/BDE vira, em memória, o texto de um LDF e de um LST
(gerador do pacote `importers/tqs/edificio_dat`, o mesmo da "pasta-sombra" do StrucTalls) e passa pelos mesmos
parsers e pelo mesmo motor de antes. Detalhes e regras de carga: `importers/tqs/dat_source.py`.

| Arquivo | Conteúdo usado | Status |
|---|---|---|
| `<pasta>/EDIFICIO.DAT` | pilares do edifício: seções por planta (onde nascem/morrem), lâminas, ângulo, ponto de inserção | CONFIRMADO |
| `<pasta>/<planta>/EDIFICIO.DAT` | vigas (nós, b/h, articulações), lajes (contornos pela rede de malhas, espessura, furos), cargas da planta | CONFIRMADO |
| `<pasta>/EDIFICIO.BDE` | plantas, ordem, repetições, **pisos com cota e pé-direito**, nome do edifício | CONFIRMADO |
| `<pasta>/TABCAR.DAT` | cargas nomeadas (permanente/acidental). Lidos os dois formatos (antigo de 128 bytes e o atual com grupos). | CONFIRMADO |
| `<pasta>/LAJEPLAN.DAT`, `DESFOR.DAT`, `CRITGRE.DAT`, `ESPACIAL/CRITPOR.DAT` | tolerâncias do Modelador e critérios das lâminas de pilar-parede usados pelo gerador | CONFIRMADO |
| `<pasta>/ESPACIAL/RESEST2.TXT` | resumo por piso com **fck** de pilares, vigas e lajes (última coluna das linhas `Pilares`/`Vigas`/`Lajes` sob `Piso k: título`). | CONFIRMADO |
| `<pasta>/CONCRETO.DAT` | catálogo de classes `Cxx` com **E inicial/secante do projeto** (MPa); quando definido, substitui a fórmula da NBR 6118. | CONFIRMADO |

Planta só com pilares `NAS`, sem vigas/lajes = planta de fundação: define a base do modelo e é a **referência dos
eixos** dos pilares. Não vira story.

### Cargas (casos 1/3/4 do formato CARGAS do LDF)

| Objeto do DAT | Vai para | Regra medida contra o LDF do TQS |
|---|---|---|
| carga da laje (`cargalaj`) | ADI na laje | valor ou nome da TABCAR |
| carga da viga (`cargavig`) | DIS na viga | idem (parede com P.D. = 0: altura = P.D. do piso acima − h da viga) |
| carga linear (`CCarLin`) | DIP na viga ou na laje | na viga se paralela, a ≤ bw/2 do eixo e cobrindo > 50% do comprimento; só nos trechos com viga e fora dos pilares; senão na laje do ponto médio |
| carga por área (`CCarAre`) | ARE na laje ou DIP na viga | dono pelo centroide, como o FXEXTME: laje → ARE; viga → DIP q·A/L no trecho projetado; sem dono (o TQS acusa erro) → laje de maior sobreposição, com aviso |
| carga adicional (`CCarAdi`) | ADI na laje | laje que contém o ponto (a menor, se sobrepostas) |
| concentrada (`CCarCon`), em pilar | não exportadas | como antes (o conversor não exporta cargas concentradas) |

Parede com carga por nome: valor da TABCAR × P.D. gravado no objeto; com P.D. = 0, altura = P.D. do piso acima
da planta − altura da viga (ou laje) que recebe a parede, como o TQS grava (`'CI14_190' PERM * 2.72`). Só os carregamentos do caso 1 do pavimento
(os casos especiais do TQS, como "BALANCEADO", não entram).

## Arquivos inspecionados e não usados

| Arquivo | Motivo |
|---|---|
| `<planta>/<planta>.LDF`, `.LST` | substituídos pelo EDIFICIO.DAT/BDE (fonte única) |
| `MODELPAVX.DAT` (XML) | lista de plantas do Modelador, incluindo entradas obsoletas (`Tipo`) |
| `PILAR/0001.DAT` | dados do TQS-Pilar (lances, PD, seções): redundante; útil só como conferência |
| `ESPACIAL/PORFOR.TXT`, `RESEST1/3–8.TXT` | esforços/vento/quantitativos do pórtico espacial |
| `PARFOR.DAT`, `CRIT*.DAT` (exceto os acima), `COMB*.DAT` | critérios e combinações |
| `*.DWG`, `FOR*.S0x`, `*.LAJ`, `*.GRF` | desenhos e resultados de grelha |

## Regras multi-pavimento

- Story k (k = 1…n) = piso k do EDIFICIO.BDE: nome `"<k>-<título>"`, altura = pé-direito; base `"BASE"` na cota da fundação.
- Pilares/paredes do story k usam a seção `R`/`G` da planta do piso k (lance que chega ao piso).
- **Eixo do pilar alinhado entre pavimentos** (decisão do usuário): as linhas de eixo de cada planta são
  transladadas para coincidir com as da planta mais baixa em que o pilar existe (`multi_story.align_columns_to_reference`);
  registrado como `column-axis-continuity`. Sem excentricidade quando a seção reduz.
- Pisos com a mesma planta: objetos definidos uma vez e atribuídos a cada story (`SIMILARTO` no E2K); o
  material de cada story vem do RESEST2 do piso correspondente (paredes `W30-C60` nos pisos 1–3, `W30-C50` acima).
- Pontos são compartilhados entre pavimentos por coordenada (mesmo nome de ponto em todos os stories).
- Pilares poligonais sem `LAMINAS` (P17/P18 em L) são decompostos em retângulos (`decompose_rectilinear`).

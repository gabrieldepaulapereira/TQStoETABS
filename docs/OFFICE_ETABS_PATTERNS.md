# Padroes de modelagem ETABS do escritorio — levantamento (2026-12-12)

Fonte: **20 modelos** lidos num ETABS 23.3.1 proprio e oculto, via COM (`DatabaseTables` + snapshot). Somente
leitura e sempre em copias. Sao 8 referencias dos pares TQS x ETABS (GPA, GPB, MAR, NT, MD, NF, NEX, MHK) e 12
exemplos de `E:\MODELOS_EDB_EXEMPLO` (BW-V167, Boliche-V26, CENTRAL-TOWER-v136, CNA-V14, FISCHER-V05,
FLAMBOYANT-C06-V25, GT-V21, ICONIC R19A, MANTUA-V18, MASSIGNAN.v93, NF-RARO-v58, Urban-ST-53).
Notacao "n/20" = quantos modelos seguem o padrao.

## Regras ditas pelo dono (2026-12-12) e o que os modelos mostram

| # | Regra | Medido nos modelos | Conversor hoje |
|---|---|---|---|
| 1 | Vigas no eixo dos pilares, sem offset e sem link | 20/20: insercao **8 (Top Center)**, end offset **Auto, fator rigido 0** (comprimento automatico, sem trecho rigido manual). Nenhum link (so a propriedade padrao NLPR1/Link1, 0 objetos). Extremos de viga livres: 0–0,4% | Top Center, sem offset: OK |
| 2 | Wall dividida no no de viga/laje/wall adjacente, de fora a fora | 20/20: **96–100%** dos extremos de viga sobre parede caem num vertice de painel | Divide por eixo da viga (painel mediano 0,6–1,5 m): conferir "de fora a fora" na revisao |
| 3 | Lajes do nucleo = membrana, confirmada em planta | 20/20 tem `S##-C##-M` Membrane (f 0,1, m 0,1 na maioria). Membrana = 3–17% da area de laje, mediana ~6 m² por painel (pocos/nucleo) | Classifica algumas como Membrane (GPB 30, NT 41, MAR 0). **Falta** a confirmacao visual (tela) |
| 4 | Pavimento "1-PAV", abreviado, em ingles | Andares nomeados: `N-G1`, `N-MEZ`, `N-WT`, `N-TOP`, `N-ROOF`, `L-N`. Tipos repetidos ficam `StoryN` (similar). PT so em ICONIC/MHK/CNA | **Diverge**: gera `0-Fundacao`, `3-1o Andar`, `15-**o Andar` (PT, com `**`) |
| 5 | Pier por perna; aberturas, LB alta e outrigger com regra propria | Nomes `P#`, `P#A/P#B/P#C`, `P#-1..n` (perna), `PE#`, `C#`, `NP#A`. Piers com 1–2 direcoes | **Diverge**: um pier por pilar (`P11`), nao por perna. Regras de abertura/LB/outrigger: **a definir com o dono** |

## Demais padroes (consenso)

**Materiais.** Concreto C40–C70 (GP: C30–C50). ν = 0,2. Peso 23,56 kN/m³ (12/20), 25 (6/20) ou 24,52 (GP).
**E nao segue NBR**: E/(5600·√fck) = 0,82–1,17. E e tabelado por projeto (ex.: C40 = 38 GPa, C50 = 40, C60 = 42).

**Secoes e nomes.**
- Vigas `B{b}X{h}-C{fck}` (20/20).
- Vigas altas / lintel `LB{b}X{h}-C{fck}` (13/20).
- Pilar-frame `C{b}X{h}-C{fck}`; dummy `DM`.
- Paredes `W{e}-C{fck}` + versao fissurada `W{e}-C{fck}-CR` (f e m = 0,5).
- Lajes `S{e}-C{fck}-SH` (Shell-Thin) / `S{e}-C{fck}-M` (Membrane) / `MAT{e}M` (radier).

**Modificadores (frame).**
- Viga B: I2 = I3 = 0,5 (ou I2 1 / I3 0,5).
- LB: 1/1.
- Dummy: tudo 0,1.
- Lajes Shell: m 0,5 (f 1 ou 0,5).
- Membrana: f/m 0,1.
- Parede: 1 (ou 0,5 na `-CR`).

**Pilares-frame.** Insercao 5 (Middle Center). Pilar-parede sempre shell.

**Liberacoes.** 18/20 tem vigas rotuladas (M2/M3 nas duas pontas ou em uma). Tipico: viga apoiada em viga ou
fora do plano da parede.

**Paredes.**
- Shell-Thin 20/20.
- Subdivisao vertical: PD inteiro (10/20), 1/2 (3/20) ou 1/3 (7/20).
- Malha automatica de 1,2192 m (4 ft) em lajes e paredes (GP: 1,25 m).

**Diafragma.** Sempre **Semi-Rigid** (`SRD`/`D1`), atribuido nas lajes (20/20). Nenhum rigido.

**Apoios.** `111000` rotulado (11/20), ou molas na base (`SPRING-LAT`, `SPRING-50CM/60CM`, `SP1.5MDIA-…`) sem
restricao (7/20). **Nenhum engaste 111111.**

**Padroes de carga.**
- `DEAD` (peso proprio 1), `SDL` e `FACADE` (Super Dead), `LIVE`, `RLIVE` (Reducible Live).
- Vento: `W50YRP` + 12 direcoes (1/12…12/12) e/ou tunel de vento `Z-WT-10YR-nn`.
- `~LLRF` interno.
- GP usa outra familia: `Dead/FCD/SDL/LIVE/RLIVE/Water/ZWT-*`.

**Sequencia construtiva.**
- Nonlinear Staged, adiciona **1 pavimento por estagio**, geometria nao linear **P-Delta**, sem efeito do tempo
  (exceto CNA/FISCHER).
- Par tipico `Seq-DEAD` + `Seq-FCD+SDL` (ou `Z-Seq` + `Z-Seq - DEAD`).
- Casos lineares partem do zero.

**Massa (MsSrc1, 18/20).**
- DEAD 1 + SDL 1 + FACADE 1 + LIVE 0,3 + RLIVE 0,25.
- Sem massa propria do elemento, so lateral, concentrada nos nos (lumped).
- Variacoes: MANTUA 0,2/0,2; Urban 0,3/0,3.

**P-Delta.** Iterativo baseado em cargas: DEAD 1 + LIVE 0,3 + RLIVE 0,25 (mesma massa), tolerancia 1e-4.

**Modal.** Eigen, **12 modos** (16/20) ou 20, rigidez **P-Delta**, massa MsSrc1.

**Combinacoes.**
- Familias `ULS3-*` (108), `CRK-*` (25), `ULS-*`, `SLS-*`, `WTENV`, `CODE-WIND-ENV`, `TOTDL`, `SER*`.
- Linear Add + Envelope.
- Dependem dos casos de vento de cada projeto: devem vir do template, nao do conversor.

**Normas no ETABS.** Frame ACI 318-08 e parede Eurocode 2 (17/20). Cracking: tracao minima 0,0018.

## O que isso implica para o conversor (propostas, nada aplicado)

1. **Geometria** (regras 1, 2, 5) e **nomes** (regra 4): mudancas no mapper. Pedem decisao do dono e teste
   de equivalencia.
2. **Propriedades de analise** (diafragma, modificadores, apoio, massa, P-Delta, modal, sequencia,
   padroes/combinacoes): sao do **template do escritorio** (Fase 3). O conversor so precisa nomear secoes e
   materiais no padrao `B/LB/C/W/S/MAT-C##` para o template casar.

## Calibracao com 10 modelos (2026-12-13) — aplicada no conversor

Medida comparando o gerado com os modelos do escritorio (NT, GPB, GPA, NEX, NF, MAR e os exemplos GT, CNA,
Flamboyant, Central), por pavimento e por barra. Scripts no scratchpad (`ana/`).

| Tema | O que o escritorio faz | O que o conversor faz agora |
|---|---|---|
| Ortogonalizacao | viga pouco inclinada vira reta; pilar movido 20–40 cm (melhor que reduzir a secao) | `orthogonalize` (<= 6 graus, <= 0,40 m), log `office-orthogonalize` por no/pilar; nao colapsa laje |
| Laje com bico no TQS | (contorno que cruza nao entra no ETABS) | tira 1 vertice se desfaz o cruzamento com <= 2% de area (`EXP-W-SLAB-SPIKE-REMOVED`) |
| Parede poligonal sem LAMINAS | eixo pela forma | girada/T/cruz: decompoe no referencial dominante; trapezio/curva: retangulo equivalente (`AXES-W-APPROX`) |
| Diagonais de pavimento rigido (GT) | parede -CR por vao (W60-C70-CR) | X/V inclinadas (PSUP/PINF) no mesmo vao -> 1 parede -CR |
| Viga-parede -CR | h >= ~2 m (CNA deixa 40x195 como barra) | `shell_beam_min_depth` 1,95 -> 2,00 |
| Diafragma | SRD semirrigido em todas as lajes (10/10) | `DIAPH "SRD"` em toda laje; o template prevalece se definir |
| Modificadores | vigas I33 0,5 (10/10) e I22 0,5 (6/10); laje f/m 0,5; membrana 0,1 (+V); -CR f/m 0,5; DM 0,1 e sem massa/peso | iguais, na secao (o template prevalece se tiver a secao) |
| Articulacao | T 94–97%; parede perpendicular 80–97% (inclusive parede-parede); pilar-frame e parede no plano ~0% | `wall_to_wall_continuous = false`; concordancia por barra 81% -> 82,4% |
| Cargas: padroes | DEAD, SDL, FACADE (GPB: FCD), LIVE (areas comuns 3,0), RLIVE (apartamento 1,4–1,5) | os mesmos; `live_nr_min = 2,5` kN/m2 decide LIVE x RLIVE; viga de borda -> FACADE |
| Cargas: valores | NT 1 tf = 10 kN; GPB 9,81 | `tf_to_kn = 10` |
| Alvenaria | viga: mesma carga em SDL; laje: media do pavimento nas lajes com alvenaria | DIP em viga -> carga parcial (TRAPF); DIP em laje: sobre viga -> viga; bordo livre -> viga DM; interior -> media (>= 0,5 kN/m2) |
| Regiao de carga (ARE) | — | carga nos paineis pela area de intersecao (forca conservada) |

Resultado de cargas no NT (tipos): SDL+FACADE -4% a +5%, acidental -2% a +8% do escritorio.

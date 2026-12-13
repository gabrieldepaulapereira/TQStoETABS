# Pendências — tqs2etabs (atualizado em 13/12/2026)

## Decisões abertas (Gabriel)
1. **DM do escritório.** O escritório lança DM em toda borda livre de laje e no topo das paredes. Implementar como opção, desligada por padrão?
2. **Fachada de perímetro.** Carga em kN/m nas vigas de periferia, por projeto: MAR 1,5 e 6,6 kN/m; NT 0,9 a 3,5 kN/m. Não existe no TQS. Implementar como opção, com padrão 0?
3. **Triângulos fundidos com mudança de seção.** Conferir:
   - NEX GARAGEM02.L14: 20 → 50 cm;
   - NEX GARAGEM03.L13: 20 → 40 cm.
4. **Faixas de borda com carga alta diluída na fusão.** A força se conserva, mas sai da borda. Aceitar ou levar o excesso para a viga?
   - NEX GARAGEM01.L13: SDL 12,31;
   - NEX GARAGEM04.L3: SDL 8,38;
   - NEX GARAGEM03.L13: SDL 4,74.

## Engenharia não resolvida
5. **Paredes 80–89%** no Flamboyant, Urban, GT, NEX e MAR.
   - Flamboyant e GT: o gerado tem mais parede (regra L/B ≥ 3).
   - Urban: o escritório tem mais parede e 2 000 pilares-barra, contra 330 no gerado.
   - Não investigado.
6. **GT viga-parede.** O escritório tem -CR só no L-23, com 60 cm, e o TQS tem 25 cm em dois níveis: revisões diferentes. Hoje o conversor gera os dois níveis.
7. **GPB SDL 121%.** Garagem com 1,9 no TQS contra 1,76 no escritório, mais o fator 9,81. Por decisão, segue o TQS.
8. **Articulações no estilo Urban/CNA** (48% e 63%). O padrão continua articulando; para esses projetos, usar `wall_to_wall_continuous = true`.

## Dados do Gabriel
9. **Processar no TQS** (processamento global), para comparar cargas com o próprio TQS: GPA, MAR, GT, CNA, Central, Urban e Flamboyant.
10. **MAXI e PLACA:** gerar o LST das plantas.
11. **GPA:** o TQS R32 tem 18 pavimentos e o ETABS do escritório tem 49. Precisa do TQS da mesma revisão.

## Alinhamento e simplificação (comentários do Gabriel nas imagens _ADJ, 2026-12-13)
18. **Eixo comum viga/pilar/parede** (`geometry_engine/axis_consolidation.py`, padrão ligado).
    - Prioridade: fixo > parede > pilar > viga mais longa.
    - Limites: viga↔pilar/parede 0,40 m; viga↔viga em sequência (dente) 0,20 m; parede anda até 0,25 m; núcleo e parede composta (L, U) não andam.
    - Log por planta: `AXIS-I-LINE` diz quem andou e quanto.
19. **Prumada:** o eixo de referência é o da seção de menor espessura. O movimento do pilar ou parede é votado pelos pisos, e o mais frequente vale para a prumada inteira. Log: `PRU-I-COLUMN-MOVED`.
20. **Lajes:** até 8 vértices; acima disso, divisão por reta em X/Y. Sem corte diagonal: corte inclinado só sobre viga ou parede inclinada existente.
21. **A validar com o Gabriel:** pódio com fachada inclinada de 2–5° (3100 LEISURE) continua inclinado, porque os pilares do pódio votam só nos pisos do pódio.

## Entrega
12. Commit dos arquivos alterados desde o 517e447. Push com o Gabriel.
13. Gerar o executável em `dist\vX.Y.Z`.
14. Atualizar a seção 1 do `docs/STATUS.md`, que ainda diz "nada aplicado".

## Notebook (Rust/Node)
15. Fase 2: vista 2D em planta e equivalência entre interface e CLI.
16. Fase 3: telas de configuração e templates.
17. Fases 5 a 7: vista 3D, acabamento e instalador.

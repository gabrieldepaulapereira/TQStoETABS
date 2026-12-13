# Requisitos de UI/UX — decisões do Gabriel (13/12/2026)

Direção visual v2 **aprovada** (prancha técnica, tela cheia, sem glow, IBM Plex, paleta Talls navy+teal).
Arquivo de referência: `desktop/design/mockup-visualizacao.html`.

Melhorias pedidas, a incorporar no app:

## 1. Tema claro (light mode)
- O usuário escolhe entre **dark** e **light**. Toggle persistente (fica em settings).
- Todos os tokens de cor precisam ter par light/dark (já previsto no design system).

## 2. Cores dos elementos = cores do ETABS
- As cores no visualizador devem ser **as mesmas do ETABS**, separadas por tema. O ETABS **troca a paleta** conforme o fundo (Set Display Colors → For Device Type → Screen: White/Black Background), não é simples inversão.
- Paleta extraída dos diálogos do escritório (13/12/2026):

| Elemento ETABS | Dark (Black Background) | Light (White Background) |
|---|---|---|
| Columns (pilares) | verde | azul |
| Beams / Braces (vigas) | amarelo | azul |
| Walls (paredes/piers) | vermelho | vermelho |
| Floors (lajes) | cinza | cinza |
| Openings (aberturas) | branco | preto |
| Grid Lines / Null Objects | cinza | cinza |
| Text | verde | preto |
| Links / Springs / Tendons | verde | preto / teal |
| Slab Panels | verde | verde |

- Transparências (Set Transparency): Columns/Beams/Braces/Floors/Links **0.5**, Walls **0.4**. Darkness: 0.3 (light) / 0.5 (dark).
- Nós (points), cargas e cotas não estão nesse diálogo — definimos cores próprias (neutras para nós, âmbar/laranja para cargas), fora da paleta do ETABS.
- Hex aproximados em uso (a refinar 1:1 lendo o ETABS via COM se preciso): ver `log-importacao.html` / tokens do app.

## 3. Visualizador mostra tudo o que é importado/criado no ETABS
- Todo elemento que será criado/importado no ETABS tem de ser **visualizável**: pilares, vigas, paredes/piers, lajes, aberturas, **nós**, **cargas**, eixos/grid, cotas, diafragmas, etc.
- O usuário **define o que ver** (camadas liga/desliga + filtros). A **primeira visualização** não precisa mostrar tudo (nós, cargas…) — mostra a geometria principal; o resto é opcional, mas acessível.

## 4. Tela de revisão/aprovação dos ajustes de modelagem + log exportável
- Uma etapa onde o usuário **vê os ajustes de modelagem que o conversor fez**, confere e **aprova** para seguir adiante (gate antes de exportar o E2K).
- Cada ajuste: código do diagnóstico, o que foi feito, onde (planta/elemento TQS → nome ETABS), antes→depois, severidade.
- **Exportar esse log para avaliação posterior** → gerar um **HTML de importação** autossuficiente (compartilhável/arquivável). Protótipo: `desktop/design/log-importacao.html`.
- **Ver detalhes (antes × depois)**: cada ajuste tem um botão que abre um **zoom em planta** dos elementos envolvidos, mostrando **como era (tracejado) × como ficou (sólido, cores ETABS)**, inclusive o que foi **apagado/removido** (hachura/✕ em vermelho). Objetivo: deixar visual a modelagem antes e depois de cada ajuste.

## TODO — editores no app (adiado; fazer depois do executável)
Testado em 13/12/2026 rodando o motor real: gera `.e2k` do `TESTE` (8 stories) e da planta `25 - Tipo`, **0 erros**. Material/E vêm do TQS (`ESPACIAL/RESEST2.TXT` + `CONCRETO.DAT`); pé-direito e nº de pavimentos/tipos saem da tabela "Definição de Pisos" do `.LST` (provado: P.D. 3,06→3,50 muda as alturas; remover uma linha de piso tira um pavimento). `NORTH TOWER` não converte: não tem os `<planta>.LDF`/`.LST` (só `ESPACIAL/PILAR.LDF`).

**Já dá pra ligar agora (o motor aceita via `config`):** material/E global de vigas-lajes (`default_material`), diafragma, modificadores do escritório, o que importar (pilares/vigas/lajes), estilo de grid, separador decimal, template `.e2k`. → expor em **Critérios/Config**.

**Precisa de trabalho novo no motor (coordenar com a conta Python):** editar **pé-direito por piso**, **adicionar/remover pavimentos**, **trocar material por piso** dentro do app — hoje o motor lê isso dos arquivos TQS, não de um "override". Exige o motor aceitar um objeto de overrides.

## Implicações de arquitetura
- O motor já emite `Diagnostic` (level/code/message/source/refs/action/location) — base pronta para a tela de ajustes e para o HTML de log.
- Tema (dark/light) + paleta de elementos viram tokens centrais; o visualizador 2D/3D lê a paleta do tema ativo.
- O gate de aprovação entra entre a etapa "Geração & avisos" e "Exportar E2K" do fluxo.

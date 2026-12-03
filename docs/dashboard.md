# Painel no Looker Studio

Link: https://datastudio.google.com/reporting/45322f8a-1d52-4c34-bc77-ae53df1da41d

Três páginas, uma pergunta por página. O painel usa duas fontes do BigQuery: `mart_colaborador_resumo` (uma linha por colaborador) e `mart_faltas_dia_semana` (faltas por dia da semana, semana e departamento). As credenciais são as do proprietário, para a banca abrir sem acesso ao projeto.

O layout é livre, com tela de 1280 x 720 e uma imagem de fundo por página, desenhada por script (`dashboard/gerar_backgrounds.py`). O fundo traz o cabeçalho e os painéis; os gráficos ficam por cima, nas posições listadas em `dashboard/LAYOUT.md`.

## 1. Visão executiva

Para quem precisa ver o tamanho do problema em poucos segundos.

- Cartões: desconto total estimado, faltas injustificadas, DSRs perdidos, faltas abonadas e colaboradores com ação recomendada.
- Colaboradores por ação recomendada, faltas por departamento (injustificadas e abonadas) e desconto por departamento.
- Tabela dos casos com ação, ordenada por número de faltas e depois por desconto. Ordenar só por desconto esconderia quem tem falta e está sem salário na base.
- Filtros de departamento e de gestor.

Valores de conferência: R$ 9.776,22, 30 faltas injustificadas, 30 DSRs perdidos, 7 faltas abonadas e 10 colaboradores com ação.

## 2. Padrão de emenda de fim de semana

Responde à suspeita de que as faltas se concentram em segunda e sexta.

- Mapa de calor com as semanas nas linhas e os dias da semana nas colunas. O domingo fica de fora, porque ninguém tem jornada nesse dia.
- Cartões com o percentual de faltas em segunda e sexta e o total de faltas.
- Taxa de falta por dia da semana (faltas sobre dias com jornada). A taxa corrige o efeito de ter menos gente escalada no sábado.
- Uma caixa de leitura com as conclusões e o que cobrar dos diretores.

Valores de conferência: 90% das faltas em segunda ou sexta (27 de 30); taxas de 3,8% na segunda, 0,2% na quarta, 2,1% na sexta e 0,6% no sábado; terça e quinta sem faltas; semana de 25/08 como pico.

## 3. Ações e gestores

Para a conversa com cada gestor.

- Ranking por gestor com colaboradores, faltas, desconto e suspensões recomendadas.
- Ações recomendadas por departamento, só para quem tem ação.
- Detalhe por colaborador, com paginação.
- Filtros de departamento e de ação recomendada.

Todos os painéis usam `mart_colaborador_resumo`. Usei essa tabela também no ranking, e não a `mart_resumo_gestor`, porque assim os filtros de departamento e de ação valem para a página inteira.

## Decisões de desenho

- As ações usam sempre a mesma escala de cor, de amarelo (alinhamento) a vermelho (suspensão), em todas as páginas.
- A leitura vai de cima para baixo: filtros, números principais, gráficos e, por último, a tabela.
- A data da última execução do pipeline aparece no cabeçalho, para quem lê saber de quando são os dados.
- O gestor é identificado por "nome · ID". Há dois gestores chamados Thiago Pereira (um ativo e um desligado), e agrupar por nome os juntaria.
- O custo total está marcado como estimado, porque há colaboradores sem salário válido.

## Campos calculados

Na fonte `mart_colaborador_resumo`:

```
colab_com_acao   COUNT_DISTINCT(CASE WHEN acao_disciplinar_recomendada != "Sem ação requerida" THEN id_colaborador END)

suspensoes       COUNT_DISTINCT(CASE WHEN acao_disciplinar_recomendada = "Suspensão Disciplinar (1 a 3 dias)" THEN id_colaborador END)

gestor_rotulo    CASE WHEN id_gestor IS NULL THEN "Sem gestor cadastrado" ELSE CONCAT(gestor_nome, " · ", id_gestor) END
```

Na fonte `mart_faltas_dia_semana`:

```
dia_semana_ordem   CASE WHEN dia_semana_num = 2 THEN "1-Seg" WHEN dia_semana_num = 3 THEN "2-Ter" WHEN dia_semana_num = 4 THEN "3-Qua"
                   WHEN dia_semana_num = 5 THEN "4-Qui" WHEN dia_semana_num = 6 THEN "5-Sex" WHEN dia_semana_num = 7 THEN "6-Sáb" ELSE "7-Dom" END

pct_faltas_seg_sex SUM(CASE WHEN dia_semana_num IN (2, 6) THEN faltas_injustificadas ELSE 0 END) / SUM(faltas_injustificadas)

taxa_falta         SUM(faltas_injustificadas) / SUM(dias_com_jornada)
```

O prefixo numérico em `dia_semana_ordem` serve só para as colunas do mapa de calor saírem de segunda a domingo.

## Filtros de tabela

O filtro "Somente com ação" exclui a ação igual a `Sem ação requerida`. O Looker Studio não tem condição "diferente de", então a regra é Excluir com Igual a.

-- ============================================================================
-- 04_mart_looker.sql  |  Tabelas finais para o dashboard (Looker Studio lê só daqui)
--   mart_colaborador_resumo   : 1 linha por colaborador (faltas, DSR, custo, ação, gestor)
--   mart_absenteismo_diario   : 1 linha por colaborador/dia (base para filtros e drill)
--   mart_faltas_dia_semana    : dia da semana x semana x departamento (heatmap da "emenda")
--   mart_resumo_gestor        : visão por gestor (cobrança dos diretores/gestores)
-- ============================================================================

CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.mart_colaborador_resumo` AS
SELECT
  f.*,
  a.acao_disciplinar_recomendada,
  a.data_ultimo_processamento,
  COALESCE(g.nome, 'Sem gestor cadastrado')                      AS gestor_nome,
  g.data_desligamento IS NOT NULL                                AS gestor_desligado
FROM `{{project}}.{{dataset}}.fct_custo_desconto` f
JOIN `{{project}}.{{dataset}}.mart_acao_disciplinar` a ON a.id_colaborador = f.id_colaborador
LEFT JOIN `{{project}}.{{dataset}}.stg_colaboradores` g ON g.id_colaborador = f.id_gestor;

CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.mart_absenteismo_diario` AS
SELECT
  p.id_colaborador,
  c.nome,
  c.departamento,
  c.cargo,
  c.id_gestor,
  COALESCE(g.nome, 'Sem gestor cadastrado')                      AS gestor_nome,
  p.data_registro,
  DATE_TRUNC(p.data_registro, MONTH)                             AS mes,
  DATE_TRUNC(p.data_registro, WEEK(MONDAY))                      AS semana_calendario,
  p.dia_semana_num,
  p.dia_semana_nome,
  p.classificacao,
  p.tipo_abono,
  p.jornada_esperada_horas,
  p.horas_trabalhadas,
  p.horas_faltadas_injustificadas,
  p.horas_abonadas,
  COALESCE(p.jornada_esperada_horas, 0) > 0                      AS dia_com_jornada
FROM `{{project}}.{{dataset}}.int_ponto_classificado` p
JOIN `{{project}}.{{dataset}}.stg_colaboradores` c ON c.id_colaborador = p.id_colaborador
LEFT JOIN `{{project}}.{{dataset}}.stg_colaboradores` g ON g.id_colaborador = c.id_gestor;

-- Heatmap: taxa = faltas / dias com jornada (normaliza porque sábado tem menos gente escalada)
CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.mart_faltas_dia_semana` AS
SELECT
  departamento,
  semana_calendario,
  dia_semana_num,
  dia_semana_nome,
  COUNTIF(dia_com_jornada)                                       AS dias_com_jornada,
  COUNTIF(classificacao = 'FALTA_INJUSTIFICADA')                 AS faltas_injustificadas,
  COUNTIF(classificacao = 'FALTA_ABONADA')                       AS faltas_abonadas
FROM `{{project}}.{{dataset}}.mart_absenteismo_diario`
GROUP BY departamento, semana_calendario, dia_semana_num, dia_semana_nome;

CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.mart_resumo_gestor` AS
SELECT
  COALESCE(id_gestor, 'SEM_GESTOR')                              AS id_gestor,
  ANY_VALUE(gestor_nome)                                         AS gestor_nome,
  LOGICAL_OR(gestor_desligado)                                   AS gestor_desligado,
  COUNT(*)                                                       AS colaboradores,
  SUM(total_faltas_injustificadas)                               AS faltas_injustificadas,
  SUM(total_faltas_abonadas)                                     AS faltas_abonadas,
  SUM(total_dsr_perdido)                                         AS dsr_perdidos,
  ROUND(SUM(desconto_total), 2)                                  AS desconto_total,
  COUNTIF(salario_ausente)                                       AS colaboradores_sem_salario,
  COUNTIF(acao_disciplinar_recomendada = 'Suspensão Disciplinar (1 a 3 dias)') AS suspensoes_recomendadas,
  COUNTIF(acao_disciplinar_recomendada = 'Advertência Escrita')  AS advertencias_recomendadas,
  COUNTIF(acao_disciplinar_recomendada = 'Alinhamento em 1-on-1') AS alinhamentos_recomendados
FROM `{{project}}.{{dataset}}.mart_colaborador_resumo`
GROUP BY COALESCE(id_gestor, 'SEM_GESTOR');

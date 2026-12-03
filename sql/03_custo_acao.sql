-- ============================================================================
-- 03_custo_acao.sql  |  Impacto financeiro (regra do financeiro) + régua disciplinar
--
--   Valor Hora       = Salário Mensal / Divisor Contratual (escalas)
--   Valor Diária DSR = Valor Hora * (Jornada Semanal / 6)
--   Desconto Total   = (Horas Faltadas Injustificadas * Valor Hora) + (DSRs Perdidos * Valor Diária DSR)
--
-- Sem salário válido ('A combinar'/NULL) o desconto fica NULL (não inventamos valor):
-- a coluna salario_ausente permite ao dashboard mostrar quantos casos ficaram sem custo.
-- ============================================================================

CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.fct_custo_desconto` AS
WITH periodo AS (
  SELECT MIN(data_registro) AS inicio, MAX(data_registro) AS fim
  FROM `{{project}}.{{dataset}}.stg_ponto`
),
ponto AS (
  SELECT
    id_colaborador,
    COUNT(*)                                                     AS dias_com_ponto,
    COUNTIF(classificacao = 'FALTA_INJUSTIFICADA')               AS total_faltas_injustificadas,
    COUNTIF(classificacao = 'FALTA_ABONADA')                     AS total_faltas_abonadas,
    COUNTIF(classificacao = 'ATRASO_OU_SAIDA_ANTECIPADA')        AS total_atrasos_saidas,
    COUNTIF(classificacao = 'DADO_INVALIDO')                     AS total_dias_dado_invalido,
    SUM(horas_faltadas_injustificadas)                           AS horas_faltadas_injustificadas,
    SUM(horas_abonadas)                                          AS horas_abonadas
  FROM `{{project}}.{{dataset}}.int_ponto_classificado`
  GROUP BY id_colaborador
),
dsr AS (
  SELECT id_colaborador, SUM(dsr_perdido) AS total_dsr_perdido
  FROM `{{project}}.{{dataset}}.int_dsr_semanal`
  GROUP BY id_colaborador
),
calc AS (
  SELECT
    c.id_colaborador, c.nome, c.cargo, c.departamento, c.id_gestor, c.id_escala,
    COALESCE(p.dias_com_ponto, 0)                  AS dias_com_ponto,
    COALESCE(p.total_faltas_injustificadas, 0)     AS total_faltas_injustificadas,
    COALESCE(p.total_faltas_abonadas, 0)           AS total_faltas_abonadas,
    COALESCE(p.total_atrasos_saidas, 0)            AS total_atrasos_saidas,
    COALESCE(p.total_dias_dado_invalido, 0)        AS total_dias_dado_invalido,
    ROUND(COALESCE(p.horas_faltadas_injustificadas, 0), 2) AS horas_faltadas_injustificadas,
    ROUND(COALESCE(p.horas_abonadas, 0), 2)        AS horas_abonadas,
    COALESCE(d.total_dsr_perdido, 0)               AS total_dsr_perdido,
    COALESCE(k.max_dsr_consecutivos, 0)            AS max_dsr_consecutivos,
    e.jornada_semanal_horas,
    e.divisor_contratual,
    CAST(c.salario_mensal AS FLOAT64)              AS salario_mensal,
    c.salario_mensal IS NULL                       AS salario_ausente
  FROM `{{project}}.{{dataset}}.stg_colaboradores` c
  CROSS JOIN periodo
  LEFT JOIN ponto p ON p.id_colaborador = c.id_colaborador
  LEFT JOIN dsr d   ON d.id_colaborador = c.id_colaborador
  LEFT JOIN `{{project}}.{{dataset}}.int_dsr_consecutivo` k ON k.id_colaborador = c.id_colaborador
  LEFT JOIN `{{project}}.{{dataset}}.stg_escalas` e ON e.id_escala = c.id_escala
  -- só quem estava na empresa durante o período analisado
  WHERE c.data_desligamento IS NULL OR c.data_desligamento >= periodo.inicio
)
SELECT
  *,
  SAFE_DIVIDE(salario_mensal, divisor_contratual)                                        AS valor_hora,
  SAFE_DIVIDE(salario_mensal, divisor_contratual) * (jornada_semanal_horas / 6)          AS valor_diaria_dsr,
  ROUND(horas_faltadas_injustificadas * SAFE_DIVIDE(salario_mensal, divisor_contratual), 2) AS desconto_horas,
  ROUND(total_dsr_perdido * SAFE_DIVIDE(salario_mensal, divisor_contratual) * (jornada_semanal_horas / 6), 2) AS desconto_dsr,
  ROUND(
    horas_faltadas_injustificadas * SAFE_DIVIDE(salario_mensal, divisor_contratual)
    + total_dsr_perdido * SAFE_DIVIDE(salario_mensal, divisor_contratual) * (jornada_semanal_horas / 6)
  , 2)                                                                                   AS desconto_total
FROM calc;

-- Régua disciplinar (jun-ago/2025). Valores EXATOS conforme a tabela do briefing.
-- A ordem do CASE importa: a condição mais grave é avaliada primeiro.
CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.mart_acao_disciplinar` AS
SELECT
  id_colaborador,
  nome,
  departamento,
  id_gestor,
  total_faltas_injustificadas,
  total_dsr_perdido,
  max_dsr_consecutivos,
  CASE
    WHEN total_faltas_injustificadas >= 4 OR max_dsr_consecutivos >= 2 THEN 'Suspensão Disciplinar (1 a 3 dias)'
    WHEN total_faltas_injustificadas BETWEEN 2 AND 3                   THEN 'Advertência Escrita'
    WHEN total_faltas_injustificadas = 1                               THEN 'Alinhamento em 1-on-1'
    ELSE 'Sem ação requerida'
  END AS acao_disciplinar_recomendada,
  CURRENT_DATE('America/Sao_Paulo') AS data_ultimo_processamento
FROM `{{project}}.{{dataset}}.fct_custo_desconto`;

-- ============================================================================
-- 01_staging.sql  |  RAW (tudo STRING)  ->  STAGING (tipado, limpo, deduplicado)
--
-- Tratamentos aplicados (detalhes e justificativas no README):
--   * 'NULL' literal e '' viram NULL de verdade
--   * datas em dd/mm/aaaa e aaaa-mm-dd normalizadas
--   * salário em 6 formatos ('R$ 2.721,03', 'R$5614', '2301,08', '2589.9', '5.036', 'A combinar')
--   * id de colaborador duplicado (EMP_019): mantém a 1ª ocorrência
--   * ponto duplicado (id+data): mantém o registro com MAIS horas (não pune por duplicidade)
--   * escala ausente: inferida pela jornada diária observada no ponto
-- ============================================================================

CREATE TEMP FUNCTION parse_data(x STRING) AS (
  COALESCE(
    SAFE.PARSE_DATE('%Y-%m-%d', SUBSTR(TRIM(x), 1, 10)),
    SAFE.PARSE_DATE('%d/%m/%Y', TRIM(x))
  )
);

CREATE TEMP FUNCTION parse_salario(x STRING) AS (
  CASE
    WHEN x IS NULL OR UPPER(TRIM(x)) IN ('', 'NULL', 'A COMBINAR') THEN NULL
    -- vírgula = decimal brasileiro; pontos são separador de milhar
    WHEN STRPOS(x, ',') > 0
      THEN SAFE_CAST(REPLACE(REPLACE(REGEXP_REPLACE(x, r'[^0-9.,]', ''), '.', ''), ',', '.') AS NUMERIC)
    -- '5.036' / '2.400': ponto seguido de exatamente 3 dígitos = milhar (5036 / 2400)
    WHEN REGEXP_CONTAINS(REGEXP_REPLACE(x, r'[^0-9.,]', ''), r'^\d+\.\d{3}$')
      THEN SAFE_CAST(REPLACE(REGEXP_REPLACE(x, r'[^0-9.,]', ''), '.', '') AS NUMERIC)
    -- '2589.9' / '1980.00' / '5614': decimal com ponto ou inteiro
    ELSE SAFE_CAST(REGEXP_REPLACE(x, r'[^0-9.,]', '') AS NUMERIC)
  END
);

-- ---------------------------------------------------------------- escalas
CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.stg_escalas` AS
SELECT
  UPPER(TRIM(id_escala))                         AS id_escala,
  TRIM(descricao)                                AS descricao,
  TRIM(dias_trabalho)                            AS dias_trabalho,
  TRIM(dia_dsr)                                  AS dia_dsr,
  SAFE_CAST(horas_diarias AS FLOAT64)            AS horas_diarias,
  SAFE_CAST(horas_sabado AS FLOAT64)             AS horas_sabado,
  SAFE_CAST(divisor_folha AS INT64)              AS divisor_contratual,
  -- Jornada semanal CONTRATUAL (44/40/36), extraída do código da escala; fallback divisor/5.
  -- (não usar a soma das horas diárias: ESC_44H somaria 8,8*5 + 4,4 = 48,4h, inconsistente com o contrato)
  COALESCE(
    SAFE_CAST(REGEXP_EXTRACT(UPPER(TRIM(id_escala)), r'^ESC_(\d+)H') AS FLOAT64),
    SAFE_CAST(divisor_folha AS INT64) / 5
  )                                              AS jornada_semanal_horas,
  -- Dia da semana (BigQuery: 1=DOM ... 7=SAB) em que a semana de apuração do DSR começa
  -- = 1º dia de trabalho da escala (SEG para 44h/40h; TER para o noturno 36h)
  CASE
    WHEN REGEXP_CONTAINS(dias_trabalho, 'SEG') THEN 2
    WHEN REGEXP_CONTAINS(dias_trabalho, 'TER') THEN 3
    WHEN REGEXP_CONTAINS(dias_trabalho, 'QUA') THEN 4
    WHEN REGEXP_CONTAINS(dias_trabalho, 'QUI') THEN 5
    WHEN REGEXP_CONTAINS(dias_trabalho, 'SEX') THEN 6
    WHEN REGEXP_CONTAINS(dias_trabalho, 'SAB') THEN 7
    ELSE 2
  END                                            AS dow_inicio_semana
FROM `{{project}}.{{dataset}}.raw_escalas`;

-- ------------------------------------------------------------------ ponto
CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.stg_ponto` AS
WITH tipado AS (
  SELECT
    UPPER(TRIM(id_colaborador))                       AS id_colaborador,
    parse_data(data_registro)                         AS data_registro,
    SAFE_CAST(jornada_esperada_horas AS FLOAT64)      AS jornada_esperada_horas,
    SAFE_CAST(horas_trabalhadas AS FLOAT64)           AS horas_trabalhadas,
    SAFE_CAST(flag_dsr AS INT64)                      AS flag_dsr_origem,
    NULLIF(TRIM(codigo_abono), '')                    AS codigo_abono_original,
    _row_number
  FROM `{{project}}.{{dataset}}.raw_ponto`
),
numerado AS (
  SELECT
    *,
    COUNT(*) OVER (PARTITION BY id_colaborador, data_registro) AS qtd_registros_origem,
    ROW_NUMBER() OVER (
      PARTITION BY id_colaborador, data_registro
      ORDER BY horas_trabalhadas DESC, _row_number
    ) AS rn
  FROM tipado
)
SELECT
  id_colaborador,
  data_registro,
  jornada_esperada_horas,
  horas_trabalhadas,
  flag_dsr_origem,          -- mantida só para auditoria: é inconsistente na origem (ver dq_issues)
  codigo_abono_original,
  UPPER(REGEXP_REPLACE(TRIM(codigo_abono_original), r'\s+', '_')) AS codigo_abono,
  qtd_registros_origem
FROM numerado
WHERE rn = 1 AND id_colaborador IS NOT NULL AND data_registro IS NOT NULL;

-- ----------------------------------------------------------- colaboradores
CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.stg_colaboradores` AS
WITH tipado AS (
  SELECT
    UPPER(TRIM(id_colaborador))                                   AS id_colaborador,
    TRIM(nome)                                                    AS nome,
    NULLIF(NULLIF(TRIM(cargo), ''), 'NULL')                       AS cargo,
    NULLIF(NULLIF(TRIM(departamento), ''), 'NULL')                AS departamento,
    parse_salario(salario_mensal)                                 AS salario_mensal,
    salario_mensal                                                AS salario_mensal_original,
    NULLIF(NULLIF(UPPER(TRIM(id_escala)), ''), 'NULL')            AS id_escala_original,
    parse_data(data_admissao)                                     AS data_admissao,
    parse_data(data_desligamento)                                 AS data_desligamento,
    NULLIF(NULLIF(UPPER(TRIM(id_gestor)), ''), 'NULL')            AS id_gestor,
    _row_number
  FROM `{{project}}.{{dataset}}.raw_colaboradores`
),
dedup AS (
  SELECT
    *,
    COUNT(*) OVER (PARTITION BY id_colaborador)                   AS qtd_registros_origem,
    ROW_NUMBER() OVER (PARTITION BY id_colaborador ORDER BY _row_number) AS rn
  FROM tipado
  WHERE id_colaborador IS NOT NULL
),
escala_ponto AS (  -- escala inferida pela jornada diária máxima registrada no ponto
  SELECT p.id_colaborador, MIN(e.id_escala) AS id_escala_inferida
  FROM (
    SELECT id_colaborador, MAX(jornada_esperada_horas) AS jornada_max
    FROM `{{project}}.{{dataset}}.stg_ponto`
    GROUP BY id_colaborador
  ) p
  JOIN `{{project}}.{{dataset}}.stg_escalas` e
    ON ABS(e.horas_diarias - p.jornada_max) < 0.001
   AND e.dias_trabalho != 'ALTERNADO'
  GROUP BY p.id_colaborador
)
SELECT
  d.id_colaborador, d.nome, d.cargo, d.departamento,
  d.salario_mensal, d.salario_mensal_original,
  COALESCE(d.id_escala_original, ep.id_escala_inferida)           AS id_escala,
  (d.id_escala_original IS NULL AND ep.id_escala_inferida IS NOT NULL) AS escala_inferida,
  d.data_admissao, d.data_desligamento, d.id_gestor,
  d.qtd_registros_origem
FROM dedup d
LEFT JOIN escala_ponto ep ON ep.id_colaborador = d.id_colaborador
WHERE d.rn = 1;

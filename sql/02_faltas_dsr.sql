-- ============================================================================
-- 02_faltas_dsr.sql  |  Classificação diária  ->  DSR semanal  ->  perdas consecutivas
--
-- Classificação de cada dia de ponto (premissas no README):
--   DADO_INVALIDO              horas negativas/nulas: não conta como falta, vai para revisão
--   SEM_JORNADA                jornada esperada = 0 (DSR, folga da escala, feriado coletivo)
--   FALTA_ABONADA              0 h trabalhadas COM código de abono (atestado, folga, declaração)
--   FALTA_INJUSTIFICADA        0 h trabalhadas SEM abono
--   ATRASO_OU_SAIDA_ANTECIPADA faltou mais que a tolerância e sem abono (gera horas faltadas, NÃO conta como "falta")
--   PRESENTE                   demais casos (inclui variações dentro da tolerância)
--
-- flag_dsr da origem é IGNORADA: é inconsistente (3 dias úteis com flag=1). O DSR vem da escala.
-- ============================================================================

DECLARE tolerancia_horas FLOAT64 DEFAULT 0.17;  -- 10 min/dia (CLT art. 58 §1º), arredondado em 2 casas como no ponto

CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.int_ponto_classificado` AS
WITH base AS (
  SELECT
    p.id_colaborador, p.data_registro, p.jornada_esperada_horas, p.horas_trabalhadas,
    p.codigo_abono, p.flag_dsr_origem, p.qtd_registros_origem,
    c.id_escala, e.jornada_semanal_horas, e.dow_inicio_semana
  FROM `{{project}}.{{dataset}}.stg_ponto` p
  JOIN `{{project}}.{{dataset}}.stg_colaboradores` c ON c.id_colaborador = p.id_colaborador
  LEFT JOIN `{{project}}.{{dataset}}.stg_escalas` e ON e.id_escala = c.id_escala
  -- descarta batidas posteriores ao desligamento (ex.: EMP_051, desligado em 15/03/2025 com ponto em junho)
  WHERE c.data_desligamento IS NULL OR p.data_registro <= c.data_desligamento
),
classif AS (
  SELECT
    *,
    CASE
      WHEN horas_trabalhadas IS NULL OR horas_trabalhadas < 0                  THEN 'DADO_INVALIDO'
      WHEN COALESCE(jornada_esperada_horas, 0) = 0                             THEN 'SEM_JORNADA'
      WHEN horas_trabalhadas = 0 AND codigo_abono IS NOT NULL                  THEN 'FALTA_ABONADA'
      WHEN horas_trabalhadas = 0                                               THEN 'FALTA_INJUSTIFICADA'
      WHEN codigo_abono IS NULL
           AND jornada_esperada_horas - horas_trabalhadas > tolerancia_horas   THEN 'ATRASO_OU_SAIDA_ANTECIPADA'
      ELSE 'PRESENTE'
    END AS classificacao
  FROM base
)
SELECT
  id_colaborador,
  data_registro,
  id_escala,
  jornada_semanal_horas,
  jornada_esperada_horas,
  horas_trabalhadas,
  codigo_abono,
  CASE
    WHEN codigo_abono LIKE 'ATESTADO%'   THEN 'ATESTADO_MEDICO'
    WHEN codigo_abono LIKE 'FOLGA%'      THEN 'FOLGA_COMPENSATORIA'
    WHEN codigo_abono LIKE 'DECLARACAO%' THEN 'DECLARACAO_HORAS'
    WHEN codigo_abono IS NOT NULL        THEN 'OUTRO'
  END AS tipo_abono,
  classificacao,
  classificacao = 'FALTA_INJUSTIFICADA' AS falta_injustificada,
  CASE classificacao
    WHEN 'FALTA_INJUSTIFICADA'         THEN jornada_esperada_horas
    WHEN 'ATRASO_OU_SAIDA_ANTECIPADA'  THEN jornada_esperada_horas - horas_trabalhadas
    ELSE 0.0
  END AS horas_faltadas_injustificadas,
  IF(classificacao = 'FALTA_ABONADA', jornada_esperada_horas, 0.0) AS horas_abonadas,
  EXTRACT(DAYOFWEEK FROM data_registro) AS dia_semana_num,      -- 1=DOM ... 7=SAB
  CASE EXTRACT(DAYOFWEEK FROM data_registro)
    WHEN 1 THEN 'Domingo' WHEN 2 THEN 'Segunda' WHEN 3 THEN 'Terça' WHEN 4 THEN 'Quarta'
    WHEN 5 THEN 'Quinta'  WHEN 6 THEN 'Sexta'   WHEN 7 THEN 'Sábado'
  END AS dia_semana_nome,
  -- semana de apuração do DSR (começa no 1º dia de trabalho da escala do colaborador)
  DATE_SUB(
    data_registro,
    INTERVAL MOD(EXTRACT(DAYOFWEEK FROM data_registro) - COALESCE(dow_inicio_semana, 2) + 7, 7) DAY
  ) AS semana_inicio
FROM classif;

-- DSR perdido: 1 por semana de apuração com pelo menos 1 falta injustificada
CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.int_dsr_semanal` AS
SELECT
  id_colaborador,
  semana_inicio,
  DATE_ADD(semana_inicio, INTERVAL 6 DAY)                       AS semana_fim,
  COUNTIF(falta_injustificada)                                  AS faltas_injustificadas,
  IF(COUNTIF(falta_injustificada) > 0, 1, 0)                    AS dsr_perdido
FROM `{{project}}.{{dataset}}.int_ponto_classificado`
GROUP BY id_colaborador, semana_inicio;

-- Perdas CONSECUTIVAS de DSR (gaps-and-islands): semanas seguidas com DSR perdido
CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.int_dsr_consecutivo` AS
WITH perdas AS (
  SELECT
    id_colaborador, semana_inicio,
    ROW_NUMBER() OVER (PARTITION BY id_colaborador ORDER BY semana_inicio) AS rn
  FROM `{{project}}.{{dataset}}.int_dsr_semanal`
  WHERE dsr_perdido = 1
),
ilhas AS (  -- grp é constante enquanto as semanas forem sequenciais
  SELECT id_colaborador, DATE_SUB(semana_inicio, INTERVAL rn * 7 DAY) AS grp
  FROM perdas
)
SELECT id_colaborador, MAX(qtd) AS max_dsr_consecutivos
FROM (SELECT id_colaborador, grp, COUNT(*) AS qtd FROM ilhas GROUP BY id_colaborador, grp)
GROUP BY id_colaborador;

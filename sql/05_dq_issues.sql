-- ============================================================================
-- 05_dq_issues.sql  |  Log de qualidade de dados: cada ruído encontrado + tratamento aplicado
-- Alimenta a documentação e pode virar uma página "Qualidade dos dados" no dashboard.
-- ============================================================================

CREATE OR REPLACE TABLE `{{project}}.{{dataset}}.dq_issues` AS

SELECT 'COLAB_ID_DUPLICADO' AS tipo, 'ALTA' AS severidade, UPPER(TRIM(id_colaborador)) AS id_colaborador,
  STRING_AGG(CONCAT(nome, ' / ', IFNULL(cargo, '?')), ' | ' ORDER BY _row_number) AS detalhe,
  'Mantida a 1ª ocorrência (a que consta na planilha dos gestores); confirmar com o RH' AS tratamento
FROM `{{project}}.{{dataset}}.raw_colaboradores`
GROUP BY UPPER(TRIM(id_colaborador)) HAVING COUNT(*) > 1

UNION ALL
SELECT 'SALARIO_NAO_NUMERICO', 'ALTA', id_colaborador, salario_mensal_original,
  'Salário NULL: desconto financeiro não calculado (ação disciplinar não depende de salário)'
FROM `{{project}}.{{dataset}}.stg_colaboradores`
WHERE salario_mensal IS NULL AND data_desligamento IS NULL

UNION ALL
SELECT 'SALARIO_FORMATO_AMBIGUO', 'MEDIA', id_colaborador, salario_mensal_original,
  'Ponto + 3 dígitos interpretado como separador de milhar (ex.: 5.036 = 5036)'
FROM `{{project}}.{{dataset}}.stg_colaboradores`
WHERE REGEXP_CONTAINS(TRIM(salario_mensal_original), r'^\d+\.\d{3}$')

UNION ALL
SELECT 'ESCALA_AUSENTE', 'MEDIA', id_colaborador, 'id_escala = NULL',
  CONCAT('Escala inferida pela jornada diária do ponto: ', id_escala)
FROM `{{project}}.{{dataset}}.stg_colaboradores`
WHERE escala_inferida

UNION ALL
SELECT 'DESLIGADO_COM_PONTO', 'MEDIA', p.id_colaborador,
  CONCAT(CAST(COUNT(*) AS STRING), ' registros entre ', CAST(MIN(p.data_registro) AS STRING), ' e ',
         CAST(MAX(p.data_registro) AS STRING), ' (desligado em ', CAST(ANY_VALUE(c.data_desligamento) AS STRING), ')'),
  'Registros posteriores ao desligamento descartados'
FROM `{{project}}.{{dataset}}.stg_ponto` p
JOIN `{{project}}.{{dataset}}.stg_colaboradores` c ON c.id_colaborador = p.id_colaborador
WHERE p.data_registro > c.data_desligamento
GROUP BY p.id_colaborador

UNION ALL
SELECT 'PONTO_DUPLICADO', 'MEDIA', id_colaborador,
  CONCAT(CAST(COUNT(*) AS STRING), ' dias com mais de 1 registro'),
  'Mantido o registro com mais horas trabalhadas (não penaliza o colaborador por duplicidade)'
FROM `{{project}}.{{dataset}}.stg_ponto`
WHERE qtd_registros_origem > 1
GROUP BY id_colaborador

UNION ALL
SELECT 'HORAS_NEGATIVAS', 'ALTA', id_colaborador,
  CONCAT(CAST(data_registro AS STRING), ': ', CAST(horas_trabalhadas AS STRING), ' h'),
  'Classificado como DADO_INVALIDO: não conta como falta; enviar para revisão do RH'
FROM `{{project}}.{{dataset}}.stg_ponto`
WHERE horas_trabalhadas < 0

UNION ALL
SELECT 'FLAG_DSR_INCONSISTENTE', 'BAIXA', id_colaborador,
  CONCAT(CAST(data_registro AS STRING), ': flag_dsr=1 em dia com jornada de ', CAST(jornada_esperada_horas AS STRING), ' h'),
  'flag_dsr da origem ignorada; DSR derivado da escala'
FROM `{{project}}.{{dataset}}.stg_ponto`
WHERE flag_dsr_origem = 1 AND jornada_esperada_horas > 0

UNION ALL
SELECT 'ABONO_NAO_PADRONIZADO', 'BAIXA', id_colaborador,
  CONCAT(CAST(data_registro AS STRING), ': ', codigo_abono_original),
  CONCAT('Padronizado para ', codigo_abono)
FROM `{{project}}.{{dataset}}.stg_ponto`
WHERE codigo_abono_original IS NOT NULL AND codigo_abono_original != codigo_abono

UNION ALL
SELECT 'DIA_SEM_JORNADA_COLETIVO', 'INFO', 'TODOS', CAST(data_registro AS STRING),
  'Ninguém escalado em dia não-domingo (provável feriado): não conta como falta'
FROM `{{project}}.{{dataset}}.stg_ponto`
GROUP BY data_registro
HAVING SUM(jornada_esperada_horas) = 0 AND EXTRACT(DAYOFWEEK FROM data_registro) != 1

UNION ALL
SELECT 'GESTOR_DESLIGADO', 'MEDIA', c.id_colaborador,
  CONCAT('gestor ', c.id_gestor, ' (', g.nome, ') desligado em ', CAST(g.data_desligamento AS STRING)),
  'Mantido como está; sinalizado para o RH atualizar o gestor'
FROM `{{project}}.{{dataset}}.stg_colaboradores` c
JOIN `{{project}}.{{dataset}}.stg_colaboradores` g ON g.id_colaborador = c.id_gestor
WHERE g.data_desligamento IS NOT NULL AND c.data_desligamento IS NULL

UNION ALL
SELECT 'GESTOR_CIRCULAR', 'MEDIA', c.id_colaborador,
  CONCAT(c.id_colaborador, ' é gestor de ', c.id_gestor, ' e vice-versa'),
  'Mantido como está (não afeta os cálculos); sinalizado para o RH'
FROM `{{project}}.{{dataset}}.stg_colaboradores` c
JOIN `{{project}}.{{dataset}}.stg_colaboradores` g ON g.id_colaborador = c.id_gestor
WHERE g.id_gestor = c.id_colaborador

UNION ALL
SELECT 'SEM_GESTOR', 'MEDIA', id_colaborador, departamento,
  'Agrupado como "Sem gestor cadastrado" no dashboard'
FROM `{{project}}.{{dataset}}.stg_colaboradores`
WHERE id_gestor IS NULL AND data_desligamento IS NULL;

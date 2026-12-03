# Dados com problema e premissas

Quase tudo aqui saiu da inspeção dos três arquivos antes de escrever o SQL. Cada caso também fica registrado na tabela `dq_issues` do BigQuery (`sql/05_dq_issues.sql`), então dá para listar o que foi encontrado direto na base.

Na coluna de impacto, "nenhum" quer dizer que o resultado final (faltas, DSR, desconto, ação) não muda com a decisão. Onde a decisão muda o resultado, está dito.

## Ruídos nos dados

| # | O que encontrei | Como tratei | Impacto |
|---|---|---|---|
| 1 | `EMP_019` aparece duas vezes no cadastro, com pessoas diferentes (Gustavo Carvalho e Ana Lima Santos), e o ponto tem 184 linhas para esse ID | Mantive a primeira ocorrência, que é a que está na planilha dos gestores. No ponto, quando o mesmo dia aparece duas vezes, fico com o registro de mais horas | Nenhum em faltas: dos 92 dias duplicados, 82 são idênticos e os 10 que diferem variam em poucas horas, nunca de 0 para trabalhado em dia útil |
| 2 | Salário em vários formatos: `R$ 2.721,03`, `R$5614`, `2301,08`, `2589.9`, `5.036`, `A combinar` e NULL | Parser em SQL. Com vírgula, o ponto é milhar e a vírgula é decimal. Sem vírgula, ponto seguido de exatamente três dígitos (`5.036`) é milhar e vira 5036. O resto é lido como número | O caso `5.036` é uma suposição, registrada em `dq_issues` |
| 3 | 10 colaboradores ativos sem salário válido | Desconto fica NULL, sem estimativa. A ação disciplinar não depende de salário e é calculada normalmente | O custo total (R$ 9.776,22) é um piso |
| 4 | `id_escala` vazio para `EMP_016` e `EMP_023` | Inferi a escala pela jornada diária registrada no ponto (8,8 h é a 44h, 7,2 h é a noturna de 36h) | Nenhum, mas é inferência |
| 5 | `EMP_051` foi desligado em 15/03/2025 e tem 7 batidas em junho | Descartei registros posteriores à data de desligamento | `EMP_051` sai do escopo |
| 6 | Desligados (`EMP_051` a `EMP_055`) com o mesmo nome de colaboradores ativos | Todos os cruzamentos são por ID, nunca por nome. No painel, o gestor aparece como "nome · ID" | Sem isso, dois gestores chamados Thiago Pereira virariam um só |
| 7 | `horas_trabalhadas` negativa para `EMP_011` em 10/06 (-0,5) | Classifiquei como dado inválido: não conta como falta e fica sinalizado para revisão | Muda o resultado: contando como falta, `EMP_011` iria de alinhamento em 1-on-1 para advertência escrita |
| 8 | `flag_dsr = 1` em três dias úteis em que a pessoa trabalhou a jornada inteira | Ignorei a flag. O dia de descanso vem da escala | Nenhum |
| 9 | 09/07/2025 sem jornada para ninguém, em dia que não é domingo | Tratei como feriado: sem jornada, sem falta. Fica registrado em `dq_issues` | Nenhum |
| 10 | `ESC_44H` tem 8,8 h por dia de segunda a sexta mais 4,4 h no sábado, o que dá 48,4 h, mas o contrato é de 44 h | Para o valor da diária de DSR usei a jornada contratual (44, 40 ou 36), extraída do código da escala | Usar a soma das horas diárias inflaria o DSR em cerca de 10% nessa escala |
| 11 | Gestor de `EMP_005` é `EMP_051`, que já foi desligado. `EMP_001` e `EMP_008` aparecem como gestores um do outro. TI não tem gestor | Mantive os dados como vieram e sinalizei em `dq_issues`. No painel, TI aparece como "Sem gestor cadastrado" | Nenhum nos cálculos |
| 12 | Código de abono `ATESTADO MEDICO` fora do padrão dos outros | Padronizei para `ATESTADO_MEDICO` | Nenhum |
| 13 | O briefing cita arquivos CSV, o e-mail anexa XLSX, e vieram cópias repetidas dos mesmos arquivos | Usei os CSV (o conteúdo é igual) e deixei um arquivo por fonte em `data/raw/`. O ingest dá prioridade ao CSV e avisa quando acha mais de um | Nenhum |
| 14 | Acentuação: abrindo os CSV no Excel aparecem sequências como `SÃ¡b` | Os arquivos estão em UTF-8 e estão corretos, é a leitura do Excel que erra. Mesmo assim o ingest tenta UTF-8 primeiro e repara texto duplamente codificado, se aparecer | Nenhum |

## Decisões de regra de negócio

O briefing não cobre estes pontos, então tomei uma decisão em cada um:

| Tema | Decisão | Motivo |
|---|---|---|
| Código de abono | Atestado médico, folga compensatória e declaração de horas contam como abono (falta justificada). No painel ficam separados por tipo | O briefing só cita atestado. Folga compensatória é compensação combinada e a declaração comprova ausência justificada |
| Atrasos e saídas antecipadas | Variação de até 10 minutos por dia é ignorada. Acima disso, o tempo todo entra nas horas faltadas injustificadas | Segue o espírito do art. 58, §1º, da CLT. O ponto vem arredondado em duas casas, então o limite no SQL é 0,17 h. Dá para mudar em `sql/02_faltas_dsr.sql` |
| Atraso como falta | Não conta como falta na régua disciplinar, só no desconto de horas | A régua fala em faltas injustificadas, não em atrasos |
| Semana do DSR | A semana começa no primeiro dia de trabalho da escala | Faz o DSR acompanhar a escala de cada pessoa |
| Escala com dois dias de descanso | Na noturna de 36h (descanso no domingo e na segunda) perde-se um DSR por semana com falta, não dois | A lei prevê um DSR por semana. O outro dia é folga da escala |
| Perdas consecutivas | Semanas sequenciais com DSR perdido | É a leitura mais direta do briefing |
| Faltas em dia sem jornada | Não contam | Descanso, folga da escala e feriado |
| Quem entra na base | Só quem estava ativo em algum momento do período | Desligados antes de junho não entram nas contas |

## O que eu confirmaria com o RH

1. Se `EMP_019` é uma pessoa só com cadastro duplicado ou duas pessoas com o mesmo ID, e qual delas está ativa.
2. O que fazer com a hora negativa de `EMP_011`, porque muda a ação recomendada.
3. O salário dos 10 colaboradores sem valor válido, para fechar o custo total.
4. Se `5.036` é de fato 5.036 reais.
5. Se folga compensatória e declaração de horas devem abonar a falta.
6. Quem é o gestor de `EMP_005` e a relação entre `EMP_001` e `EMP_008`.

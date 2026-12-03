# Absenteísmo, DSR e ações disciplinares

Solução do desafio técnico da Demarco. O pipeline lê o cadastro de colaboradores, as escalas e o espelho de ponto de junho a agosto de 2025, separando falta justificada de injustificada, calculando a perda de DSR e o desconto de folha, grava tudo no BigQuery e devolve a ação disciplinar recomendada para a planilha dos BPs de RH, sem realizar nenhuma alteração nas anotações feitas pelos gestores.

| Entrega | Link |
|---|---|
| Painel no Looker Studio | https://datastudio.google.com/reporting/45322f8a-1d52-4c34-bc77-ae53df1da41d |
| Planilha dos gestores (Google Sheets) | https://docs.google.com/spreadsheets/d/1r-zkM4_iCZnU2-TA1ZZihZvViqvBu7bkEqcu_ZCrnOE/edit?usp=drive_link |
| Código e SQL | https://github.com/PatrickSales97/demarco-absenteismo |

## O que o período mostra

- 40 colaboradores ativos, 30 faltas injustificadas e 7 abonadas.
- 30 DSRs perdidos e R$ 9.776,22 de desconto. Esse valor é um piso: 10 colaboradores estão sem salário válido na base e ficaram sem custo calculado (detalhes em [docs/premissas_e_ruidos.md](docs/premissas_e_ruidos.md)).
- Ações recomendadas: 30 sem ação, 1 alinhamento em 1-on-1, 2 advertências escritas e 7 suspensões.
- 27 das 30 faltas (90%) caem em segunda ou sexta. A taxa de falta na segunda é 3,8%, contra 1,1% na média da semana. Operações e Logística concentram 21 das 30 faltas.

## Como funciona

```
data/raw (csv)
   |  01_ingest_bigquery.py
   v
BigQuery: raw_*  (texto puro + metadados de carga)
   |  02_run_sql.py  ->  sql/01 ... sql/05
   v
stg_*  ->  int_*  ->  fct_* / mart_*  (+ dq_issues)
   |                         |
   |                         +--> Looker Studio (mart_colaborador_resumo, mart_faltas_dia_semana)
   +--> 03_update_sheet.py --> Google Sheets dos gestores
```

O Python só move dados. Limpeza e regras de negócio ficam em SQL, no BigQuery, para que qualquer pessoa leia a lógica sem precisar rodar nada.

| Camada | Tabelas | O que tem |
|---|---|---|
| raw | `raw_colaboradores`, `raw_escalas`, `raw_ponto` | Cópia fiel dos arquivos, tudo como texto, mais `_source_file`, `_loaded_at` e `_row_number` |
| staging | `stg_colaboradores`, `stg_escalas`, `stg_ponto` | Tipagem, limpeza e deduplicação |
| intermediate | `int_ponto_classificado`, `int_dsr_semanal`, `int_dsr_consecutivo` | Classificação de cada dia e DSR por semana |
| marts | `fct_custo_desconto`, `mart_acao_disciplinar`, `mart_colaborador_resumo`, `mart_absenteismo_diario`, `mart_faltas_dia_semana`, `mart_resumo_gestor` | Consumo do painel e do Reverse ETL |
| qualidade | `dq_issues` | Um registro para cada problema encontrado nos dados e o tratamento dado |

## Estrutura do repositório

```
demarco-absenteismo/
├── 01_ingest_bigquery.py     leitura dos arquivos e carga na camada raw
├── 02_run_sql.py             executa os .sql em ordem
├── 03_update_sheet.py        Reverse ETL para a planilha dos gestores
├── common.py                 configuração e autenticação
├── requirements.txt
├── .env
├── sql/
│   ├── 01_staging.sql
│   ├── 02_faltas_dsr.sql
│   ├── 03_custo_acao.sql
│   ├── 04_mart_looker.sql
│   └── 05_dq_issues.sql
├── tests/
│   ├── test_reverse_etl.py   testes do Reverse ETL
│   └── reference_check.py    reimplementação das regras em pandas, para conferir o SQL
├── dashboard/                fundos das páginas, guia de posições e gerador das imagens
├── docs/
│   ├── premissas_e_ruidos.md
│   └── dashboard.md
└── data/raw/                 arquivos de entrada (não versionados)
└── backgrounds/              pasta com os arquivos .png usados como plano de fundo do dashboard
│   ├── fundo_p1_visao_executiva.png
│   ├── fundo_p2_padrao_emenda.png
│   └── fundo_p3_acoes_gestores.png
```

## Como executar

Precisa de Python 3.10 ou superior, um projeto no Google Cloud e a planilha dos gestores importada no Google Drive.

1. Criar o ambiente e instalar as dependências:
   ```
   python -m venv .venv
   .venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. No Google Cloud, ativar as APIs do BigQuery, do Google Sheets e do Google Drive. O dataset `absenteismo` é criado pelo script de ingestão.
3. Autenticação: OAuth com a conta do usuário (a que usei): criar um OAuth client do tipo "App para computador", salvar o JSON em `credentials/oauth_client.json` e apontar `OAUTH_CLIENT_FILE` no `.env`. O navegador abre no primeiro uso e o token fica em `credentials/token.json`. No meu projeto a organização bloqueava a criação de chaves de service account, por isso fui por aqui.
4. Importar `template_acoes_disciplinares.xlsx` no Drive e converter para Planilha Google (Arquivo -> Salvar como Planilhas Google).
5. Copiar `.env.example` para `.env` e preencher `GCP_PROJECT` e `SHEET_ID`.
6. Colocar `base_colaboradores`, `escalas` e `espelho_ponto_marcaoes` em `data/raw/`, um arquivo por fonte (CSV tem prioridade sobre XLSX).
7. Rodar:
   ```
   python 01_ingest_bigquery.py
   python 02_run_sql.py
   python 03_update_sheet.py --dry-run (para validar a atualização das colunas corretas no arquivo de ações disciplinares)
   python 03_update_sheet.py
   ```
   O `02_run_sql.py` aceita `--only 03` para rodar um arquivo só.

## Regras de negócio

- Falta injustificada: dia com jornada esperada, zero hora trabalhada e sem código de abono.
- Falta abonada: zero hora com código de abono (atestado médico, folga compensatória ou declaração de horas). Não gera desconto nem perda de DSR.
- Atraso ou saída antecipada sem abono: as horas que passam de 10 minutos no dia entram em "horas faltadas injustificadas", mas não contam como falta na régua.
- DSR perdido: um por semana que tenha pelo menos uma falta injustificada. A semana começa no primeiro dia de trabalho da escala (segunda para 44h e 40h, terça para o noturno de 36h).
- Perdas consecutivas de DSR: semanas seguidas com DSR perdido, calculadas com gaps and islands em `02_faltas_dsr.sql`.
- Desconto: as fórmulas do briefing, sem alteração. Valor hora é salário dividido pelo divisor da escala, valor da diária de DSR é o valor hora vezes a jornada semanal sobre 6, e o desconto soma horas faltadas e DSRs perdidos.
- Régua disciplinar: 4 ou mais faltas, ou 2 ou mais perdas consecutivas de DSR, dá suspensão; 2 ou 3 faltas dá advertência escrita; 1 falta dá alinhamento em 1-on-1; nenhuma falta, sem ação. O `CASE` avalia a condição mais grave primeiro.

## Reverse ETL

A planilha dos gestores tem quatro colunas calculadas e três preenchidas à mão. O script escreve apenas nas calculadas (`Total_Faltas_Injustificadas`, `Total_DSR_Perdido`, `Acao_Disciplinar_Recomendada` e `Data_Ultimo_Processamento`). `Data_Conversa_1on1`, `Advertencia_Aplicada_SN`, `Observacoes_Gestor` e as colunas de identificação não são lidas para escrita em nenhum momento.

O que o script faz:

- localiza cada linha pelo `ID_Colaborador`, não pela posição, então ordenar ou filtrar a planilha não desloca nada;
- grava célula a célula, só onde o valor mudou, e nunca reescreve a aba inteira;
- cria uma aba `backup_AAAAMMDD_HHMMSS` antes de escrever;
- lê a planilha de novo depois da escrita e falha se alguma célula fora das colunas calculadas tiver mudado;
- não apaga nada de quem está na planilha e não aparece no mart. Quem está no mart e não está na planilha só é incluído com `--append-missing`;
- tem `--dry-run`, que mostra o que mudaria sem escrever.

As abas de backup que ficaram na planilha entregue guardam o estado anterior, para comparar com a aba principal.

## Painel

Três páginas em layout livre 1280 x 720, com fundo desenhado por script: visão executiva, padrão de emenda de fim de semana e ações por gestor. Campos calculados, decisões de desenho e valores de conferência estão em [docs/dashboard.md](docs/dashboard.md).

## Dados com problema

Os arquivos têm ruídos que mudam resultado: um ID duplicado com duas pessoas diferentes, salário em seis formatos, escala ausente, batidas depois do desligamento, horas negativas, flag de DSR inconsistente e homônimos entre desligados e ativos. A tabela completa, com como cada caso foi tratado e o que eu confirmaria com o RH, está em [docs/premissas_e_ruidos.md](docs/premissas_e_ruidos.md). Os mesmos casos ficam registrados na tabela `dq_issues` do BigQuery.

## Como conferi os resultados

- `tests/reference_check.py` refaz o cálculo inteiro em pandas, de forma independente do SQL, e gera um gabarito por colaborador (`docs/gabarito_referencia.csv`, que não vai para o repositório por ter dado individual). Os totais do BigQuery batem com ele.
- `tests/test_reverse_etl.py` tem 6 testes sobre as regras de escrita na planilha: só colunas calculadas, só quando muda, localização por chave, linha sem correspondência intacta e detecção de sobrescrita.
- Na planilha, comparei as colunas dos gestores antes e depois da execução.

## Limitações e o que mudaria em produção

- A carga é `WRITE_TRUNCATE`, porque o extrato é fixo. Em produção, colaboradores seria snapshot diário completo, escalas carga eventual e ponto incremental com `MERGE`.
- A execução é manual. Em produção, um job agendado (Cloud Scheduler com Cloud Run Job, ou Airflow) rodaria as três etapas, com a planilha dos gestores atualizada antes de segunda-feira.
- Se o projeto estiver no BigQuery Sandbox, as tabelas expiram em 60 dias e o painel deixa de mostrar dados depois disso. O token OAuth de um app em modo de teste também expira em cerca de 7 dias.
- O painel usa as credenciais do proprietário para que a banca consiga abrir sem acesso ao BigQuery.
- O custo total é subestimado enquanto houver colaborador sem salário válido na base.
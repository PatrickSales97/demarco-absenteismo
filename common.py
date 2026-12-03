"""Configuração e utilitários compartilhados pelos scripts do pipeline."""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # permite importar as funções puras sem dependências instaladas
    load_dotenv = None

ROOT = Path(__file__).resolve().parent
if load_dotenv:
    load_dotenv(ROOT / ".env")

RAW_DIR = ROOT / "data" / "raw"
QUALITY_DIR = ROOT / "data" / "quality_reports"
SQL_DIR = ROOT / "sql"

GCP_PROJECT = os.getenv("GCP_PROJECT", "")
BQ_DATASET = os.getenv("BQ_DATASET", "absenteismo")
BQ_LOCATION = os.getenv("BQ_LOCATION", "US")
CREDENTIALS = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")      # opcional: chave JSON de service account
OAUTH_CLIENT_FILE = os.getenv("OAUTH_CLIENT_FILE", "")              # alternativa: OAuth client (app para computador)
TOKEN_FILE = ROOT / "credentials" / "token.json"                    # token do login, gerado automaticamente
SCOPES = [
    "https://www.googleapis.com/auth/bigquery",
    "https://www.googleapis.com/auth/spreadsheets",
]

SHEET_ID = os.getenv("SHEET_ID", "")
SHEET_TAB = os.getenv("SHEET_TAB", "Ações Disciplinares")
SHEET_HEADER_ROW = int(os.getenv("SHEET_HEADER_ROW", "1"))

# --- Reverse ETL: contrato entre o mart e a planilha dos gestores ---------------------
MART_TABLE = os.getenv("MART_TABLE", "mart_acao_disciplinar")
SHEET_KEY_COLUMN = "ID_Colaborador"          # chave para localizar a linha (nunca a posição)
MART_KEY_COLUMN = "id_colaborador"
# Colunas da planilha que o PIPELINE escreve  ->  coluna correspondente no mart.
# QUALQUER outra coluna (ex.: Data_Conversa_1on1, Advertencia_Aplicada_SN, Observacoes_Gestor) é dos gestores e nunca é tocada.
SHEET_WRITE_COLUMNS = {
    "Total_Faltas_Injustificadas": "total_faltas_injustificadas",
    "Total_DSR_Perdido": "total_dsr_perdido",
    "Acao_Disciplinar_Recomendada": "acao_disciplinar_recomendada",
    "Data_Ultimo_Processamento": "data_ultimo_processamento",
}
# Só usadas para preencher linhas NOVAS (opção --append-missing); linhas existentes nunca são alteradas nestas colunas.
SHEET_ID_COLUMNS = {"Nome": "nome", "Departamento": "departamento", "Gestor": "id_gestor"}

# prefixo do arquivo em data/raw  ->  nome da tabela na camada raw
RAW_SOURCES = {
    "base_colaboradores": "raw_colaboradores",
    "escalas": "raw_escalas",
    "espelho_ponto_marcaoes": "raw_ponto",
}


def normalize_name(text: str) -> str:
    """'Acao Disciplinar (Rec.)' -> 'acao_disciplinar_rec'. Usado em colunas e comparações."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    text = re.sub(r"[^0-9a-zA-Z]+", "_", text).strip("_").lower()
    if not text:
        return "col"
    return f"c_{text}" if text[0].isdigit() else text


def require(**values: str) -> None:
    missing = [k for k, v in values.items() if not v]
    if missing:
        raise SystemExit(f"Configuração ausente no .env: {', '.join(missing)} (veja .env.example)")


def get_credentials():
    """Credenciais do Google, na ordem:
    1) service account (se GOOGLE_APPLICATION_CREDENTIALS apontar para uma chave JSON);
    2) login do próprio usuário via OAuth (OAUTH_CLIENT_FILE) - abre o navegador na 1ª vez e guarda o token;
    3) Application Default Credentials (gcloud auth application-default login).
    """
    if CREDENTIALS:
        from google.oauth2 import service_account

        return service_account.Credentials.from_service_account_file(CREDENTIALS, scopes=SCOPES)
    if OAUTH_CLIENT_FILE:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow

        creds = None
        if TOKEN_FILE.exists():
            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                creds = InstalledAppFlow.from_client_secrets_file(OAUTH_CLIENT_FILE, SCOPES).run_local_server(port=0)
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        return creds
    import google.auth

    creds, _ = google.auth.default(scopes=SCOPES)
    return creds


def bq_client():
    from google.cloud import bigquery

    require(GCP_PROJECT=GCP_PROJECT)
    return bigquery.Client(project=GCP_PROJECT, credentials=get_credentials(), location=BQ_LOCATION)


def sheets_client():
    import gspread

    return gspread.authorize(get_credentials())

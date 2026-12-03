"""Etapa 1 - Ingestão: lê os arquivos brutos e carrega na camada RAW do BigQuery.

Princípios:
  * RAW é fiel à origem: todas as colunas entram como STRING (nada de tipagem aqui,
    a limpeza e a tipagem acontecem em SQL, na camada staging).
  * Cada linha ganha metadados de rastreabilidade (_source_file, _loaded_at, _row_number).
  * Gera um relatório rápido de qualidade em data/quality_reports/ (nulos, duplicatas).
  * Carga idempotente (WRITE_TRUNCATE): rodar duas vezes dá o mesmo resultado.
    Em produção, ponto seria incremental com MERGE (ver README).

Uso:  python 01_ingest_bigquery.py
"""
from __future__ import annotations

import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import common


def find_source(prefix: str) -> Path:
    candidates = sorted(
        (p for p in common.RAW_DIR.iterdir()
         if p.name.lower().startswith(prefix.lower()) and p.suffix.lower() in {".csv", ".xlsx", ".xls"}),
        key=lambda p: (p.suffix.lower() != ".csv", p.name),
    )
    if not candidates:
        raise SystemExit(f"Arquivo '{prefix}*' não encontrado em {common.RAW_DIR}")
    if len(candidates) > 1:
        print(f"[aviso] {len(candidates)} arquivos para '{prefix}' ({', '.join(c.name for c in candidates)}); usando {candidates[0].name}")
    return candidates[0]


def read_any(path: Path) -> pd.DataFrame:
    """Lê tudo como texto. keep_default_na=False preserva o literal 'NULL' (tratado em SQL); só vazio vira nulo."""
    kw = dict(dtype=str, keep_default_na=False, na_values=[""])
    if path.suffix.lower() in {".xlsx", ".xls"}:
        return pd.read_excel(path, sheet_name=0, **kw)
    for enc in ("utf-8-sig", "latin-1"):
        try:
            with open(path, encoding=enc) as fh:
                head = fh.readline()
            sep = ";" if head.count(";") > head.count(",") else ","
            return pd.read_csv(path, sep=sep, encoding=enc, **kw)
        except UnicodeDecodeError:
            continue
    raise SystemExit(f"Não consegui decodificar {path.name}")


def fix_mojibake(value):
    """Repara texto 'duplamente codificado' (ex.: 'SÃ¡b' -> 'Sáb') e normaliza para Unicode NFC.
    Só mexe em textos que contenham os marcadores típicos (Ã, Â); o resto passa intacto."""
    if not isinstance(value, str):
        return value
    if "Ã" in value or "Â" in value:
        for enc in ("cp1252", "latin-1"):
            try:
                value = value.encode(enc).decode("utf-8")
                break
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
    return unicodedata.normalize("NFC", value)


def repair_text(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Aplica fix_mojibake a cabeçalhos e células; devolve o df e quantas células foram alteradas."""
    df = df.copy()
    df.columns = [fix_mojibake(c) for c in df.columns]
    changed = 0
    for col in df.columns:
        fixed = df[col].map(fix_mojibake)
        changed += int((fixed != df[col]).fillna(False).sum())
        df[col] = fixed
    return df, changed


def sanitize_columns(df: pd.DataFrame) -> pd.DataFrame:
    seen: dict[str, int] = {}
    new_cols = []
    for col in df.columns:
        name = common.normalize_name(col)
        seen[name] = seen.get(name, 0) + 1
        new_cols.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    df = df.copy()
    df.columns = new_cols
    return df


def profile(df: pd.DataFrame, name: str) -> str:
    lines = [f"# Perfil de {name}", f"linhas: {len(df)}", f"linhas 100% duplicadas: {int(df.duplicated().sum())}", ""]
    lines.append(f"{'coluna':40} {'nulos':>8} {'distintos':>10}")
    for col in df.columns:
        lines.append(f"{col:40} {int(df[col].isna().sum()):>8} {df[col].nunique(dropna=True):>10}")
    return "\n".join(lines)


def load_raw(client, df: pd.DataFrame, table: str, source_name: str) -> None:
    from google.cloud import bigquery

    df = df.astype(object).where(df.notna(), None)
    df["_source_file"] = source_name
    df["_loaded_at"] = datetime.now(timezone.utc)
    df["_row_number"] = range(1, len(df) + 1)

    schema = [bigquery.SchemaField(c, "STRING") for c in df.columns if not c.startswith("_")]
    schema += [
        bigquery.SchemaField("_source_file", "STRING"),
        bigquery.SchemaField("_loaded_at", "TIMESTAMP"),
        bigquery.SchemaField("_row_number", "INT64"),
    ]
    table_id = f"{common.GCP_PROJECT}.{common.BQ_DATASET}.{table}"
    job = client.load_table_from_dataframe(
        df,
        table_id,
        job_config=bigquery.LoadJobConfig(schema=schema, write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE),
    )
    job.result()
    print(f"[ok] {table_id}: {len(df)} linhas")


def main() -> None:
    from google.cloud import bigquery

    client = common.bq_client()
    dataset = bigquery.Dataset(f"{common.GCP_PROJECT}.{common.BQ_DATASET}")
    dataset.location = common.BQ_LOCATION
    client.create_dataset(dataset, exists_ok=True)

    common.QUALITY_DIR.mkdir(parents=True, exist_ok=True)
    for prefix, table in common.RAW_SOURCES.items():
        path = find_source(prefix)
        df, reparadas = repair_text(read_any(path))
        if reparadas:
            print(f"[aviso] {path.name}: {reparadas} células com acentuação corrompida foram reparadas")
        df = sanitize_columns(df)
        (common.QUALITY_DIR / f"{table}_perfil.txt").write_text(profile(df, table), encoding="utf-8")
        load_raw(client, df, table, path.name)


if __name__ == "__main__":
    main()

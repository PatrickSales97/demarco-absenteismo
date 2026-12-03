"""Etapa 2 - Transformação: executa os arquivos .sql de /sql em ordem numérica.

Os .sql usam os placeholders {{project}} e {{dataset}}, substituídos aqui.
Cada arquivo pode ter vários comandos (BigQuery scripting).

Uso:
  python 02_run_sql.py              # roda tudo
  python 02_run_sql.py --only 03    # roda só o(s) arquivo(s) que começam com 03
  python 02_run_sql.py --dry-run    # só imprime o SQL renderizado
"""
from __future__ import annotations

import argparse
import time

import common


def render(sql: str) -> str:
    return sql.replace("{{project}}", common.GCP_PROJECT).replace("{{dataset}}", common.BQ_DATASET)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="prefixo numérico do arquivo, ex.: 02")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    files = sorted(common.SQL_DIR.glob("*.sql"))
    if args.only:
        files = [f for f in files if f.name.startswith(args.only)]
    if not files:
        raise SystemExit("Nenhum arquivo .sql encontrado para executar.")

    client = None if args.dry_run else common.bq_client()
    for f in files:
        sql = render(f.read_text(encoding="utf-8"))
        if args.dry_run:
            print(f"-- ===== {f.name} =====\n{sql}\n")
            continue
        start = time.time()
        client.query(sql).result()
        print(f"[ok] {f.name} ({time.time() - start:.1f}s)")


if __name__ == "__main__":
    main()

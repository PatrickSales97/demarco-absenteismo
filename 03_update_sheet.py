"""Etapa 3 - Reverse ETL: grava o resultado do pipeline na planilha dos gestores.

GARANTIA CENTRAL: o histórico manual dos gestores nunca é perdido ou sobrescrito.
  1. Só as colunas calculadas (common.SHEET_WRITE_COLUMNS) são escritas, célula a célula e
     apenas onde o valor mudou. A aba nunca é reescrita inteira.
     Colunas dos gestores (Data_Conversa_1on1, Advertencia_Aplicada_SN, Observacoes_Gestor)
     e de identificação (ID, Nome, Departamento, Gestor) NUNCA são tocadas.
  2. As linhas são localizadas pela CHAVE (ID_Colaborador), não pela posição: reordenar ou
     filtrar a planilha não desloca nada.
  3. Antes de escrever, é criada uma aba de backup (backup_AAAAMMDD_HHMMSS).
  4. Depois de escrever, a planilha é relida e comparada: se qualquer célula fora das colunas
     calculadas diferir do estado anterior, o script acusa erro.
  5. Linha da planilha sem correspondência no mart NÃO tem células apagadas.

Uso:
  python 03_update_sheet.py --dry-run          # mostra o que mudaria, sem escrever
  python 03_update_sheet.py                    # aplica
  python 03_update_sheet.py --append-missing   # também acrescenta colaboradores novos no fim
  python 03_update_sheet.py --no-backup        # não cria aba de backup
"""
from __future__ import annotations

import argparse
import re
from datetime import datetime

import common


# ----------------------------- funções puras (testáveis) -----------------------------
def norm_key(value) -> str:
    """Normaliza a chave só para COMPARAR (a planilha não é alterada): 'emp_001', ' EMP_001 ' casam."""
    s = str(value).strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    return s.upper()


def fmt(value):
    """Valor Python -> valor a gravar (inteiros como número, datas em ISO, None em vazio)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return str(value)  # datetime.date -> 'AAAA-MM-DD'


def pad(rows: list[list[str]]) -> list[list[str]]:
    width = max((len(r) for r in rows), default=0)
    return [list(r) + [""] * (width - len(r)) for r in rows]


def find_col(header: list[str], wanted: str) -> int:
    target = common.normalize_name(wanted)
    for i, h in enumerate(header):
        if common.normalize_name(h) == target:
            return i
    raise SystemExit(f"Coluna '{wanted}' não encontrada na planilha. Cabeçalhos: {header}")


def plan_changes(rows, header_row: int, key_col: int, target_cols: dict[str, int], mapping: dict[str, dict]):
    """Planeja as escritas.

    mapping[chave_normalizada] = {"write": {coluna_da_planilha: valor}, ...}
    Devolve (mudanças, chaves_da_planilha_sem_mart, chaves_do_mart_fora_da_planilha), onde
    mudanças = lista de (linha_1_based, coluna_0_based, novo_valor) SOMENTE nas colunas-alvo.
    """
    changes, not_in_mart, seen = [], [], set()
    for idx in range(header_row, len(rows)):  # header_row é 1-based => primeira linha de dados
        raw_key = rows[idx][key_col]
        if not str(raw_key).strip():
            continue
        k = norm_key(raw_key)
        seen.add(k)
        rec = mapping.get(k)
        if rec is None:
            not_in_mart.append(raw_key)
            continue
        for col_name, col_idx in target_cols.items():
            new = fmt(rec["write"][col_name])
            if rows[idx][col_idx] != str(new):
                changes.append((idx + 1, col_idx, new))
    missing_in_sheet = [k for k in mapping if k not in seen]
    return changes, not_in_mart, missing_in_sheet


def untouched_equal(before, after, target_cols: set[int]) -> list[tuple[int, int]]:
    """Células (linha, coluna) 1-based FORA das colunas-alvo que diferem entre before e after."""
    diffs = []
    after = pad(after)
    for r, row in enumerate(before):
        for c, val in enumerate(row):
            if c in target_cols:
                continue
            other = after[r][c] if r < len(after) and c < len(after[r]) else ""
            if val != other:
                diffs.append((r + 1, c + 1))
    return diffs


# ----------------------------------- I/O -----------------------------------
def load_mapping() -> dict[str, dict]:
    client = common.bq_client()
    cols = {common.MART_KEY_COLUMN, *common.SHEET_WRITE_COLUMNS.values(), *common.SHEET_ID_COLUMNS.values()}
    sql = f"SELECT {', '.join(sorted(cols))} FROM `{common.GCP_PROJECT}.{common.BQ_DATASET}.{common.MART_TABLE}`"
    mapping: dict[str, dict] = {}
    for row in client.query(sql).result():
        k = norm_key(row[common.MART_KEY_COLUMN])
        if k in mapping:
            raise SystemExit(f"Chave duplicada no mart: {row[common.MART_KEY_COLUMN]}")
        mapping[k] = {
            "key_raw": row[common.MART_KEY_COLUMN],
            "write": {sheet_col: row[mart_col] for sheet_col, mart_col in common.SHEET_WRITE_COLUMNS.items()},
            "ids": {sheet_col: row[mart_col] for sheet_col, mart_col in common.SHEET_ID_COLUMNS.items()},
        }
    return mapping


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--append-missing", action="store_true")
    parser.add_argument("--no-backup", action="store_true")
    args = parser.parse_args()

    common.require(SHEET_ID=common.SHEET_ID, SHEET_TAB=common.SHEET_TAB)
    mapping = load_mapping()
    print(f"[info] {len(mapping)} colaboradores no mart")

    sh = common.sheets_client().open_by_key(common.SHEET_ID)
    ws = sh.worksheet(common.SHEET_TAB)
    before = pad(ws.get_all_values())
    header = before[common.SHEET_HEADER_ROW - 1]
    key_col = find_col(header, common.SHEET_KEY_COLUMN)
    target_cols = {name: find_col(header, name) for name in common.SHEET_WRITE_COLUMNS}

    changes, not_in_mart, missing_in_sheet = plan_changes(before, common.SHEET_HEADER_ROW, key_col, target_cols, mapping)
    print(f"[info] {len(changes)} células a atualizar | {len(not_in_mart)} linhas da planilha sem correspondência "
          f"(mantidas intactas) | {len(missing_in_sheet)} colaboradores do mart fora da planilha")
    for key in not_in_mart[:10]:
        print(f"  [sem mart] {key}")
    for key in missing_in_sheet[:10]:
        print(f"  [fora da planilha] {key}")

    if args.dry_run:
        for row, col, new in changes[:25]:
            print(f"  [dry-run] linha {row}, {header[col]}: {before[row - 1][col]!r} -> {new!r}")
        return

    if not args.no_backup:
        name = f"backup_{datetime.now():%Y%m%d_%H%M%S}"
        sh.duplicate_sheet(ws.id, new_sheet_name=name)
        print(f"[ok] backup criado na aba '{name}'")

    from gspread.utils import rowcol_to_a1

    payload = [{"range": rowcol_to_a1(r, c + 1), "values": [[v]]} for r, c, v in changes]
    for i in range(0, len(payload), 400):
        ws.batch_update(payload[i:i + 400], value_input_option="RAW")

    if args.append_missing and missing_in_sheet:
        id_cols = {name: find_col(header, name) for name in common.SHEET_ID_COLUMNS}
        new_rows = []
        for k in missing_in_sheet:
            row = [""] * len(header)
            row[key_col] = mapping[k]["key_raw"]
            for name, idx in id_cols.items():
                row[idx] = fmt(mapping[k]["ids"][name])
            for name, idx in target_cols.items():
                row[idx] = fmt(mapping[k]["write"][name])
            new_rows.append(row)
        ws.append_rows(new_rows, value_input_option="RAW")
        print(f"[ok] {len(new_rows)} colaboradores novos adicionados ao final")

    # Verificação pós-escrita: nada fora das colunas calculadas pode ter mudado.
    after = ws.get_all_values()
    diffs = untouched_equal(before, after, set(target_cols.values()))
    if diffs:
        raise SystemExit(f"FALHA DE INTEGRIDADE: {len(diffs)} células fora das colunas calculadas mudaram: {diffs[:10]}. "
                         f"Restaure a partir da aba de backup.")
    print("[ok] verificação de integridade passou: histórico manual intacto")


if __name__ == "__main__":
    main()

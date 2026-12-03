"""Testes das regras do Reverse ETL (sem acesso a Google). Rodar: python tests/test_reverse_etl.py"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("update_sheet", ROOT / "03_update_sheet.py")
us = importlib.util.module_from_spec(spec)
spec.loader.exec_module(us)

HEADER = ["ID_Colaborador", "Nome", "Departamento", "Gestor", "Total_Faltas_Injustificadas", "Total_DSR_Perdido",
          "Acao_Disciplinar_Recomendada", "Data_Ultimo_Processamento", "Data_Conversa_1on1",
          "Advertencia_Aplicada_SN", "Observacoes_Gestor"]
ROWS = [
    HEADER,
    ["EMP_002", "Rafael", "Operações", "EMP_008", "", "", "", "", "2025-06-10", "S", "Reincidente — terceira advertência"],
    ["EMP_003", "Rodrigo", "Operações", "EMP_008", "1", "1", "Alinhamento em 1-on-1", "2026-11-01", "2025-06-18", "N", "Justificou com atestado"],
    ["EMP_004", "Roberta", "Operações", "EMP_008", "", "", "", "", "", "", ""],
    ["EMP_099", "Diego", "TI", "", "7", "", "valor antigo", "", "", "", "histórico precioso"],  # sem correspondência no mart
]
TARGETS = {n: HEADER.index(n) for n in us.common.SHEET_WRITE_COLUMNS}


def rec(faltas, dsr, acao, dt="2026-12-02"):
    return {"write": {"Total_Faltas_Injustificadas": faltas, "Total_DSR_Perdido": dsr,
                      "Acao_Disciplinar_Recomendada": acao, "Data_Ultimo_Processamento": dt}}


MAPPING = {
    "EMP_002": rec(4, 4, "Suspensão Disciplinar (1 a 3 dias)"),
    "EMP_003": rec(1, 1, "Alinhamento em 1-on-1"),
    "EMP_004": rec(0, 0, "Sem ação requerida"),
    "EMP_777": rec(0, 0, "Sem ação requerida"),
}


def test_norm_key():
    assert us.norm_key(" emp_001 ") == "EMP_001"


def test_fmt():
    assert us.fmt(4) == 4 and us.fmt(None) == "" and us.fmt(3.0) == 3


def test_only_target_columns_and_only_when_changed():
    changes, not_in_mart, missing = us.plan_changes(ROWS, 1, 0, TARGETS, MAPPING)
    assert {c for _, c, _ in changes} <= set(TARGETS.values())          # nunca fora das colunas calculadas
    assert (3, TARGETS["Acao_Disciplinar_Recomendada"], "Alinhamento em 1-on-1") not in changes  # EMP_003: ação já igual
    assert (3, TARGETS["Data_Ultimo_Processamento"], "2026-12-02") in changes                      # data mudou
    assert not_in_mart == ["EMP_099"] and missing == ["EMP_777"]


def test_manual_columns_survive():
    changes, _, _ = us.plan_changes(ROWS, 1, 0, TARGETS, MAPPING)
    after = [r[:] for r in ROWS]
    for row, col, val in changes:
        after[row - 1][col] = str(val)
    assert us.untouched_equal(ROWS, after, set(TARGETS.values())) == []
    assert after[1][HEADER.index("Observacoes_Gestor")] == "Reincidente — terceira advertência"
    assert after[4][4] == "7" and after[4][6] == "valor antigo"          # linha sem mart: células intactas


def test_integrity_check_detects_overwrite():
    after = [r[:] for r in ROWS]
    after[1][HEADER.index("Observacoes_Gestor")] = "sobrescrito!"
    assert us.untouched_equal(ROWS, after, set(TARGETS.values())) == [(2, HEADER.index("Observacoes_Gestor") + 1)]


def test_rows_found_by_key_not_position():
    shuffled = [HEADER, ROWS[3], ROWS[1], ROWS[2], ROWS[4]]
    a, _, _ = us.plan_changes(shuffled, 1, 0, TARGETS, MAPPING)
    assert (2, TARGETS["Total_Faltas_Injustificadas"], 0) in a            # EMP_004 agora na linha 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

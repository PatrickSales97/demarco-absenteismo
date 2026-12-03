"""Implementação INDEPENDENTE em pandas das mesmas regras do SQL (validação cruzada).

Uso: python tests/reference_check.py
Gera docs/gabarito_referencia.csv; depois compare com mart_colaborador_resumo no BigQuery
(faltas, DSR, desconto e ação devem ser idênticos). Serve como teste de regressão das regras.
"""
import re, pandas as pd, numpy as np
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RAW=ROOT/"data"/"raw"

def _find(prefix):
    c=sorted((p for p in RAW.iterdir() if p.name.lower().startswith(prefix) and p.suffix.lower() in {".csv",".xlsx"}),
             key=lambda p:(p.suffix.lower()!=".csv",p.name))
    if not c: raise SystemExit(f"{prefix}* não encontrado em {RAW}")
    return c[0]
TOL=0.17  # ~10 min (CLT art. 58 §1), arredondado em 2 casas como vem no ponto

def parse_salary(s):
    s=str(s).strip()
    if s.upper() in ("NULL","","A COMBINAR"): return np.nan
    s=re.sub(r"[Rr]\$","",s).strip()
    if "," in s: s=s.replace(".","").replace(",",".")
    elif re.fullmatch(r"\d+\.\d{3}",s): s=s.replace(".","")
    try: return float(s)
    except: return np.nan

def run(negativo_conta_falta=False, verbose=True):
    c=pd.read_csv(_find("base_colaboradores"),dtype=str,keep_default_na=False)
    esc=pd.read_csv(_find("escalas"))
    p=pd.read_csv(_find("espelho_ponto_marcaoes"),keep_default_na=False)
    c["_ord"]=range(len(c))
    c=c.sort_values("_ord").drop_duplicates("id_colaborador",keep="first")      # EMP_019: mantém 1ª ocorrência
    c["salario"]=c.salario_mensal.map(parse_salary)
    c["desl"]=pd.to_datetime(c.data_desligamento.replace("NULL",None),errors="coerce")
    esc_in={"EMP_016":"ESC_44H","EMP_023":"ESC_36H_NOT"}                        # inferido pelo ponto/departamento
    c["id_escala"]=c.apply(lambda r: esc_in.get(r.id_colaborador,r.id_escala) if r.id_escala=="NULL" else r.id_escala,axis=1)
    c=c.merge(esc[["id_escala","divisor_folha"]],on="id_escala",how="left")
    jorn={"ESC_44H":44,"ESC_40H":40,"ESC_36H_NOT":36}
    c["jornada_sem"]=c.id_escala.map(jorn)
    # ponto
    p["d"]=pd.to_datetime(p.data_registro)
    p=p.sort_values("horas_trabalhadas",ascending=False).drop_duplicates(["id_colaborador","d"],keep="first")  # dup: maior horas
    p=p.merge(c[["id_colaborador","desl","id_escala"]],on="id_colaborador",how="inner")
    p=p[p.desl.isna()|(p.d<=p.desl)]                                           # remove pós-desligamento
    p["invalido"]=p.horas_trabalhadas<0
    p["abono"]=p.codigo_abono!=""
    wd=(p.jornada_esperada_horas>0)
    p["falta_dia"]=wd&(p.horas_trabalhadas==0)&~p.abono
    if negativo_conta_falta: p.loc[wd&p.invalido&~p.abono,"falta_dia"]=True
    p["falta_abonada"]=wd&(p.horas_trabalhadas<=0)&p.abono
    short=(wd&(p.horas_trabalhadas>0)&~p.abono)*(p.jornada_esperada_horas-p.horas_trabalhadas)
    p["h_parcial"]=short.where(short>TOL,0.0)
    p["h_falt"]=np.where(p.falta_dia,p.jornada_esperada_horas,0.0)+p.h_parcial
    # semana por escala (44/40: seg-dom ; 36 noturno: ter-seg)
    start=np.where(p.id_escala=="ESC_36H_NOT",1,0)   # weekday(): seg=0, ter=1
    p["semana"]=p.d-pd.to_timedelta((p.d.dt.weekday-start)%7,unit="D")
    sem=p.groupby(["id_colaborador","semana"]).falta_dia.any().reset_index(name="dsr_perdido")
    dsr=sem.groupby("id_colaborador").dsr_perdido.sum()
    def maxrun(g):
        g=g[g.dsr_perdido].semana.sort_values().tolist(); best=cur=0; prev=None
        for s in g:
            cur=cur+1 if prev is not None and (s-prev).days==7 else 1; best=max(best,cur); prev=s
        return best
    cons=sem.groupby("id_colaborador").apply(maxrun)
    ag=p.groupby("id_colaborador").agg(faltas=("falta_dia","sum"),abonadas=("falta_abonada","sum"),h_falt=("h_falt","sum"))
    r=c[c.desl.isna()].set_index("id_colaborador")[["nome","departamento","id_gestor","salario","divisor_folha","jornada_sem"]].join(ag).join(dsr.rename("dsr")).join(cons.rename("cons"))
    r[["faltas","abonadas","h_falt","dsr","cons"]]=r[["faltas","abonadas","h_falt","dsr","cons"]].fillna(0)
    r["vh"]=r.salario/r.divisor_folha; r["vd"]=r.vh*(r.jornada_sem/6)
    r["desconto"]=r.h_falt*r.vh+r.dsr*r.vd
    def acao(x):
        if x.faltas>=4 or x.cons>=2: return "Suspensão Disciplinar (1 a 3 dias)"
        if x.faltas>=2: return "Advertência Escrita"
        if x.faltas==1: return "Alinhamento em 1-on-1"
        return "Sem ação requerida"
    r["acao"]=r.apply(acao,axis=1)
    return r,p

if __name__=="__main__":
    pd.set_option("display.width",250,"display.max_columns",50,"display.max_rows",100)
    r,p=run()
    out=r.reset_index()[["id_colaborador","nome","departamento","faltas","abonadas","dsr","cons","h_falt","salario","desconto","acao"]].round(2)
    (ROOT/"docs").mkdir(exist_ok=True)
    out.to_csv(ROOT/"docs"/"gabarito_referencia.csv",index=False,encoding="utf-8-sig")
    print(out.to_string(index=False))
    print("\nAções:",r.acao.value_counts().to_dict())
    print("Faltas injustificadas:",int(r.faltas.sum())," | desconto total (só quem tem salário):",round(r.desconto.sum(),2)," | sem salário:",int(r.salario.isna().sum()))
    f=p[p.falta_dia]; print("Faltas por dia da semana:",f.d.dt.day_name().value_counts().to_dict())

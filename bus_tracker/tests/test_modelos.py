"""Previsto x real, treino e a regra para um modelo entrar em uso."""

import json
import math
import os
import random
import shutil
import subprocess
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.base import clima
from app.rede import modelos, previsoes

TZ = ZoneInfo("America/Bahia")
T0 = datetime(2026, 12, 1, 12, tzinfo=TZ)
BASE = lambda a, b: ((b - a) / 5.0, True)       # noqa: E731


@pytest.fixture(autouse=True)
def limpo(monkeypatch, tmp_path):
    previsoes.limpar()
    modelos.limpar()
    monkeypatch.setattr(previsoes, "ARQ", str(tmp_path / "previsoes.jsonl"))
    monkeypatch.setattr(modelos, "ARQ", str(tmp_path / "modelos.json"))
    monkeypatch.setattr(modelos, "ARQ_ESTADO", str(tmp_path / "estado.json"))
    monkeypatch.setattr(modelos, "DIR_DADOS", str(tmp_path))
    monkeypatch.setattr(previsoes, "DIR_DADOS", str(tmp_path))


def andar(vid, pares):
    """[(segundos, metros)]"""
    for seg, s in pares:
        dt = T0 + timedelta(seconds=seg)
        previsoes.registrar(vid, "1|7", s, 12000, dt.timestamp(), dt, BASE, 20)


def test_grava_o_previsto_com_a_hora_em_que_passou(monkeypatch):
    monkeypatch.setattr(previsoes.time, "time", lambda: T0.timestamp() + 600)      # as notas valem 30 dias
    andar("a", [(t, 500 + 10 * t) for t in range(0, 151, 30)])     # 10 m/s, o dobro do previsto
    (n,) = previsoes.notas()                # só o alvo de 1 km já passou
    assert n[7] == 1000 and n[4] == 200 and n[3] == pytest.approx(100, abs=.2)
    previsoes.carregar()                    # e volta do disco
    assert previsoes.notas() == [n] and previsoes.resumo()["viagens"] == 1


def test_posicao_congelada_ou_salto_nao_vira_medida():
    parado = [(t, 500) for t in range(0, 600, 30)]
    andar("congelou", parado + [(600, 1240), (630, 1700)])
    assert len(previsoes.notas()) == 1      # andou menos de 750 m: a hora ainda é boa
    previsoes.limpar()
    andar("longe", parado + [(700, 1600)])
    andar("voltou", [(0, 5000), (30, 5200), (60, 1000), (90, 1300)])
    assert previsoes.notas() == []


def test_sem_modelo_a_previsao_nao_muda():
    andar("a", [(0, 500), (30, 700)])
    assert previsoes.corrigir("a", 700, 5000, 860, True) == 860


def notas(fator_arvore, fator_rede, dias=6, viagens=20, seed=1):
    r, saida = random.Random(seed), []
    for d in range(dias):
        for v in range(viagens):
            ritmo = r.gauss(1, .2)
            ts = (T0 + timedelta(days=d, minutes=v)).timestamp()
            for m in (1000, 2500):
                real = m / 5 * ritmo * 1.3
                saida.append((ts, f"{d}-{v}", "1|7", real, m / 5, m / 5 * fator_arvore(r), m / 5 * fator_rede(r), m))
    return saida


def avaliar(n, dias=6):
    modelos._modelo = {"x": 1, "relatorio": None}
    return modelos.avaliar(n, (T0 + timedelta(days=dias)).timestamp(), TZ)


def test_so_entra_em_uso_se_for_melhor_com_certeza():
    p = avaliar(notas(lambda r: 1.0, lambda r: r.gauss(1, .02)))["linhas"]["1"]       # iguais à conta atual
    assert not p["arvore"]["aprovado"] and not p["rede"]["aprovado"] and modelos.usos() == {}
    avaliar(notas(lambda r: 1.3, lambda r: 1.15, dias=3), 3)          # melhor, mas com poucos dias
    assert modelos.usos() == {}
    p = avaliar(notas(lambda r: 1.3, lambda r: 1.15))["linhas"]["1"]
    assert p["arvore"]["aprovado"] and p["arvore"]["ganho_min"][0] > 0
    assert modelos.em_uso("1|7") == modelos.em_uso("1|8") == "arvore" and modelos.em_uso("2|9") is None
    avaliar(notas(lambda r: .8, lambda r: .8))                        # piorou: volta sozinho
    assert modelos.usos() == {}
    assert [h["para"] for h in modelos._estado["historico"]] == ["arvore", None]


def da_linha(sigla, ns):
    return [(x[0], sigla + x[1], sigla + "|7", *x[3:]) for x in ns]


def test_cada_linha_aprova_sozinha():
    bom, ruim = (lambda r: 1.3), (lambda r: .8)
    n = da_linha("59", notas(bom, ruim)) + da_linha("85", notas(ruim, bom, seed=2)) \
        + da_linha("3", notas(bom, bom, viagens=5, seed=3))           # melhor, mas só 30 viagens
    p = avaliar(n)
    assert modelos.usos() == {"59": "arvore", "85": "rede"}
    assert p["linhas"]["3"]["rede"]["viagens"] == 30 and p["geral"]["rede"]["viagens"] == 270
    # piora só na 59: a 85 continua
    avaliar(da_linha("59", notas(ruim, ruim)) + da_linha("85", notas(ruim, bom, seed=2)))
    assert modelos.usos() == {"85": "rede"}
    t = modelos.tela(lambda: n, {"dias": 9, "viagens": 9, "comparacoes": 9}, T0.timestamp(), TZ, lambda s: "0" + s)
    assert [x["linha"] for x in t["linhas"]] == ["03", "059", "085"] and t["historico"][0]["linha"] == "059"
    assert any("linha 59 agora usa a conta atual" in x for x, _ in modelos.recados())


def test_a_correcao_so_vale_na_linha_aprovada(monkeypatch):
    modelos._modelo, modelos._estado["uso"] = {"x": 1}, {"1": "rede"}
    monkeypatch.setattr(modelos, "prever", lambda k, x: {"arvore": 9, "rede": 2})
    andar("a", [(0, 500), (30, 700)])
    assert previsoes.corrigir("a", 700, 5000, 860, True) == 1720
    modelos._estado["uso"] = {"2": "rede"}
    assert previsoes.corrigir("a", 700, 5000, 860, True) == 860


def test_estado_antigo_com_um_modelo_so_volta_a_conta_atual(tmp_path):
    (tmp_path / "estado.json").write_text(json.dumps({"uso": "arvore", "historico": []}))
    modelos.carregar()
    assert modelos.usos() == {} and modelos._estado["uso"] == {}


def ctx(hora=12, tipo=0):
    return {"ts": 0, "hora": hora, "tipo": tipo, "comprimento": 12000, "vel": 20, "ritmo": 0, "vizinho": 0}


def gravar(chove, fator, dias=12, por_dia=250, seed=5):
    """Comparações de `dias` dias; `chove(dia)` em mm/h e `fator(r, mm)` = tempo real / conta atual."""
    r = random.Random(seed)
    with open(previsoes.ARQ, "w") as f:
        for i in range(dias * por_dia):
            d, mm = T0 + timedelta(days=i // por_dia, hours=r.uniform(-6, 9)), chove(i // por_dia, r)
            x = previsoes._entrada(ctx(d.hour), 500, 3000, 500, True)
            x[11] = x[13] = math.log1p(mm)
            f.write(json.dumps({"ts": d.timestamp(), "v": str(i // 5), "k": "1|7", "m": 2500, "b": 500,
                                "d": d.date().isoformat(), "x": x, "r": 500 * fator(r, mm)}) + "\n")


def com_chuva(mm):
    x = previsoes._entrada(ctx(), 500, 3000, 500, True)
    x[11] = x[13] = math.log1p(mm)
    return x


ALTERNADA = lambda dia, r: 2.0 if dia % 2 and r.random() < .6 else 0.0      # noqa: E731


def conferir_a_tela(d, x, fator):
    """web/rede.js refaz a conta no aparelho: tem de dar o mesmo que `modelos.prever`."""
    if not shutil.which("node"):
        return
    r = subprocess.run(["node", os.path.join(os.path.dirname(__file__), "rede_conta.js")], text=True, timeout=60,
                       input=json.dumps({"rede": d, "k": "1|7", "x": x}), capture_output=True)
    assert r.returncode == 0, r.stderr
    r = json.loads(r.stdout)
    assert r["fator"] == pytest.approx(fator, abs=.002)
    assert r["medio"] + sum(r["phi"]) == pytest.approx(r["y"], abs=1e-9)        # Shapley fecha
    assert r["y"] == pytest.approx(math.log(fator), abs=.002) and r["volta"] == pytest.approx(x, abs=.002)


def test_treina_num_processo_a_parte_e_melhora(tmp_path):
    """O tempo real depende da chuva; a conta atual não sabe disso."""
    pytest.importorskip("numpy")
    gravar(ALTERNADA, lambda r, mm: (1.5 if mm else .9) * r.gauss(1, .05))
    modelos._treinar()
    assert modelos._estado["erro"] == ""
    e = modelos._modelo["relatorio"]["ensaio"]
    assert e["arvore"] < .4 * e["base"] and e["rede"] < .4 * e["base"]
    assert modelos._modelo["relatorio"]["pesa"][0]["nome"] == "chuva"
    c = modelos._modelo["relatorio"]["clima"]
    assert c["usa"] and c["dias"] == 6 and c["prova"]["dias"] == 6 and c["prova"]["chuva"][1] < c["prova"]["chuva"][0]
    x = com_chuva(2)
    fator = modelos.prever("1|7", x)
    assert fator["arvore"] == pytest.approx(1.5, abs=.12) and fator["rede"] == pytest.approx(1.5, abs=.12)
    d = modelos.desenho({"1|7", "9|1"}, str)
    assert d["treinada"] and d["chaves"] == ["1|7", "9|1"] and d["conhece"] == 1 and d["clima"]
    assert d["camadas"] == [len(modelos.ENTRADAS) + 1, *modelos.CAMADAS, 1] == [len(d["media"]), 24, 12, 1]
    assert [[len(b) for _, b in rede] for rede in d["redes"]] == [[*modelos.CAMADAS, 1]] * 3
    eps = [ep for ep, _ in d["filme"]["quadros"]]
    assert eps[0] == 0 and eps[-1] == modelos._modelo["relatorio"]["epoca"] and eps == sorted(set(eps))
    assert len(d["filme"]["media"]) == len(d["filme"]["desvio"]) == len(d["media"]) and d["filme"]["chaves"] == ["1|7"]
    json.dumps(d)
    assert "w" not in modelos._estado["ultimo"] and "regua" not in modelos._estado["ultimo"]
    assert len(modelos._modelo["relatorio"]["datas"]) == 12
    conferir_a_tela(d, x, fator["rede"])
    a = modelos.andamento()
    assert not a["treinando"] and [p["estado"] for p in a["treino"]["passos"]] == ["feito"] * 6
    assert all(p["s"] is not None for p in a["treino"]["passos"]) and len(a["treino"]["curva"]) > 3
    json.dumps(a)
    (_, _), (texto, _) = modelos.recados()
    assert "modelos treinados" in texto and len(modelos._estado["treinos"]) == 1
    modelos.limpar()
    modelos.carregar()                      # sobrevive a reinício
    assert len(modelos._estado["treinos"]) == 1 and modelos.andamento()["treino"]["fim"]
    assert modelos.prever("1|7", x) == fator


def test_sem_numpy_o_app_segue_com_a_conta_atual(monkeypatch, tmp_path):
    pasta = tmp_path / "falso"
    pasta.mkdir()
    (pasta / "numpy.py").write_text("raise ModuleNotFoundError(\"No module named 'numpy'\")")
    monkeypatch.setenv("PYTHONPATH", str(pasta))
    modelos._treinar()
    passos = modelos.andamento()["treino"]["passos"]
    assert passos[0]["estado"] == "erro" and passos[1]["estado"] == "espera"
    modelos.conferir_numpy()
    (_, _), (treino, _), (inicio, nivel) = modelos.recados()
    assert "No module named 'numpy'" in inicio and nivel == "warning" and "falhou" in treino
    assert modelos.recados() == []
    assert "numpy" in modelos._estado["erro"] and modelos.usos() == {}
    assert modelos.tela(previsoes.notas, previsoes.resumo(), T0.timestamp(), TZ)["fase"] == "juntando"


def test_antes_do_treino_o_desenho_so_tem_o_formato():
    d = modelos.desenho({"1|8", "1|7"}, str)
    assert not d["treinada"] and d["redes"] == [] and d["filme"] is None and "media" not in d
    assert d["camadas"] == [16, 24, 12, 1] and d["nomes"] == ["1|7", "1|8"]
    assert modelos.CAMADAS == pytest.importorskip("app.rede.treino").OCULTAS
    assert len(modelos.ENTRADAS) == len(previsoes._entrada(
        {"hora": 1, "tipo": 0, "comprimento": 9000, "vel": 1, "ritmo": 0, "vizinho": 0, "ts": 0}, 0, 900, 9, 1))


def test_treina_uma_vez_por_dia_e_so_com_dados(monkeypatch):
    chamou = []
    monkeypatch.setattr(modelos, "_treinar", lambda hoje: chamou.append(1))
    agora = T0.timestamp()
    pouco, bastante = {"dias": 2, "viagens": 99, "comparacoes": 9999}, {"dias": 3, "viagens": 99, "comparacoes": 9999}
    assert not modelos.talvez_treinar(pouco, agora, 2)
    assert modelos.talvez_treinar(bastante, agora, 12)          # o primeiro não espera a madrugada
    modelos._treinando, modelos._modelo = False, {"x": 1}
    assert not modelos.talvez_treinar(bastante, agora + 3600, 2)
    assert not modelos.talvez_treinar(bastante, agora + 90000, 13)
    assert modelos.talvez_treinar(bastante, agora + 90000, 2)


def test_o_dia_que_mal_comecou_nao_mede_o_erro():
    treino = pytest.importorskip("app.rede.treino")
    dias = [f"2027-01-{d:02d}" for d in range(1, 13)]
    assert treino.separar(dias, dias[-1]) == (dias[:7], dias[7:9], dias[9:11])
    assert treino.separar(dias, "2027-01-13") == (dias[:8], dias[8:10], dias[10:])
    assert treino.separar(dias[:4], dias[3]) == (dias[:1], dias[1:2], dias[2:3])
    assert treino.separar(dias[:3], dias[2]) == (dias[:1], dias[1:2], dias[2:3])     # sem 3 encerrados, usa todos
    gravar(lambda dia, r: 0.0, lambda r, mm: r.gauss(1.2, .1), dias=5, por_dia=200)
    with open(previsoes.ARQ) as f:
        linhas = f.readlines()
    with open(previsoes.ARQ, "w") as f:
        f.writelines(linhas[:803])                      # o 5º dia só tem 3 comparações
    hoje = json.loads(linhas[802])["d"]
    modelos._treinar(hoje)
    r = modelos._modelo["relatorio"]
    assert (r["ensaio"]["dias"], r["ensaio"]["n"], r["ensaio"]["aberto"]) == (1, 200, hoje)
    assert r["dias"] == 5 and r["amostras"] == 803      # a versão final usa tudo


def test_a_chuva_que_nao_ajuda_ou_que_mal_apareceu_fica_de_fora():
    pytest.importorskip("numpy")
    # choveu bastante, mas o ônibus anda igual
    gravar(ALTERNADA, lambda r, mm: r.gauss(1.2, .1), por_dia=100)
    modelos._treinar()
    c = modelos._modelo["relatorio"]["clima"]
    assert c["prova"] and not c["usa"] and not modelos._modelo["clima"]
    assert modelos.prever("1|7", com_chuva(9)) == modelos.prever("1|7", com_chuva(0))
    assert "chuva" not in [p["nome"] for p in modelos._modelo["relatorio"]["pesa"]]
    # efeito enorme, mas em três dias só: pode ser outra coisa
    gravar(lambda dia, r: 2.0 if dia < 3 else 0.0, lambda r, mm: (1.5 if mm else 1) * r.gauss(1, .05), por_dia=100)
    modelos._treinar()
    c = modelos._modelo["relatorio"]["clima"]
    assert (c["dias"], c["viagens"], c["prova"], c["usa"]) == (3, 60, None, False)
    assert modelos.prever("1|7", com_chuva(9)) == modelos.prever("1|7", com_chuva(0))


def test_um_dia_ruim_que_por_acaso_choveu_nao_engana():
    """Em cada dia de chuva o atraso vem de outra coisa, para mais ou para menos."""
    pytest.importorskip("numpy")
    do_dia = [1, 1.5, 1, .8, 1, 1.3, 1, .7, 1, 1.2, 1, .75]
    n = iter(range(10 ** 6))
    gravar(lambda dia, r: 2.0 * (dia % 2), lambda r, mm: do_dia[next(n) // 100] * r.gauss(1, .05), por_dia=100)
    modelos._treinar()
    c = modelos._modelo["relatorio"]["clima"]
    assert c["prova"] and not c["usa"]


def test_dado_antigo_com_chuva_sim_ou_nao_continua_valendo():
    treino = pytest.importorskip("app.rede.treino")
    velho = [0.5] * 11 + [1.0, 0.0]
    linha = {"ts": T0.timestamp(), "v": "a|1", "k": "1|7", "m": 1000, "b": 200, "r": 210, "d": "2026-12-01"}
    with open(previsoes.ARQ, "w") as f:
        for x in (velho, [0.5] * 13, [0.5] * 9, [0.5] * 14):
            f.write(json.dumps({**linha, "x": x}) + "\n")
    lidas = [a["x"] for a in treino.ler(previsoes.ARQ)]
    assert [len(x) for x in lidas] == [14, 14, 14]
    assert lidas[0][11] == pytest.approx(math.log1p(.3), abs=1e-3) and lidas[0][12:] == [0.0, 0.0]
    assert previsoes.converter([0.5] * 11 + [0.0, 1.0])[11:] == [0.0, 1.0, 0.0]
    previsoes.carregar()
    assert previsoes.resumo()["dias_chuva"] == 1 and previsoes.resumo()["viagens_chuva"] == 1


def test_modelo_com_outras_entradas_sai_e_treina_logo(tmp_path):
    (tmp_path / "modelos.json").write_text(json.dumps({"entradas": 13, "chaves": ["1|7"]}))
    (tmp_path / "estado.json").write_text(json.dumps({"uso": {"1": "rede"}, "tentou": T0.timestamp()}))
    modelos.carregar()
    assert modelos._modelo is None and modelos.usos() == {} and modelos._estado["tentou"] == 0

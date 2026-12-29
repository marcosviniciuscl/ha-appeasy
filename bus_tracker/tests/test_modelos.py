"""Previsto x real, treino e a regra para um modelo entrar em uso."""

import json
import math
import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import modelos
import previsoes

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


def test_grava_o_previsto_com_a_hora_em_que_passou():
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


def test_treina_num_processo_a_parte_e_melhora(tmp_path):
    """O tempo real depende da hora; a conta atual não sabe disso."""
    pytest.importorskip("numpy")
    r = random.Random(5)
    with open(previsoes.ARQ, "w") as f:
        for i in range(1500):
            d, chuva = T0 + timedelta(days=i // 250, hours=r.uniform(-6, 9)), r.random() < .3
            c = {"hora": d.hour, "tipo": 0, "comprimento": 12000, "vel": 20, "ritmo": 0, "vizinho": 0, "chuva": chuva}
            f.write(json.dumps({"ts": d.timestamp(), "v": str(i // 5), "k": "1|7", "m": 2500, "b": 500,
                                "d": d.date().isoformat(), "x": previsoes._entrada(c, 500, 3000, 500, True),
                                "r": 500 * (1.5 if chuva else .9) * r.gauss(1, .05)}) + "\n")
    modelos._treinar()
    assert modelos._estado["erro"] == ""
    e = modelos._modelo["relatorio"]["ensaio"]
    assert e["arvore"] < .4 * e["base"] and e["rede"] < .4 * e["base"]
    assert modelos._modelo["relatorio"]["pesa"][0]["nome"] == "chuva"
    c["chuva"] = True
    fator = modelos.prever("1|7", previsoes._entrada(c, 500, 3000, 500, True))
    assert fator["arvore"] == pytest.approx(1.5, abs=.12) and fator["rede"] == pytest.approx(1.5, abs=.12)
    x = previsoes._entrada(c, 500, 3000, 500, True)
    d = modelos.desenho({"ts": 1, "k": "1|7", "m": 2500, "b": 500, "x": x}, [], str)
    assert d["treinada"] and d["camadas"] == [len(d["nos"]), *modelos.CAMADAS, 1]
    assert [len(p) for p in d["quadros"][0]["pesos"]] == [*modelos.CAMADAS, 1]
    eps = [q["ep"] for q in d["quadros"]]
    assert eps[0] == 0 and eps[-2:] == [d["epoca"], None] and eps[:-1] == sorted(set(eps[:-1]))
    assert d["exemplo"]["fator"] == pytest.approx(fator["rede"], abs=.001)
    assert abs(d["exemplo"]["ativ"][-1][0] - math.log(fator["rede"])) < .15      # a 1ª das três redes
    a = modelos.andamento()
    assert not a["treinando"] and [p["estado"] for p in a["treino"]["passos"]] == ["feito"] * 5
    assert all(p["s"] is not None for p in a["treino"]["passos"]) and len(a["treino"]["curva"]) > 3
    json.dumps(a)
    (_, _), (texto, _) = modelos.recados()
    assert "modelos treinados" in texto and len(modelos._estado["treinos"]) == 1
    modelos.limpar()
    modelos.carregar()                      # sobrevive a reinício
    assert len(modelos._estado["treinos"]) == 1 and modelos.andamento()["treino"]["fim"]
    assert modelos.prever("1|7", previsoes._entrada(c, 500, 3000, 500, True)) == fator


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
    d = modelos.desenho(None, {"1|7", "1|8"}, str)
    assert not d["treinada"] and d["quadros"] == [] and d["exemplo"] is None
    assert d["camadas"] == [15, 24, 12, 1] and d["nos"][-2:] == ["1|7", "1|8"]
    assert modelos.CAMADAS == pytest.importorskip("treino").OCULTAS
    assert len(modelos.ENTRADAS) == len(previsoes._entrada(
        {"hora": 1, "tipo": 0, "comprimento": 9000, "vel": 1, "ritmo": 0, "vizinho": 0, "chuva": 0}, 0, 900, 9, 1))


def test_treina_uma_vez_por_dia_e_so_com_dados(monkeypatch):
    chamou = []
    monkeypatch.setattr(modelos, "_treinar", lambda: chamou.append(1))
    agora = T0.timestamp()
    pouco, bastante = {"dias": 2, "viagens": 99, "comparacoes": 9999}, {"dias": 3, "viagens": 99, "comparacoes": 9999}
    assert not modelos.talvez_treinar(pouco, agora, 2)
    assert modelos.talvez_treinar(bastante, agora, 12)          # o primeiro não espera a madrugada
    modelos._treinando, modelos._modelo = False, {"x": 1}
    assert not modelos.talvez_treinar(bastante, agora + 3600, 2)
    assert not modelos.talvez_treinar(bastante, agora + 90000, 13)
    assert modelos.talvez_treinar(bastante, agora + 90000, 2)

"""Linhas de toda a cidade: consulta aos poucos, guarda e usa na rota."""

import json
import time

import pytest

from app.base import geo, siumobile as api
from app.memoria import cidade
from app.painel import lugares, planejador
from test_pontos import m           # noqa: F401
from test_viagem import p

LINHAS = [{"cod": 1, "sgl": "001", "nom": "RUA A / TERMINAL"}, {"cod": 3, "sgl": "003", "nom": "UEFS DIRETA"},
          {"cod": 5, "sgl": "005", "nom": "OUTRA"}]


@pytest.fixture
def cid(m, monkeypatch, tmp_path):      # noqa: F811
    """A 003 (itinerário 30) sobe por uma rua ao lado, sem ônibus previsto."""
    cidade.limpar()
    monkeypatch.setattr(cidade, "ARQ", str(tmp_path / "linhas_cidade.json"))
    velhas = api.rota_do_itinerario, api.paradas_do_itinerario
    r30 = geo.Rota([p(4000 + x, 200) for x in range(0, 6001, 200)])
    ps = [{"cod": 700 + i, "nome": f"UEFS {i}" if i == 6 else f"R{i}", "lat": p(4000 + 1000 * i, 200)[0],
           "lon": p(4000 + 1000 * i, 200)[1]} for i in range(7)]
    monkeypatch.setattr(api, "buscar_linhas", lambda forcar=False: LINHAS)
    monkeypatch.setattr(api, "rota_do_itinerario", lambda c: r30 if c == 30 else velhas[0](c))
    monkeypatch.setattr(api, "paradas_do_itinerario", lambda c: ps if c == 30 else velhas[1](c))
    monkeypatch.setattr(api, "itinerarios_da_linha", lambda cod, sigla: {3: [30]}.get(cod, []))
    m.pessoa(p(4000, 100))
    yield m
    cidade.limpar()


def conhecer():
    for _ in range(8):
        cidade.passo()


def test_a_busca_poe_a_linha_na_frente_e_guarda_no_disco(cid):
    assert cidade.linhas_com_nome("uefs") == ["003"]
    cidade.passo()                                      # a 003 antes das outras
    assert cidade.andamento() == {"vistas": 1, "total": 3}
    conhecer()
    assert cidade.andamento()["vistas"] == 3 and cidade.passo() == cidade.PAUSA_DEPOIS_S
    antes = cidade.linhas(lambda s, ps: s, cods=[30])[0]
    cidade.salvar(force=True)
    cidade.limpar()
    cidade.carregar()
    li, = cidade.linhas(lambda s, ps: s, cods=[30])
    assert li["paradas"] == antes["paradas"] and [x["s"] for x in li["paradas"]][:2] == [0, 1000]
    assert li["rota"].projetar(p(6000, 200))[0] == pytest.approx(2000, abs=5)


def test_linha_conhecida_so_e_conferida_uma_vez_por_semana(cid, monkeypatch):
    vezes, agora = [], [time.time()]
    monkeypatch.setattr(cidade.time, "time", lambda: agora[0])
    monkeypatch.setattr(api, "itinerarios_da_linha", lambda cod, s: vezes.append((cod, agora[0])) or {3: [30]}.get(cod, []))
    for _ in range(28 * 24):
        for _ in range(8):
            cidade.passo()
        agora[0] += 3600
    dias = [round((t - vezes[0][1]) / 86400) for cod, t in vezes if cod == 3]
    assert dias == [0, 1, 2, 9, 16, 23]
    assert sum(cod == 1 for cod, _ in vezes) < 40           # sem ônibus: poucas tentativas


def test_outra_cidade_esquece_tudo(cid):
    conhecer()
    cidade._chave = "outra"
    cidade.ver("9", 90)
    assert list(cidade._its) == [90]


def test_linha_fora_do_ar_aparece_sem_hora_inventada(cid):
    conhecer()
    r = planejador.planejar(cid.motor, p(10000, 200), pedido="x")
    assert all(not o["linhas"] for o in r["opcoes"])
    so = next(o for o in r["sem_hora"] if o["linhas"] == ("003",))
    bus = so["etapas"][1]
    assert (bus["de"], bus["ate"], bus["minha"]) == ("R0", "UEFS 6", False) and bus["vista"]
    assert "ini" not in bus and len(bus["caminho"]) > 1
    passos = planejador.andamento("x")
    assert [x["estado"] for x in passos] == ["feito"] * 4 and all(x["detalhe"] for x in passos)
    json.dumps(r)
    # nada de voltar pelo mesmo caminho: a linha só vai num sentido
    cid.pessoa(p(10000, 100))
    assert not any("003" in o["linhas"] for o in planejador.planejar(cid.motor, p(4000, 200))["sem_hora"])


def test_com_previsao_da_cidade_vira_opcao_com_hora(cid, monkeypatch):
    conhecer()
    monkeypatch.setattr(api, "previsoes_da_parada", lambda c, a=False: [
        {"prev": "12 Minutos", "sgLin": "003", "codItinerario": 30, "numVeicGestor": "z"}] if int(c) == 700 else [])
    api._previsoes_cache.clear()
    r = planejador.planejar(cid.motor, p(10000, 200))
    bus = r["opcoes"][0]["etapas"][2]
    assert bus["linha"] == "003" and not bus["minha"]
    assert not any("003" in o["linhas"] for o in r["sem_hora"])


def test_busca_acha_ponto_de_linha_nao_acompanhada(cid):
    conhecer()
    assert [x["nome"] for x in lugares.conhecidos(cid.motor, "uefs")] == ["UEFS 6"]


def test_cidade_inteira_calcula_rapido(cid):
    """Feira tem 135 linhas: a conta das trocas não pode crescer demais."""
    for k in range(260):
        pts = [p((k * 37) % 3000 + x, (k * 211) % 9000 + x * (k % 5) / 5) for x in range(0, 12001, 300)]
        rota = geo.Rota(pts)
        ps = [[k * 100 + i, f"P{k}-{i}", a, b, round(rota.acum[i])] for i, (a, b) in enumerate(pts)]
        cidade.ver(str(200 + k // 2), 1000 + k)
        cidade._its[1000 + k].update(geo=time.time(), c=rota.comprimento, p=ps, r=";".join(f"{a},{b}" for a, b in pts))
    t = time.time()
    r = planejador.planejar(cid.motor, p(9000, 8000))
    assert r["ok"] and r["sem_hora"] and time.time() - t < 6

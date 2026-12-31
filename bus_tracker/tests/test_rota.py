"""Rota até um lugar: escolha do ônibus, troca, espera e confiança."""

import pytest

from app.base import geo, siumobile as api
from app.painel import planejador
from test_pontos import dias_uteis, m, olhar, viagem_as      # noqa: F401
from test_viagem import p

LADO = 1000


@pytest.fixture
def pe(m):      # noqa: F811
    m.pessoa(p(4000, 100))
    return m


def rota(m, metros=10000, **k):     # noqa: F811
    r = planejador.planejar(m.motor, p(metros, 100), **k)
    assert r["ok"]
    return r["opcoes"]


def tipos(o):
    return [e["tipo"] for e in o["etapas"]]


def test_onibus_ao_vivo(pe):
    pe.bus = {"b1": 1000, "passou": 6000}
    pe.motor.ciclo()
    o = rota(pe)[0]
    assert tipos(o) == ["pe", "espera", "onibus", "pe"]
    onibus = o["etapas"][2]
    assert (onibus["id"], onibus["de"], onibus["ate"], onibus["paradas"]) == ("b1", "P4000", "P10000", 6)
    assert o["etapas"][1]["conf"] == "alta" and o["conf"] == "baixa"    # tempo a bordo só estimado
    for a, b in zip(o["etapas"], o["etapas"][1:]):
        assert b["ini"] == pytest.approx(a["fim"])
    # sai a tempo, sem esperar além da folga
    assert o["sair"] >= pe.agora.timestamp() and o["etapas"][1]["max"] <= 2.01


def test_nao_manda_para_o_sentido_contrario(pe):
    pe.bus = {"b1": 1000}
    pe.motor.ciclo()
    assert all(not o["linhas"] for o in rota(pe, 1000))


def test_sem_onibus_usa_o_que_aprendeu_e_diz_a_faixa(pe):
    dias = dias_uteis(4)
    olhar(dias)
    for i, d in enumerate(dias):
        viagem_as(d, 13, i * 2)                 # no ponto entre 13:12 e 13:18
    pe.motor.ciclo()
    o = rota(pe)[0]
    espera, bus = o["etapas"][1], o["etapas"][2]
    assert bus["fonte"] == "aprendido" and espera["conf"] == "media"      # 4 de 4 dias
    assert espera["porque"] == "Passou em 4 de 4 dias úteis"
    # chega antes do mais cedo que já passou, e a espera vai até o mais tarde
    assert espera["min"] == pytest.approx(2) and espera["max"] == pytest.approx(8)


def test_sair_mais_tarde_ignora_o_onibus_de_agora(pe):
    dias = dias_uteis(4)
    olhar(dias)
    for d in dias:
        viagem_as(d, 15, 0)
    pe.bus = {"b1": 1000}
    pe.motor.ciclo()
    sair = pe.agora.timestamp() + 2 * 3600
    o = rota(pe, sair=sair)[0]
    assert o["sair"] >= sair and o["etapas"][2]["fonte"] == "aprendido"


def duas_linhas(m, monkeypatch, linha2_min):       # noqa: F811
    """001 sobe a rua e a 002, que o app não acompanha, sai de lado a partir do km 8."""
    r1 = geo.Rota([p(x) for x in range(0, 12001, 200)])
    r2 = geo.Rota([p(8000, x) for x in range(0, 9001, 200)])
    ps = {7: [{"cod": x, "nome": f"P{x}", "lat": p(x)[0], "lon": p(x)[1]} for x in range(1000, 12001, 1000)],
          9: [{"cod": 50000 + x, "nome": f"Q{x}", "lat": p(8000, x)[0], "lon": p(8000, x)[1]}
              for x in range(0, 9001, 1000)]}
    monkeypatch.setattr(api, "rota_do_itinerario", {7: r1, 9: r2}.get)
    monkeypatch.setattr(api, "paradas_do_itinerario", ps.get)
    monkeypatch.setattr(api, "paradas_proximas", lambda lat, lon, *a, **k: [
        x for x in ps[9] if geo.haversine((lat, lon), (x["lat"], x["lon"])) < LADO])
    monkeypatch.setattr(api, "previsoes_da_parada", lambda c, a=False: [
        {"prev": f"{linha2_min} Minutos", "sgLin": "002", "codItinerario": 9, "numVeicGestor": "z"}]
        if int(c) >= 50000 else [])


@pytest.mark.parametrize("linha2_min,ha", [(40, True), (3, False)])
def test_troca_de_onibus(pe, monkeypatch, linha2_min, ha):
    duas_linhas(pe, monkeypatch, linha2_min)
    pe.bus = {"b1": 3000}
    pe.motor.ciclo()
    r = planejador.planejar(pe.motor, p(8000, 8000))
    if not ha:              # a segunda passa antes de dar tempo de chegar lá
        assert r["opcoes"] == []
        return
    o = r["opcoes"][0]
    assert o["linhas"] == ["001", "002"] or o["linhas"] == ["001", "2"]
    assert tipos(o) == ["pe", "espera", "onibus", "pe", "espera", "onibus", "pe"]
    assert o["etapas"][4]["porque"] == "Previsão da cidade"


def test_perto_sugere_ir_a_pe(pe):
    pe.motor.ciclo()
    (o,) = rota(pe, 4800)
    assert o["linhas"] == [] and tipos(o) == ["pe"]


def test_sem_posicao(pe):
    pe.estados.clear()
    assert not planejador.planejar(pe.motor, p(0))["ok"]


def test_direto_longe_a_pe_nao_impede_a_troca(pe, monkeypatch):
    """Dá para ir a pé até a 002, mas a 001 até lá poupa a caminhada."""
    duas_linhas(pe, monkeypatch, 40)
    pe.pessoa(p(6700))
    pe.bus = {"b1": 5000}
    pe.motor.ciclo()
    opcoes = planejador.planejar(pe.motor, p(8000, 8000))["opcoes"]
    assert {len(o["linhas"]) for o in opcoes} == {1, 2}

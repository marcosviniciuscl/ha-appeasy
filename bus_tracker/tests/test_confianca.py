"""Confiança do ônibus previsto no ponto e o que abre ao tocar em cada um."""

from datetime import timedelta

import pytest

from app.base import siumobile as api
from app.memoria import chance
from app.painel import pontos
from test_pontos import dias_uteis, m, no_ponto, olhar, viagem_as  # noqa: F401,F811
from test_viagem import hora, p

QUADRO = {"prev": "SAÍDA: 12:20", "sgLin": "001", "codItinerario": 7}


def test_pontinhos_descontam_poucos_dias():
    c = chance.pontinhos
    assert [c(0, 0), c(0, 6), c(1, 6), c(1, 1), c(4, 7), c(5, 7), c(4, 4), c(7, 8), c(16, 16)] == [0, 1, 1, 2, 2, 3, 4, 4, 5]


def chegada(m):
    """Minuto do dia em que a saída das 12:20 passa no ponto, pela conta do app."""
    m.previsoes = [QUADRO]
    m.motor.ciclo()
    o = no_ponto(m)["destaque"]
    em = hora(12) + timedelta(minutes=o["eta_min"])
    return em.hour * 60 + em.minute


def test_previsto_leva_a_conta_dos_dias(m):
    c = chegada(m) - 12                 # a viagem gravada passa no ponto 12 min depois do início
    dias = dias_uteis(6)
    olhar(dias)
    for d in dias[:5]:
        viagem_as(d, c // 60, c % 60)
    viagem_as(dias[5], 5, 0)            # o app já gravava viagens antes
    r = no_ponto(m)["destaque"]
    assert (r["id"], r["chance"]["vezes"], r["chance"]["dias"]) == ("", 5, 6)
    assert r["chance"]["pontinhos"] == chance.pontinhos(5, 6)


def test_quadro_que_nunca_se_cumpre_tem_um_pontinho(m):
    dias = dias_uteis(5)
    olhar(dias)
    viagem_as(dias[-1], 5, 0)
    m.previsoes = [QUADRO]
    m.motor.ciclo()
    c = no_ponto(m)["destaque"]["chance"]
    assert (c["vezes"], c["pontinhos"]) == (0, 1) and c["dias"] >= 4


def test_sem_dias_olhados_e_com_veiculo_nao_ha_chance(m):
    m.previsoes = [QUADRO]
    m.motor.ciclo()
    assert no_ponto(m)["destaque"].get("chance") is None
    m.agora += timedelta(minutes=2)       # a previsão fica 1 min guardada
    m.previsoes = [{"prev": "9 Minutos", "sgLin": "020", "numVeicGestor": "x9", "codItinerario": 30}]
    assert "chance" not in no_ponto(m)["destaque"]


def test_o_mesmo_onibus_nao_aparece_duas_vezes():
    def o(vid, eta, **k):
        return {"id": vid, "linha": "059", "destino": "A", "eta_min": eta, "termina": False, "no_terminal": False, **k}
    quadro, longe, outro = o("", 16.8), o("", 40), o("", 17, destino="B")
    assert pontos._sem_repetir([quadro, o("13034", 17.5), longe, outro]) == [o("13034", 17.5), longe, outro]
    # um ônibus tira uma saída só, a mais perto dele
    assert pontos._sem_repetir([o("", 12), o("", 18), o("v", 17)]) == [o("", 12), o("v", 17)]
    # parado no terminal sem hora: não se sabe qual saída é
    assert len(pontos._sem_repetir([o("", 12), o("v", 12, no_terminal=True)])) == 2


@pytest.fixture
def cidade(m, monkeypatch):  # noqa: F811
    m.consultas = []
    pontos._lidos.clear()

    def veiculos(cod):
        m.consultas.append(cod)
        if m.api_fora:
            raise RuntimeError("fora do ar")
        return [{"numVeicGestor": "x9", "lat": p(2000)[0], "long": p(2000)[1], "flagAnimacao": "true"}]
    monkeypatch.setattr(api, "veiculos_do_itinerario", veiculos)
    monkeypatch.setattr(api, "previsoes_da_parada", lambda *a: pytest.fail("não precisa da previsão"))
    return m


def test_tocar_em_quem_vem_mostra_onde_ele_esta(cidade):
    r = pontos.previsto(cidade.motor, "001", 7, "x9", cod="4000", eta=6)
    assert r["ok"] and r["onibus"]["lat"] == pytest.approx(p(2000)[0]) and r["onibus"]["rumo"] is not None
    passou = {x["nome"]: x["passou"] for x in r["paradas"]}
    assert passou["P4000"] is False
    assert next(x["eta_min"] for x in r["paradas"] if x["nome"] == "P4000") == pytest.approx(6, abs=.2)
    assert r["linhas"] or r["rota"]
    # a tela relê a cada 12 s; a cidade, uma vez por minuto
    for _ in range(4):
        cidade.agora += timedelta(seconds=12)
        pontos.previsto(cidade.motor, "001", 7, "x9")
    assert cidade.consultas == [7]
    cidade.agora += timedelta(seconds=15)
    cidade.api_fora = True
    r = pontos.previsto(cidade.motor, "001", 7, "x9")
    assert r["onibus"]["lat"] is not None and r["onibus"]["lido_s"] >= 60      # fica a última, com a idade
    pontos.previsto(cidade.motor, "001", 7, "x9")
    assert len(cidade.consultas) == 2


def test_tocar_na_saida_sem_onibus_mostra_so_a_rota(cidade):
    r = pontos.previsto(cidade.motor, "001", 7, hora="12:20")
    assert cidade.consultas == [] and r["onibus"]["lat"] is None and r["onibus"]["rumo"] is None
    assert not any(x["passou"] for x in r["paradas"])
    assert min(x["eta_min"] for x in r["paradas"]) >= 20


def test_onibus_que_a_cidade_nao_mostra_abre_sem_posicao(cidade):
    r = pontos.previsto(cidade.motor, "001", 7, "sumiu")
    assert r["ok"] and r["onibus"]["lat"] is None and r["paradas"]

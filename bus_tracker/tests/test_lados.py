"""Os dois lados do ponto: o outro lado da rua no mesmo card, com o destino e um ícone."""

import pytest

from app.base import siumobile as api
from app.memoria import cidade
from app.painel import pontos
from test_viagem import Mundo, hora, p


def parada(cod, nome, m, lado=0.0):
    return {"cod": cod, "nome": nome, "lat": p(m, lado)[0], "lon": p(m, lado)[1]}


ALVO = parada(1, "COND. VERDE AGUA (CHEGADA)", 4000)


def test_mesmo_nome_do_outro_lado_e_em_sentido_oposto_vira_par():
    outro = parada(2, "CONDOMINIO VERDE ÁGUA (SAIDA)", 4000, 90)
    assert pontos.outros_lados(ALVO, [outro], {"1": [0.0], "2": [180.0]}) == [outro]


def test_mesmo_nome_no_mesmo_sentido_nao_e_o_outro_lado():
    seguinte = parada(2, "COND. VERDE AGUA", 4120)
    assert pontos.outros_lados(ALVO, [seguinte], {"1": [0.0], "2": [5.0]}) == []


def test_longe_demais_ou_outro_nome_fica_de_fora():
    longe = parada(2, "COND. VERDE AGUA (SAIDA)", 4000, 200)
    outro = parada(3, "POSTO SHELL", 4000, 30)
    assert pontos.outros_lados(ALVO, [longe, outro], {"1": [0.0], "2": [180.0], "3": [180.0]}) == []


def test_sem_rumo_so_vale_saida_e_chegada_no_nome():
    saida = parada(2, "COND. VERDE AGUA (SAIDA)", 4000, 60)
    sem_lado = {**saida, "cod": 3, "nome": "COND. VERDE AGUA"}
    assert pontos.outros_lados(ALVO, [saida], {}) == [saida]
    assert pontos.outros_lados(ALVO, [sem_lado], {}) == []


def test_endereco_precisa_da_mesma_rua_e_ficar_bem_perto():
    a = parada(1, "R. Papa Joao XXIII, 945 - Chacara Sao Cosme", 4000)
    b = parada(2, "R. Papa Joao XXIII, 976-980 - Chacara Sao Cosme", 4000, 8)
    c = parada(3, "R. Papa Joao XXIII, 1200", 4000, 60)
    rumos = {"1": [0.0], "2": [180.0], "3": [180.0]}
    assert pontos.outros_lados(a, [b, c], rumos) == [b]


def test_no_mesmo_sentido_fica_o_mais_perto_e_cruzamento_tem_ate_tres():
    perto = parada(2, "COND. VERDE AGUA (SAIDA)", 4000, 40)
    marginal = parada(3, "COND. VERDE AGUA (SAIDA)", 4000, 120)
    cruza = parada(4, "COND. VERDE AGUA", 4050, -50)
    rumos = {"1": [0.0], "2": [180.0], "3": [178.0], "4": [180.0]}
    assert pontos.outros_lados(ALVO, [marginal, perto], rumos) == [perto]
    rumos["4"] = [90.0]                 # rua que cruza: não é oposto ao alvo
    assert pontos.outros_lados(ALVO, [perto, cruza], rumos) == [perto]


def test_saida_e_chegada_sao_par_mesmo_sem_rumo_oposto():
    """Fim de linha: o ônibus faz a volta e os rumos não são opostos, mas a cidade diz que são os dois sentidos."""
    saida = parada(2, "COND. VERDE AGUA (SAIDA)", 4000, 30)
    assert pontos.outros_lados(ALVO, [saida], {"1": [0.0], "2": [90.0]}) == [saida]



@pytest.fixture
def m(monkeypatch):
    monkeypatch.setattr(api, "linhas_da_parada", lambda c: [])
    api.previsoes_falhas.clear()
    m = Mundo(monkeypatch)
    m.agora = hora(12)
    m.motor.cfg["trajetos"] = []
    m.motor.cfg["mapa"]["onibus"] = ["001"]
    return m


def parado(cod, nome, m, lado=0.0):
    return {"cods": [str(cod)], "nome": nome, "lat": p(m, lado)[0], "lon": p(m, lado)[1]}


def test_mapa_marca_o_par_sem_juntar_as_paradas():
    lugares = [parado(4000, "COND. VERDE AGUA (CHEGADA)", 4000), parado(9001, "COND. VERDE AGUA (SAIDA)", 4000, 30),
               parado(5000, "P5000", 5000)]
    r = pontos.marcar_pares(lugares, [])
    assert [x["cods"] for x in r] == [["4000"], ["9001"], ["5000"]]
    assert r[0]["par"] == r[1]["par"] == "4000,9001" and "par" not in r[2]


def test_lista_e_mapa_trazem_as_duas_paradas_do_verde_agua_com_o_par(m, monkeypatch):
    # fora do itinerário de teste, que chama as paradas de "P4000"
    chegada, saida = parada(8001, "COND. VERDE AGUA (CHEGADA)", 4500, 20), parada(9001, "COND. VERDE AGUA (SAIDA)", 4500, 50)
    monkeypatch.setattr(api, "paradas_proximas", lambda *a, **k: [chegada, saida])
    monkeypatch.setattr(cidade, "andamento", lambda: {"total": 0, "vistas": 0})
    m.motor.ciclo()
    lista = {x["cods"][0]: x for x in pontos.proximos(m.motor, centro=p(4500))["pontos"]}
    area = {x["cods"][0]: x for x in pontos.na_area(m.motor, *p(4500), 800)["pontos"]}
    for d in (lista, area):
        assert d["8001"]["par"] == d["9001"]["par"] == "8001,9001"
    assert all(len(x["cods"]) == 1 for x in [*lista.values(), *area.values()])
    assert "lados" not in pontos.ponto(m.motor, ["4000"], *p(4000), "COND. VERDE AGUA (CHEGADA)")

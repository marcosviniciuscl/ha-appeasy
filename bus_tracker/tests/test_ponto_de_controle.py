"""Ponto de controle da operação ("PC ...") não é onde o App manda subir."""

import pytest

from app.base import siumobile as api
from app.memoria import calcadas
from app.painel import inicio, planejador, pontos
from test_viagem import Mundo, hora, p

PC = {"cod": 5504, "nome": "PC VIADUTO", "lat": p(4400)[0], "lon": p(0, 20)[1]}     # a 20 m do traçado


@pytest.fixture
def mundo(monkeypatch):
    """A linha do `Mundo` com um ponto de controle entre o P4000 e o P5000."""
    def criar(tirar=(), **t):
        m = Mundo(monkeypatch, **t)
        paradas = [x for x in api.paradas_do_itinerario(7) if x["cod"] not in tirar] + [PC]
        monkeypatch.setattr(api, "paradas_do_itinerario", lambda c: paradas)
        monkeypatch.setattr(api, "paradas_com_coordenadas", lambda c: paradas)
        m.agora = hora(6, 20)
        m.pessoa(p(4380, 60))           # o PC a ~45 m, o P4000 a ~380 m
        m.bus = {"b1": 500}
        return m
    return criar


def no_mapa(m):
    m.motor.ciclo()
    return m.motor.estado_publico()["trajetos"][0]["ponto"]["nome"]


@pytest.mark.parametrize("nome, e", [
    ("PC VIADUTO DA GETÚLIO", True), ("PC- MURO", True), ("PC - FEIRA X", True), ("PC1 082", True), (" pc senai", True),
    ("Av. Getúlio Vargas, 3417", False), ("PCH Energia", False), ("PRAÇA DO JACÚ", False), ("", False), (None, False)])
def test_nome_de_ponto_de_controle(nome, e):
    assert api.ponto_de_controle(nome) is e


def test_em_outra_cidade_pc_pode_ser_praca():
    api.configurar(cidade="belo_horizonte")
    try:
        assert not api.ponto_de_controle("PC RAUL SOARES")
    finally:
        api.configurar(cidade=api.CIDADE_PADRAO)


def test_so_sai_com_parada_comum_perto_na_mesma_rota():
    pc, perto, longe = {"nome": "PC X", "s": 1000}, {"nome": "Rua A", "s": 1600}, {"nome": "Rua B", "s": 1601}
    assert calcadas.para_embarcar([pc, perto]) == [perto]
    assert calcadas.para_embarcar([pc, longe]) == [pc, longe]
    assert calcadas.para_embarcar([pc, {"nome": "PC Y", "s": 1010}])[0] is pc       # outro PC não conta


def test_trajeto_sem_ponto_fixo_manda_para_a_parada_comum(mundo):
    """O caso de 30/12: a parada mais perto é a do viaduto, onde o ônibus não para."""
    assert no_mapa(mundo()) == "P4000"


def test_sem_parada_comum_perto_o_pc_continua(mundo):
    assert no_mapa(mundo(tirar=(4000, 5000))) == "PC VIADUTO"


def test_ponto_escolhido_pela_pessoa_vale(mundo):
    assert no_mapa(mundo(ponto={"cod": "5504", "nome": "PC VIADUTO", "lat": PC["lat"], "lon": PC["lon"]})) == "PC VIADUTO"


def test_pc_continua_na_lista_para_escolher_a_mao(mundo):
    m = mundo()
    m.motor.ciclo()
    assert "PC VIADUTO" in {x["nome"] for x in m.motor.candidatos_embarque(m.cfg["trajetos"][0])}


def test_busca_de_rota_e_primeiro_uso(mundo):
    m = mundo()
    m.motor.ciclo()
    r = str(planejador.planejar(m.motor, p(9000, 8))["opcoes"][0])
    assert "P4000" in r and "PC VIADUTO" not in r
    x, = inicio.diretas(m.motor, pontos._linhas(m.motor), p(4380, 60), p(9000))
    assert x["sobe"] in ("P4000", "P5000")


def test_lista_de_pontos_mostra_o_pc_mas_nao_o_destaca(mundo, monkeypatch):
    m = mundo()
    monkeypatch.setattr(pontos.cidade, "perto", lambda *a: [])
    m.motor.ciclo()
    r = pontos.proximos(m.motor)
    assert "PC VIADUTO" in {x["nome"] for x in r["pontos"]}
    assert r["por_linha"] and all(r["pontos"][g["ponto"]]["nome"] != "PC VIADUTO" for g in r["por_linha"])

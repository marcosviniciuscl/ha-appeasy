"""Linhas de cada ponto e ônibus acessível, com respostas reais de Feira (29/12/2026)."""

import pytest

from app.base import consultas, siumobile as api
from app.memoria import cidade
from app.painel import planejador, pontos
from test_cidade import cid                 # noqa: F401
from test_pontos import m, no_ponto         # noqa: F401
from test_viagem import p

RESPOSTA = ('retornoJSON({"sucesso":true,"mensagem":"","linhas":['
            '{"cod_linha":50,"num_linha":"053","descricao":"JAIBA / PC DO TROPEIRO","cor":4},'
            '{"cod_linha":55,"num_linha":"059","descricao":"TAPERA II / TERMINAL CENTRAL","cor":4},'
            '{"cod_linha":80,"num_linha":"085","descricao":"SANTO ANTONIO DOS PRAZERES","cor":4},'
            '{"cod_linha":225,"num_linha":"85A","descricao":"JAIBA VIA SANTO ANTONIO","cor":4}]})')


def test_uma_consulta_por_ponto(monkeypatch):
    pedidos = []
    monkeypatch.setattr(api, "_get", lambda c: pedidos.append(c) or RESPOSTA)
    for _ in range(3):
        assert api.linhas_da_parada(567) == ["53", "59", "85", "85A"]
    assert pedidos == ["/retornaLinhasQueAtendemParada/567/0/retornoJSON"]
    assert consultas.TIPOS["retornaLinhasQueAtendemParada"] == "paradas"


def test_cidade_fora_do_ar_nao_e_perguntada_a_cada_tela(monkeypatch):
    pedidos = []

    def cai(c):
        pedidos.append(c)
        raise RuntimeError("fora")
    monkeypatch.setattr(api, "_get", cai)
    assert [api.linhas_da_parada(567) for _ in range(3)] == [[], [], []] and len(pedidos) == 1


@pytest.mark.parametrize("codigo,sim", [(10, True), (4, True), ("10", True), (6, False), (1, False),
                                        (0, False), (None, False)])
def test_codigo_de_acessivel(codigo, sim):
    assert api.acessivel({"tpAcess": codigo}) is sim


def test_ponto_mostra_linhas_sem_onibus_e_o_acessivel(m, monkeypatch):      # noqa: F811
    monkeypatch.setattr(api, "linhas_da_parada", lambda c: ["85A"])
    m.bus = {"b1": 1000}
    m.motor.ciclo()
    m.previsoes = [{"prev": "9 Minutos", "sgLin": "020", "numVeicGestor": "x9", "tpAcess": 6},
                   {"prev": "7 Minutos", "sgLin": "001", "numVeicGestor": "b1", "tpAcess": 10}]
    r = no_ponto(m)
    assert "85A" in r["linhas"] and len(r["linhas"]) == 2       # e a acompanhada
    todos = {o["id"]: o["acessivel"] for o in r["vindo"] + [r["destaque"]]}
    assert todos == {"b1": True, "x9": False}


@pytest.fixture
def perto(cid, monkeypatch):        # noqa: F811
    """A busca da cidade acha um ponto na origem (4000) e um no destino (10000)."""
    monkeypatch.setattr(api, "paradas_proximas", lambda lat, lon, *a: [
        {"cod": x, "nome": f"P{x}", "lat": p(x)[0], "lon": p(x)[1]} for x in (4000, 10000)])
    return cid


def rota(m):        # noqa: F811
    return planejador.planejar(m.motor, p(10000, 200))


def test_rota_diz_o_que_falta_e_passa_na_frente(perto, monkeypatch):
    monkeypatch.setattr(api, "linhas_da_parada", lambda c: ["3", "5"] if int(c) == 4000 else ["3"])
    perto.motor.ciclo()
    r = rota(perto)
    assert r["faltam"] == {"dos_dois": ["003"], "outras": ["005"]}
    assert cidade._frente == ["3", "5"]         # a que pode ir direto vem antes
    cidade.passo()
    cidade.passo()
    assert rota(perto)["faltam"] == {"dos_dois": [], "outras": ["005"]}


def test_linha_sem_onibus_nao_volta_para_a_fila_a_cada_busca(perto, monkeypatch):
    monkeypatch.setattr(api, "linhas_da_parada", lambda c: ["5"])
    perto.motor.ciclo()
    rota(perto)
    cidade.passo()                              # a 005 não tinha ônibus: espera 2 h
    assert "5" in cidade._olhou and rota(perto)["faltam"]["dos_dois"] == ["005"] and cidade._frente == []


def test_conhecendo_todas_nao_pergunta(m, monkeypatch):     # noqa: F811
    monkeypatch.setattr(cidade, "sem_caminho", lambda: set())
    monkeypatch.setattr(api, "linhas_da_parada", lambda c: pytest.fail("consulta à toa"))
    m.motor.ciclo()
    assert rota(m)["faltam"] == {"dos_dois": [], "outras": []}


def test_pontos_de_um_lugar_somam_as_linhas(m, monkeypatch):        # noqa: F811
    monkeypatch.setattr(api, "linhas_da_parada", {1: ["53"], 2: ["85A", "53"]}.get)
    assert pontos._atendem(m.motor, ["1", "2"], []) == ["53", "85A"]

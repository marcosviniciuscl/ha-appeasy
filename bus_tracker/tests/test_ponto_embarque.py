"""Escolha do ponto de embarque: travessia que falta no mapa, folga, GPS e um ponto só."""

import pytest

from app.base import consultas, geo, rotas, siumobile as api, store, vias
from app.motor import engine
from test_viagem import Mundo, cartoes, hora, p


@pytest.fixture
def mundo(monkeypatch):
    return lambda **t: Mundo(monkeypatch, **t)


AVENIDA = geo.Rota([p(m) for m in range(0, 12001, 200)])


def volta(mp, extra=590, expressa=False):
    """Roteador que só acha uma travessia longe."""
    mp.setattr(rotas, "caminhada", lambda a, b: {
        "dist_m": geo.haversine(a, b) + extra, "pontos": [a, b], "fonte": "ruas"})
    mp.setattr(vias, "expressa", lambda p, t: expressa)


def anda(a, b, tracados=(AVENIDA,), acc=10):
    return rotas.ate_parada(a, b, tracados, acc)


# ------------------------------------------------------------ caminhada
def test_travessia_que_falta_no_mapa_usa_a_linha_reta(monkeypatch):
    volta(monkeypatch)
    x = anda(p(3965, 20), p(4000))               # ~40 m em linha reta, 630 m pelo mapa
    assert x["dist_m"] < 60 and x["extra_min"] == rotas.TRAVESSIA_MIN and x["fonte"] == "travessia"
    assert anda(p(3870, 20), p(4000))["dist_m"] < 180      # a 130 m vale igual


@pytest.mark.parametrize("expressa", [True, None])
def test_via_expressa_ou_sem_saber_mantem_a_rota_do_mapa(monkeypatch, expressa):
    volta(monkeypatch, expressa=expressa)
    assert anda(p(3965, 25), p(4000))["dist_m"] > 600
    assert anda(p(4000, 17), p(4000))["dist_m"] > 600      # pontos opostos do Contorno


def test_condominio_com_muro_mantem_a_volta(monkeypatch):
    volta(monkeypatch)
    assert anda(p(4000, 120), p(4000))["dist_m"] > 600     # a 120 m da rua do ônibus
    assert anda(p(3965, 20), p(4000), tracados=())["dist_m"] > 600


def test_dentro_da_margem_do_gps_nao_conclui_o_lado(monkeypatch):
    volta(monkeypatch, extra=100)
    assert anda(p(4000, 18), p(4000))["extra_min"] == 0
    assert anda(p(4000, 18), p(4000))["dist_m"] < 30
    assert anda(p(4000, 45), p(4000), acc=10)["dist_m"] > 140
    assert anda(p(4000, 45), p(4000), acc=65)["dist_m"] < 60       # GPS ruim, margem maior


def ruas(mp, tipos):
    """Nominatim falso: `tipos(metros para o lado)` dá o tipo da rua, ou um status de erro."""
    pedidos = []

    def get(url, params, **k):
        pedidos.append((float(params["lat"]), float(params["lon"])))
        t = tipos(round(float(params["lon"]) * 111195))

        class R:
            status_code = t if isinstance(t, int) else 200
            json = staticmethod(lambda: {"category": "highway", "type": t})
        return R
    mp.setattr(vias.requests, "get", get)
    mp.setattr(vias.time, "sleep", lambda s: None)
    mp.setattr(vias, "_tentar", {})
    return pedidos


def perguntar():
    antes = vias.expressa(p(4000), [AVENIDA])
    vias._fila.join()
    return antes, vias.expressa(p(4000), [AVENIDA])


def test_tipo_da_rua_em_segundo_plano_so_com_a_posicao_do_ponto(monkeypatch):
    pedidos = ruas(monkeypatch, lambda lado: "primary")
    assert perguntar() == (None, False)
    assert perguntar() == (False, False) and len(pedidos) == len(vias.AMOSTRAS_M)
    assert all(abs(lat - p(4000)[0]) < 1e-5 for lat, _ in pedidos)       # atravessado na rua
    d, = consultas.tela()["dias"]
    assert d["total"] == 0 and d["tipos"] == {"vias": 7}      # não conta como consulta à cidade


def test_ponto_na_marginal_acha_a_pista_expressa(monkeypatch):
    ruas(monkeypatch, lambda lado: "trunk" if 10 < lado < 25 else "tertiary")
    assert perguntar() == (None, True)


def test_falha_do_nominatim_nao_vira_resposta(monkeypatch):
    pedidos = ruas(monkeypatch, lambda lado: 629)
    assert perguntar() == (None, None) and len(pedidos) == 3
    assert perguntar() == (None, None) and len(pedidos) == 3      # espera antes de insistir


# ---------------------------------------------------------------- escolha
def melhor(*opcoes, atual=None):
    motor = engine.Motor(store._padroes(), lambda c: None)
    nomes = {n: {"n": n} for _, _, n in opcoes}
    return motor._melhor_parada([(f, pe, nomes[n]) for f, pe, n in opcoes], nomes.get(atual))[2]["n"]


def test_ponto_com_mais_folga_para_o_mesmo_onibus():
    assert melhor((-2, 5, "antes"), (1.5, 6, "depois")) == "depois"
    assert melhor((12, 1, "perto"), (19, 9, "longe")) == "perto"      # sobra tempo: não anda à toa
    assert melhor((-0.5, 1, "perto"), (0.3, 4, "longe")) == "longe"   # só um dá tempo
    assert melhor((-4, 3, "a"), (-3.5, 9, "b")) == "a"                # nenhum dá: o mais perto


def test_ponto_ja_dito_so_troca_se_for_claramente_melhor():
    assert melhor((3, 5, "novo"), (2, 5.5, "dito"), atual="dito") == "dito"
    assert melhor((4, 5, "novo"), (2, 5.5, "dito"), atual="dito") == "novo"
    assert melhor((9, 1, "novo"), (9, 4, "dito"), atual="dito") == "novo"
    # deixou de dar tempo no ponto dito, mas no outro também não melhora
    assert melhor((-3, 8, "novo"), (-2.5, 7, "dito"), atual="dito") == "dito"


# ------------------------------------------------------- a viagem de 29/12
def avenida_dupla(m, mp, expressa=False):
    """A pessoa do outro lado da avenida, a 40 m do P4000; o mapa manda dar a volta."""
    m.agora = hora(6, 20)
    m.pessoa(p(3965, 20))

    def osrm(a, b):
        extra = 590 if b[0] > a[0] else -600          # o ponto de trás parece mais perto
        return {"dist_m": max(380, geo.haversine(a, b) + extra), "pontos": [a, b], "fonte": "ruas"}
    mp.setattr(rotas, "caminhada", osrm)
    mp.setattr(vias, "expressa", lambda p, t: expressa)


def test_mapa_e_aviso_no_ponto_do_lado(mundo, monkeypatch):
    m = mundo()
    avenida_dupla(m, monkeypatch)
    vistos = []

    def passo(s):
        m.bus = {"b1": 1000 + s * 5}
        if s % 30 == 15 and m.motor.rastreios and m.motor.rastreios["t1"]["bus_id"]:
            t, = m.motor.estado_publico()["trajetos"]
            vistos.append((t["ponto"]["nome"], m.motor.rastreios["t1"]["ponto"]["nome"], t["bus_id"],
                           t["onibus"][0]["risco"]))
    m.rodar(hora(6, 20), hora(6, 29), passo)
    assert vistos and {v[:3] for v in vistos} == {("P4000", "P4000", "b1")}
    msgs = " ".join(x["msg"] for x in m.motor.log)
    assert "Não dá mais tempo" not in msgs and "Ponto mudou" not in msgs
    assert any("Você está no ponto" in d["message"] for _, d in cartoes(m))


def test_via_expressa_nao_manda_atravessar(mundo, monkeypatch):
    m = mundo()
    avenida_dupla(m, monkeypatch, expressa=True)
    m.bus = {"b1": 1000}
    m.motor.ciclo()
    t, = m.motor.estado_publico()["trajetos"]
    assert t["fonte"] == "ruas" and t["ponto"]["dist_m"] >= 380


def test_onibus_que_passou_do_ponto_perto_da_tempo_no_seguinte(mundo):
    m = mundo()
    m.agora = hora(6, 25)
    m.pessoa(p(4300, 0))                 # P4000 a 300 m para trás, P5000 a 700 m
    m.bus = {"b1": 1000}
    m.motor.ciclo()
    assert m.motor.estado_publico()["trajetos"][0]["ponto"]["nome"] == "P4000"


def test_no_maximo_uma_previsao_da_cidade_por_linha(mundo, monkeypatch):
    m = mundo()
    m.agora = hora(6, 25)
    m.pessoa(p(3500, 0))
    pedidas = set()
    monkeypatch.setattr(api, "previsoes_recentes", lambda c, ttl=60: pedidas.add(c) or [])
    m.bus = {"b1": 1000, "b2": 2000, "b3": 3000}
    m.motor.ciclo()
    m.motor.estado_publico()
    assert len(pedidas) == 1

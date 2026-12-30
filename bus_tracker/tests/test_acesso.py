"""Ônibus que chega por ruas fora do traçado, e ponto que falta na lista da variação."""

import json

import pytest

import acesso
import engine
import geo
import rotas
from test_viagem import hora, livre, mundo, p, trajeto_no_mapa  # noqa: F401

ROTA = geo.Rota([p(m) for m in range(0, 12001, 200)])       # sul-norte
V = 5                                                       # m/s


def por_fora(s):
    """Vem do leste numa rua transversal e entra no traçado aos 2 km, em 600 s."""
    m = s * V
    return p(2000, 3000 - m) if m < 3000 else p(2000 + m - 3000)


def pelas_ruas(a, b):
    lado = a[1] * engine.geo.R_TERRA * 3.14159265 / 180
    return [list(a), list(p(2000, 0)), list(b)] if lado > 1 else [list(a), list(b)]


def anda(vid="a", ini=0.0, passo=30):
    for s in range(0, 601, passo):
        pos = por_fora(s)
        if s < 600:
            acesso.registrar(vid, "1", 7, pos, ini + s)
    acesso.entrou(vid, 2000, ini + 600)


def test_sem_viagem_medida_a_distancia_vem_das_ruas(monkeypatch):
    pedidos = []
    monkeypatch.setattr(rotas, "de_carro", lambda a, b: pedidos.append(a) or pelas_ruas(a, b))
    for s in range(0, 540, 30):
        x = acesso.prever("a", "1", 7, ROTA, por_fora(s), 270, 1000 + s)
        assert x["s"] == pytest.approx(2000, abs=60) and not x["medido"]
        assert x["dist"] == pytest.approx(3000 - s * V, abs=60)
        assert x["seg"] == pytest.approx(x["dist"] / 5, abs=1)         # 18 km/h
    assert len(pedidos) == 1        # seguindo o caminho, não pergunta de novo


def test_mapa_de_ruas_fora_do_ar_nao_derruba_a_previsao(monkeypatch):
    pedidos = []
    monkeypatch.setattr(rotas, "de_carro", lambda a, b: pedidos.append(a))
    for s in range(0, 120, 15):
        x = acesso.prever("a", "1", 7, ROTA, por_fora(s), 270, 1000 + s)
        assert x["dist"] == pytest.approx((3000 - s * V) * 1.3, abs=5)
    assert len(pedidos) == 2


def test_com_tres_viagens_vale_o_tempo_medido(monkeypatch):
    agora = acesso.time.time()
    anda(ini=agora - 9000)
    anda(ini=agora - 6000)
    assert not acesso.prever("b", "1", 7, ROTA, por_fora(300), 270, agora)["medido"]
    anda(ini=agora - 3000)
    x = acesso.prever("b", "1", 7, ROTA, por_fora(300), 270, agora)
    assert x["medido"] and x["seg"] == pytest.approx(300, abs=5) and x["s"] == 2000
    # na mesma rua, indo para o outro lado, a medida não serve; em outro lugar também não
    assert not acesso.prever("b", "1", 7, ROTA, por_fora(300), 90, agora)["medido"]
    assert not acesso.prever("b", "1", 7, ROTA, p(6000, 1500), 270, agora)["medido"]
    acesso.limpar()
    acesso.carregar()
    assert acesso.prever("b", "1", 7, ROTA, por_fora(300), 270, agora)["medido"]


def test_parado_conta_desde_a_chegada():
    agora = acesso.time.time()
    for k in range(3):
        ini = agora - 9000 + k * 2000
        for t, m in ((0, 1000), (30, 1000), (300, 1000), (330, 800), (400, 400)):
            acesso.registrar("a", "1", 7, p(2000, m), ini + t)
        acesso.entrou("a", 2000, ini + 500)
    x = acesso.prever("b", "1", 7, ROTA, p(2000, 1000), 270, agora)
    assert x["seg"] == pytest.approx(500, abs=1)


@pytest.fixture
def vindo(mundo, monkeypatch):  # noqa: F811
    m = livre(mundo)
    monkeypatch.setattr(rotas, "de_carro", pelas_ruas)
    m.pos = None
    monkeypatch.setattr(engine.api, "veiculos_do_itinerario", lambda c: [
        {"numVeicGestor": "b1", "lat": m.pos[0], "long": m.pos[1], "flagAnimacao": "true"}] if m.pos else [])
    return m


def test_onibus_por_fora_aparece_com_a_hora_do_caminho_todo(vindo):
    m = vindo
    m.rodar(hora(17, 30), hora(17, 32), lambda s: setattr(m, "pos", por_fora(s)))
    t = trajeto_no_mapa(m)
    assert t["bus_id"] == "b1"
    b = t["onibus"][0]
    # faltam 2.400 m por fora e 2.000 m no traçado, até o ponto dos 4 km
    assert b["dist_m"] == pytest.approx(4400, abs=100) and b["eta_min"] == pytest.approx(14.7, abs=1)
    assert b["aprox"] and b["trecho"][0] == pytest.approx(por_fora(120), abs=1e-4)
    assert json.dumps(m.motor.estado_publico())


def test_por_fora_nao_avisa_que_chegou_nem_que_passou(vindo):
    m = vindo
    m.pessoa(p(2000, -20))
    m.rodar(hora(17, 30), hora(17, 38), lambda s: setattr(m, "pos", por_fora(s)))
    assert not [d for _, d in m.avisos() if "chegando" in d["message"] or "passou" in d["message"]]


def test_depois_de_entrar_vale_o_tracado_e_a_viagem_fica_guardada(vindo):
    m = vindo
    m.cfg["ajustes"]["aprender_percurso"] = True
    m.rodar(hora(17, 30), hora(17, 42), lambda s: setattr(m, "pos", por_fora(s)))
    b = m.motor.onibus["b1"]
    assert b["entrou"] and not b["acesso"] and b["s"] == pytest.approx(2600, abs=100)
    v, = acesso._viagens["1|7"]
    assert v["s"] == pytest.approx(2000, abs=200) and v["p"][0][2] == pytest.approx(600, abs=60)


def test_quem_vai_para_o_terminal_segue_como_antes(vindo, monkeypatch):
    m = vindo
    monkeypatch.setattr(rotas, "de_carro", lambda a, b: [list(a), list(p(0)), list(b)])
    m.rodar(hora(17, 30), hora(17, 31), lambda s: setattr(m, "pos", p(-1500 + s)))
    b = m.motor.onibus["b1"]
    assert b["acesso"] is None and b["s"] == 0


def test_ponto_que_falta_vem_de_outra_variacao():
    def item(lado, cod_it=10, rota=ROTA, s=4000, cod=1):
        return ({"cod": cod, "nome": "x", "lat": p(4000)[0], "lon": p(0, lado)[1]}, cod_it, s, 9000, rota)
    longe = ({"cod": 9, "nome": "y", "lat": p(6000)[0], "lon": p(0, 5)[1]}, 20, 6000, 9000, ROTA)
    x, = [e for e in engine._emprestar([item(5), longe]) if e[1] == 20]
    assert x[0]["cod"] == 1 and x[2] == pytest.approx(4000, abs=1) and x[3] == 9000

    def falta(*paradas):
        return not [e for e in engine._emprestar(list(paradas)) if e[1] == 20 and e[0]["cod"] == 1]
    assert falta(item(-5), longe)                   # à esquerda: é a calçada contrária
    assert falta(item(20), longe)                   # outra rua
    volta = geo.Rota([p(m) for m in range(12000, -1, -200)])
    assert falta(item(5, rota=volta, s=8000), longe)        # a outra variação passa voltando
    assert falta(item(5), longe, item(8, cod_it=20, cod=2))         # já tem uma parada ali
    antes = (*longe[:3], 3000, ROTA)
    assert falta(item(5), antes)                    # depois do destino


def test_ponto_emprestado_atende_e_nao_consulta_a_cidade(mundo, monkeypatch):  # noqa: F811
    m = livre(mundo)
    todas = engine.api.paradas_do_itinerario(0)
    monkeypatch.setattr(engine.api, "itinerarios_da_linha", lambda *a: [1, 2])
    monkeypatch.setattr(engine.api, "paradas_do_itinerario",
                        lambda c: [x for x in todas if c == 1 or x["cod"] > 7000])
    monkeypatch.setattr(engine.api, "veiculos_do_itinerario", lambda c: m._veiculos(c) if c == 2 else [])
    pedidas = []
    monkeypatch.setattr(engine.api, "previsoes_da_parada", lambda c, a=False: pedidas.append(c) or [])
    m.pessoa(p(4000, 100))
    m.rodar(hora(17, 30), hora(17, 33), lambda s: m.bus.update(b1=s * 5))
    t = trajeto_no_mapa(m)
    assert t["bus_id"] == "b1" and t["onibus"][0]["ponto"]["cod"] == 4000
    assert not pedidas

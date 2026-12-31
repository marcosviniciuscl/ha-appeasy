"""Filtro de embarque: contas puras e viagens simuladas ao lado das regras de hoje."""

import json

import pytest

from app.viagem import embarque
from test_viagem import Mundo, circulando, hora, p, viagem_completa
from app.viagem.viagem import Fix

V = 25 / 3.6


@pytest.fixture
def mundo(monkeypatch):
    return lambda **t: Mundo(monkeypatch, **t)


def onibus(x0, ate, atraso=0, passo=30, lado=0.0):
    """Trilha de um ônibus a 25 km/h; em t=0 está a `x0` metros do ponto da pessoa."""
    return [(t, *p(5000 + x0 + (t - atraso) * V, lado)) for t in range(-600, ate + 1, passo)]


def pessoa(*leituras, acc=20):
    return [Fix(t, *p(5000 + m, lado), acc, None) for t, m, lado in leituras]


ESPERA = [(-300, 5, 0), (-120, -8, 5)]


# ------------------------------------------------------------------ filtro
def test_uma_posicao_junto_do_onibus_ja_confirma():
    e = embarque.estimar(pessoa(*ESPERA, (120, 120 * V, 8)), {"b1": onibus(0, 150)})
    assert e["bus"] == "b1" and e["embarcou"] > embarque.CONFIRMA


def test_onibus_que_vai_e_volta_confirma_mesmo_perto_em_linha_reta():
    # caso real: 251 m em linha reta entre as posições, e `trecho_junto` exige 300 m
    ida = [(t, *p(5000 + (t if t <= 120 else 240 - t) * V)) for t in range(-300, 211, 30)]
    e = embarque.estimar(pessoa(*ESPERA, (30, 30 * V, 5), (205, 35 * V, 5)), {"b1": ida})
    assert e["bus"] == "b1" and e["embarcou"] > embarque.CONFIRMA


@pytest.mark.parametrize("acc", [10, 20, 40, 70])
@pytest.mark.parametrize("quando", [[20], [10, 25, 40, 55], [45, 150], range(0, 90, 15)])
@pytest.mark.parametrize("congelado", [False, True])
def test_ficar_no_ponto_nunca_confirma(acc, quando, congelado):
    # muitas leituras enquanto o ônibus passa não podem somar uma chance nova cada uma
    trilha = onibus(0, 420)
    if congelado:
        trilha = [q if q[0] <= 0 else (q[0], *p(5000)) for q in trilha]
    fixes = pessoa(*ESPERA, *[(t, 8 * (-1) ** i, 5) for i, t in enumerate(quando)], (300, 4, 4), acc=acc)
    es = [embarque.estimar(fixes[:n], {"b1": trilha})["embarcou"] for n in range(1, len(fixes) + 1)]
    assert max(es) < .85
    assert congelado or es[-1] < .05


def test_onibus_parado_ao_lado_da_pessoa_nao_confirma():
    parado = {"b1": [(t, *p(5010)) for t in range(-300, 1201, 30)]}
    fixes = pessoa(*[(t, (t // 60) % 7 - 3, 4) for t in range(-300, 1200, 100)])
    for n in range(1, len(fixes) + 1):
        assert embarque.estimar(fixes[:n], parado)["embarcou"] < embarque.CONFIRMA


def test_carona_por_outra_rua_nao_e_embarque():
    e = embarque.estimar(pessoa(*ESPERA, (60, 0, 500), (180, 100, 1500)), {"b1": onibus(0, 200)})
    assert e["embarcou"] < .05 and e["p"]["outro"] > .8


def test_onibus_que_nao_passou_pela_pessoa_nao_conta():
    longe = {"b1": onibus(0, 150, lado=600)}
    assert embarque.estimar(pessoa(*ESPERA, (120, 0, 300)), longe)["embarcou"] < .05


def test_dois_onibus_separados_por_dois_minutos():
    trilhas = {"b1": onibus(0, 200), "b2": onibus(0, 200, atraso=120)}
    e = embarque.estimar(pessoa(*ESPERA, (180, 180 * V, 5)), trilhas)
    assert e["bus"] == "b1" and e["p_bus"] > embarque.CONFIRMA


def test_posicao_do_onibus_que_chega_depois_refaz_a_conta():
    fixes = pessoa(*ESPERA, (170, 170 * V, 5))
    antes = embarque.estimar(fixes, {"b1": onibus(0, 100)})["embarcou"]
    assert antes < embarque.CONFIRMA < embarque.estimar(fixes, {"b1": onibus(0, 180)})["embarcou"]


def test_walking_dentro_do_onibus_nao_derruba():
    fixes = pessoa(*ESPERA, (120, 120 * V, 8), (300, 300 * V, 8))
    e = embarque.estimar(fixes, {"b1": onibus(0, 330)}, [(-300, "stationary"), (110, "walking")])
    assert e["embarcou"] > embarque.CONFIRMA


def test_sem_posicao_ou_sem_onibus():
    assert embarque.estimar([], {}) is None
    e = embarque.estimar(pessoa(*ESPERA), {})
    assert e["bus"] is None and e["embarcou"] == 0


# ----------------------------------------------------------- pedido de posição
def test_pede_a_posicao_duas_vezes_e_so_depois_que_o_onibus_passou():
    fix, trilha, pedidos = pessoa(*ESPERA)[-1], onibus(0, 900), []
    for agora in range(-100, 900, 15):
        visto = {"b1": [q for q in trilha if q[0] <= agora]}
        if embarque.hora_de_pedir(fix, visto, pedidos, agora):
            pedidos.append(agora)
    assert len(pedidos) == 2 and 45 <= pedidos[0] <= 90 and 150 <= pedidos[1] <= 180


def test_nao_pede_se_ja_chegou_posicao_nem_passa_do_limite():
    trilhas = {"b1": onibus(0, 90)}
    fix = pessoa(*ESPERA)[-1]
    assert embarque.hora_de_pedir(fix, trilhas, [], 75)
    assert not embarque.hora_de_pedir(fix, trilhas, [-3000, -2000, -1000], 75)
    assert not embarque.hora_de_pedir(pessoa((70, 3, 3))[0], trilhas, [], 75)


# ------------------------------------------------------------ dentro do app
@pytest.mark.parametrize("gps_s", [60, 150, 300])
def test_compara_com_as_regras_sem_mudar_a_viagem(mundo, monkeypatch, gps_s):
    m = mundo()
    m.rodar(hora(6, 20), hora(7, 30), viagem_completa(m, gps_s))
    v, = embarque.listar()
    assert v["filtro"][1] == v["regras"][1] == "b1" and v["resultado"] == "chegou ao destino"
    assert v["filtro"][0] <= v["regras"][0]
    assert v["gabarito"]["bus"] == "b1" and v["gabarito"]["fonte"] == "trajeto"
    r = embarque.resumir([v])
    assert r["embarques"] == r["filtro"]["certos"] == r["regras"]["certos"] == 1
    # as mesmas notificações de uma viagem sem o filtro
    outro = mundo()
    monkeypatch.setattr(outro.motor, "_filtro_em_paralelo", lambda *a: None)
    outro.rodar(hora(6, 20), hora(7, 30), viagem_completa(outro, gps_s))
    assert [(a, d["message"]) for a, d in outro.envios] == [(a, d["message"]) for a, d in m.envios]
    assert m.motor._envios == outro.motor._envios      # o pedido de GPS não entra na cota


def test_quem_fica_no_ponto_nao_embarca_e_pede_no_maximo_tres_por_hora(mundo):
    m = mundo()
    anda = circulando(m)

    def passo(s):
        anda(s)
        if s % 1200 == 0:         # o iPhone parado fica muito tempo sem mandar nada
            m.pessoa(p(4000 + s / 200, 10))
    m.rodar(hora(6), hora(7, 15), passo)
    assert m.pedidos_gps
    for a in m.pedidos_gps:
        assert sum(1 for b in m.pedidos_gps if 0 <= (b - a).total_seconds() < 3600) <= 3
    assert all(v["filtro"] is None for v in embarque.listar())


def test_celular_que_responde_ao_pedido(mundo):
    m = mundo()
    base, chegou = viagem_completa(m, 1e9), set()

    def passo(s):
        base(s)
        for a in m.pedidos_gps:
            if a not in chegou:
                chegou.add(a)
                x = 1000 + s * V
                m.pessoa(p(min(max(4000, x), 10000), 15), acc=30)
    m.rodar(hora(6, 20), hora(7, 30), passo)
    v = embarque.listar()[-1]
    assert v["pedidos"] and v["pedidos"][0][1] is not None
    assert v["filtro"][1] == "b1"
    # o ônibus passa no ponto 432 s depois das 6h20
    assert v["filtro"][0] - (hora(6, 20).timestamp() + 432) < 120


@pytest.mark.parametrize("servico,pede", [("telegram", False), ("notify.mobile_app_x", True)])
def test_pedido_so_vai_para_o_app_do_ha(mundo, servico, pede):
    m = mundo()
    m.agora = hora(6)
    m.cfg["pessoas"][0]["notify"] = servico
    m.pessoa(p(4000, 10))
    m.rodar(hora(6), hora(7, 15), circulando(m))
    assert bool(m.pedidos_gps) == pede


def test_nada_de_posicao_no_disco(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(7, 30), viagem_completa(m, 60))
    v, = embarque.listar()
    assert set(v) == {"inicio", "fim", "pessoa", "trajeto", "resultado", "regras", "filtro",
                      "maior", "gabarito", "pedidos", "respostas", "leituras"}
    assert all(set(x) == {"ts", "acc", "andou", "d"} for x in v["leituras"])
    assert "lat" not in json.dumps(v)


def test_filtro_sobrevive_a_reinicio(mundo):
    m = mundo()
    passo = viagem_completa(m, 60)

    def com_reinicio(s):
        if s == 600:
            m.reiniciar()
        passo(s)
    m.rodar(hora(6, 20), hora(7, 30), com_reinicio)
    v, = embarque.listar()
    assert v["filtro"][1] == v["gabarito"]["bus"] == "b1"


def test_erro_no_filtro_nao_para_a_viagem(mundo, monkeypatch):
    m = mundo()
    monkeypatch.setattr(embarque, "estimar", lambda *a: 1 / 0)
    with pytest.raises(AssertionError):       # o Mundo acusa o erro registrado
        m.rodar(hora(6, 20), hora(7, 30), viagem_completa(m, 60))
    assert m.titulos().count("🏁 Chegando ao destino") == 1
    assert sum("filtro de embarque" in x["msg"] for x in m.motor.log) == 1


# ----------------------------------------------------------------- gabarito
def registro(ds, respostas=()):
    return {**embarque.novo(), "respostas": [list(r) for r in respostas], "leituras": [
        {"ts": i * 60, "acc": 10, "andou": 800 if i else 0, "d": {"b1": d}}
        for i, d in enumerate(ds)]}


def test_gabarito():
    assert embarque.gabarito(registro([2000, 10, 20, 30]))["bus"] == "b1"
    assert embarque.gabarito(registro([2000, 10, 20, 900])) is None
    assert embarque.gabarito(registro([2000, 900], [(5, True, "b7")]))["bus"] == "b7"
    assert embarque.gabarito(registro([2000, 900], [(5, False, "b7")])) == {
        "bus": None, "entre": None, "fonte": "resposta"}


def test_grava_e_le(monkeypatch, tmp_path):
    monkeypatch.setattr(embarque, "ARQ", str(tmp_path / "e.jsonl"))
    monkeypatch.setattr(embarque, "DIR_DADOS", str(tmp_path))
    embarque.limpar()
    embarque.fechar(registro([10, 20, 30, 40]), {"inicio": 1, "pessoa_id": "m"}, "fim")
    (tmp_path / "e.jsonl").open("a").write('{"cort')
    antes = embarque.listar()
    embarque.limpar()
    embarque.carregar()
    assert embarque.listar() == antes and len(antes) == 1
    embarque.limpar()

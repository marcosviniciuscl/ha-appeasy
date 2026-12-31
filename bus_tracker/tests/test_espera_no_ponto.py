"""A viagem segue aberta enquanto a pessoa espera no ponto (rota inventada, ver test_viagem)."""

from datetime import timedelta

import pytest

from app.viagem import embarque
from test_viagem import Mundo, hora, p

MS = 25 / 3.6
PONTO = p(4000, 5)


@pytest.fixture
def mundo(monkeypatch):
    return lambda **t: Mundo(monkeypatch, **{"tipo_horario": "liberado", "horarios": ["06:10"], **t})


def esperar(m, ini, fim, onde=lambda s: PONTO, onibus=lambda s: {}, a_cada=300):
    """`onde(s)`: posição da pessoa ou None (o celular não mandou nada). Devolve quando a viagem existia."""
    vivas = []

    def passo(s):
        m.bus = onibus(s)
        pos = onde(s) if s % a_cada == 0 else None
        if pos:
            m.pessoa(pos)
        vivas.append((m.agora, "t1" in m.motor.rastreios))
    m.rodar(ini, fim, passo)
    return vivas


def fechou(vivas):
    ult = max((a for a, v in vivas if v), default=None)
    return None if ult is None or ult == vivas[-1][0] else ult


def test_no_ponto_passa_dos_60_min_e_para_em_5_h(mundo):
    m = mundo()
    fim = fechou(esperar(m, hora(6), hora(12)))
    assert hora(11, 9) <= fim <= hora(11, 11)


def test_celular_calado_no_ponto_nao_fecha(mundo):
    """Uma posição só, ao chegar: parado, o iPhone fica horas sem mandar outra."""
    m = mundo()
    assert fechou(esperar(m, hora(6), hora(9), lambda s: PONTO if s == 0 else None)) is None


def test_longe_do_ponto_valem_os_60_min(mundo):
    m = mundo()
    fim = fechou(esperar(m, hora(6), hora(9), lambda s: p(4000, 400)))
    assert hora(7, 8) <= fim <= hora(7, 11)


def test_saiu_do_ponto_fecha_depois_de_10_min(mundo):
    m = mundo()
    fim = fechou(esperar(m, hora(6), hora(9), lambda s: PONTO if s < 5400 else p(4000, 600)))
    assert hora(7, 38) <= fim <= hora(7, 42)
    assert any("saiu do ponto sem embarque" in x["msg"] for x in m.motor.log)


def test_embarca_depois_dos_60_min(mundo):
    """O caso real: o horário acaba e o ônibus passa 1 min depois, com posições a cada 5 min."""
    m = mundo()
    ini, sai = hora(6), 4260            # embarca às 07:11
    esperar(m, ini, hora(7, 22), lambda s: PONTO if s < sai else p(4000 + (s - sai) * MS, 5),
            lambda s: {"b1": 4000 + (s - sai) * MS} if 0 <= 4000 + (s - sai) * MS <= 12000 else {})
    r = m.motor.rastreios["t1"]
    assert r["a_bordo"] and r["bus_id"] == "b1"


def test_casa_ao_lado_do_ponto_nao_e_espera(mundo):
    m = mundo()
    m.cfg["casa"] = {"lat": PONTO[0], "lon": PONTO[1], "raio": 100}
    fim = fechou(esperar(m, hora(6), hora(9)))
    assert hora(7, 8) <= fim <= hora(7, 11)


def test_limite_do_trajeto_continua_valendo(mundo):
    m = mundo(limite="08:00")
    fim = fechou(esperar(m, hora(6), hora(9)))
    assert hora(7, 58) <= fim <= hora(8, 1)


def test_parar_nao_volta(mundo):
    m = mundo()
    esperar(m, hora(6), hora(7, 30))
    m.motor.tratar_acao("PARAR|t1")
    assert not any(v for _, v in esperar(m, hora(7, 30, 28), hora(8, 30)))


def test_reinicio_no_meio_da_espera(mundo):
    m = mundo()
    esperar(m, hora(6), hora(7, 30))
    m.reiniciar()
    assert fechou(esperar(m, hora(7, 30), hora(8, 30))) is None


def test_quero_chegar_segue_no_ponto(mundo):
    m = mundo(tipo_horario="chegar", horarios=["07:00"])
    passa = lambda s: {"b1": 4000 + (s - 4800) * MS} if 0 <= 4000 + (s - 4800) * MS <= 12000 else \
        ({"b0": 3000 + s} if s < 3600 else {})
    esperar(m, hora(6), hora(7, 19), onibus=passa)
    assert m.motor.rastreios["t1"]["bus_id"] == "b1"


def test_horas_de_espera_nao_gastam_a_cota(mundo):
    """Um ônibus a cada 20 min passa sem a pessoa subir, com a previsão mudando sempre."""
    def onibus(s):
        x = (s % 1200) * MS * (0.8 + 0.2 * ((s // 90) % 2))
        return {f"b{int(s // 1200)}": x} if x <= 12000 else {}
    m = mundo()
    vivas = esperar(m, hora(6), hora(11), onibus=onibus)
    assert fechou(vivas) is None
    depois = [d for a, d in m.avisos() if a >= hora(7, 10)]
    sons = [d for d in depois if (d["data"].get("push") or {}).get("interruption-level") == "time-sensitive"]
    assert len(depois) <= 70 and len(sons) <= 16


def test_gps_pedido_mesmo_com_o_filtro_certo(mundo, monkeypatch):
    """O filtro acerta antes das regras; o pedido continua até elas confirmarem."""
    m = mundo()
    monkeypatch.setattr(embarque, "PEDIR_APOS_S", (45, 150))
    sai = 1800
    esperar(m, hora(6, 5), hora(6, 40), lambda s: PONTO if s < sai else p(4000 + 250, 5) if s == sai + 30 else None,
            lambda s: {"b1": 4000 + (s - sai) * MS} if 0 <= 4000 + (s - sai) * MS <= 12000 else {}, a_cada=30)
    r = m.motor.rastreios["t1"]
    assert r["filtro"]["confirmou"] and not r["a_bordo"]
    assert any(a.timestamp() >= r["filtro"]["confirmou"][0] for a in m.pedidos_gps)
    assert len(m.pedidos_gps) <= embarque.PEDIDOS_HORA

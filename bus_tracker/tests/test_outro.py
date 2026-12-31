"""Van, carona ou carro durante a espera do ônibus (rota inventada, ver test_viagem)."""

from datetime import timedelta

import pytest

from app.viagem import entidades, rotina
from test_viagem import Mundo, hora, p

MS = 30 / 3.6
SAI = 1200               # a van passa às 06:20


@pytest.fixture
def mundo(monkeypatch):
    return lambda **t: Mundo(monkeypatch, **{"tipo_horario": "liberado", "horarios": ["06:10"], **t})


def onde(s, para=None):
    """No ponto até a van; depois pelo mesmo caminho da linha, até `para` metros da rota."""
    if s < SAI:
        return p(4000, 5)
    return p(min(4000 + (s - SAI) * MS, para or 12000), 5)


def ir(m, fim, pos=onde, onibus=lambda s: {"b1": 100.0 + s % 60}, a_cada=60):
    vistos = []

    def passo(s):
        m.bus = onibus(s)
        if s % a_cada == 0 and pos(s):
            m.pessoa(pos(s))
        r = m.motor.rastreios.get("t1") or {}
        vistos.append((m.agora, bool(r.get("outro")), bool(r.get("a_bordo"))))
    m.rodar(hora(6), fim, passo)
    return vistos


def test_van_pelo_caminho_da_linha_nao_e_onibus(mundo):
    m = mundo()
    vistos = ir(m, hora(6, 28))
    r = m.motor.rastreios["t1"]
    assert r["outro"] and not any(b for _, _, b in vistos)
    entrou = next(a for a, o, _ in vistos if o)
    assert hora(6, 20) < entrou <= hora(6, 25)
    # chega ao destino (6 km a 30 km/h) às 06:32
    assert abs(r["outro"]["chega_ts"] - hora(6, 32).timestamp()) < 90
    e = m.motor.estado_publico()
    assert e["lugares"][0]["outro"] and not e["trajetos"][0]["bus_ids"]


def test_chegou_encerra_sem_som(mundo):
    m = mundo()
    antes = len(m.avisos())
    ir(m, hora(6, 45), lambda s: onde(s, 10000))
    assert "t1" not in m.motor.rastreios
    assert any("chegou em outro transporte" in x["msg"] for x in m.motor.log)
    assert not any("Chegando" in d["title"] or "descer" in d["title"] for _, d in m.avisos()[antes:])


def test_parou_no_caminho_volta_a_procurar(mundo):
    m = mundo()
    vistos = ir(m, hora(6, 45), lambda s: onde(s, 7000))        # para às 06:26
    volta = max(a for a, o, _ in vistos if o)
    assert hora(6, 30) <= volta <= hora(6, 34)
    assert not (m.motor.rastreios.get("t1") or {}).get("outro")


def test_transito_lento_nao_tira_do_outro(mundo):
    m = mundo()

    def pos(s):
        d = s - SAI
        return p(4000, 5) if d < 0 else p(4000 + min(d, 300) * MS + max(0, d - 300) * 1.2, 5)
    vistos = ir(m, hora(6, 45), pos)
    entrou = next(i for i, (_, o, _) in enumerate(vistos) if o)
    assert all(o for _, o, _ in vistos[entrou:])


@pytest.mark.parametrize("a_cada", [30, 60, 150, 300])
def test_no_onibus_nunca_vira_outro(mundo, a_cada):
    m = mundo()
    vistos = ir(m, hora(6, 31), a_cada=a_cada,
                onibus=lambda s: {"b1": max(0.0, 4000 + (s - SAI) * MS)})
    assert vistos[-1][2] and not any(o for _, o, _ in vistos)


def test_a_pe_nao_e_transporte(mundo):
    m = mundo()
    vistos = ir(m, hora(7), lambda s: p(4000 + max(0, s - SAI) * 1.4, 5))
    assert not any(o or b for _, o, b in vistos)


def test_cidade_fora_do_ar_nao_vira_outro(mundo):
    m = mundo()

    def pos(s):
        m.api_fora = s > SAI - 300
        return onde(s)
    assert not any(o for _, o, _ in ir(m, hora(6, 30), pos))


def test_onibus_de_outra_linha_ao_lado_nao_vira_outro(mundo):
    m = mundo()

    def pos(s):
        q = onde(s)
        m.motor.trilhas["z9"] = [(m.agora.timestamp() - d, *onde(max(0, s - d))) for d in range(300, -1, -30)]
        return q
    assert not any(o for _, o, _ in ir(m, hora(6, 30), pos))


def test_estou_num_onibus_segue_pelo_tracado(mundo):
    m = mundo()
    ir(m, hora(6, 27))
    assert m.motor.outro.era_onibus("t1") == {"ok": True}
    r = m.motor.rastreios["t1"]
    assert r["a_bordo"] and r["bus_id"] is None and "outro" not in r
    assert not m.motor.outro.era_onibus("t1")["ok"]


def test_avisos_param_e_sem_som(mundo):
    m = mundo()
    ir(m, hora(6, 30))
    desde = next(x["ts"] for x in m.motor.log if "outro transporte" in x["msg"])
    depois = [d for a, d in m.avisos() if a.timestamp() >= desde]
    assert len(depois) <= 1 and all("outro transporte" in d["message"] for d in depois)


def test_nao_ensina_a_linha(mundo):
    m = mundo()
    ir(m, hora(6, 45), lambda s: onde(s, 10000))
    ini = hora(6, 20).timestamp()
    f = rotina._pessoa("m")
    assert rotina._em_outro(f, {"i": ini, "f": ini + 720})
    assert not rotina._em_outro(f, {"i": ini + 3600, "f": ini + 4320})


def test_reinicio_no_meio_continua(mundo):
    m = mundo()
    ir(m, hora(6, 27))
    m.agora += timedelta(seconds=20)
    m.reiniciar()
    assert m.motor.rastreios["t1"]["outro"]


def test_celular_calado_e_perguntado_em_silencio(mundo):
    """Parado, o iPhone não manda nada: o app pede a posição e, sem resposta, desiste em 15 min."""
    m = mundo()
    vistos = ir(m, hora(6, 50), lambda s: onde(s) if s <= SAI + 360 else None)
    volta = max(a for a, o, _ in vistos if o)
    assert hora(6, 40) <= volta <= hora(6, 43)
    assert 1 <= len(m.pedidos_gps) <= 3


def test_sensor_de_voz_diz_outro_transporte(mundo):
    m = mundo()
    ir(m, hora(6, 28))
    partes = entidades.montar(m.motor, m.cfg["pessoas"][0], m.cfg["trajetos"][0], m.agora.timestamp())
    assert len(partes) == 4 and partes[0][0] == partes[3][0] == "em outro transporte"
    assert "Deve chegar em P10000 perto das 06:3" in partes[0][1]["resumo"]

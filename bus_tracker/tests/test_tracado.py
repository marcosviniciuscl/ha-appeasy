import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.base import geo, guardado, rotas
from app.memoria import desvios, percurso, tracado

M = 1 / 111320.0


def p(x, y=0.0):
    """x metros para leste, y para norte."""
    return (y * M, x * M)


ROTA = geo.Rota([p(i * 100) for i in range(31)])


def servico(lado, estraga=()):
    """Imita o encaixe: a rua fica `lado` metros ao norte. Pernas em `estraga` dão uma volta."""
    pedidos = []

    def consultar(pontos, raios):
        pedidos.append((pontos, raios))
        assert len(pontos) == len(raios) <= rotas.MAX_PONTOS
        na_rua = [(lado * M, q[1]) for q in pontos]
        pernas = []
        for a, b in zip(na_rua, na_rua[1:]):
            volta = [(300 * M, a[1])] if round(a[1] / M / 100) in estraga else [(a[0], (a[1] + b[1]) / 2)]
            pernas.append({"steps": [{"geometry": {"coordinates": [q[::-1] for q in [a, *volta, b]]}}]})
        return {"matchings": [{"legs": pernas}],
                "tracepoints": [{"matchings_index": 0, "waypoint_index": i} for i in range(len(pontos))]}
    consultar.pedidos = pedidos
    return consultar


def test_linha_vai_para_a_rua_e_o_s_nao_muda():
    s = servico(10)
    pontos, parte = tracado.encaixar(ROTA, s)
    forma = tracado.Forma(pontos)
    assert parte == pytest.approx(1) and len(pontos) == 2           # reta: só as pontas
    for m in (0, 555, 1234, 3000):
        assert geo.haversine(forma.ponto_em(m), p(m, 10)) < 5
    # do segundo bloco em diante, começa presa à pista em que o anterior terminou
    assert s.pedidos[0][1][0] == tracado.RAIO_M and s.pedidos[1][1][:3] == [tracado.RAIO_PRESO_M] * 3


def test_perna_que_da_uma_volta_fica_como_a_cidade_mandou():
    pontos, parte = tracado.encaixar(ROTA, servico(10, estraga={12}))
    assert parte == pytest.approx(29 / 30)
    assert max(q[1] for q in pontos) < 11 * M
    assert [q[0] for q in pontos] == sorted(q[0] for q in pontos)


def test_rua_longe_ou_sem_resposta_deixa_o_tracado():
    for s in (servico(40), lambda *_: {}):
        pontos, parte = tracado.encaixar(ROTA, s)
        assert parte == 0 and all(abs(q[1]) < M for q in pontos)


def test_trecho_usa_a_linha_guardada_e_a_da_cidade_enquanto_nao_ha():
    assert percurso.trecho(None, ROTA, 0, 200)[0] == [0, 0]
    guardado.por("ruas", tracado._chave(ROTA), tracado.encaixar(ROTA, servico(10))[0])
    t = percurso.trecho(None, ROTA, 150, 950)
    assert geo.haversine(t[0], p(150, 10)) < 2 and geo.haversine(t[-1], p(950, 10)) < 2
    # dentro de um desvio aprendido vale o caminho dos ônibus
    real = {"pontos": [(400, *p(400, 200)), (600, *p(600, 200))], "desvios": [(400, 600)]}
    t = percurso.trecho(real, ROTA, 0, 1000)
    assert [round(q[0] / M / 10) for q in t] == [1, 20, 20, 1]


def test_bloco_que_falha_nao_e_pedido_de_novo(monkeypatch):
    pedidos = []

    def encaixe(pontos, raios, **_):
        pedidos.append(pontos)
        if len(pedidos) == 3:
            raise OSError("caiu")
        return servico(10)(pontos, raios)
    monkeypatch.undo()
    monkeypatch.setattr(rotas, "encaixe", encaixe)
    monkeypatch.setattr(tracado, "PAUSA_S", 0)
    monkeypatch.setattr(guardado, "por", lambda g, k, v: feito.append((g, v)))
    feito, rota = [], geo.Rota(ROTA.pts)
    tracado._pedir("x", rota)
    tracado._pedir("x", rota)
    tracado._fila.join()
    assert len(feito) == 1 and len(pedidos) == len(list(tracado._blocos(31))) + 1


def test_desvio_confirmado_apaga_o_trecho_oficial():
    d = {"liga": [1000, 1100], "aprendendo": False, "pct": 100}
    assert desvios.partir([d], 3000) == ([(0.0, 1000), (1100, 3000)], [(1000, 1100)])
    for muda in ({"aprendendo": True}, {"pct": 60}, {"liga": None}):
        assert desvios.partir([{**d, **muda}], 3000) == ([(0.0, 3000)], [])


def test_desvio_encosta_na_linha_da_rota():
    guardado.por("ruas", tracado._chave(ROTA), tracado.encaixar(ROTA, servico(10))[0])
    pts, a, b = desvios._emendar(
        {"pts": [p(1012, 25), p(1200, 200), p(1390, 25)], "des": None, "a": 1000, "b": 1400}, ROTA)
    assert abs(a - 1012) < 3 and abs(b - 1390) < 3
    assert geo.haversine(pts[0], p(1012, 10)) < 3 and geo.haversine(pts[-1], p(1390, 10)) < 3
    longe = [p(1000, 200), p(1200, 200)]
    assert desvios._emendar({"pts": longe, "des": None, "a": 1000, "b": 1200}, ROTA) == (longe, None, None)

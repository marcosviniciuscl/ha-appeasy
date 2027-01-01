"""Desvios: o caminho que os ônibus fazem fora do traçado, com quantas viagens, e a previsão neles."""

import json
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.base import geo, rotas, siumobile as api, store
from app.memoria import aprendizado, desvios, percurso, saidas, tempos, voltas
from app.motor import comum, engine

TZ = ZoneInfo("America/Bahia")
GRAU_M = 111195.0
V = 25 / 3.6
K = "85|7"


def p(m, lado=0.0):
    return (m / GRAU_M, lado / GRAU_M)


# sobe 4 km por uma avenida, retorna e desce pela outra pista; aí vira à direita
ROTA = geo.Rota([p(0), p(4000), p(4000, -28), p(3000, -28), p(3000, 5000)])
RETORNO = [p(4000), p(4400), p(4400, -28), p(4000, -28)]       # o de verdade: 400 m depois
RELOGIO = [0.0]


@pytest.fixture(autouse=True)
def limpo(monkeypatch, tmp_path):
    for m, arq in ((voltas, "voltas.jsonl"), (tempos, "tempos.json"), (desvios, "desvios.json")):
        monkeypatch.setattr(m, "ARQ", str(tmp_path / arq))
    for m in (voltas, tempos):
        monkeypatch.setattr(m, "DIR_DADOS", str(tmp_path))
    RELOGIO[0] = quando(23, dia=30)
    for m in (voltas, tempos, desvios):
        monkeypatch.setattr(m.time, "time", lambda: RELOGIO[0])
    for m in (voltas, saidas, tempos, desvios):
        m.limpar()
    percurso._dados.clear()
    percurso.limpar_cache()
    monkeypatch.setattr(rotas, "pelas_ruas", lambda pts: None)


def quando(h, m=0, dia=30):
    return datetime(2026, 12, dia, h, m, tzinfo=TZ).timestamp()


def leituras(volta=True, fase=0.0, passo=30):
    """[(segundos, posição)] de uma viagem a 25 km/h."""
    meio = RETORNO[1:3] if volta else []
    linha = geo.Rota([p(0), p(4000), *meio, p(4000, -28), p(3000, -28), p(3000, 5000)])
    n = int(linha.comprimento / (V * passo))
    return [(i * passo, linha.ponto_em(fase + i * passo * V)) for i in range(n)]


def viagem(t0, volta=True, fase=0.0, vid="1", mede=False):
    for dt, pos in leituras(volta, fase):
        voltas.registrar(vid, "85", 7, ROTA, pos, t0 + dt)
        if mede:
            s, off = ROTA.projetar(pos)
            d = desvios.agora_em(voltas.fora_agora(vid))
            if d and d["resto"] is not None:            # como em Motor._ler_cidade
                tempos.esquecer(vid)
            elif off <= 400:
                tempos.registrar(vid, "85", 7, s, t0 + dt, 8)
    voltas.fechar_todas()


def semana(n=12, retos=0, mede=False):
    for i in range(n + retos):
        dia = 28 + i % 3
        viagem(quando(6 + i, dia=dia), i < n, fase=17.0 * i, vid=str(i), mede=mede)


def test_percentual_conta_so_quem_foi_visto_ali():
    semana(3, 1)
    # sinal congelado durante a volta: não diz nada
    ls = [(dt, pos) for dt, pos in leituras() if not 3700 < dt * V < 5100]
    for dt, pos in ls:
        voltas.registrar("x", "85", 7, ROTA, pos, quando(12) + dt)
    # esta parou antes de chegar no retorno
    for dt, pos in leituras()[:15]:
        voltas.registrar("y", "85", 7, ROTA, pos, quando(13) + dt)
    voltas.fechar_todas()
    assert len(voltas.listar(K)) == 6
    desvios.atualizar(K, ROTA, TZ)
    (d,) = desvios.do_mapa(K, TZ, ROTA)
    assert (d["foi"], d["total"], d["pct"]) == (3, 4, 75)
    assert not d["uso"] and tempos._dados.get(K) is None
    assert d["a"] == pytest.approx(4000, abs=30) and d["b"] == pytest.approx(4028, abs=30)
    assert d["mais_s"] == pytest.approx(828 / V, abs=35)


def test_viagem_gravada_antes_da_versao_entra_na_conta():
    semana(3)
    for v in voltas._viagens:
        del v["x"], v["g"]
        assert v["d"]
    desvios.atualizar(K, ROTA, TZ)
    (d,) = desvios.do_mapa(K, TZ, ROTA)
    assert (d["foi"], d["total"]) == (3, 3) and d["mais_s"] is None


def test_duas_viagens_ainda_nao_aparecem():
    semana(2)
    desvios.atualizar(K, ROTA, TZ)
    assert desvios.do_mapa(K, TZ, ROTA) == []


def test_depois_do_ponto_final_nao_e_desvio():
    for i in range(4):
        t = quando(8 + i)
        for j, pos in enumerate([ls[1] for ls in leituras(False)] + [p(3000, 5000 + 210 * x) for x in range(1, 6)]):
            voltas.registrar(str(i), "85", 7, ROTA, pos, t + 30 * j)
    voltas.fechar_todas()
    desvios.atualizar(K, ROTA, TZ)
    assert desvios.do_mapa(K, TZ, ROTA) == []
    assert desvios.depois_do_fim(voltas.listar(K), ROTA) == (4, 4)


def test_forma_das_ruas_e_pedida_uma_vez_e_recusada_se_nao_combina(monkeypatch):
    pedidos = []

    def ruas(pts):
        pedidos.append(pts)
        return resposta
    monkeypatch.setattr(rotas, "pelas_ruas", ruas)
    resposta = [p(3500), p(3500, 3000), p(4000, -28), p(3700, -28)]       # outro bairro
    semana(3)
    desvios.atualizar(K, ROTA, TZ)
    assert len(pedidos) == 1 and len(desvios.do_mapa(K, TZ, ROTA)) == 1
    assert not desvios._grupos[K][0]["ruas"]
    resposta = [p(3400), *RETORNO, p(3600, -28)]
    RELOGIO[0] += desvios.TENTAR_S + 60
    desvios.atualizar(K, ROTA, TZ)
    g = desvios._grupos[K][0]
    assert len(pedidos) == 2 and g["ruas"] and g["foi"] == 3
    assert g["forma"].comprimento == pytest.approx(828, abs=70)
    # viagem nova e reinício não pedem de novo
    viagem(quando(20), vid="n")
    desvios.atualizar(K, ROTA, TZ)
    desvios.limpar()
    desvios.carregar()
    desvios.atualizar(K, ROTA, TZ)
    assert len(pedidos) == 2 and desvios.do_mapa(K, TZ, ROTA)[0]["foi"] == 4


def confirmado(monkeypatch):
    monkeypatch.setattr(rotas, "pelas_ruas", lambda pts: [p(3400), *RETORNO, p(3600, -28)])
    semana(12, mede=True)
    recados = desvios.atualizar(K, ROTA, TZ)
    assert len(recados) == 1 and "entrou na previsão" in recados[0]
    # as viagens seguintes medem os trechos em volta sem a demora do desvio
    for i in range(6):
        viagem(quando(6 + i, dia=30), fase=31.0 * i, vid=f"n{i}", mede=True)
    desvios.atualizar(K, ROTA, TZ)


def test_confirmado_soma_o_tempo_uma_vez_so(monkeypatch):
    confirmado(monkeypatch)
    real = (4000 - 1000 + 828 + 1000) / V          # de 1000 m até 500 m depois da volta
    s1 = 5000 + 28 - 28
    assert tempos.segundos("85", 7, 1000, s1, 8) == pytest.approx(real, rel=.06)
    assert tempos.medido("85", 7, 1000, s1)[0] == pytest.approx(real, rel=.06)
    # quem não passa pelo desvio não paga por ele
    assert tempos.segundos("85", 7, 1000, 3000, 8) == pytest.approx(2000 / V, rel=.05)
    assert tempos.segundos("85", 7, 4400, 6400, 8) == pytest.approx(2000 / V, rel=.05)
    # o que sai para outro app não leva os trechos sem a demora
    assert not any(3500 < int(c.split("|")[0]) * 250 < 4500 for c in tempos.minhas()[K]["t"])


def test_deixa_de_valer_quando_param_de_fazer(monkeypatch):
    confirmado(monkeypatch)
    for i in range(14):
        viagem(quando(6, 30 + i, dia=30), False, vid=f"r{i}")
    recados = desvios.atualizar(K, ROTA, TZ)
    assert recados and "saiu" in recados[0] and tempos._dados[K]["x"] == []


def motor():
    m = engine.Motor(json.loads(json.dumps(store._padroes())), lambda c: None)
    m.cfg["ajustes"]["fuso"] = "America/Bahia"
    return m


def test_previsao_e_seta_durante_a_volta(monkeypatch):
    confirmado(monkeypatch)
    m, t0 = motor(), quando(22)
    alvo = ROTA.projetar(p(3300, -28))[0]           # ponto logo depois do retorno
    chega = (4000 + 828 + 700) / V
    erros, setas = [], {}
    for dt, pos in leituras():
        RELOGIO[0] = t0 + dt
        voltas.registrar("z", "85", 7, ROTA, pos, t0 + dt)
        s, off = ROTA.projetar(pos)
        b = {"id": "z", "linha": "85", "cod_it": 7, "s": s, "offset": off, "lat": pos[0], "lon": pos[1],
             "vel_kmh": 25, "em_movimento": True, "pos_ts": t0 + dt, "direcao": None, "rumo": None,
             "desvio": desvios.agora_em(voltas.fora_agora("z"))}
        d = dt * V
        if 4100 < d < 4700:
            assert b["desvio"]["resto"] is not None
            setas[d] = comum._rumo_mapa(b, ROTA)
        if 2000 < d < 5300:
            erros.append(abs(60 * m._eta(b, alvo)[0] - (chega - dt)))
    assert max(erros) < 30, erros
    assert [r for d, r in setas.items() if d < 4350] and all(
        geo.diferenca_rumo(r, 0 if d < 4350 else 180) < 45 for d, r in setas.items()
        if not 4350 < d < 4480), setas


def test_seta_fora_do_tracado_sem_desvio_conhecido():
    """O caso da captura: indo para leste, com o traçado já mandando voltar."""
    pos = p(4200)
    s, off = ROTA.projetar(pos)
    b = {"lat": pos[0], "lon": pos[1], "s": s, "offset": off, "rumo": 1.0, "direcao": None}
    assert comum._rumo_mapa(b, ROTA) == 1


def test_tela_da_memoria_por_horario(monkeypatch):
    monkeypatch.setattr(api, "rota_do_itinerario", lambda c: ROTA)
    monkeypatch.setattr(api, "paradas_do_itinerario", lambda c: [
        {"cod": m, "nome": f"P{m}", "lat": p(m)[0], "lon": 0.0} for m in (0, 2000, 3900)])
    for dia in (28, 29, 30):
        viagem(quando(8, dia=dia), True, vid="manha")
        viagem(quando(20, dia=dia), False, vid="noite")
    desvios.atualizar(K, ROTA, TZ)
    d = aprendizado.detalhe(K, 0, TZ)
    (x,) = d["caminhos"]
    assert x["perto"] == "P3900" and x["faixas"][""]["pct"] == 50
    assert x["faixas"]["4"] == {"foi": 3, "total": 3, "dias": 3, "aprendendo": False, "pct": 100}
    assert x["faixas"]["10"]["pct"] == 0 and d["alem_do_fim"] == (0, 6)
    json.dumps(d)


def test_viagem_real_de_29_12(monkeypatch):
    """085 13042, 13:34 a 13:38: posições lidas do HA, com o retorno 400 m depois do traçado."""
    rota = geo.Rota([(-12.25638, -38.93647), (-12.2564, -38.93463), (-12.25629, -38.93379), (-12.25636, -38.93282),
                     (-12.25642, -38.93098), (-12.25653, -38.93008), (-12.25656, -38.92914), (-12.25632, -38.92914),
                     (-12.25625, -38.93062), (-12.25621, -38.93202), (-12.25575, -38.93226), (-12.25309, -38.93268),
                     (-12.25046, -38.93333), (-12.24875, -38.93389), (-12.24626, -38.93495), (-12.24546, -38.93536)])
    lidas = [(0, -12.256385, -38.936801), (30, -12.25642, -38.932187), (60, -12.256488, -38.927608),
             (94, -12.256567, -38.925618), (120, -12.256323, -38.925777), (150, -12.256315, -38.926548),
             (180, -12.256333, -38.929157), (210, -12.2559, -38.932244), (240, -12.250796, -38.933214),
             (270, -12.247438, -38.934417)]
    for i in range(3):
        for dt, *pos in lidas:
            voltas.registrar("13042", "85", 7, rota, tuple(pos), quando(9 + i) + dt)
        voltas.fechar_todas()
    desvios.atualizar(K, rota, TZ)
    (d,) = desvios.do_mapa(K, TZ, ROTA)
    assert (d["foi"], d["total"]) == (3, 3) and 90 < d["mais_s"] < 160
    setas = {}
    for dt, *pos in lidas[:7]:
        voltas.registrar("13042", "85", 7, rota, tuple(pos), quando(15) + dt)
        a = desvios.agora_em(voltas.fora_agora("13042"))
        setas[dt] = a and a["rumo"]
    assert setas[60] == pytest.approx(90, abs=20) and setas[150] == pytest.approx(270, abs=20), setas
    assert setas[0] is None and setas[180] is None

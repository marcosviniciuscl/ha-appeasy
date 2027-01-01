"""Registro de cada viagem: passou, pulou ou não foi visto."""

import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.base import geo, siumobile as api
from app.memoria import aprendizado, percurso, saidas, tempos, voltas

TZ = ZoneInfo("America/Bahia")
GRAU_M = 111195.0
V = 25 / 3.6


def p(m, lado=0.0):
    return (m / GRAU_M, lado / GRAU_M)


IDA = geo.Rota([p(m) for m in range(0, 12001, 200)])
VOLTA = geo.Rota([p(m, 15) for m in range(12000, -1, -200)])


@pytest.fixture(autouse=True)
def limpo(monkeypatch, tmp_path):
    monkeypatch.setattr(voltas, "ARQ", str(tmp_path / "voltas.jsonl"))
    monkeypatch.setattr(voltas, "DIR_DADOS", str(tmp_path))
    agora = datetime(2026, 12, 28, 23, tzinfo=TZ).timestamp()
    monkeypatch.setattr(voltas.time, "time", lambda: agora)
    for m in (voltas, saidas, tempos):
        m.limpar()
    percurso._dados.clear()
    percurso.limpar_cache()


def andar(pontos, t0, rota=IDA, cod=7, vid="b1"):
    """`pontos`: posições a cada 30 s. Devolve a hora da próxima leitura."""
    for pos in pontos:
        voltas.registrar(vid, "001", cod, rota, pos, t0)
        t0 += 30
    return t0


def reta(a, b, lado=0.0):
    passo = V * 30 * (1 if b > a else -1)
    return [p(a + i * passo, lado) for i in range(int((b - a) / passo) + 1)]


def quando(h, m=0, dia=28):
    return datetime(2026, 12, dia, h, m, tzinfo=TZ).timestamp()


def unica():
    (v,) = voltas.listar("1|7")
    return v["t"]


def estado(t, m):
    x = t[int(m // 100)]
    return None if x is None else x >= 0


def test_viagem_inteira():
    andar(reta(0, 12000), quando(8))
    voltas.fechar_todas()
    t = unica()
    assert all(x is not None and x >= 0 for x in t[1:-2])
    assert t[60] == pytest.approx(6000 / V / 60, abs=1.5)


def test_desvio_e_trecho_pulado():
    fora = [p(4000 + i * 200, 400) for i in range(11)]
    andar(reta(0, 4000) + fora + reta(6000, 12000), quando(21))
    voltas.fechar_todas()
    t = unica()
    assert estado(t, 3500) and estado(t, 7000)
    assert estado(t, 5000) is False
    assert voltas.listar("1|7")[0]["d"]


def test_volta_antes_do_fim():
    ts = andar(reta(0, 7000), quando(21))
    andar(reta(7000, 5000, 15), ts, VOLTA, 8)
    voltas.fechar_todas()
    t = unica()
    assert estado(t, 6500) and estado(t, 9000) is False and estado(t, 11900) is False
    # a volta também não começou no terminal de lá
    (v,) = voltas.listar("1|8")
    assert estado(v["t"], 1000) is False and estado(v["t"], 6000)


def test_volta_com_o_codigo_da_ida_ainda_ligado():
    """A cidade demora a trocar o itinerário: o ônibus aparece recuando na ida."""
    ts = andar(reta(0, 7000), quando(21))
    ts = andar(reta(6800, 5000, 15), ts)
    andar(reta(4800, 2000, 15), ts, VOLTA, 8)
    voltas.fechar_todas()
    assert estado(unica(), 9000) is False


@pytest.mark.parametrize("parado_min", [10, 25])
def test_posicao_congelada_nao_vira_pulou(parado_min):
    """A cidade repete a posição e o ônibus reaparece adiante: não se sabe."""
    ts = andar(reta(0, 4000), quando(18))
    ts = andar([p(4000)] * (parado_min * 2), ts)
    andar(reta(4000 + V * parado_min * 60 if parado_min == 10 else 9000, 12000), ts)
    voltas.fechar_todas()
    t = unica()
    assert estado(t, 6000) is None
    assert False not in {estado(t, m) for m in range(0, 12000, 100)}


def test_sumir_no_meio_nao_vira_pulou():
    andar(reta(0, 7000), quando(21))
    voltas.varrer(quando(22))
    assert estado(unica(), 9000) is None


def test_congelado_na_ida_e_reaparece_na_volta():
    ts = andar(reta(0, 6000), quando(18))
    ts = andar([p(6000)] * 80, ts)
    andar(reta(9000, 6000, 15), ts, VOLTA, 8)
    voltas.fechar_todas()
    assert estado(unica(), 9000) is None


def test_atalho_que_pula_uma_volta_no_bairro():
    """A rota entra 1 km numa rua e volta por ela; o ônibus segue reto."""
    rota = geo.Rota([p(m) for m in range(0, 4001, 200)]
                    + [p(4000, x) for x in range(200, 1001, 200)]
                    + [p(4000, x) for x in range(800, -1, -200)]
                    + [p(m) for m in range(4200, 8001, 200)])
    andar(reta(0, 8000), quando(21), rota)
    voltas.fechar_todas()
    t = unica()
    assert estado(t, 3500) and estado(t, 5000) is False and estado(t, 7000)


def test_erro_isolado_de_gps_nao_corta_a_viagem():
    pontos = reta(0, 12000)
    pontos[10] = p(200)
    pontos[20] = p(4000, 900)
    andar(pontos, quando(8))
    voltas.fechar_todas()
    assert False not in {estado(unica(), m) for m in range(0, 12000, 100)}


def test_duas_viagens_seguidas_no_mesmo_itinerario():
    ts = andar(reta(0, 12000), quando(8))
    andar(reta(0, 12000), ts)
    voltas.fechar_todas()
    assert len(voltas.listar("1|7")) == 2


def test_disco_guarda_e_ignora_linha_cortada():
    andar(reta(0, 12000), quando(8))
    voltas.fechar_todas()
    antes = voltas.listar("1|7")
    with open(voltas.ARQ, "a") as f:
        f.write('{"k":"1|7","i":')
    voltas.limpar()
    voltas.carregar()
    assert voltas.listar("1|7") == antes
    assert len(open(voltas.ARQ).readlines()) == 1


# ------------------------------------------------------------------- tela
def test_tela_separa_por_horario(monkeypatch):
    paradas = [{"cod": m, "nome": f"P{m}", "lat": p(m)[0], "lon": 0.0}
               for m in range(1000, 12000, 1000)]
    monkeypatch.setattr(api, "rota_do_itinerario", lambda c: IDA)
    monkeypatch.setattr(api, "paradas_do_itinerario", lambda c: paradas)
    fora = [p(4000 + i * 200, 400) for i in range(11)]
    for dia in (22, 23, 24, 28):
        andar(reta(0, 12000), quando(8, dia=dia), vid="dia")
        andar(reta(0, 4000) + fora + reta(6000, 12000), quando(20, dia=dia), vid="noite")
    andar(reta(0, 12000), quando(8, dia=26), vid="sabado")
    voltas.fechar_todas()
    d = aprendizado.detalhe("1|7", 0, TZ)
    p5 = next(x for x in d["paradas"] if x["nome"] == "P5000")
    assert p5["faixas"]["4"]["situacao"] == "vai"
    assert p5["faixas"]["10"] == {"foi": 0, "pulou": 4, "dias": 4, "ultima": None,
                                  "situacao": "nao_vai"}
    assert p5["faixas"][""]["situacao"] == "as_vezes"
    assert d["viagens_tipo"] == 8 and d["dias"] == 4
    noite = next(v for v in d["viagens"] if v["veiculo"] == "noite")
    assert [d["paradas"][n]["nome"] for n in noite["pulou"]] == ["P5000"]
    sab = aprendizado.detalhe("1|7", 1, TZ)
    assert sab["paradas"][4]["faixas"]["4"]["situacao"] == "aprendendo"
    json.dumps(d)

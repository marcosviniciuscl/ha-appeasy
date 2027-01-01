"""Ônibus sem GPS confirmado pela pessoa: o talvez, a chance e a pergunta da chegada."""

import pytest

from app.memoria import chance, semgps
from app.viagem import rotina
from test_outro import SAI, ir, mundo, onde  # noqa: F401
from test_pontos import dias_uteis, m as m_pontos, no_ponto, olhar, viagem_as  # noqa: F401
from test_viagem import TZ, hora, p


def passou(dia, h, mi, quem="m", s=4000, linha="1"):
    ts = round(dia.replace(hour=h, minute=mi, second=0, microsecond=0).timestamp())
    semgps.guardar(quem, {"l": linha, "it": 7, "s": s, "nome": f"P{s}", "lat": p(s)[0], "lon": p(s)[1],
                          "ts": ts, "de": ts - 60, "ate": ts + 60})


def test_estou_num_onibus_guarda_a_passagem(mundo):  # noqa: F811
    m = mundo()
    ir(m, hora(6, 27))
    assert m.motor.outro.era_onibus("t1")["ok"]
    (x,) = semgps._d["passagens"]
    assert (x["it"], x["s"], x["quem"]) == (7, 4000, "m")
    assert abs(x["ts"] - hora(6, 20).timestamp()) <= 60 and x["de"] <= x["ts"] <= x["ate"]
    assert "linhas" not in str(m.motor.estado_publico()["rastreios"][0].get("outro"))


@pytest.mark.parametrize("a_cada", [60, 150])
def test_hora_da_subida_fica_entre_as_duas_leituras(mundo, a_cada):  # noqa: F811
    m = mundo()
    ir(m, hora(6, 32), lambda s: onde(s, 9000), a_cada=a_cada)
    (x,) = m.motor.rastreios["t1"]["outro"]["linhas"]["001"]
    assert x["de"] <= hora(6, 20).timestamp() + 1 and abs(x["ts"] - hora(6, 20).timestamp()) <= 150


def test_chegada_pergunta_e_a_resposta_ensina(mundo):  # noqa: F811
    m = mundo()
    ir(m, hora(6, 45), lambda s: onde(s, 10000))
    (q,) = m.motor.estado_publico()["foi_onibus"]
    assert q["linhas"] == ["001"] and q["pessoa"] == "Marcos" and not semgps._d["passagens"]
    assert rotina._pessoa("m")["fora"]
    assert not m.motor.outro.foi_onibus(q["id"], "999")
    assert m.motor.outro.foi_onibus(q["id"], "001")
    assert len(semgps._d["passagens"]) == 1 and not rotina._pessoa("m")["fora"]
    assert not m.motor.estado_publico()["foi_onibus"] and not m.motor.outro.foi_onibus(q["id"], None)


def test_outro_transporte_nao_ensina(mundo):  # noqa: F811
    m = mundo()
    ir(m, hora(6, 45), lambda s: onde(s, 10000))
    assert m.motor.outro.foi_onibus(semgps.perguntas()[0]["id"], None)
    assert not semgps._d["passagens"] and not semgps.perguntas() and rotina._pessoa("m")["fora"]


def test_por_outro_caminho_nao_pergunta(mundo):  # noqa: F811
    m = mundo()
    ir(m, hora(6, 45), lambda s: onde(s, 10000) if s < SAI + 60 or s > SAI + 660 else
       p(4000 + (s - SAI) * 30 / 3.6, 600))
    assert not semgps.perguntas()


def test_talvez_no_ponto_separado_do_que_se_sabe(m_pontos):  # noqa: F811
    m = m_pontos
    d = dias_uteis(3)
    passou(d[0], 13, 10)
    passou(d[2], 13, 16, quem="v")
    m.motor.ciclo()
    r = no_ponto(m)
    (x,) = r["talvez"]
    assert (x["linha"], x["min"], x["vezes"]) == ("001", 13 * 60 + 13, 2) and not r["depois"]
    assert not no_ponto(m, 5000)["talvez"]          # só no ponto em que alguém subiu


def test_talvez_some_quando_o_gps_ja_sabe(m_pontos):  # noqa: F811
    m = m_pontos
    d = dias_uteis(4)
    passou(d[0], 13, 12)
    for x in d[1:]:
        viagem_as(x, 13, 0)              # passa em 4 km às 13:12, com GPS
    olhar(d)
    m.motor.ciclo()
    r = no_ponto(m)
    assert r["depois"] and not r["talvez"]


def test_era_um_onibus_com_gps(m_pontos):  # noqa: F811
    d = dias_uteis(1)
    passou(d[0], 13, 12)
    viagem_as(d[0], 13, 0)
    assert semgps._tinha_gps(semgps._d["passagens"][0], TZ)


def test_dia_sem_gps_nao_conta_como_falta(m_pontos):  # noqa: F811
    d = dias_uteis(4)
    for x in d[1:]:
        viagem_as(x, 13, 0)
    olhar(d)
    antes = chance.horarios("1", [(7, 4000)], hora(12).date(), TZ)
    passou(d[0], 13, 14)
    depois = chance.horarios("1", [(7, 4000)], hora(12).date(), TZ)
    assert [(h["vezes"], h["dias"]) for h in antes + depois] == [(3, 4), (3, 3)]


def test_guarda_so_uma_vez_e_esquece_a_pessoa(m_pontos):  # noqa: F811
    d = dias_uteis(1)[0]
    passou(d, 13, 10)
    passou(d, 13, 12)
    passou(d, 13, 10, quem="v")
    assert len(semgps._d["passagens"]) == 2
    semgps.carregar()
    semgps.esquecer("m")
    assert [x["quem"] for x in semgps._d["passagens"]] == ["v"]


def test_talvez_na_viagem_nao_avisa(mundo):  # noqa: F811
    m = mundo()
    m.agora = hora(6)
    passou(dias_uteis(1)[0], 6, 40)
    ir(m, hora(6, 25), lambda s: p(4000, 5), onibus=lambda s: {})
    t = m.motor.estado_publico()["trajetos"][0]
    assert t["talvez"][0]["min"] == 400 and t["talvez"][0]["quem"] == ["Marcos"]
    assert not any("alvez" in d["message"] or "sair" in d["title"].lower() for _, d in m.avisos())

"""Pontos próximos: quem vem, se dá tempo e a chance pelo que o app viu."""

from datetime import date, timedelta

import pytest

from app.base import feriados, siumobile as api
from app.memoria import chance, saidas, voltas
from app.painel import pontos
from test_viagem import Mundo, TZ, dias_uteis_antes, hora, p


@pytest.fixture
def m(monkeypatch):
    monkeypatch.setattr(api, "paradas_proximas", lambda *a, **k: [])
    monkeypatch.setattr(api, "linhas_da_parada", lambda c: [])
    api.previsoes_falhas.clear()
    m = Mundo(monkeypatch)
    m.agora = hora(12)
    m.motor.cfg["trajetos"] = []
    m.motor.cfg["mapa"]["onibus"] = ["001"]
    return m


def dias_uteis(n):
    """Do mais novo para o mais velho; o Natal de 2026 cai numa sexta-feira."""
    return [d for d in dias_uteis_antes(n + 1) if not feriados.eh_feriado(d)][:n]


def viagem_as(dia, h, mi, ate=120, pulou=(), vazio=()):
    """Viagem de 12 km, um trecho de 100 m a cada 0,3 min, a partir de h:mi."""
    ini = dia.replace(hour=h, minute=mi, second=0, microsecond=0).timestamp()
    t = [None if i >= ate or i in vazio else -1 - round(i * .3) if i in pulou else round(i * .3)
         for i in range(121)]
    voltas._viagens.append({"k": "1|7", "v": "b", "i": ini, "f": ini + 2000, "c": 12000, "t": t})


def olhar(dias, horas=range(5, 23)):
    for d in dias:
        for h in horas:
            saidas.olhou("001", 7, d.replace(hour=h))


def no_ponto(m, cod=4000):
    return pontos.ponto(m.motor, [str(cod)], *p(cod), f"P{cod}")


def test_lista_acha_pontos_mesmo_se_a_busca_da_cidade_vem_vazia(m):
    m.motor.ciclo()
    r = pontos.proximos(m.motor)
    assert r["pontos"][0]["nome"] == "P4000" and r["aviso"] == ""
    assert r["pontos"][0]["pe"]["dist_m"] == pytest.approx(300, abs=5)


def test_quem_vem_e_se_da_tempo(m):
    m.bus = {"perto": 3700, "longe": 1000, "passou": 5000}
    m.motor.ciclo()
    r = no_ponto(m)
    # 300 m a pé são 4 min: o ônibus a 300 m do ponto não dá mais para pegar
    assert r["destaque"]["id"] == "longe" and r["destaque"]["tempo"]["como"] == "da"
    assert [(o["id"], o["tempo"]["como"]) for o in r["vindo"]] == [("perto", "nao_da")]
    assert len(r["trecho"]) > 1


def test_outra_linha_vem_da_previsao_da_cidade(m):
    m.bus = {"b1": 5000}
    m.motor.ciclo()
    m.previsoes = [{"prev": "9 Minutos", "sgLin": "020", "numVeicGestor": "x9", "apelidoLinha": "CENTRO"},
                   {"prev": "2 Minutos", "sgLin": "001", "numVeicGestor": "b1"}]     # já passou
    r = no_ponto(m)
    assert (r["destaque"]["id"], r["destaque"]["fonte"], r["destaque"]["eta_min"]) == ("x9", "cidade", 9)
    assert r["vindo"] == []


def test_parado_no_terminal_sem_hora_nao_promete_minutos(m, monkeypatch):
    monkeypatch.setattr(m, "_veiculos", None)
    monkeypatch.setattr(api, "veiculos_do_itinerario", lambda c: [
        {"numVeicGestor": "t", "lat": p(0)[0], "long": p(0)[1], "flagAnimacao": "false"}])
    m.motor.ciclo()
    r = no_ponto(m)
    assert r["destaque"] is None and r["vindo"][0]["no_terminal"]


def test_no_fim_da_linha_nao_convida_a_subir(m, monkeypatch):
    fim = [{"cod": 12000, "nome": "FINAL (CHEGADA)", "lat": p(12000)[0], "lon": p(12000)[1]}]
    monkeypatch.setattr(api, "paradas_do_itinerario", lambda c: fim)
    m.bus = {"b1": 9000}
    m.motor.ciclo()
    r = no_ponto(m, 12000)
    assert r["destaque"] is None and r["vindo"][0]["termina"] and r["depois"] == []


def test_cidade_fora_do_ar_e_dita(m, monkeypatch):
    m.motor.ciclo()

    def cai(*a):
        raise RuntimeError("fora")
    monkeypatch.setattr(api, "previsoes_da_parada", cai)
    assert "não respondeu" in no_ponto(m)["aviso"]


def test_nenhuma_parada_e_juntada_com_outra():
    a = {"cod": 1, "nome": "TERMINAL (SAIDA)", "lat": 0, "lon": 0}
    b = {"cod": 2, "nome": "TERMINAL (CHEGADA)", "lat": p(20)[0], "lon": 0}
    c = {"cod": 3, "nome": "Rua X", "lat": 0, "lon": 0}
    d = {"cod": 4, "nome": "Rua X", "lat": p(20)[0], "lon": 0}      # os dois lados da rua
    r = pontos._por_codigo([a, b, c, d, dict(a)])                   # a mesma parada em dois itinerários
    assert [x["cods"] for x in r] == [["1"], ["2"], ["3"], ["4"]]
    assert [x["nome"] for x in r][:2] == ["TERMINAL (SAIDA)", "TERMINAL (CHEGADA)"]


# ---------------------------------------------------------------- chance
def horarios(h=None):
    r = chance.horarios("1", [(7, 4000)], hora(12).date(), TZ)
    return [x for x in r if h is None or x["min"] // 60 == h]


def test_chance_conta_os_dias_em_que_passou(m):
    dias = dias_uteis(5)
    olhar(dias)
    for i, d in enumerate(dias):
        viagem_as(d, 9, i)                  # todo dia, com 4 min de variação
        if i < 2:
            viagem_as(d, 15, 0)             # 2 de 5 dias
        if i == 0:
            viagem_as(d, 19, 0)             # uma vez só
    (a,), (b,), (c,) = horarios(9), horarios(15), horarios(19)
    assert (a["vezes"], a["dias"], a["situacao"]) == (5, 5, "boa")
    assert (a["de"], a["ate"]) == (9 * 60 + 12, 9 * 60 + 16)        # 4 km adiante do terminal
    assert (b["vezes"], b["dias"], b["situacao"]) == (2, 5, "as_vezes")
    assert c["situacao"] == "rara"


def test_poucos_dias_ainda_aprende_e_dia_sem_olhar_nao_conta(m):
    dias = dias_uteis(4)
    olhar(dias[:2])
    olhar(dias[2:], horas=[6])              # app desligado o resto do dia
    for d in dias[:2]:
        viagem_as(d, 9, 0)
    (a,) = horarios()
    assert (a["vezes"], a["dias"], a["situacao"]) == (2, 2, "aprendendo")


def test_dia_sem_onibus_no_itinerario_conta_como_nao_passou(m):
    """Itinerário sem ônibus some da resposta da cidade; as outras linhas provam que olhava."""
    dias = dias_uteis(4)              # do mais novo para o mais velho
    for d in dias[2:]:
        saidas.olhou("001", 7, d.replace(hour=9))
        viagem_as(d, 9, 0)
    for d in dias[:2]:
        saidas.olhou("002", 8, d.replace(hour=9))
    (a,) = horarios()
    assert (a["vezes"], a["dias"], a["situacao"]) == (2, 4, "as_vezes")


def test_pulou_nao_passou_e_sinal_perdido_nao_prova_nada(m):
    dias = dias_uteis(5)
    olhar(dias)
    viagem_as(dias[4], 9, 0)
    viagem_as(dias[3], 9, 0, vazio=range(37, 43))        # buraco curto: passou
    viagem_as(dias[2], 9, 0, ate=30)                     # sinal acabou antes: fora da conta
    viagem_as(dias[1], 9, 0, pulou=range(35, 50))        # não foi até lá
    viagem_as(dias[0], 9, 0)
    (a,) = horarios()
    assert (a["vezes"], a["dias"]) == (3, 4)


def test_antes_da_primeira_viagem_gravada_nao_conta(m):
    dias = dias_uteis(5)
    olhar(dias)
    for d in dias[:3]:
        viagem_as(d, 9, 0)
    (a,) = horarios()
    assert (a["vezes"], a["dias"], a["situacao"]) == (3, 3, "aprendendo")


def test_costuma_passar_nao_repete_quem_ja_vem(m):
    dias = dias_uteis(4)
    olhar(dias)
    for d in dias:
        viagem_as(d, 12, 0)                 # passa no ponto às 12:12
        viagem_as(d, 13, 0)
    m.motor.ciclo()
    assert [x["min"] for x in no_ponto(m)["depois"]] == [12 * 60 + 12, 13 * 60 + 12]
    m.bus = {"b1": 1000}                    # chega às ~12:10
    m.agora += timedelta(minutes=1)
    m.motor.ciclo()
    assert [x["min"] for x in no_ponto(m)["depois"]] == [13 * 60 + 12]


def test_feriado_conta_como_domingo():
    assert [saidas.tipo_do_dia(date(2027, 1, 1) + timedelta(days=i)) for i in range(4)] == [2, 1, 2, 0]
    assert feriados.eh_feriado(date(2027, 3, 26)) and not feriados.eh_feriado(date(2027, 3, 25))
    assert feriados.eh_feriado(date(2026, 4, 3))         # sexta-feira santa


def test_por_linha_mostra_cada_onibus_uma_vez_no_ponto_mais_perto(m):
    """Os mesmos ônibus passam em todos os pontos da rua: vale o ponto mais perto a pé."""
    m.bus = {"perto": 3700, "longe": 1000, "atras": 200}
    m.motor.ciclo()
    r = pontos.proximos(m.motor)
    assert len(r["pontos"]) >= 5
    (g,) = [g for g in r["por_linha"] if g["linha"] == "001"]
    assert r["pontos"][g["ponto"]]["nome"] == "P4000"
    assert g["vindo"][0]["id"] == "longe"       # o "perto" passa antes de dar tempo de chegar


def test_por_linha_sem_nada_vindo_usa_o_aprendido(m):
    dias = dias_uteis(4)
    olhar(dias)
    for d in dias:
        viagem_as(d, 13, 20)
    m.motor.ciclo()
    r = pontos.proximos(m.motor)
    (g,) = r["por_linha"]
    assert g["vindo"] == [] and g["depois"]["situacao"] == "boa"


@pytest.mark.parametrize("vezes,dias,minimo,situacao", [
    (3, 3, .44, "aprendendo"), (4, 4, .51, "boa"), (10, 10, .72, "boa"), (16, 16, .81, "alta"),
    (24, 25, .80, "alta"), (5, 10, .24, "as_vezes"), (1, 6, .03, "rara"), (2, 2, .34, "aprendendo")])
def test_wilson_so_promete_com_dias_suficientes(vezes, dias, minimo, situacao):
    assert chance.wilson(vezes, dias) == pytest.approx(minimo, abs=.006)
    assert chance.situacao(vezes, dias) == situacao

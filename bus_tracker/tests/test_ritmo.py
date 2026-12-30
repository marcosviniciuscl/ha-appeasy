"""Frequência dinâmica: a espera de Poisson e o CUSUM que só observa."""

import json
import math
from datetime import timedelta

import pytest

import consultas
import modelos
import ritmo
import saidas
import vigia
import voltas
from test_consultas import ciclos, dois, lidas                     # noqa: F401
from test_viagem import hora, mundo                                # noqa: F401


def dias_uteis_antes(n):
    """Sem feriado, que conta como domingo."""
    dias = (hora(12) - timedelta(days=x) for x in range(1, 30))
    return [d for d in dias if saidas.tipo_do_dia(d.date()) == 0][:n]


def olhou(dias, h=12, viagens=0, k="1|7"):
    """Em cada dia o app consultou a cidade na hora `h` e viu surgir `viagens` ônibus."""
    for d in dias:
        consultas._dias.setdefault(d.date().isoformat(), {}).setdefault("posicao", [0] * 24)[h] = 60
        for n in range(viagens):
            i = d.replace(hour=h, minute=0).timestamp() + 60 * n
            voltas._viagens.append({"k": k, "v": str(n), "i": i, "f": i + 900, "c": 3000, "t": [0] * 31})
    voltas._viagens.append({"k": "1|99", "v": "x", "i": min(dias).replace(hour=1).timestamp(), "f": 0, "c": 1, "t": []})


@pytest.mark.parametrize("por_dia, segundos", [(0, 300), (2, 223), (4, 115), (20, 60)])
def test_espera_segue_a_formula(dois, por_dia, segundos):          # noqa: F811
    olhou(dias_uteis_antes(4), viagens=por_dia)
    s, taxa = ritmo.espera("1|7", hora(12))
    assert taxa == pytest.approx((4 * por_dia + .5) / 5)
    assert s == pytest.approx(min(300, max(60, -math.log(.9) / taxa * 3600))) and round(s) == segundos


def test_com_poucos_dias_ou_perto_da_hora_cheia_e_prudente(dois):  # noqa: F811
    olhou(dias_uteis_antes(2))
    assert ritmo.espera("1|7", hora(12)) == (60, None)
    voltas._viagens.clear()
    olhou(dias_uteis_antes(4))
    olhou(dias_uteis_antes(4), h=13, viagens=20)
    assert ritmo.espera("1|7", hora(12, 30))[0] == 300
    assert ritmo.espera("1|7", hora(12, 57))[0] == 60               # às 13 h surgem muitos


def test_vazio_espera_5_min_e_o_onibus_do_mapa_nao(dois):          # noqa: F811
    olhou(dias_uteis_antes(4))
    dois.onde = {"b": (7, 1000)}
    ciclos(dois, 40)                                                # 20 min
    assert lidas(dois, 7) == 40 and lidas(dois, 8) == lidas(dois, 9) == 4
    x, = dois.motor.ritmo_tela()["linhas"]
    assert (x["onibus"], x["vazios"], x["espera"], x["motivos"]) == (1, 2, [300, 300], ["chance"])


def test_tela_aberta_viagem_e_saida_conhecida_voltam_a_1_min(dois):   # noqa: F811
    olhou(dias_uteis_antes(4))
    m = dois.motor

    def motivo(tela=True):
        return set(m._esperas("1", [8], dois.agora.timestamp(), tela).values())
    assert motivo() == {(300, "chance")}
    m.tela_ts = dois.agora.timestamp() - 5
    assert motivo() == {(60, "tela")} and motivo(False) == {(300, "chance")}
    m.tela_ts = 0
    m.rastreios["x"] = {}
    assert motivo() == {(60, "viagem")}
    m.rastreios.clear()
    d = saidas._dia("1|8", dias_uteis_antes(1)[0])
    d["s"].append(12 * 60 + 5)
    d["h"].append(12)
    assert motivo() == {(60, "saida")}
    dois.agora += timedelta(minutes=30)
    assert motivo() == {(300, "chance")}


def test_no_horario_do_trajeto_o_vazio_fica_em_1_min(mundo):       # noqa: F811
    m = mundo()
    olhou(dias_uteis_antes(4), h=6)
    m.agora = hora(6, 20)
    assert m.motor._esperas("1", [7], m.agora.timestamp()) == {7: (60, "trajeto")}
    m.agora = hora(6, 20) + timedelta(hours=5)


def test_importado_nao_muda_a_espera(dois):                        # noqa: F811
    olhou(dias_uteis_antes(4))
    i = dias_uteis_antes(1)[0].replace(hour=12).timestamp()
    voltas.por_de_fora([{"k": "1|7", "v": str(n), "i": i, "f": i + 9, "c": 3000, "t": [0] * 31} for n in range(99)])
    assert ritmo.espera("1|7", hora(12))[0] == 300


# ----------------------------------------------------------------- CUSUM
T0 = hora(12).timestamp()


def notas(erros, ini=0, k="85|7", por_dia=25):
    """Uma viagem por erro (min), `por_dia` em cada dia, com duas previsões cada."""
    saida = []
    for n, e in enumerate(erros, ini):
        ts = T0 + n // por_dia * 86400 + n % por_dia * 600
        saida += [(ts + j, f"v{n}", k, 600 + 60 * e, 600, None, None, 2500) for j in (0, 180)]
    return saida


def ver(xs):
    vigia._vez = 0
    agora = max(x[0] for x in xs) + vigia.TERMINOU_S
    return vigia.atualizar(lambda: xs, agora, hora(12).tzinfo), agora


NORMAL = [2.8, .8] * 65                 # média 1,8 e desvio 1


def test_aprende_e_so_a_piora_seguida_da_alarme():
    recados, agora = ver(notas(NORMAL[:98]))
    assert recados == [] and vigia.tela("85", agora)["fase"] == "aprendendo"      # faltam viagens e dias
    xs = notas(NORMAL)
    (r,), agora = ver(xs)
    t = vigia.tela("85", agora)
    assert r[0] == "85" and "aprendida" in r[1] and (t["fase"], t["mu"], t["sugere"]) == ("estavel", 1.8, 60)
    xs += notas([30], len(NORMAL))                                  # uma viagem absurda
    assert ver(xs)[0] == [] and vigia._linhas["85"]["S"] == pytest.approx(2.5, abs=.05)
    xs += notas([1.5, 1, 1], len(NORMAL) + 1)
    assert ver(xs)[0] == [] and vigia._linhas["85"]["S"] == 0
    xs += notas([3.5, 4, 3.8], len(NORMAL) + 4)
    assert ver(xs)[0] == [] and vigia._linhas["85"]["S"] == pytest.approx(4.4, abs=.1)     # o exemplo do roteiro
    xs += notas([3.6, 4], len(NORMAL) + 7)
    assert ver(xs)[0] == [] and vigia._linhas["85"]["S"] == pytest.approx(7.4, abs=.1)
    xs += notas([3.8], len(NORMAL) + 9)
    (r,), agora = ver(xs)
    t = vigia.tela("85", agora)
    assert r[2] == "warning" and (t["fase"], t["viagens"], t["sugere"]) == ("aprendendo", 0, 30) and t["alarme"]


def test_conta_cada_viagem_uma_vez_e_volta_do_disco():
    xs = notas(NORMAL[:40])
    ver(xs)
    ver(xs)
    antes = json.dumps(vigia._linhas)
    assert vigia._linhas["85"]["n"] == 40
    vigia.limpar()
    vigia.carregar()
    assert json.dumps(vigia._linhas) == antes
    ver(xs)
    assert vigia._linhas["85"]["n"] == 40
    with open(vigia.ARQ, "w") as f:
        f.write("{")
    vigia.carregar()
    assert vigia._linhas == {}


def test_viagem_em_andamento_espera_terminar():
    xs = notas([1])
    assert vigia.atualizar(lambda: xs, xs[-1][0] + 60, hora(12).tzinfo) == [] and vigia._linhas == {}


def test_linhas_separadas_e_troca_de_modelo_recomeca(monkeypatch):
    xs = notas(NORMAL) + notas(NORMAL[:10], k="59|3")
    _, agora = ver(xs)
    assert vigia.tela("85", agora)["fase"] == "estavel" and vigia._linhas["59"]["n"] == 10
    assert vigia.tela("85", agora + 8 * 86400)["sugere"] == 90
    monkeypatch.setattr(modelos, "usos", lambda: {"85": "rede"})
    _, agora = ver(xs + notas([1], len(NORMAL)))
    t = vigia.tela("85", agora)
    assert (t["fase"], t["viagens"], t["alarme"]) == ("aprendendo", 1, None)


def test_so_observa(dois):                                         # noqa: F811
    """O que o CUSUM diz não muda a leitura de quem está no mapa."""
    ver(notas(NORMAL, k="1|7"))
    vigia._linhas["1"]["desde"] = 0
    assert vigia.tela("1", T0)["sugere"] == 90
    dois.onde = {"b": (7, 1000)}
    ciclos(dois, 20)
    assert lidas(dois, 7) == 20

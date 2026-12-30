"""Variações da linha com o mesmo traçado aprendem juntas, e o desvio confirmado vira o caminho normal."""

import pytest

import desvios
import engine
import geo
import guardado
import percurso
import rotas
import tempos
import tracado
import variacoes
import voltas
from test_desvios import GRAU_M, RELOGIO, TZ, V, limpo, motor, quando  # noqa: F401


def q(leste, norte=0.0):
    return (norte / GRAU_M, leste / GRAU_M)


# a cidade manda virar à esquerda em 3000 m; os ônibus seguem, retornam a 700 m dali e aí sobem
PONTOS = [q(0), q(1500), q(3000), q(3010, 40), q(3010, 3000)]
VOLTA = [q(3000, 12), q(3700, 12), q(3700, 40), q(3010, 40)]        # 12 m ao lado: o viaduto
REAL = geo.Rota([q(0), q(2700), q(2720, 12), *VOLTA, q(3010, 3000)])
# outra variação: o traçado dela já vai pela avenida, mas retorna antes de onde os ônibus retornam
OUTRA = geo.Rota([q(0), q(3300), q(3300, 28), q(3010, 28), q(3010, -2500)])
REAL_OUTRA = geo.Rota([q(0), q(3700), q(3700, 28), q(3010, 28), q(3010, -2500)])
ROTA = geo.Rota(PONTOS)
PARADA = q(3300, 48)            # à direita de quem volta do retorno


def viagem(t0, cod, caminho=REAL, rota=ROTA, fase=0.0, vid="1", ate=None):
    for i in range(int((ate or caminho.comprimento) / (V * 30))):
        voltas.registrar(vid, "85", cod, rota, caminho.ponto_em(fase + i * 30 * V), t0 + 30 * i)
    voltas.fechar_todas()


def espalhar(n, dias=2):
    """`n` viagens, uma em cada variação."""
    for i in range(n):
        variacoes.anotar(f"85|{10 + i}", geo.Rota(PONTOS))
        viagem(quando(6 + i, dia=30 - i % dias), 10 + i, fase=17.0 * i, vid=str(i))


def ruas(monkeypatch):
    monkeypatch.setattr(rotas, "pelas_ruas", lambda pts: [q(2600), q(2700), q(2720, 12), *VOLTA, q(3010, 300)])
    guardado.por("ruas", tracado._chave(ROTA), tracado.oficial(ROTA).pontos)


def test_iguais_somam_as_viagens(monkeypatch):
    ruas(monkeypatch)
    espalhar(4)
    assert all(len(voltas.listar(f"85|{10 + i}")) == 1 for i in range(4))       # gravadas em separado
    for i in range(4):
        desvios.atualizar(f"85|{10 + i}", ROTA, TZ)
    variacoes.anotar("85|30", geo.Rota(PONTOS))
    for k in ("85|10", "85|13"):
        (d,) = desvios.do_mapa(k, TZ, ROTA)
        assert (d["foi"], d["total"], d["aprendendo"]) == (4, 4, True)
    assert variacoes.iguais("85|11")[0] == "85|11" and len(variacoes.iguais("85|11")) == 5


def test_traçado_diferente_ou_outra_linha_nao_somam():
    variacoes.anotar("85|1", ROTA)
    variacoes.anotar("59|2", ROTA)
    variacoes.anotar("85|3", geo.Rota([*PONTOS[:-1], q(3010, 3010)]))
    assert variacoes.iguais("85|1") == ["85|1"]
    variacoes.anotar("85|3", ROTA)                  # a cidade mudou o desenho
    assert variacoes.iguais("85|1") == ["85|1", "85|3"]


def test_desenho_comeca_onde_as_pistas_se_separam(monkeypatch):
    ruas(monkeypatch)
    espalhar(3)
    desvios.atualizar("85|10", ROTA, TZ)
    (d,) = desvios.do_mapa("85|10", TZ, ROTA)
    assert d["pts"][1][1] * GRAU_M == pytest.approx(2705, abs=15)       # não depois do viaduto
    assert d["liga"][0] == pytest.approx(2712, abs=15) and d["a"] > 2950      # a conta não muda
    desvios.limpar()
    desvios.carregar()
    desvios.atualizar("85|10", ROTA, TZ)
    assert desvios.do_mapa("85|10", TZ, ROTA)[0]["pts"] == d["pts"]


def confirmar(monkeypatch):
    """3 viagens daqui em 2 dias, e a outra variação com o retorno dela confirmado em 3."""
    monkeypatch.setattr(rotas, "pelas_ruas", lambda pts: None)
    for i in range(12):
        viagem(quando(5 + i, dia=28 + i % 3), 50, REAL_OUTRA, OUTRA, 13.0 * i, f"o{i}")
    espalhar(3)
    ruas(monkeypatch)
    rs = {"85|10": ROTA, "85|11": ROTA, "85|12": ROTA, "85|50": OUTRA}
    for k, r in rs.items():
        variacoes.anotar(k, r)
    monkeypatch.setattr(rotas, "pelas_ruas", lambda pts: [q(2600), q(2700), q(2720, 12), *VOLTA, q(3010, 300)]
                        if pts[-1][0] > 0 else REAL_OUTRA.pts[:4])
    for k, r in rs.items():
        desvios.atualizar(k, r, TZ)
    return rs


def test_outra_variacao_confirma_o_desenho_mas_nao_a_previsao(monkeypatch):
    rs = confirmar(monkeypatch)
    assert desvios.do_mapa("85|10", TZ, ROTA)[0]["aprendendo"] and not desvios.certos("85|10")
    recados = desvios.provar(rs, TZ)
    assert len(recados) == 1 and "confirmado" in recados[0][1]
    (d,) = desvios.do_mapa("85|11", TZ, ROTA)
    assert d["prova"] and not d["aprendendo"] and not d["uso"]
    assert desvios.partir([d], ROTA.comprimento)[1]             # apaga a virada que ninguém faz
    assert desvios.provar(rs, TZ) == []


def test_outra_variacao_noutras_ruas_nao_confirma(monkeypatch):
    rs = confirmar(monkeypatch)
    longe = [(q(3000 + m, 200), 90.0) for m in range(0, 700, 25)]
    contra = [(q(3700 - m), 270.0) for m in range(0, 700, 25)]
    dela = desvios.certos("85|50")
    assert dela and not desvios._segue(longe, dela, OUTRA, "85|50", TZ)
    assert rs and not desvios._segue(contra, [{**dela[0], "forma": geo.Rota([q(0), q(3700)])}], OUTRA, "85|50", TZ)


def test_tempos_somam_e_o_desvio_vale_para_todas():
    for c in (1, 2, 3):
        variacoes.anotar(f"85|{c}", ROTA)
        for v in range(2):
            for i in range(20):
                tempos.registrar(f"{c}{v}", "85", c, 200 + 250 * i, 1000 * v + 50 * i, 8)
    assert tempos.medido("85", 1, 500, 2500)[1] == 6
    tempos.desvios("85", 1, [(3000, 3040, 200)])
    assert tempos.segundos("85", 3, 1000, 4500, 8) == pytest.approx(3460 / 5 + 200, rel=.03)
    assert not any(2500 < int(c.split("|")[0]) * 250 < 3500 for k in ("85|2", "85|3") for c in tempos._dados[k]["t"])
    # metade do desvio, metade do tempo
    assert tempos.segundos("85", 2, 3020, 3040, 8) == pytest.approx(100)
    tempos.desvios("85", 2, [])
    assert not any(d["x"] for d in tempos._dados.values())


def test_percurso_soma(monkeypatch):
    monkeypatch.setattr(percurso, "_dados", {"85|1": {"1,1": [2, 5]}, "85|2": {"1,1": [3, 9], "2,2": [1, 1]}})
    variacoes.anotar("85|1", ROTA)
    variacoes.anotar("85|2", ROTA)
    assert percurso._celulas("85|1") == {"1,1": [5, 9], "2,2": [1, 1]}
    assert percurso._dados["85|1"] == {"1,1": [2, 5]}


def test_ponto_do_retorno_vale_para_a_variacao_igual(monkeypatch):
    rs = confirmar(monkeypatch)
    ponto = {"cod": 9, "nome": "Ponto", "lat": PARADA[0], "lon": PARADA[1]}
    fim = {"cod": 1, "nome": "Fim", "lat": q(3015, 2000)[0], "lon": q(3015, 2000)[1]}
    lista = [(ponto, 50, OUTRA.projetar(PARADA)[0], 5000, OUTRA), (fim, 10, 5000, 5500, ROTA)]
    assert not [x for x in engine._emprestar(lista, "85") if x[0] is ponto]     # ainda não confirmado
    desvios.provar(rs, TZ)
    (x,) = [x for x in engine._emprestar(lista, "85") if x[0] is ponto]
    (g,) = desvios.certos("85|10")
    assert x[1] == 10 and g["a"] < x[2] < g["b"]
    assert desvios.onde_para("85|10", ROTA, PARADA) == x[2]
    # 1000 m de rota, 700 de ida, o retorno e mais 400 de volta
    assert desvios.metros("85|10", 2000, x[2]) == pytest.approx(1000 + 700 + 28 + 400, abs=60)
    # a calçada contrária não vale
    outro = {**ponto, "lat": q(0, 30)[0]}
    assert not [x for x in engine._emprestar([(outro, 50, 3700, 5000, OUTRA), lista[1]], "85") if x[0] is outro]


@pytest.mark.parametrize("fase", [0.0, 60.0, 130.0, 190.0])
def test_hora_e_distancia_ate_o_ponto_durante_o_retorno(monkeypatch, fase):
    """A distância só diminui, o ponto só fica para trás depois de passar e a hora acompanha."""
    rs = confirmar(monkeypatch)
    desvios.provar(rs, TZ)
    m, t0, antigo = motor(), quando(22), None
    alvo, depois = desvios.onde_para("85|10", ROTA, PARADA), ROTA.projetar(q(3010, 800))[0]
    no_ponto = REAL.projetar(q(3300, 40))[0]
    no_fim = REAL.projetar(q(3010, 800))[0]
    faltas = []
    for i in range(70):
        d = fase + 30 * i * V
        if d > no_fim:
            break
        t, pos = t0 + 30 * i, REAL.ponto_em(d)
        RELOGIO[0] = t
        voltas.registrar("z", "85", 10, ROTA, pos, t)
        s, off = ROTA.projetar(pos)
        b = {"id": "z", "linha": "85", "cod_it": 10, "s": s, "offset": off, "lat": pos[0], "lon": pos[1], "vel_kmh": 25,
             "em_movimento": True, "pos_ts": t, "desvio": desvios.agora_em(voltas.fora_agora("z"))}
        b["s"], b["voltou"] = desvios.situar("85|10", b, antigo, t)
        antigo = b
        falta = m._falta_m(b, alvo)
        faltas.append(falta)
        if d > 300:
            assert falta == pytest.approx(no_ponto - d, abs=130), (d, falta)
            assert m._falta_m(b, depois) == pytest.approx(no_fim - d, abs=130), d
        if 300 < d < no_ponto - 100:
            assert abs(60 * m._eta(b, alvo)[0] - (no_ponto - d) / V) < 75, d
    assert all(b < a + 20 for a, b in zip(faltas[1:], faltas[2:])), faltas


def test_trecho_da_viagem_passa_pelo_desvio(monkeypatch):
    rs = confirmar(monkeypatch)
    desvios.provar(rs, TZ)
    m = motor()
    pts = m._trecho("85", 10, ROTA, 1000, 5000)
    leste = [x[1] * GRAU_M for x in pts]
    assert max(leste) == pytest.approx(3700, abs=5)
    assert geo.Rota(pts).comprimento == pytest.approx(4000 + 700 * 2 - 10, rel=.03)
    ate = m._trecho("85", 10, ROTA, 1000, desvios.onde_para("85|10", ROTA, PARADA))
    assert ate[-1][1] * GRAU_M == pytest.approx(3300, abs=15) and geo.Rota(ate).comprimento == pytest.approx(3128, abs=60)
    # sem desvio confirmado, a rota da cidade
    assert m._trecho("85", 77, ROTA, 1000, 5000) == percurso.trecho(None, ROTA, 1000, 5000)

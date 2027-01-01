"""Embarque provisório: o ônibus chega ao ponto com a pessoa nele (rota inventada, ver test_viagem)."""

import pytest

from app.base import geo
from app.viagem import provisorio
from app.viagem.viagem import Fix
from test_viagem import Mundo, hora, p

PONTO = p(4000, 10)


@pytest.fixture
def mundo(monkeypatch):
    return lambda **t: Mundo(monkeypatch, **t)


def degraus(*pares):
    """Função do tempo que segura o último valor, como a posição repetida da cidade."""
    return lambda s: [v for t, v in pares if s >= t][-1]


def viver(m, onibus, celular, fim=hora(6, 32), vel=None):
    """Começa às 06:20; `celular`: {segundo: (metros na rota, m/s)}. Devolve a fase a cada volta."""
    m.agora, fases = hora(6, 20), []
    m.pessoa(PONTO)

    def passo(s):
        m.bus = {k: v for k, v in onibus(s).items() if v is not None}
        if s in celular:
            x, v = celular[s]
            m.pessoa(p(x, 10))
            m.estados["device_tracker.iphone"]["attributes"]["speed"] = v
        r = m.motor.rastreios.get("t1") or {}
        fases.append((s, r.get("fase"), bool(r.get("a_bordo")), r.get("bus_id")))
    m.rodar(hora(6, 20), fim, passo)
    return fases


def textos(m, desde=None):
    return [d["message"] for a, d in m.avisos() if desde is None or a >= desde]


# a volta real de 30/12, em metros: o ônibus aparece no ponto, a cidade repete a posição e o
# celular já está 380 m adiante
VOLTA = degraus((0, 2000), (120, 2800), (240, 3617), (330, 4000), (390, 4363), (420, 4836), (450, 5200),
                (480, 5500), (510, 5800), (540, 6100), (570, 6400), (600, 6700))


def test_celular_sai_do_ponto_antes_do_onibus_no_mapa(mundo):
    m = mundo()
    fases = viver(m, lambda s: {"b1": VOLTA(s), "b2": max(0, VOLTA(s) - 3000)},
                  {375: (4380, None), 510: (5800, None)}, hora(6, 30))
    msgs = textos(m, hora(6, 25))
    assert "deve estar nela" in msgs[0]
    assert not any("Corra" in x or "Não dá mais" in x for x in msgs)
    bordo = min(s for s, _, b, _ in fases if b)
    assert bordo <= 420 and m.motor.rastreios["t1"]["bus_id"] == "b1"
    assert not any("Ponto mudou" in x["msg"] for x in m.motor.log)


def test_saida_em_veiculo_com_o_onibus_parado_antes_do_ponto(mundo):
    """A cidade repete a posição 380 m antes do ponto e o celular já foi embora no ônibus."""
    m = mundo()
    pos = degraus((0, 2000), (120, 2800), (240, 3617), (450, 5000), (480, 5300), (510, 5600))
    viver(m, lambda s: {"b1": pos(s)}, {300: (4000, None), 360: (4390, None), 480: (5300, None)}, hora(6, 29))
    msgs = textos(m, hora(6, 26))
    assert "deve estar nela" in msgs[0] and not any("Corra" in x for x in msgs)
    assert m.motor.rastreios["t1"]["a_bordo"]


def test_uma_posicao_com_velocidade_confirma(mundo):
    m = mundo()
    v = 25 / 3.6
    fases = viver(m, lambda s: {"b1": 1000 + s * v}, {495: (1000 + 460 * v, 7)}, hora(6, 30))
    assert 495 <= min(s for s, _, b, _ in fases if b) <= 510


def test_continuou_no_ponto_desfaz_e_procura_o_proximo(mundo):
    """A resposta ao pedido de GPS repete a posição: ela não subiu."""
    m = mundo()
    v = 25 / 3.6
    fases = viver(m, lambda s: {"b1": 1000 + s * v, "b2": max(0, s * v - 3000)},
                  {495: (4000, None), 585: (4000, None)}, hora(6, 32))
    assert any("continua no ponto" in x["msg"] for x in m.motor.log)
    assert not any("embarcou na linha" in x["msg"] for x in m.motor.log)
    assert m.motor.rastreios["t1"]["bus_id"] == "b2" and not any(b for _, _, b, _ in fases)


def test_foi_para_outro_lado_desfaz(mundo):
    m = mundo()
    v = 25 / 3.6
    viver(m, lambda s: {"b1": 1000 + s * v}, {600: (3300, None)}, hora(6, 32))
    assert any("está longe do ônibus" in x["msg"] for x in m.motor.log)


def test_onibus_congelado_no_ponto_nao_volta_a_ser_o_proximo(mundo):
    m = mundo()
    fases = viver(m, lambda s: {"b1": min(4000, 1000 + s * 25 / 3.6)}, {}, hora(6, 45))
    chegou = min(s for s, f, _, _ in fases if f == "passou")
    assert all(b is None for s, _, _, b in fases if s > chegou)


def test_ninguem_no_ponto_nao_comeca(mundo):
    m = mundo()
    m.agora = hora(6, 20)
    m.pessoa(p(4000, 250))
    m.rodar(hora(6, 20), hora(6, 26), lambda s: setattr(m, "bus", {"b1": min(4000, 1000 + s * 25 / 3.6)}))
    assert not m.motor.rastreios["t1"].get("passou")


def fix(x, ts, vel=None, acc=5):
    return Fix(ts, *p(x), acc, vel)


@pytest.mark.parametrize("fixo,vale", [
    (fix(4100, 100, 25), True),
    (fix(4100, 100, 5), False),         # a pé
    (fix(4040, 100, 25), False),        # ainda em cima do ponto
    (fix(3900, 100, 25), False),        # para o lado contrário
    (fix(4100, 100, 25, acc=60), False),
])
def test_uma_posicao_so(fixo, vale):
    trilha = [(80, *p(3990)), (110, *p(4120))]
    assert provisorio.uma_posicao(fixo, trilha, p(4000)) is vale


def test_uma_posicao_espera_o_onibus_sair_do_ponto():
    assert not provisorio.uma_posicao(fix(4100, 100, 25), [(80, *p(3990)), (110, *p(4005))], p(4000))


def test_a_pe_na_rota_nao_e_veiculo():
    rota = geo.Rota([p(m) for m in range(0, 12001, 200)])
    assert not provisorio.saiu_em_veiculo([fix(4000, 0), fix(4300, 240)], p(4000), rota, 250)
    assert provisorio.saiu_em_veiculo([fix(4000, 0), fix(4380, 83)], p(4000), rota, 90)


def test_onibus_repetido_nao_prova_que_ela_nao_esta_nele():
    """O celular 380 m à frente de um ônibus que a cidade não atualiza não desfaz nada."""
    p0 = {"ts": 0, "lat": p(4000)[0], "lon": p(4000)[1]}
    trilha = [(30 * i, *p(4310)) for i in range(1, 12)]
    assert provisorio.nao_embarcou([fix(4000, 0), fix(4900, 100)], trilha, p0) is None

"""As paradas de cada variação na calçada certa, mesmo com o cadastro da cidade errado."""

import pytest

from app.base import geo, siumobile as api
from app.memoria import calcadas
from app.painel import planejador, pontos
from test_pontos import m, no_ponto  # noqa: F401
from test_viagem import p

IDA = geo.Rota([p(x) for x in range(0, 12001, 200)])            # sul-norte: a direita é o leste
VOLTA = geo.Rota([p(x) for x in range(12000, -1, -200)])
LESTE = [{"cod": x, "nome": f"L{x}", "lat": p(x)[0], "lon": p(0, 8)[1]} for x in range(1000, 11001, 1000)]
OESTE = [{"cod": 50000 + x, "nome": f"O{x}", "lat": p(x + 10)[0], "lon": p(0, -8)[1]} for x in range(1000, 11001, 1000)]


def cods(cod_it):
    return [x["cod"] for x in calcadas.lista("001", cod_it)]


def anotar(**its):
    calcadas.limpar()
    for k, (rota, ps) in its.items():
        calcadas.anotar("001", int(k[1:]), rota, ps)


def ponto(lado, cod=1, x=4000):
    return {"cod": cod, "nome": "x", "lat": p(x)[0], "lon": p(0, lado)[1]}


def test_lista_do_sentido_contrario_e_trocada():
    anotar(i7=(IDA, LESTE), i8=(IDA, OESTE), i9=(VOLTA, OESTE))
    assert cods(8) == cods(7) == [x["cod"] for x in LESTE]
    assert cods(9) == [x["cod"] for x in reversed(OESTE)]                       # a sã não muda
    x = calcadas.lista("001", 8)[0]
    assert (x["cod_cidade"], x["s"]) == (51000, pytest.approx(1000, abs=1)) and abs(x["cidade_m"]) < 15
    assert calcadas.fora_daqui("001", 8, 51000) and not calcadas.fora_daqui("001", 9, 51000)
    assert calcadas.pelo_cadastro(["001"], ["4000"]) == (54000, {8: pytest.approx(-10, abs=1)})
    assert calcadas.pelo_cadastro(["001"], ["54000"]) == (None, {})


def test_calcadas_longe_uma_da_outra():
    """Avenida larga, com as paradas de cada lado em lugares diferentes: não há gêmea a 60 m."""
    longe = [{**x, "lat": p(x["cod"] - 50000 + 200)[0], "lon": p(0, -30)[1]} for x in OESTE]
    anotar(i7=(IDA, LESTE), i8=(IDA, longe), i9=(VOLTA, longe))
    assert cods(8) == [x["cod"] for x in LESTE]
    assert calcadas.lista("001", 8)[0]["cidade_m"] == pytest.approx(-200, abs=2)


def test_sem_referencia_a_lista_fica_como_esta():
    anotar(i8=(IDA, OESTE), i9=(VOLTA, OESTE))          # nenhuma sã no sentido da 8
    assert cods(8) == [x["cod"] for x in OESTE]
    anotar(i7=(IDA, OESTE), i8=(IDA, OESTE))            # todas erradas
    assert cods(8) == [x["cod"] for x in OESTE]


def test_trecho_que_so_a_trocada_faz_fica():
    curta = geo.Rota([p(x) for x in range(0, 6001, 200)])
    anotar(i7=(curta, LESTE[:6]), i8=(IDA, OESTE), i9=(VOLTA, OESTE))
    assert cods(8) == [x["cod"] for x in LESTE[:6] + OESTE[6:]]


def test_trocada_nao_empresta():
    anotar(i7=(IDA, [x for x in LESTE if x["cod"] != 4000]), i8=(IDA, [*OESTE[:3], ponto(.5), *OESTE[4:]]),
           i9=(VOLTA, OESTE))
    assert 1 not in cods(7)


def test_outra_linha_nao_mistura():
    anotar(i8=(IDA, OESTE), i9=(VOLTA, OESTE))
    calcadas.anotar("002", 7, IDA, LESTE)
    assert cods(8) == [x["cod"] for x in OESTE]


def test_ponto_que_falta_vem_de_outra_variacao():
    longe = ponto(5, 9, 6000)

    def tem(*dela, rota=IDA, minhas=(longe,)):
        anotar(i10=(rota, list(dela)), i20=(IDA, list(minhas)))
        return 1 in cods(20)
    assert tem(ponto(5)) and calcadas.lista("001", 20)[0]["s"] == pytest.approx(4000, abs=1)
    assert calcadas.lista("001", 20)[0]["cod_cidade"] is None
    assert not tem(ponto(-5))                       # à esquerda: é a calçada contrária
    assert not tem(ponto(20))                       # outra rua
    assert not tem(ponto(5), rota=VOLTA)            # a outra variação passa voltando
    assert not tem(ponto(5), minhas=(longe, ponto(8, 2)))       # já tem uma parada ali


def test_uma_parada_so_na_calcada_contraria():
    certo, errado = ponto(15, 1), ponto(-15, 2, 4010)
    anotar(i10=(IDA, [certo]), i20=(IDA, [errado]))
    assert cods(20) == [1] and calcadas.lista("001", 20)[0]["s"] == pytest.approx(4000, abs=1)
    anotar(i10=(IDA, [certo]), i20=(VOLTA, [errado]))
    assert cods(20) == [2]                          # sentidos diferentes: nada muda


@pytest.fixture
def tres(m, monkeypatch):       # noqa: F811
    """A 7 e a 9 certas, e a 8, que vai com a 7, com as paradas da 9."""
    rotas = {7: IDA, 8: IDA, 9: VOLTA}
    ps = {7: LESTE, 8: OESTE, 9: OESTE}
    monkeypatch.setattr(api, "itinerarios_da_linha", lambda *a: [7, 8, 9])
    monkeypatch.setattr(api, "rota_do_itinerario", rotas.get)
    monkeypatch.setattr(api, "paradas_do_itinerario", lambda c: ps.get(c, []))
    todos = api.veiculos_do_itinerario
    monkeypatch.setattr(api, "veiculos_do_itinerario", lambda c: todos(c) if c == 8 else [])
    m.pedidas = []
    m.no = {}
    monkeypatch.setattr(api, "previsoes_da_parada", lambda c, a=False: m.pedidas.append(c) or m.no.get(c, []))
    api._previsoes_cache.clear()
    yield m
    api._previsoes_cache.clear()


def test_onibus_da_variacao_trocada_aparece_no_ponto_certo(tres):
    tres.bus = {"b1": 1000}
    tres.motor.ciclo()
    assert no_ponto(tres)["destaque"]["id"] == "b1"
    outro = no_ponto(tres, 54000)
    assert outro["destaque"] is None and outro["vindo"] == []


def test_previsao_vem_da_parada_do_cadastro(tres):
    """Sem ônibus acompanhado: a cidade só fala da variação 8 na parada do outro lado."""
    tres.motor.ciclo()
    tres.no = {54000: [{"prev": "9 Minutos", "sgLin": "001", "codItinerario": 8, "numVeicGestor": "x8"},
                       {"prev": "5 Minutos", "sgLin": "001", "codItinerario": 9, "numVeicGestor": "x9"}]}
    tres.pedidas.clear()
    r = no_ponto(tres)
    assert [r["destaque"]["id"], r["vindo"]] == ["x8", []] and r["destaque"]["eta_min"] == pytest.approx(9, abs=.1)
    assert sorted(tres.pedidas) == [4000, 54000]            # uma consulta a mais, e só uma
    tres.pedidas.clear()
    r = no_ponto(tres, 54000)
    assert r["destaque"]["id"] == "x9" and r["vindo"] == [] and not tres.pedidas       # do outro lado, só a 9


def test_lista_de_pontos_nao_consulta_a_mais(tres):
    tres.motor.ciclo()
    tres.pedidas.clear()
    r = pontos.proximos(tres.motor)
    perto = {int(c) for x in r["pontos"] for c in x["cods"]}
    assert set(tres.pedidas) <= perto and len(tres.pedidas) == len(set(tres.pedidas))


def test_onibus_aberto_mostra_a_calcada_certa_e_a_previsao(tres):
    tres.bus = {"b1": 3500}
    tres.motor.ciclo()
    tres.no = {54000: [{"prev": "2 Minutos", "sgLin": "001", "codItinerario": 8, "numVeicGestor": "b1"}]}
    d = tres.motor.detalhes_onibus("b1")
    x = next(x for x in d["paradas"] if x["cod"] == 4000)
    assert x["prev"] == "2 Minutos" and "_cod" not in x and not [y for y in d["paradas"] if y["cod"] > 50000]


def test_rota_embarca_do_lado_certo(tres):
    tres.bus = {"b1": 1000}
    tres.motor.ciclo()
    o = planejador.planejar(tres.motor, p(9000, 8))["opcoes"][0]
    assert "L4000" in str(o) and "O4000" not in str(o)

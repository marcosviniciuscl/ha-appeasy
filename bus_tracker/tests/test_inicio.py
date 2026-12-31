"""Primeiro uso: cidade, pessoa, linhas achadas sozinhas e quem não deve ver nada disso."""

import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import pytest

from app.base import clima, geo, ha, siumobile as api, store
from app.memoria import cidade
from app.painel import inicio, lugares, webapp
from test_viagem import Mundo, p

FEIRA = (-12.26, -38.96)


def zona(lat, lon):
    return {"entity_id": "zone.home", "state": "0", "attributes": {"latitude": lat, "longitude": lon, "friendly_name": "Lar"}}


def gps(nome, minutos, **a):
    quando = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - minutos * 60))
    return {"entity_id": f"device_tracker.{nome}", "state": "home", "last_updated": quando,
            "attributes": {"latitude": 1, "longitude": 1, "friendly_name": nome, **a}}


def pessoa(nome, usuario, *celulares):
    return {"entity_id": f"person.{nome.lower()}", "state": "home", "attributes": {
        "friendly_name": nome, "user_id": usuario, "device_trackers": [f"device_tracker.{c}" for c in celulares]}}


@pytest.fixture
def casa(monkeypatch, tmp_path):
    """App instalado agora: sem pessoa, sem trajeto e com a cidade por confirmar."""
    m = Mundo(monkeypatch)
    m.agora = datetime.now().astimezone()
    m.cfg.update(pessoas=[], trajetos=[])
    m.ha = [zona(*p(4000, 100)), pessoa("Ana", "u1", "iphone_ana_2", "tablet"), pessoa("Bruno", "u2", "galaxy"),
            gps("iphone_ana_2", 2), gps("tablet", 300), gps("galaxy", 5),
            {"entity_id": "weather.so_dia", "state": "sunny", "attributes": {"supported_features": 1}},
            {"entity_id": "weather.horas", "state": "rainy", "attributes": {"supported_features": 3}}]
    m.estados["zone.home"] = m.ha[0]
    monkeypatch.setattr(ha, "estados", lambda: m.ha)
    monkeypatch.setattr(ha, "servicos", lambda: [{"domain": "notify", "services": {
        "mobile_app_iphone_ana": {}, "mobile_app_tablet": {}, "mobile_app_galaxy": {}, "persistent_notification": {}}}])
    monkeypatch.setattr(cidade, "ARQ", str(tmp_path / "linhas.json"))
    monkeypatch.setattr(inicio, "_completou", [0.0])
    monkeypatch.setitem(api._estado, "liberada", False)
    antes = dict(api._estado)
    cidade.limpar()
    yield m
    cidade.limpar()
    api._estado.update(antes, liberada=True)


@pytest.fixture
def web(casa):
    httpd = webapp.criar(casa.motor, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def pedir(caminho, corpo=None, usuario="u1"):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}{caminho}",
                                     None if corpo is None else json.dumps(corpo).encode(),
                                     {"X-Remote-User-Id": usuario})
        try:
            return json.load(urllib.request.urlopen(req))
        except urllib.error.HTTPError as e:
            return json.load(e)
    yield pedir
    httpd.shutdown()
    httpd.server_close()


# ------------------------------------------------------------------ quem vê
@pytest.mark.parametrize("salvo, feito", [
    ({}, False), ({"pessoas": [{"id": "a"}]}, True), ({"trajetos": [{"id": "t"}]}, True),
    ({"pessoas": [{"id": "a"}], "inicio": {"feito": False, "passo": 3, "dispensados": []}}, False)])
def test_quem_ja_usava_nao_ve(monkeypatch, tmp_path, salvo, feito):
    arq = tmp_path / "c.json"
    arq.write_text(json.dumps(salvo))
    monkeypatch.setattr(store, "ARQ_CONFIG", str(arq))
    cfg = store.carregar()
    assert cfg["inicio"]["feito"] is feito
    assert inicio.falta_cidade(cfg) is not feito


def test_instalacao_nova_nao_consulta_a_cidade(casa, monkeypatch):
    pedidos = []
    monkeypatch.setattr(api.requests, "get", lambda *a, **k: pedidos.append(a))
    with pytest.raises(RuntimeError):
        api._get("/buscarLinhas/x")
    assert pedidos == []


def test_outra_pessoa_da_casa_ve_so_os_passos_dela(casa, web):
    casa.cfg["inicio"]["feito"] = True
    casa.cfg["pessoas"] = [{"id": "a", "nome": "Ana", "ativo": False, "notify": "notify.mobile_app_iphone_ana", "entidade": ""}]
    assert not web("/api/inicio")["nova"]                       # cadastrada, mesmo desligada
    assert web("/api/inicio", usuario="u2")["nova"]
    assert not web("/api/inicio", usuario="")["nova"]
    web("/api/inicio", {"dispensar": True}, usuario="u2")
    assert not web("/api/inicio", usuario="u2")["nova"]


# ------------------------------------------------------------------ casa e cidade
def test_cidade_mais_perto_ate_50_km():
    assert inicio.sugerir_cidade(FEIRA)["chave"] == "feira_de_santana"
    assert inicio.sugerir_cidade((-19.9, -44.1))["chave"] == "belo_horizonte"
    assert inicio.sugerir_cidade((-12.97, -38.50)) is None       # Salvador, a uns 90 km
    assert inicio.sugerir_cidade(None) is None


def test_pino_vale_so_no_app(casa, web):
    d = web("/api/inicio")
    assert d["sugerida"] is None and not d["confirmada"] and d["passo"] == 0
    d = web("/api/inicio", {"casa": {"lat": FEIRA[0], "lon": FEIRA[1]}, "passo": 1})
    assert d["sugerida"]["chave"] == "feira_de_santana" and d["passo"] == 1
    assert casa.motor.posicao_casa() == FEIRA
    assert lugares.salvos(casa.motor)[0]["lat"] == FEIRA[0]      # o atalho Casa vai junto
    assert "erro" in web("/api/inicio", {"casa": {"lat": 200, "lon": 0}})


def test_endereco_digitado_so_vale_se_responder(casa, web, monkeypatch):
    monkeypatch.setattr(casa.motor, "reiniciar", lambda: None)
    corpo = {"cidade": "custom", "api_base": "http://x.exemplo/ws", "conferir": True}
    monkeypatch.setattr(api, "buscar_linhas", lambda: [])
    r = web("/api/cidade", corpo)
    assert not r["ok"] and api.cidade_atual()["chave"] == "feira_de_santana" and not api.liberada()
    assert not casa.cfg["cidade"]
    monkeypatch.setattr(api, "buscar_linhas", lambda: [{"cod": 1, "sgl": "001"}])
    assert web("/api/cidade", corpo)["ok"] and api.liberada()
    assert casa.cfg["cidade"]["base"] == "http://x.exemplo/ws"


# ------------------------------------------------------------------ pessoa e clima
def test_reconhece_pessoa_celular_e_clima(casa, web):
    d = web("/api/inicio")
    ana = next(g for g in d["gente"] if g["entidade"] == d["eu"])
    assert ana["nome"] == "Ana" and "usuario" not in ana
    # o de posição mais nova primeiro, mesmo com o rastreador terminado em "_2"
    assert [c["notify"] for c in ana["celulares"]] == ["mobile_app_iphone_ana", "mobile_app_tablet"]
    assert ana["celulares"][0]["entidade"] == "device_tracker.iphone_ana_2" and 60 < ana["celulares"][0]["gps_s"] < 240
    assert d["clima"] == "weather.horas" and [c["horaria"] for c in d["climas"]] == [True, False]


def test_usa_o_clima_escolhido(casa, web, monkeypatch):
    agora = time.time()
    clima.atualizar(agora, casa.cfg["ajustes"]["clima"])        # sem escolha, a primeira do HA
    primeira = clima.tela(agora)["entidade"]
    web("/api/ajustes", {"clima": "weather.horas"})
    web("/api/ajustes", {"clima": "light.sala"})
    assert casa.cfg["ajustes"]["clima"] == "weather.horas" != primeira
    monkeypatch.setattr(ha, "previsao_por_hora", lambda e: [
        {"datetime": datetime.fromtimestamp(agora // 3600 * 3600, timezone.utc).isoformat(), "precipitation": 2}])
    clima.atualizar(agora, casa.cfg["ajustes"]["clima"])
    assert clima.instante(agora)[0] == 2


def test_so_termina_com_cidade_e_pessoa(casa, web):
    assert not web("/api/inicio", {"feito": True}).get("feito")
    api.liberar(True)
    casa.cfg["pessoas"] = [{"id": "a", "nome": "Ana"}]
    assert web("/api/inicio", {"feito": True})["feito"]


def test_sem_home_assistant_nao_quebra(casa, web, monkeypatch):
    monkeypatch.setattr(ha, "estados", lambda: 1 / 0)
    d = web("/api/inicio")
    assert not d["ok"] and d["gente"] == [] and d["clima"] == ""


# ------------------------------------------------------------------ linhas e trajeto
def itinerario(sigla, cod, ini, fim, lado=0, passo=500):
    """Guarda em `cidade` um itinerário reto de `ini` a `fim` metros."""
    s = 1 if fim > ini else -1
    rota = geo.Rota([p(x, lado) for x in range(ini, fim + s, s * 100)])
    ps = [[f"{cod}{x}", f"{sigla}-{x}", *p(x, lado), abs(x - ini)] for x in range(ini, fim + s, s * passo)]
    agora = time.time()
    cidade._its[cod] = {"s": sigla, "ts": agora, "geo": agora, "c": rota.comprimento,
                        "r": ";".join(f"{a},{b}" for a, b in rota.pts), "p": ps}


@pytest.fixture
def linhas(casa, monkeypatch):
    api.liberar(True)
    cidade._chave = cidade._cidade()
    monkeypatch.setattr(api, "linha_por_sigla", lambda s: {"sgl": s.zfill(3)})
    itinerario("1", 101, 0, 12000)              # ida
    itinerario("1", 102, 12000, 0)              # volta
    itinerario("2", 103, 12000, 0, 20)          # só no sentido contrário
    itinerario("3", 104, 0, 12000, 900)         # serve, mas longe a pé
    itinerario("4", 105, 0, 6000)               # não chega
    itinerario("5", 106, 0, 12000, 300)
    return casa


def test_acha_so_as_que_vao_no_sentido_certo(linhas):
    r = inicio._guardadas(linhas.motor, p(4000, 100), p(10000, 100))
    assert [(x["linha"], x["marcada"]) for x in r] == [("001", True), ("005", True), ("003", False)]
    assert r[0]["desce"]["nome"] == "1-10000" and r[0]["sobe"] == "1-4000" and r[0]["pe_min"] == 2
    volta = inicio._guardadas(linhas.motor, p(10000, 100), p(4000, 100))
    assert [x["linha"] for x in volta] == ["002", "001"]      # a 002 passa do lado da casa


def test_nota_e_a_conta_explicada(linhas):
    x = inicio._guardadas(linhas.motor, p(4000, 100), p(10000, 100))[0]
    pe = 2 * .1 * 1.3 / 4.5 * 60
    assert x["nota"] == pytest.approx(6 / 18 * 60 + pe + .3 * pe, abs=.1)


def corpo(**k):
    x, y = p(10000, 100)
    return {"pessoa": "a", "lugar": {"nome": "Faculdade", "lat": x, "lon": y}, "linhas": ["001"], "dias": [0, 1],
            "tipo": "chegar", "hora": "08:00", "volta": "17:00", **k}


def test_salva_ida_e_volta_sem_repetir(linhas, web):
    linhas.cfg["pessoas"] = [{"id": "a", "nome": "Ana"}]
    ids = web("/api/inicio/trajeto", corpo())["ids"]
    ida, volta = linhas.cfg["trajetos"]
    assert (ida["linhas"], ida["tipo_horario"], ida["destino"]["nome"]) == (["001"], "chegar", "1-10000")
    assert (volta["linhas"], volta["tipo_horario"], volta["destino"]["nome"]) == (["002", "001"], "liberado", "2-4000")
    # voltou um passo, mudou a hora e desligou a volta
    web("/api/inicio/trajeto", corpo(hora="09:00", volta="", ids=ids))
    assert [(t["id"], t["horarios"]) for t in linhas.cfg["trajetos"]] == [(ids["ida"], ["09:00"])]
    for ruim in ({"hora": "25:00"}, {"dias": []}, {"pessoa": "x"}, {"lugar": {}}, {"volta": "x"}):
        assert "erro" in web("/api/inicio/trajeto", corpo(**ruim))
    assert len(linhas.cfg["trajetos"]) == 1


def test_madrugada_salva_sem_linha_e_completa_depois(linhas, web, monkeypatch):
    linhas.cfg["pessoas"] = [{"id": "a", "nome": "Ana"}]
    guardados = dict(cidade._its)
    cidade._its.clear()
    monkeypatch.setattr(api, "previsoes_da_parada", lambda *a: pytest.fail("completar não consulta a cidade"))
    web("/api/inicio/trajeto", corpo(linhas=[], volta=""))
    t = linhas.cfg["trajetos"][0]
    assert t["linhas"] == [] and t["destino"]["nome"] == "Faculdade" and t["completar"]
    # editar a hora em Trajetos não perde a pendência; mudar o destino perde
    web("/api/trajetos", {"trajeto": {**{k: v for k, v in t.items() if k != "completar"}, "horarios": ["07:30"]}})
    t = linhas.cfg["trajetos"][0]
    assert t["completar"] and t["horarios"] == ["07:30"]
    inicio.completar(linhas.motor)
    assert t["linhas"] == []
    cidade._its.update(guardados)
    inicio.completar(linhas.motor)                  # ainda não deu 10 min
    assert t["linhas"] == []
    inicio._completou[0] = 0
    inicio.completar(linhas.motor)
    assert t["linhas"] == ["001", "005"] and t["destino"]["nome"] == "1-10000" and not t["completar"]


def test_desiste_depois_de_uma_semana(linhas, web):
    linhas.cfg["pessoas"] = [{"id": "a", "nome": "Ana"}]
    cidade._its.clear()
    web("/api/inicio/trajeto", corpo(linhas=[], volta=""))
    linhas.cfg["trajetos"][0]["completar"]["desde"] -= inicio.DESISTIR_S + 1
    inicio.completar(linhas.motor)
    assert linhas.cfg["trajetos"][0]["completar"] == {}
    assert "escolha as linhas em Trajetos" in linhas.motor.log[-1]["msg"] + linhas.motor.log[0]["msg"]


def test_mudar_o_destino_tira_a_pendencia(linhas, web):
    linhas.cfg["pessoas"] = [{"id": "a", "nome": "Ana"}]
    cidade._its.clear()
    web("/api/inicio/trajeto", corpo(linhas=[], volta=""))
    t = linhas.cfg["trajetos"][0]
    web("/api/trajetos", {"trajeto": {**t, "completar": None, "destino": {"nome": "X", "lat": 0.01, "lon": 0}}})
    assert linhas.cfg["trajetos"][0]["completar"] == {}


def test_releitura_nao_consulta_a_cidade(linhas, web, monkeypatch):
    monkeypatch.setattr(api, "previsoes_da_parada", lambda *a: pytest.fail("consultou"))
    monkeypatch.setattr(api, "paradas_proximas", lambda *a: pytest.fail("consultou"))
    x, y = p(10000, 100)
    r = web(f"/api/inicio/linhas?lat={x}&lon={y}&de_novo=1")
    assert [li["linha"] for li in r["linhas"]] == ["001", "005", "003"] and r["pendente"]

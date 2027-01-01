"""A pergunta "Você está na 001?" com o app aberto. A rota é inventada (ver test_viagem)."""

import json
import threading
import urllib.request
from datetime import timedelta

import pytest

from app.base import ha, store
from app.painel import webapp
from test_viagem import Mundo, hora, p

MS = 25 / 3.6


@pytest.fixture
def mundo(monkeypatch):
    def cria(**t):
        m = Mundo(monkeypatch, **{"horarios": ["22:00"], **t})
        return m
    return cria


def andar(m, ini, seg, onde, tela=True, onibus=None):
    """`onde(s)` posição da pessoa em metros; a tela pergunta a cada 10-15 s. Devolve as perguntas."""
    vistas, pessoa = [], m.cfg["pessoas"][0]
    onibus = onibus or (lambda s: {"b1": 4000 + s * MS})

    def passo(s):
        m.bus = onibus(s)
        lado = 5
        if tela:
            m.motor.no_onibus.posicao("m", {"lat": p(onde(s), lado)[0], "lon": p(onde(s), lado)[1],
                                            "acc": 8, "idade_s": 1})
        elif s % 120 == 0:
            m.pessoa(p(onde(s), lado))
        vistas.append((s, m.motor.no_onibus.pergunta(pessoa)))
    m.rodar(ini, ini + timedelta(seconds=seg), passo)
    return vistas


def primeira(vistas):
    return next(((s, q) for s, q in vistas if q), (None, None))


@pytest.mark.parametrize("tela, ate", [(True, 130), (False, 260)])
def test_pergunta_quando_andam_juntos(mundo, tela, ate):
    m = mundo()
    vistas = andar(m, hora(12), 400, lambda s: 4000 + s * MS, tela)
    s, q = next((s, q) for s, q in vistas if q and q["onibus"][0]["metros"])
    assert s <= ate and primeira(vistas)[0] <= s
    assert q["voltar"] is None and [o["id"] for o in q["onibus"]] == ["b1"]
    assert q["onibus"][0]["desce"] == "P10000" and q["onibus"][0]["metros"] >= 300
    assert not m.motor.rastreios          # perguntar não começa nada


def test_desligada_nao_pergunta(mundo):
    m = mundo()
    m.cfg["ajustes"]["perguntar_onibus"] = False
    assert primeira(andar(m, hora(12), 300, lambda s: 4000 + s * MS))[1] is None


@pytest.mark.parametrize("onde, onibus", [
    (lambda s: 6000, lambda s: {"b1": 4000 + s * MS}),                 # parado, o ônibus passa
    (lambda s: 6000 + (s % 30), lambda s: {"b1": 6000}),               # os dois parados no mesmo lugar
    (lambda s: 6000 + s * 1.3, lambda s: {"b1": 6000 + s * MS}),       # a pé, depois que ele saiu
    (lambda s: 4000 + s * MS, lambda s: {"b1": 9000 - s * MS}),        # carro no sentido contrário
])
def test_nao_pergunta_a_toa(mundo, onde, onibus):
    assert primeira(andar(mundo(), hora(12), 600, onde, onibus=onibus))[1] is None


def test_posicao_da_cidade_atrasada(mundo):
    """A cidade mostra onde o ônibus estava 35 s antes, como nas viagens reais."""
    s, q = primeira(andar(mundo(), hora(12), 300, lambda s: 4000 + s * MS,
                          onibus=lambda s: {"b1": 4000 + (s - 35) * MS}))
    assert q and s <= 160


def test_dois_onibus_juntos(mundo):
    m = mundo()
    _, q = andar(m, hora(12), 200, lambda s: 4000 + s * MS,
                 onibus=lambda s: {"b1": 4000 + s * MS, "b2": 4050 + s * MS, "b3": 1000 + s * MS})[-1]
    assert {o["id"] for o in q["onibus"]} == {"b1", "b2"}
    assert {o["rotulo"] for o in q["onibus"]} == {"001 (b1)", "001 (b2)"}     # mesma linha: diz o veículo


def test_nao_vale_por_30_min(mundo):
    m = mundo()
    andar(m, hora(12), 150, lambda s: 4000 + s * MS)
    pessoa = m.cfg["pessoas"][0]
    assert m.motor.no_onibus.pergunta(pessoa)
    m.motor.no_onibus.nao(pessoa, ["b1"])
    assert m.motor.no_onibus.pergunta(pessoa) is None
    m.agora += timedelta(minutes=31)
    assert m.motor.no_onibus.recusas[("m", "b1")] < m.agora.timestamp()


def test_sim_comeca_a_bordo_e_chega(mundo):
    m = mundo()
    andar(m, hora(12), 150, lambda s: 4000 + s * MS)
    pessoa = m.cfg["pessoas"][0]
    assert m.motor.no_onibus.sim(pessoa, "b1") == {"ok": True, "trajeto": "t1"}
    r = m.motor.rastreios["t1"]
    assert r["a_bordo"] and r["bus_id"] == "b1" and r["destino_nome"] == "P10000"
    assert m.motor.no_onibus.pergunta(pessoa) is None
    ini = m.agora
    andar(m, ini, 900, lambda s: 5060 + s * MS, onibus=lambda s: {"b1": 5060 + s * MS})
    assert not m.motor.rastreios
    assert any("Prepare-se" in t for t in m.titulos())


def test_onibus_fora_dos_trajetos_pergunta_onde_desce(mundo):
    m = mundo(destino={"cod": "3000", "nome": "P3000", "lat": p(3000)[0], "lon": p(3000)[1]})
    _, q = andar(m, hora(12), 150, lambda s: 4000 + s * MS)[-1]
    pessoa = m.cfg["pessoas"][0]
    assert q["onibus"][0]["desce"] is None
    e = m.motor.no_onibus.sim(pessoa, "b1")["escolher"]
    assert e["trajetos"] == [] and [x["cod"] for x in e["paradas"]] == [6000, 7000, 8000, 9000, 10000, 11000]
    assert not m.motor.rastreios
    assert not m.motor.no_onibus.sim(pessoa, "b1", cod=2000)["ok"]
    chave = m.motor.no_onibus.sim(pessoa, "b1", cod=8000)["trajeto"]
    assert m.motor.rastreios[chave]["a_bordo"] and len(m.cfg["trajetos"]) == 1
    t = next(t for t in m.motor.estado_publico()["trajetos"] if t["id"] == chave)
    assert t["a_bordo"] and t["rota"] and not t["fora_do_horario"]
    m.reiniciar()                          # atualizar o app no meio não perde a viagem
    ini = m.agora
    andar(m, ini, 700, lambda s: 5060 + s * MS, onibus=lambda s: {"b1": 5060 + s * MS})
    assert not m.motor.rastreios and any("Prepare-se" in t for t in m.titulos())
    assert m.motor._trajeto(chave) is None


def test_ja_desci_sem_querer(mundo):
    m = mundo()
    andar(m, hora(12), 150, lambda s: 4000 + s * MS)
    pessoa = m.cfg["pessoas"][0]
    m.motor.no_onibus.sim(pessoa, "b1")
    m.motor.tratar_acao("DESCI|t1")
    assert m.motor.no_onibus.pergunta(pessoa) is None        # o que andaram antes não conta
    s, q = primeira(andar(m, m.agora, 200, lambda s: 5060 + s * MS,
                          onibus=lambda s: {"b1": 5060 + s * MS}))
    assert 30 <= s <= 150 and q["voltar"] == "t1" and q["linha"] == "001"
    m.motor.tratar_acao("VOLTAR|t1")
    assert m.motor.rastreios["t1"]["a_bordo"]
    m.motor.tratar_acao("DESCI|t1")
    m.motor.tratar_acao("DESCIMESMO|t1")
    assert primeira(andar(m, m.agora, 200, lambda s: 6500 + s * MS,
                          onibus=lambda s: {"b1": 6500 + s * MS}))[1] is None


def test_desceu_de_verdade_nao_pergunta(mundo):
    m = mundo()
    andar(m, hora(12), 150, lambda s: 4000 + s * MS)
    m.motor.no_onibus.sim(m.cfg["pessoas"][0], "b1")
    m.motor.tratar_acao("DESCI|t1")
    assert primeira(andar(m, m.agora, 300, lambda s: 5060 + s, onibus=lambda s: {"b1": 5060 + s * MS}))[1] is None


def test_posicao_da_tela_nao_entra_nas_regras_nem_no_disco(mundo):
    m = mundo()
    andar(m, hora(12), 60, lambda s: 4000 + s * MS)
    assert len(m.motor.no_onibus.tela["m"]) >= 4 and len(m.motor.fixes["m"]) == 1
    m.motor.no_onibus.sim(m.cfg["pessoas"][0], "b1")
    m.motor.guardar_viagens()
    assert "tela" not in json.loads(m.disco)["dados"]
    antes = len(m.motor.no_onibus.tela["m"])
    for ruim in ({}, {"lat": "x", "lon": 1}, {"lat": 95, "lon": 1}, {"lat": 0, "lon": 0, "acc": 900},
                 {"lat": 0, "lon": 0, "acc": 5, "idade_s": 9999}):
        m.motor.no_onibus.posicao("m", ruim)
    assert len(m.motor.no_onibus.tela["m"]) == antes


def test_vem_ligada_e_respeita_quem_desligou(monkeypatch, tmp_path):
    arq = tmp_path / "config.json"
    monkeypatch.setattr(store, "ARQ_CONFIG", str(arq))
    assert store.carregar()["ajustes"]["perguntar_onibus"] is True
    arq.write_text(json.dumps({"ajustes": {"perguntar_onibus": False}}))       # gravado pela 0.548.0
    cfg = store.carregar()
    assert cfg["ajustes"]["perguntar_onibus"] is True
    cfg["ajustes"]["perguntar_onibus"] = False
    arq.write_text(json.dumps(cfg))
    assert store.carregar()["ajustes"]["perguntar_onibus"] is False


def test_em_casa_a_tela_nao_le_o_gps(mundo):
    m = mundo()
    m.agora = hora(12)
    pessoa = m.cfg["pessoas"][0]
    assert m.motor.no_onibus.ler_gps(pessoa)              # sem casa conhecida, lê
    m.cfg["casa"] = {"entidade": "", "lat": p(4000)[0], "lon": p(4000)[1], "raio": 150}
    m.pessoa(p(4000, 50))
    assert not m.motor.no_onibus.ler_gps(pessoa)
    m.pessoa(p(4000, 400))
    assert m.motor.no_onibus.ler_gps(pessoa)


def test_quem_abriu_a_tela(mundo, monkeypatch):
    m = mundo()
    andar(m, hora(12), 150, lambda s: 4000 + s * MS)
    monkeypatch.setattr(ha, "estados", lambda: [
        {"entity_id": "person.a", "attributes": {"user_id": "u1", "device_trackers": ["device_tracker.iphone"]}},
        {"entity_id": "person.b", "attributes": {"user_id": "u2", "device_trackers": []}}])
    monkeypatch.setattr(ha, "servicos", lambda: [])
    httpd = webapp.criar(m.motor, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def pede(rota, dados, uid):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}{rota}", json.dumps(dados).encode(),
                                     {"Content-Type": "application/json", "X-Remote-User-Id": uid})
        return json.load(urllib.request.urlopen(req))
    try:
        assert pede("/api/aqui", {"pos": None}, "u1")["pergunta"]["onibus"][0]["id"] == "b1"
        for uid in ("u2", "", "outro"):
            assert pede("/api/aqui", {"pos": None}, uid) == {"ok": True, "pessoa": None, "pergunta": None}
            pede("/api/no_onibus", {"sim": True, "id": "b1"}, uid)
        assert not m.motor.rastreios
        assert pede("/api/no_onibus", {"sim": True, "id": "b1"}, "u1")["trajeto"] == "t1"
        assert m.motor.rastreios["t1"]["a_bordo"]
    finally:
        httpd.shutdown()
        httpd.server_close()


def esparso(m, onde, onibus, fixes, seg=400):
    """Só as posições do HA, nos segundos de `fixes`, como quando o iPhone manda poucas."""
    vistas, pessoa = [], m.cfg["pessoas"][0]

    def passo(s):
        m.bus = onibus(s)
        if any(s - 15 < f <= s for f in fixes):
            m.pessoa(p(onde(s), 5))
        vistas.append((s, m.motor.no_onibus.pergunta(pessoa)))
    ini = hora(12)
    m.rodar(ini, ini + timedelta(seconds=seg), passo)
    return vistas


def test_pergunta_pela_chance_com_pouco_gps(mundo):
    """Parado no ponto, o ônibus passa e só chega mais uma posição, a menos de 300 m dali."""
    m = mundo()
    s, q = primeira(esparso(m, lambda s: 6000 + max(0, s - 120) * MS, lambda s: {"b1": 6000 + (s - 120) * MS}, [0, 105, 150]))
    assert s is not None and s <= 200
    o = q["onibus"][0]
    assert o["id"] == "b1" and o["metros"] == 0 and 95 <= o["chance"] <= 99
    assert not m.motor.rastreios


def test_chance_com_dois_onibus_deixa_escolher(mundo):
    m = mundo()
    s, q = primeira(esparso(m, lambda s: 6000 + max(0, s - 120) * MS,
                            lambda s: {"b1": 6000 + (s - 120) * MS, "b2": 6030 + (s - 120) * MS}, [0, 105, 150]))
    assert q and {o["id"] for o in q["onibus"]} == {"b1", "b2"}
    pessoa = m.cfg["pessoas"][0]
    m.motor.no_onibus.nao(pessoa, ["b1", "b2"])
    assert m.motor.no_onibus.pergunta(pessoa) is None


@pytest.mark.parametrize("onde", [
    lambda s: 6000,                                     # ficou no ponto
    lambda s: 6000 + max(0, s - 120) * 1.3,             # saiu a pé no mesmo rumo
])
@pytest.mark.parametrize("fixes", [[0, 105, 150], [0, 60, 105, 150, 210, 270, 330], list(range(0, 400, 15))])
def test_chance_nao_pergunta_a_toa(mundo, onde, fixes):
    assert primeira(esparso(mundo(), onde, lambda s: {"b1": 6000 + (s - 120) * MS}, fixes))[1] is None


def test_gps_da_tela_vai_para_a_atividade_uma_vez(mundo):
    m = mundo()
    m.agora = hora(12)
    n, pessoa = m.motor.no_onibus, m.cfg["pessoas"][0]
    for estado in ("ok", "ok", "calado", "ok", "", "inventado"):
        n.anotar_gps(pessoa, estado)
    msgs = [x["msg"] for x in m.motor.log if "GPS da tela" in x["msg"]]
    assert sorted(msgs) == ["GPS da tela de Marcos: chegou ao app",
                            "GPS da tela de Marcos: o celular não respondeu ao pedido"]
    m.agora += timedelta(minutes=31)
    n.anotar_gps(pessoa, "ok")
    assert len([x for x in m.motor.log if "GPS da tela" in x["msg"]]) == 3


def test_chance_com_uma_posicao_so_na_espera(mundo):
    """O iPhone mandou uma posição ao chegar no ponto e outra 40 min depois, já no ônibus."""
    m = mundo()
    sai = 2400
    s, q = primeira(esparso(m, lambda s: 6000 + max(0, s - sai) * MS,
                            lambda s: {"b1": 6000 + (s - sai) * MS} if s > sai - 800 else {}, [0, sai + 35], sai + 200))
    assert s is not None and q["onibus"][0]["chance"] >= 95

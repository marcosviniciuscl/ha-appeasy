"""Rotas e viagens inventadas: posição real de alguém nunca entra aqui (o repositório é público)."""
import json
import os
import sys
import threading
import urllib.request
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.base import geo, ha, store
from app.memoria import compartilhar, tempos, voltas
from app.painel import webapp
from app.viagem import rotina

TZ = timezone(timedelta(hours=-3))
SEG = datetime(2026, 3, 2, tzinfo=TZ)          # segunda, sem feriado na semana
G = 1 / 111195                                 # graus por metro perto do equador


def p(leste, norte=0):
    return (norte * G, leste * G)


def linha(sigla, pontos, cods=range(500, 10000, 1000)):
    r = geo.Rota(pontos)
    ps = [{"cod": f"{sigla}-{s}", "nome": f"P{s}", "lat": r.ponto_em(s)[0], "lon": r.ponto_em(s)[1], "s": s} for s in cods]
    return {"sigla": sigla, "cod_it": sigla, "rota": r, "paradas": ps}


IDA = linha("001", [p(x) for x in range(0, 10001, 200)])
VOLTA = linha("001", [p(x, 15) for x in range(10000, -1, -200)])
IRMA = linha("002", [p(x) for x in range(0, 8001, 200)] + [p(8000, y) for y in range(200, 3001, 200)], range(500, 8001, 1000))
OUTRA = linha("003", [p(x, 2500) for x in range(0, 10001, 200)])
ITS = [IDA, VOLTA, IRMA, OUTRA]


def viagem_de(quando, espera_min=8, de=1500, ate=6500, norte=0):
    """Casa a 300 m do ponto, espera, 5 km a 25 km/h e a chegada. `quando` é a hora em que anda."""
    t0, sinal = quando.timestamp(), 1 if ate > de else -1
    casa = p(de, norte - 300)
    xs = [(t0 - 3 * 3600, *casa, 10), (t0 - espera_min * 60 - 240, *casa, 10)]
    if espera_min:
        xs += [(t0 - espera_min * 60 + k * 60, *p(de + 5 * (k % 2), norte + 3), 10) for k in range(espera_min + 1)]
    n = abs(ate - de) // 500
    xs += [(t0 + 72 * k, *p(de + sinal * 500 * k, norte + 4), 12) for k in range(1, n + 1)]
    return xs + [(t0 + 72 * n + 300, *p(ate + 60, norte + 80), 10)]


@pytest.fixture
def mundo(monkeypatch):
    m = type("M", (), {})()
    m.gps, m.pedidos = [], []
    m.cfg = store._padroes()
    m.cfg["pessoas"] = [{"id": "a", "nome": "Ana", "entidade": "person.ana", "notify": "notify.ana", "ativo": True}]
    m.cfg["trajetos"] = []

    def historico(e, ini, fim):
        m.pedidos.append((ini, fim))
        return None if m.gps is None else [x for x in m.gps if ini <= x[0] <= fim]
    monkeypatch.setattr(ha, "historico", historico)
    monkeypatch.setattr(rotina.time, "sleep", lambda s: None)
    monkeypatch.setattr(rotina, "_its_perto", lambda lugares: ITS)
    m.ler = lambda quando: rotina.ler(m.cfg["pessoas"][0], quando.timestamp(), TZ)
    m.rotinas = lambda quando: rotina.rotinas("a", m.cfg, quando.timestamp(), TZ)
    m.viagens = lambda: rotina._d["pessoas"]["a"]["viagens"]
    return m


def dia(n, h=7, mi=30):
    return SEG + timedelta(days=n, hours=h, minutes=mi)


def test_reconhece_pontos_linhas_e_espera(mundo):
    mundo.gps = viagem_de(dia(0))
    assert mundo.ler(dia(0, 9)) == 1
    v = mundo.viagens()[0]
    assert (v["a"]["cod"], v["b"]["cod"]) in {("001-1500", "001-6500"), ("002-1500", "002-6500")}
    assert v["linhas"] == ["001", "002"]              # as duas servem; a paralela e a volta não
    assert v["espera"] >= 7 * 60
    assert rotina.chance(v["espera"]) >= rotina.CERTA


def test_sentido_contrario_usa_a_volta(mundo):
    mundo.gps = viagem_de(dia(0), de=6500, ate=1500, norte=15)
    mundo.ler(dia(0, 9))
    v = mundo.viagens()[0]
    assert v["linhas"] == ["001"]
    assert (v["a"]["cod"], v["b"]["cod"]) == ("001-3500", "001-8500")


def test_carro_no_mesmo_caminho_fica_em_duvida(mundo):
    mundo.gps = viagem_de(dia(0), espera_min=0)
    mundo.ler(dia(0, 9))
    assert rotina.DUVIDA <= rotina.chance(mundo.viagens()[0]["espera"]) < rotina.CERTA


def test_caminho_fora_das_linhas_nao_e_viagem(mundo):
    mundo.gps = viagem_de(dia(0), norte=900)
    assert mundo.ler(dia(0, 9)) == 0


def test_viagem_em_curso_espera_e_nao_se_repete(mundo):
    mundo.gps = viagem_de(dia(0))
    assert mundo.ler(dia(0, 7, 40)) == 0
    assert mundo.ler(dia(0, 9)) == 1
    assert mundo.ler(dia(0, 9, 15)) == 0
    assert len(mundo.viagens()) == 1


def test_pausa_no_gps_troca_o_pedaco_pela_viagem_inteira(mundo):
    tudo = viagem_de(dia(0), ate=8500)
    corte = dia(0).timestamp() + 72 * 7
    mundo.gps = [x for x in tudo if x[0] <= corte]
    assert mundo.ler(dia(0, 7, 55)) == 1
    mundo.gps = tudo
    assert mundo.ler(dia(0, 9)) == 1
    assert [v["b"]["cod"][-4:] for v in mundo.viagens()] in (["8500"], ["7500"])


def test_ha_fora_do_ar_tenta_de_novo(mundo):
    mundo.gps = None
    assert mundo.ler(dia(0, 9)) == 0
    assert not rotina._d["pessoas"]["a"]["lido"]
    mundo.gps = viagem_de(dia(0))
    assert mundo.ler(dia(0, 10)) == 1


def rotina_pronta(mundo, dias=(0, 1, 2), **k):
    mundo.gps = [x for n in dias for x in viagem_de(dia(n), **k)]
    mundo.ler(dia(max(dias), 12))
    return dia(max(dias), 12)


def test_tres_dias_viram_sugestao_com_trajeto_pronto(mundo):
    agora = rotina_pronta(mundo, (0, 1))
    assert [r["estado"] for r in mundo.rotinas(agora)] == ["juntando"]
    agora = rotina_pronta(mundo)
    r, = mundo.rotinas(agora)
    assert (r["estado"], r["k"], r["n"], r["dias"]) == ("sugerir", 3, 3, [0, 1, 2, 3, 4])
    assert r["hora"] == "07:10"                       # chega ao ponto 07:22, menos 10, arredondado
    assert r["w"] == round(rotina.wilson(3, 3), 2) == .65


def test_uma_vez_por_semana_nao_vira_todo_dia_util(mundo):
    quintas = (3, 10, 17)
    mundo.gps = [x for n in range(19) for x in
                 (viagem_de(dia(n)) if n in quintas else [(dia(n).timestamp(), *p(0, -5000), 10)])]
    for n in (9, 19):
        mundo.ler(dia(n, 12))
    r, = mundo.rotinas(dia(19, 12))
    assert (r["estado"], r["dias"], r["k"], r["n"]) == ("sugerir", [3], 3, 3)


def test_duvida_repetida_pergunta_e_a_resposta_vale(mundo):
    agora = rotina_pronta(mundo, espera_min=0)
    r, = mundo.rotinas(agora)
    assert r["estado"] == "perguntar"
    assert not rotina.linhas_agora(mundo.cfg, dia(2, 7, 30).timestamp(), TZ)
    ts = agora.timestamp()
    assert rotina.responder("a", r["id"], "sim", mundo.cfg, ts, TZ)
    assert [x["estado"] for x in mundo.rotinas(agora)] == ["sugerir"]
    assert rotina.responder("a", r["id"], "nao", mundo.cfg, ts, TZ) is False       # a rotina certa tem outro id
    r, = mundo.rotinas(agora)
    assert rotina.responder("a", r["id"], "nao", mundo.cfg, ts, TZ)
    assert mundo.rotinas(agora) == []


def test_nao_de_uma_viagem_vale_so_para_ela(mundo):
    agora = rotina_pronta(mundo)
    ts, v = agora.timestamp(), mundo.viagens()[0]
    diz = lambda acao: rotina.responder("a", None, acao, mundo.cfg, ts, TZ, vista=v["i"])      # noqa: E731
    pessoa, antes = rotina._d["pessoas"]["a"], rotina._contagem(rotina._d["pessoas"]["a"])
    k = mundo.rotinas(agora)[0]["k"]
    assert diz("nao") and diz("nao")
    assert [rotina._resposta(pessoa, x) for x in mundo.viagens()] == ["nao"] + [None] * (k - 1)
    assert len(pessoa["respostas"]) == 1 and mundo.rotinas(agora)[0]["k"] == k - 1
    assert rotina._contagem(pessoa) == (antes[0], 5 / 30)
    assert diz("desfazer") and pessoa["respostas"] == [] and mundo.rotinas(agora)[0]["k"] == k
    assert not diz("recusada") and not rotina.responder("a", None, "nao", mundo.cfg, ts, TZ, vista=1)


def test_resposta_da_viagem_ganha_da_do_caminho_e_a_antiga_nao_vale_para_as_proximas(mundo):
    agora = rotina_pronta(mundo)
    pessoa, (v, *_, u) = rotina._d["pessoas"]["a"], mundo.viagens()
    pessoa["respostas"] = [{"r": "nao", "a": v["a"], "b": v["b"], "min": 0, "ts": u["i"] - 60}]      # até a 0.572.0
    assert rotina._resposta(pessoa, v) == "nao" and rotina._resposta(pessoa, u) is None
    assert rotina.responder("a", None, "desfazer", mundo.cfg, agora.timestamp(), TZ, vista=v["i"])
    assert rotina._resposta(pessoa, v) is None
    pessoa["respostas"].append({"r": "sim", "a": v["a"], "b": v["b"], "min": 450, "ts": agora.timestamp()})
    assert rotina._resposta(pessoa, u) == "sim" and rotina._resposta(pessoa, v) is None


def test_parado_uma_hora_perto_do_ponto_com_o_gps_calado_nao_e_espera(mundo):
    t0 = dia(0).timestamp()
    xs = [x for x in viagem_de(dia(0), espera_min=0) if x[0] > t0]
    # 37 min vistos junto do ponto, 54 min sem GPS e uma leitura já fora dele, antes de sair
    mundo.gps = [(t0 - 91 * 60, *p(1500, 3), 10), (t0 - 54 * 60, *p(1505, 3), 10), (t0, *p(1650, 3), 5)] + xs
    mundo.ler(dia(0, 12))
    v, = mundo.viagens()
    assert v["espera"] == 0 and v["ponto"] == v["i"]
    v.update(espera=2220, ponto=v["i"] - 91 * 60)              # como a 0.572.0 guardou
    rotina._salvar()
    rotina.carregar()
    assert mundo.viagens()[0]["espera"] == 0


def test_recusa_vale_60_dias(mundo):
    agora = rotina_pronta(mundo)
    r, = mundo.rotinas(agora)
    rotina.responder("a", r["id"], "recusada", mundo.cfg, agora.timestamp(), TZ)
    assert mundo.rotinas(agora)[0]["estado"] == "recusada"
    assert not rotina.linhas_agora(mundo.cfg, dia(3).timestamp(), TZ)
    rotina._d["pessoas"]["a"]["respostas"][0]["ts"] -= 61 * rotina.DIA
    assert mundo.rotinas(agora)[0]["estado"] == "sugerir"


def test_trajeto_que_ja_cobre_nao_e_sugerido(mundo):
    agora = rotina_pronta(mundo)
    r, = mundo.rotinas(agora)
    t = {"id": "t", "pessoa": "a", "ativo": True, "tipo_horario": "liberado", "dias": [0, 1, 2, 3, 4],
         "horarios": [r["hora"]], "linhas": r["linhas"], "destino": r["b"]}
    mundo.cfg["trajetos"] = [t]
    assert mundo.rotinas(agora)[0]["estado"] == "trajeto"
    t["horarios"] = ["17:00"]
    assert mundo.rotinas(agora)[0]["estado"] == "sugerir"


def test_so_acompanha_na_hora_da_rotina(mundo):
    rotina_pronta(mundo)

    def linhas(quando):
        rotina.mudou()
        return rotina.linhas_agora(mundo.cfg, quando.timestamp(), TZ)
    assert linhas(dia(3, 7, 0)) == {"1", "2"}
    assert linhas(dia(3, 12)) == linhas(dia(5, 7, 30)) == set()       # fora da hora; sábado
    rotina.responder("a", None, "tirar", mundo.cfg, 0, TZ, linha="002")
    assert linhas(dia(3, 7, 0)) == {"1"}
    rotina.acompanhar_de_novo("002")
    assert linhas(dia(3, 7, 0)) == {"1", "2"}
    assert linhas(dia(2 + 31, 7, 0)) == set()                         # 30 dias sem uso


def test_disco_guarda_so_pontos_e_horas_e_nao_vai_no_arquivo_exportado(mundo):
    agora = rotina_pronta(mundo)
    antes = mundo.rotinas(agora)
    texto = open(rotina.ARQ, encoding="utf-8").read()
    for x in mundo.gps:
        assert str(x[1]) not in texto or x[1] == 0
    rotina.limpar()
    rotina.carregar()
    assert mundo.rotinas(agora) == antes
    assert "rotina" not in open(compartilhar.__file__, encoding="utf-8").read()


def test_painel_mostra_responde_e_esquece(mundo, monkeypatch):
    agora = rotina_pronta(mundo)
    monkeypatch.setattr(webapp.time, "time", lambda: agora.timestamp())

    class Motor:
        cfg = mundo.cfg
        fuso = staticmethod(lambda: TZ)
        sigla_exib = staticmethod(lambda s: str(s).zfill(3))
        linhas_marcadas = staticmethod(lambda: ["001"])
        celular_existe = staticmethod(lambda n: True)
        registrar = salvar = staticmethod(lambda *_: None)
        pessoa_do_usuario = staticmethod(lambda u: None)

        def _pessoa(self, pid):
            return next((x for x in self.cfg["pessoas"] if x["id"] == pid), None)

    httpd = webapp.criar(Motor(), 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def post(url, dados):
        return json.load(urllib.request.urlopen(urllib.request.Request(
            base + url, json.dumps(dados).encode(), {"Content-Type": "application/json"})))
    try:
        d = json.load(urllib.request.urlopen(base + "/api/rotina"))["pessoas"][0]
        r = d["rotinas"][0]
        assert (r["linhas"], r["aprendidas"], r["horario"]) == (["001", "002"], ["002"], "07:30")
        assert d["viagens"][0]["chance"] == 95
        assert post("/api/rotina", {"pessoa": "a", "linha": "002", "acao": "tirar"})["ok"]
        assert json.load(urllib.request.urlopen(base + "/api/rotina"))["pessoas"][0]["rotinas"][0]["aprendidas"] == []
        try:
            velha = post("/api/rotina", {"pessoa": "a", "id": "nada", "acao": "sim"})["ok"]
        except urllib.error.HTTPError:
            velha = False
        assert not velha
        assert post("/api/pessoas", {"pessoa": {**mundo.cfg["pessoas"][0], "aprender": False}})["ok"]
        assert "a" not in rotina._d["pessoas"]
        assert json.load(urllib.request.urlopen(base + "/api/rotina"))["pessoas"] == []
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_espera_conhecer_as_linhas(monkeypatch):
    n = {"total": 100, "vistas": 40}
    monkeypatch.setattr(rotina.cidade, "andamento", lambda: n)
    monkeypatch.setattr(rotina.api, "liberada", lambda: True)
    assert not rotina.pronta()
    n["vistas"] = 96
    assert rotina.pronta()
    monkeypatch.setattr(rotina.api, "liberada", lambda: False)
    assert not rotina.pronta()


def test_historico_le_a_resposta_do_ha(monkeypatch):
    pedido = {}

    class R:
        status_code = 200

        def json(self):
            return [[{"last_updated": "2026-03-02T10:00:00+00:00", "attributes": {"latitude": 1, "longitude": 2, "gps_accuracy": 9}},
                     {"last_updated": "2026-03-02T10:01:00+00:00", "attributes": {}}]]

    def get(url, **k):
        pedido.update(url=url, **k)
        return R()
    monkeypatch.setattr(ha.requests, "get", get)
    ts = datetime(2026, 3, 2, 10, tzinfo=timezone.utc).timestamp()
    assert ha.historico("person.ana", ts - 60, ts + 60) == [(ts, 1.0, 2.0, 9.0)]
    assert "2026-03-02T09%3A59%3A00%2B00%3A00" in pedido["url"]
    R.status_code = 500
    assert ha.historico("person.ana", ts - 60, ts + 60) is None


class Tela:
    """O que `rotina.mapa` usa do motor."""

    def __init__(self, cfg):
        self.cfg = cfg

    def _pessoa(self, pid):
        return next((x for x in self.cfg["pessoas"] if x["id"] == pid), None)

    fuso = staticmethod(lambda: TZ)
    sigla_exib = staticmethod(lambda s: str(s).zfill(3))


@pytest.fixture
def viagem_no_mapa(mundo, monkeypatch):
    for n, li in enumerate(ITS):
        monkeypatch.setitem(li, "cod_it", n)
    mundo.gps = viagem_de(dia(0))
    mundo.ler(dia(0, 9))
    mundo.onibus = []
    monkeypatch.setattr(voltas, "listar", lambda k, *a, **b: [v for v in mundo.onibus if v["k"] == k])
    monkeypatch.setattr(tempos, "medido", lambda *a: None)
    mundo.mapa = lambda: rotina.mapa(Tela(mundo.cfg), "a", mundo.viagens()[0]["i"])
    return mundo


def onibus(atraso_min=0, k="1|0", id="77"):
    """Passa em 1.500 m às 07:30 mais o atraso, a 25 km/h."""
    ini = dia(0).timestamp() + 60 * atraso_min - 1500 * .144
    return {"k": k, "v": id, "i": ini, "f": ini + 1440, "t": [round((s * 100 + 50) * .144 / 60) for s in range(100)]}


def test_mapa_tem_caminho_velocidade_e_onibus_junto(viagem_no_mapa):
    m = viagem_no_mapa
    m.onibus = [onibus(9, id="9"), onibus(1)]
    d = m.mapa()
    assert d["vel"] == m.viagens()[0]["vel"]
    media, pico, minutos = d["vel"]
    assert (22 <= media <= 27, 24 <= pico <= 27, 11 <= minutos <= 13) == (True, True, True)
    assert len(d["gps"]) >= 8 and len(d["rota"]) > 50
    assert (d["junto"]["id"], d["junto"]["linha"], d["vistas"]) == ("77", "001", ["001"])
    assert str(d["gps"][3][1]) not in open(rotina.ARQ, encoding="utf-8").read()


def test_onibus_em_outra_hora_nao_foi_junto(viagem_no_mapa):
    viagem_no_mapa.onibus = [onibus(-5), onibus(5)]
    d = viagem_no_mapa.mapa()
    assert (d["junto"], d["vistas"]) == (None, ["001"])
    viagem_no_mapa.onibus = [onibus(180)]
    assert viagem_no_mapa.mapa()["vistas"] == []           # nada gravado nessa hora: não prova nada


def test_onibus_parado_no_ponto_ainda_conta(viagem_no_mapa):
    v = onibus(0)
    v["t"] = [t if s <= 40 else t + 4 for s, t in enumerate(v["t"])]     # 4 min parado em 4 km
    fx = [rotina.viagem.Fix(v["i"] + 60 * m, *p(s), 10, None) for s, m in
          ((1500, 4), (2500, 6), (3200, 8), (4050, 12), (5500, 17), (6500, 20))]
    c = [(i, s) for i, s in enumerate((1500, 2500, 3200, 4050, 5500, 6500))]
    assert rotina.junto(fx, c, [v])


def test_tempo_da_linha(viagem_no_mapa, monkeypatch):
    for levou, ok in ((12, True), (30, False), (6, False)):
        monkeypatch.setattr(tempos, "medido", lambda *a: (levou * 60, 5))
        assert viagem_no_mapa.mapa()["ritmo"] == {"linha": "001", "min": levou, "ok": ok} or \
            viagem_no_mapa.mapa()["ritmo"] == {"linha": "002", "min": levou, "ok": ok}


def test_mapa_sem_gps_mostra_so_a_rota(viagem_no_mapa):
    m = viagem_no_mapa
    m.gps = []
    d = m.mapa()
    assert (d["sem_gps"], d["gps"], d["junto"]) == ("velho", [], None)
    assert d["vel"] and len(d["rota"]) > 50
    m.gps = None
    assert m.mapa()["sem_gps"] == "fora"
    assert rotina.mapa(Tela(m.cfg), "a", 123) is None

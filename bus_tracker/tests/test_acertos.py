"""O que a tela Rede neural recebe das comparações gravadas."""

import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.memoria import aprendizado
from app.painel import webapp
from app.rede import acertos, modelos, previsoes

TZ = ZoneInfo("America/Bahia")
T0 = datetime(2026, 12, 1, 12, tzinfo=TZ)


@pytest.fixture(autouse=True)
def limpo(monkeypatch, tmp_path):
    previsoes.limpar()
    modelos.limpar()
    monkeypatch.setattr(previsoes, "ARQ", str(tmp_path / "p.jsonl"))
    monkeypatch.setattr(previsoes, "ARQ_FORA", str(tmp_path / "fora.jsonl"))
    monkeypatch.setattr(previsoes.time, "time", lambda: T0.timestamp() + 86400)
    yield
    previsoes.limpar()


def nota(i, k="85|7", m=2500, real=600, a=None, n=None):
    dt = T0 + timedelta(minutes=i)
    c = {"ts": dt.timestamp(), "hora": dt.hour + dt.minute / 60, "tipo": 0, "comprimento": 10000, "vel": 30,
         "ritmo": 0, "vizinho": 0}
    return {"ts": round(dt.timestamp()), "v": f"o|{i}", "k": k, "m": m, "d": dt.date().isoformat(), "b": 500.0, "r": real,
            "a": a, "n": n, "x": previsoes._entrada(c, 1000, 1000 + m, 500, True)}


def tela(**mais):
    return acertos.tela(previsoes.notas(), **previsoes.para_a_tela(), agora=T0.timestamp() + 7200, tz=TZ, **mais)


def test_sem_nada_gravado_a_resposta_vem_vazia():
    d = tela()
    assert d["ok"] and d["blocos"] == d["pontos"] == d["recentes"] == d["amostras"] == [] and d["vistos"]["n"] == 0


def test_resume_por_linha_e_so_mostra_modelo_que_previu():
    previsoes._gravar([nota(0), nota(1, real=380), nota(2, "59|1", 5000)])
    previsoes.carregar()
    d = tela(nome=lambda s: "0" + s)
    assert [(b["id"], b["nome"], b["n"]) for b in d["blocos"]] == [("", "Todas", 3), ("59", "059", 1), ("85", "085", 2)]
    todas = d["blocos"][0]
    assert list(todas["modelos"]) == ["base"] and todas["modelos"]["base"]["media"] == pytest.approx(320 / 180, abs=.001)
    lado = todas["modelos"]["base"]["lado"]
    assert sum(lado) == 3 and lado[6] == 2 and lado[14] == 1      # -1,67 min duas vezes e +2 min
    assert [(x["nome"], x["n"]) for x in todas["dist"]] == [(2500, 2), (5000, 1)] and todas["hora"][0]["nome"] == 12
    previsoes._gravar([nota(3, a=590, n=610)])
    previsoes.carregar()
    d = tela()
    assert d["blocos"][0]["n"] == 1 and set(d["blocos"][0]["modelos"]) == {"base", "arvore", "rede"}
    assert d["recentes"][0]["v"] == "o|3" and len(d["recentes"]) == 4       # a mais nova em cima
    json.dumps(d)


def test_conta_o_que_ja_viu_e_o_comprimento_com_as_importadas():
    previsoes._gravar([nota(0), nota(1, m=8000)])
    previsoes.carregar()
    previsoes.por_de_fora([nota(5, "59|1")])
    v = tela()["vistos"]
    assert v["n"] == 3 and v["linha"] == {"85|7": 2, "59|1": 1} and v["dia"] == [3, 0, 0] and v["medido"] == [0, 3]
    assert v["comp"]["85|7"] == pytest.approx(10000, abs=5) and sum(v["hora"]) == sum(v["dist"]) == 3


def test_muitas_viram_uma_amostra_espalhada(monkeypatch):
    monkeypatch.setattr(acertos, "PONTOS", 10)
    previsoes._gravar([nota(i) for i in range(95)])
    previsoes.carregar()
    d = tela()
    assert len(d["pontos"]) == 10 and d["blocos"][0]["n"] == 95 and d["pontos"][-1][1] == "o|85"


def test_rotas_da_tela(monkeypatch):
    previsoes._gravar([nota(0)])
    previsoes.carregar()

    class Motor:
        cfg = {}
        linhas_observadas = staticmethod(lambda: [])
        sigla_exib = staticmethod(lambda s: s)
        fuso = staticmethod(lambda: TZ)

    httpd = webapp.criar(Motor(), 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    ler = lambda u: json.load(urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}{u}"))    # noqa: E731
    try:
        r = ler("/api/rede")
        assert r["chaves"] == ["85|7"] and not r["treinada"] and r["etapas"] == list(modelos.ETAPAS)
        assert ler("/api/rede/notas")["ok"]
        a = ler(f"/api/rede/nota?ts={round(T0.timestamp())}&v=o%7C0&m=2500")
        assert a["ok"] and len(a["x"]) == len(modelos.ENTRADAS)
        for u in ("ts=1&v=o&m=2500", "ts=x"):
            with pytest.raises(urllib.error.HTTPError):
                ler("/api/rede/nota?" + u)
        js = urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}/static/rede.js?v=1")
        assert "javascript" in js.headers["Content-Type"]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_caminhos_do_mesmo_destino_ganham_uma_rua_so_deles():
    def it(para, *ruas):
        return {"linha": "085", "para": para, "_ruas": list(ruas)}
    a, b, c, d = aprendizado._diferenciar([it("T", "A", "B", "Z"), it("T", "A", "C", "Z"), it("T", "A", "Z"), it("U", "A")])
    assert [x["por"] for x in (a, b, c, d)] == ["por B", "por C", "caminho 3", ""] and "_ruas" not in a

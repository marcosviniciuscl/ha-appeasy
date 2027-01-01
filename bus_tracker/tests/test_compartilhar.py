"""Exportar num app e importar em outro: o que sai, o que entra e o que não conta em dobro."""

import gzip
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.base import siumobile as api
from app.memoria import chance, compartilhar, percurso, saidas, tempos, voltas
from app.painel import webapp
from app.rede import modelos, previsoes, treino

TZ = ZoneInfo("America/Bahia")
HOJE = datetime.now(TZ).replace(hour=12, minute=0, second=0, microsecond=0)
while saidas.tipo_do_dia(HOJE.date()):          # o teste compara dias úteis: no feriado, vale o último
    HOJE -= timedelta(days=1)
DIAS = [d for d in (HOJE - timedelta(days=n) for n in range(1, 30)) if saidas.tipo_do_dia(d.date()) == 0][:6]
X = [0.1] * len(treino.ENTRADAS)


class App:
    """Uma instalação: trocar de app troca a pasta e esvazia a memória."""

    def __init__(self, mp, pasta):
        self.mp, self.pasta = mp, pasta
        pasta.mkdir()

    def usar(self):
        for m in (compartilhar, voltas, previsoes, saidas, tempos, percurso):
            self.mp.setattr(m, "DIR_DADOS", str(self.pasta))
        for m, n in ((voltas, "voltas.jsonl"), (previsoes, "previsoes.jsonl"), (saidas, "saidas.json"),
                     (tempos, "tempos.json"), (percurso, "percursos.json")):
            self.mp.setattr(m, "ARQ", str(self.pasta / n))
        self.mp.setattr(previsoes, "ARQ_FORA", str(self.pasta / "fora.jsonl"))
        zerar()
        for m in (voltas, previsoes, saidas, tempos, percurso):
            m.carregar()
        compartilhar.aplicar()
        return self


def zerar():
    for m in (voltas, previsoes, saidas, tempos):
        m.limpar()
    percurso._dados.clear()
    percurso.por_de_fora({})
    compartilhar._aplicado.update(ts=0.0, resumos=[])


@pytest.fixture
def apps(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "metros_guardados", lambda c: 3000)
    yield App(monkeypatch, tmp_path / "a"), App(monkeypatch, tmp_path / "b")
    zerar()


def viu(dias, k="85|7", v="100", hora=8, atraso=0):
    """O app viu, em cada dia, o ônibus sair às `hora` e fazer a rota de 3 km em 15 min."""
    sigla, cod = k.split("|")
    for d in dias:
        t0 = (d.replace(hour=hora) + timedelta(seconds=atraso)).timestamp()
        viagem = {"k": k, "v": v, "i": round(t0), "f": round(t0) + 900, "c": 3000,
                  "t": [i // 2 for i in range(31)], "d": [[-12.1, -38.9]]}
        with voltas._lock:
            voltas._viagens.append(viagem)
        voltas._gravar(viagem)
        x = saidas._dados.setdefault(k, {}).setdefault(d.date().isoformat(), {"s": [], "h": []})
        x["s"].append(hora * 60 + atraso // 60)
        x["h"] = sorted({*x["h"], *range(6, 20)})
        previsoes._gravar([{"ts": round(t0) + 300, "v": f"{v}|{round(t0)}", "k": k, "m": 1000, "b": 200.0, "r": 260.0,
                            "d": d.date().isoformat(), "x": X, "a": 210.0, "n": None}])
        percurso.registrar(sigla, int(cod), -12.25, -38.95)
        tempos.registrar(v, sigla, int(cod), 500, t0, hora)
        tempos.registrar(v, sigla, int(cod), 2500, t0 + 400, hora)
    saidas.salvar(force=True)
    tempos.salvar(force=True)
    percurso.salvar(force=True)
    previsoes.carregar()


def abrir(dados):
    return json.loads(gzip.decompress(dados))


def fechar(p):
    return gzip.compress(json.dumps(p).encode())


def test_de_um_app_para_outro(apps):
    a, b = apps
    a.usar()
    viu(DIAS)
    nome, arq = compartilhar.exportar({"85"})
    assert nome.endswith(".json.gz") and "/" not in nome
    b.usar()
    assert tempos.segundos("085", 7, 500, 2500, 8) is None
    r = compartilhar.importar(arq)
    assert r["viagens"] == 6 and r["comparacoes"] == 6 and r["linhas"] == [{"linha": "85", "viagens": 6}]
    for _ in range(2):                              # agora e depois de reiniciar
        assert len(voltas.listar("85|7")) == 6
        assert tempos.segundos("085", 7, 500, 2500, 8) == pytest.approx(400, abs=2)
        assert tempos.medido("085", 7, 500, 2500, 4)[1] == 6
        assert saidas.habituais("085", 7, HOJE.date()) == [480]
        assert percurso._celulas("85|7") and previsoes.resumo()["comparacoes"] == 6
        for s in (0, 1500):                         # no terminal e no meio do caminho
            (h,) = chance.horarios("085", [(7, s)], HOJE.date(), TZ)
            assert (h["vezes"], h["dias"]) == (6, 6)
        b.usar()
    # nada disso vira dado daqui, nem vale para aviso, aprovação de modelo ou consulta à cidade
    assert voltas.minhas() == [] == previsoes.notas() and saidas.minhas() == {} == tempos.minhas()
    assert voltas.listar("85|7", minhas=True) == [] and voltas.chaves() == set() == saidas.chaves()
    assert chance.horarios("085", [(7, 1500)], HOJE.date(), TZ, minhas=True) == []
    assert saidas.vistas("085", 7, 0, minhas=True) == []
    with pytest.raises(compartilhar.Recusado):
        compartilhar.exportar()
    assert compartilhar.remover(r["origem"]) and not compartilhar.remover(r["origem"])
    assert voltas.listar("85|7") == [] and tempos.segundos("085", 7, 500, 2500, 8) is None
    assert previsoes.resumo()["comparacoes"] == 0 and percurso._celulas("85|7") == {}
    assert not compartilhar.remover("../../origem")


def test_o_que_os_dois_viram_conta_uma_vez(apps):
    a, b = apps
    a.usar()
    viu(DIAS)
    viu(DIAS, v="200", hora=10)
    _, arq = compartilhar.exportar()
    b.usar()
    viu(DIAS[:4], atraso=60)                        # os mesmos ônibus das 8 h, lidos 1 min depois
    compartilhar.importar(arq)
    compartilhar.importar(arq)                      # e o mesmo arquivo duas vezes
    assert len(compartilhar.tela()["importados"]) == 1
    assert len(voltas.listar("85|7")) == 6 + 6
    assert compartilhar.tela()["importados"][0]["usadas"] == {"viagens": 8, "comparacoes": 8, "mudou": []}
    assert previsoes.resumo()["comparacoes"] == 12 and len(treino.ler_tudo()) == 12
    assert all(len(x) == 2 for x in saidas.do_itinerario("85", 7).values())
    assert [h["dias"] for h in chance.horarios("85", [(7, 1500)], HOJE.date(), TZ)] == [6, 6]


def test_dia_em_que_so_um_olhava_nao_vira_falta(apps):
    a, b = apps
    a.usar()
    viu(DIAS[:3])
    _, arq = compartilhar.exportar()
    b.usar()
    viu(DIAS[3:], k="59|3", v="300")                # nos outros dias este app só via outra linha
    compartilhar.importar(arq)
    (h,) = chance.horarios("85", [(7, 1500)], HOJE.date(), TZ)
    assert (h["vezes"], h["dias"]) == (3, 3)


def test_o_tempo_daqui_vale_mais(apps):
    a, b = apps
    a.usar()
    viu(DIAS)
    _, arq = compartilhar.exportar()
    b.usar()
    for n in range(4):
        tempos.registrar("9", "85", 7, 500, n * 9000, 8)
        tempos.registrar("9", "85", 7, 1500, n * 9000 + 500, 8)
    compartilhar.importar(arq)
    assert tempos.segundos("85", 7, 500, 1500, 8) == pytest.approx(500, abs=2)
    assert tempos.segundos("85", 7, 500, 2500, 8) == pytest.approx(500 + 200, abs=2)


def test_nada_de_pessoa_sai(apps):
    """Mesmo que um registro ganhe um campo novo, só sai o que a peneira conhece."""
    apps[0].usar()
    viu(DIAS)
    viu(DIAS, k="59|3", v="300")
    for grupo in (voltas._viagens, saidas._dados["85|7"].values(), tempos._dados.values()):
        for x in grupo:
            x["pessoa"] = "SEGREDO"
    with open(previsoes.ARQ, "a") as f:
        f.write(json.dumps({**json.loads(open(previsoes.ARQ).readline()), "zona": "SEGREDO"}) + "\n")
    p = abrir(compartilhar.exportar({"85"})[1])
    texto = json.dumps(p)
    assert "SEGREDO" not in texto and "59|3" not in texto and api.cidade_atual()["base"] not in texto
    assert set(p) == {"formato", "v", "origem", "cidade", "app", "criado", "metros", "viagens", "previsoes",
                      "saidas", "olhadas", "tempos", "caminho"}
    assert {c for v in p["viagens"] for c in v} == set("kvifct")
    assert {c for v in p["previsoes"] for c in v} == {"ts", "v", "k", "m", "d", "b", "r", "x"}


def test_saidas_da_rota_viajam_e_o_estranho_nao():
    agora = time.time()
    v = {"k": "85|7", "v": "1", "i": agora - 900, "f": agora, "c": 3000, "t": [None] * 31, "g": [[100, 900]],
         "x": [[1000, 1500, 60, 150, [[-12.1, -38.9, 90]]], [2900, None, 400, None, [[-12.1, -38.9, 420]]]]}
    assert {c: compartilhar._viagem(v, agora)[c] for c in "xg"} == {c: v[c] for c in "xg"}
    for x in ([["SEGREDO", 1, 1, 1, []]], [[1, 1, 1, 1, [["SEGREDO", 0, 0]]]], [[1, 99999, 1, 1, []]]):
        assert compartilhar._lista([{**v, "x": x}], compartilhar._viagem, agora, 9) == []


def test_rota_que_mudou_fica_de_fora(apps, monkeypatch):
    a, b = apps
    a.usar()
    viu(DIAS)
    _, arq = compartilhar.exportar()
    b.usar()
    monkeypatch.setattr(api, "metros_guardados", lambda c: 4200)
    compartilhar.importar(arq)
    assert voltas.listar("85|7") == [] and tempos.segundos("85", 7, 500, 2500, 8) is None
    assert compartilhar.tela()["importados"][0]["usadas"]["mudou"] == ["85"]


def test_arquivo_que_nao_serve(apps, monkeypatch):
    a, b = apps
    a.usar()
    viu(DIAS)
    _, arq = compartilhar.exportar()
    with pytest.raises(compartilhar.Recusado, match="deste mesmo app"):
        compartilhar.importar(arq)
    b.usar()
    p = abrir(arq)
    for ruim, motivo in ((b"", "não é"), (b"oi", "não é"), (arq[:-40], "incompleto|estragado"), (b"[1]", "não é"),
                         (b"[" * 200000, "não é"), (fechar({**p, "cidade": "0" * 16}), "outra cidade"),
                         (fechar({**p, "v": 2}), "outra versão"), (fechar({**p, "origem": "../../x"}), "estragado"),
                         (fechar({**p, "criado": 1e300}), "estragado")):
        with pytest.raises(compartilhar.Recusado, match=motivo):
            compartilhar.importar(ruim)
    monkeypatch.setattr(compartilhar, "MAX_ABERTO", 1000)
    with pytest.raises(compartilhar.Recusado, match="grande demais"):
        compartilhar.importar(arq)
    monkeypatch.undo()


def test_registro_impossivel_e_ignorado(apps):
    a, b = apps
    a.usar()
    viu(DIAS)
    p = abrir(compartilhar.exportar()[1])
    b.usar()
    v, q = p["viagens"][0], p["previsoes"][0]
    p["viagens"] += [{**v, "k": "<img src=x>|1"}, {**v, "i": time.time() + 9e6}, {**v, "t": [1]}, {**v, "f": "x"}, 5]
    p["previsoes"] += [{**q, "r": float("nan")}, {**q, "x": [float("inf")]}, {**q, "b": 0}, {**q, "b": True}]
    p["saidas"]["85|7"]["2020-01-01"] = {"s": [1], "h": [1]}
    p["saidas"]["85|7"][DIAS[0].date().isoformat()] = {"s": [99999], "h": [1]}
    p["tempos"]["85|8"] = {"ts": time.time(), "t": {"1|4": [1000, 0]}}
    p["caminho"]["85|7"] = [1, 2]
    r = compartilhar.importar(fechar(p))
    assert r["viagens"] == 6 and r["comparacoes"] == 6
    assert len(saidas.do_itinerario("85", 7)) == 5 and tempos.segundos("85", 8, 0, 250, 8) is None


def test_modelo_nao_e_aprovado_com_dado_de_fora(apps):
    a, b = apps
    a.usar()
    viu(DIAS)
    _, arq = compartilhar.exportar()
    b.usar()
    compartilhar.importar(arq)
    assert previsoes.resumo()["de_fora"] == 6
    assert modelos.avaliar(previsoes.notas(), time.time(), TZ)["linhas"] == {}


def test_pelo_painel(apps):
    class Motor:
        cfg = {}

        def sigla_exib(self, s):
            return "0" + s

        def registrar(self, *a):
            pass

    a, b = apps
    a.usar()
    viu(DIAS)
    httpd = webapp.criar(Motor(), 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def pede(caminho, dados=None):
        try:
            return urllib.request.urlopen(base + caminho, dados)
        except urllib.error.HTTPError as e:
            return e
    try:
        assert json.load(pede("/api/compartilhar"))["linhas"] == [
            {"linha": "085", "viagens": 6, "dias": 6, "id": "85"}]
        r = pede("/api/exportar?linhas=85")
        assert "attachment" in r.headers["Content-Disposition"]
        arq = r.read()
        assert json.load(pede("/api/exportar?linhas="))["ok"] is False
        b.usar()
        d = json.load(pede("/api/importar?conferir=1", arq))
        assert d["arquivo"]["linhas"] == [{"linha": "085", "viagens": 6}] and voltas.listar("85|7") == []
        d = json.load(pede("/api/importar", arq))
        assert d["ok"] and d["importados"][0]["usadas"]["viagens"] == 6
        assert "erro" in json.load(pede("/api/importar", b"oi"))
        d = json.load(pede("/api/importados", json.dumps({"remover": d["importados"][0]["origem"]}).encode()))
        assert d["ok"] and d["importados"] == []
    finally:
        httpd.shutdown()
        httpd.server_close()

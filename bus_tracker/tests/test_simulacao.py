"""A simulação inteira, com o processo de verdade: rota, ônibus e pessoa inventados (ver test_viagem)."""

import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.base import geo, guardado, ha, siumobile as api, store
from app.memoria import voltas
from app.motor.engine import Motor
from app.painel import webapp
from app.simulador import simulacao
from test_viagem import p

KMH = 24 / 3.6
TZ = ZoneInfo("America/Bahia")


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


@pytest.fixture
def casa(monkeypatch, tmp_path):
    """Ontem às 15:00 o ônibus "b" fez a linha 001 inteira (12 km), com posição a cada 30 s."""
    monkeypatch.setattr(store, "DIR_DADOS", str(tmp_path))
    for nome in ("ARQ", "DIR_DADOS"):
        monkeypatch.setattr(voltas, nome, str(tmp_path / ("voltas.jsonl" if nome == "ARQ" else "")))
    api.configurar(cidade="feira_de_santana")
    api.liberar(True)
    monkeypatch.setattr(api, "_get", lambda c: pytest.fail(f"consultou a cidade: {c}"))
    onde = f"{api._estado['base']}|{api._estado['praca']}|"
    pontos = [list(p(m)) for m in range(0, 12001, 200)]
    paradas = [{"cod": m, "nome": f"P{m}", "lat": p(m)[0], "lon": p(m, 8)[1]} for m in range(1000, 12001, 1000)]
    guardado.por("cidade", onde + "linhas|", [{"cod": 1, "sgl": "001", "nom": "TESTE"}])
    guardado.por("cidade", onde + "tracado|7", pontos)
    guardado.por("cidade", onde + "iti|7", paradas)
    guardado.por("cidade", onde + "linha|1", paradas)

    ini = (datetime.now(TZ) - timedelta(days=1)).replace(hour=15, minute=0, second=0, microsecond=0).timestamp()
    rota = geo.Rota(pontos)
    voltas.limpar()
    lidos = []
    for k in range(0, 61):
        ts, m = ini + 30 * k, 30 * k * KMH
        voltas.registrar("b", "001", 7, rota, p(m), ts)
        lidos.append({"state": "Em movimento", "last_updated": iso(ts), "attributes": {
            "latitude": p(m)[0], "longitude": p(m)[1], "em_movimento": True}})
    voltas.fechar_todas()
    pessoal = [{"state": "not_home", "last_updated": iso(ini + 60 * k), "attributes": {
        "latitude": p(2000)[0], "longitude": p(2000)[1], "gps_accuracy": 10}} for k in range(-20, 40, 3)]
    historico = {"device_tracker.bustracker_b": lidos, "device_tracker.x": pessoal}
    monkeypatch.setattr(ha, "historico_bruto", lambda e, a, b: [
        s for s in historico.get(e, []) if a <= ha.quando(s) <= b])
    monkeypatch.setattr(ha, "estados", lambda: [{"entity_id": "zone.home", "attributes": {"latitude": 1, "longitude": 1}}])
    monkeypatch.setattr(ha, "estado", lambda *a, **k: None)
    monkeypatch.setattr(ha, "servicos", lambda: [])
    monkeypatch.setattr(ha, "chamar_servico", lambda *a: pytest.fail("chamou um serviço do HA"))
    cfg = store._padroes()
    cfg["ajustes"].update(fuso="America/Bahia", modo_dev=True, osrm_base="http://127.0.0.1:9/routed-foot")
    cfg["pessoas"] = [{"id": "m", "nome": "Marcos", "ativo": True, "notify": "mobile_app_x",
                       "entidade": "device_tracker.x", "atividade": ""}]
    cfg["mapa"]["onibus"] = ["001"]
    motor = Motor(cfg, lambda c: None)
    httpd = webapp.criar(motor, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    class Casa:
        inicio, pasta = ini, tmp_path

        @staticmethod
        def pede(rota, dados=None):
            req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}{rota}",
                                         None if dados is None else json.dumps(dados).encode(),
                                         {"Content-Type": "application/json"})
            try:
                return json.load(urllib.request.urlopen(req))
            except urllib.error.HTTPError as e:
                return json.load(e)

        def abre(self, **mais):
            v = self.pede("/api/simular")["viagens"][0]
            ps = {x["nome"]: x["i"] for x in self.pede(f"/api/simular/viagem?id={v['id']}")["paradas"]}
            assert self.pede("/api/simular", {"id": v["id"], "pessoa": "m", "sobe": ps["P5000"], "desce": ps["P10000"],
                                              "modo": "pega", **mais})["ok"]
            fim = time.monotonic() + 40
            while (a := self.pede("/api/simular/andamento"))["etapa"] and time.monotonic() < fim:
                time.sleep(.1)
            return a

        def ate(self, quando, vel=1000):
            """Deixa o relógio da simulação correr até `quando(tela)`."""
            self.pede("/sim/api/sim", {"pausado": False, "vel": vel})
            fim = time.monotonic() + 40
            while time.monotonic() < fim:
                t = self.pede("/sim/api/sim")
                if quando(t) or t.get("acabou"):
                    self.pede("/sim/api/sim", {"pausado": True})
                    return t
                time.sleep(.02)
            pytest.fail("a simulação não chegou lá")
    c = Casa()
    c.motor, c.cfg = motor, cfg
    yield c
    simulacao.parar()
    voltas.limpar()
    httpd.shutdown()
    httpd.server_close()


def test_a_viagem_inteira_sem_tocar_no_app(casa):
    antes = json.dumps(casa.cfg, sort_keys=True)
    arquivos = sorted(os.listdir(casa.pasta))
    assert casa.abre() == {"ok": True, "etapa": "", "erro": "", "rodando": True}
    t = casa.pede("/sim/api/sim")
    assert t["ini"] <= t["agora"] < casa.inicio + 600             # a hora é a de ontem, não a de agora
    assert casa.pede("/sim/api/mapa")["eu"]["id"] == "m"

    def a_bordo(_):
        return any(r.get("a_bordo") for r in casa.pede("/sim/api/mapa")["rastreios"])
    t = casa.ate(a_bordo)
    assert not t["acabou"]
    m = casa.pede("/sim/api/mapa")
    assert m["rastreios"][0]["bus_id"] == "b" and abs(m["agora"] - t["agora"]) < 120
    t = casa.ate(lambda _: False)
    textos = [a["texto"] for a in t["avisos"]]
    assert any("A bordo da 001" in x for x in textos) and any("Desça em P10000" in x for x in textos)
    assert all(a["quem"] == "Marcos" and t["ini"] <= a["ts"] <= t["fim"] for a in t["avisos"])
    log = [x for x in casa.pede("/sim/api/log")["log"] if x["nivel"] == "error"]
    assert not log

    assert not casa.motor.rastreios and not casa.motor.onibus     # o App não viu nada
    assert json.dumps(casa.cfg, sort_keys=True) == antes and sorted(os.listdir(casa.pasta)) == arquivos
    pasta = simulacao._atual["pasta"]
    casa.pede("/api/simular/parar", {})
    for _ in range(100):
        if not os.path.exists(pasta):
            break
        time.sleep(.05)
    assert not os.path.exists(pasta)
    assert casa.pede("/sim/api/mapa")["sem_simulacao"]


def test_quem_perde_o_onibus_nao_embarca(casa):
    casa.abre(modo="perde")
    casa.ate(lambda _: False)
    assert "embarcou" not in " ".join(x["msg"] for x in casa.pede("/sim/api/log")["log"])


def test_o_que_a_simulacao_muda_fica_nela(casa):
    casa.abre()
    casa.pede("/sim/api/sim", {"pausado": True})
    assert casa.pede("/sim/api/ajustes", {"aviso_descer_min": 9})["ajustes"]["aviso_descer_min"] == 9
    assert casa.pede("/api/estado")["ajustes"]["aviso_descer_min"] == 3
    a = casa.pede("/sim/api/sim")["agora"]
    time.sleep(.5)
    assert casa.pede("/sim/api/sim")["agora"] == a                # pausado, o relógio não anda


def test_a_copia_nao_sabe_do_futuro_nem_tem_a_chave_do_ha(casa, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "segredo")
    casa.abre()
    with open(os.path.join(simulacao._atual["pasta"], "voltas.jsonl")) as f:
        assert f.read() == ""                                     # só havia a própria viagem
    with open(f"/proc/{simulacao._atual['p'].pid}/environ") as f:
        assert "segredo" not in f.read()


def test_gps_real_do_dia(casa):
    casa.abre(modo="real")
    t = casa.ate(lambda t: t["agora"] > casa.inicio + 300)
    lugar = casa.pede("/sim/api/mapa")["lugares"][0]
    assert abs(lugar["lat"] - p(2000)[0]) < 1e-6 and t["agora"] < casa.inicio + 900


def test_recusas(casa, monkeypatch):
    assert "descida depois" in casa.abre(sobe=5, desce=2)["erro"]
    assert casa.abre(pessoa="z")["erro"] == "Escolha quem viaja."
    monkeypatch.setattr(ha, "historico_bruto", lambda *a: [])
    assert "não guarda mais" in casa.abre()["erro"]
    monkeypatch.setattr(ha, "historico_bruto", lambda *a: None)
    assert "não respondeu" in casa.abre()["erro"]
    casa.cfg["ajustes"]["modo_dev"] = False
    assert casa.pede("/api/simular")["erro"] == casa.pede("/api/simular", {})["erro"] == "Ligue o modo desenvolvedor."


def test_em_que_itinerario_estava():
    vs = [{"k": "1|7", "i": 1000, "f": 2000}, {"k": "1|8", "i": 2600, "f": 3000}]
    it = simulacao._itinerario
    assert [it(vs, t) for t in (99, 500, 1500, 2100, 2700, 3100, 9000)] == [None, 7, 7, 8, 8, 8, None]

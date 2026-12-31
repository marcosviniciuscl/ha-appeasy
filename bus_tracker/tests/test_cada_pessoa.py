"""Cada um vê a tela certa: só quem viaja responde pela própria viagem. A rota é inventada (ver test_viagem)."""

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

import pytest

from app.base import ha
from app.memoria import semgps
from app.painel import webapp
from test_viagem import Mundo, hora, p, so_ate_passar, viagem_completa


@pytest.fixture
def casa(monkeypatch):
    """Duas pessoas no app: "m" viaja (u1), "a" acompanha (u2)."""
    m = Mundo(monkeypatch)
    m.cfg["pessoas"].append({"id": "a", "nome": "Ana", "entidade": "person.ana", "notify": "", "ativo": True})
    ent = m.cfg["pessoas"][0]["entidade"]
    monkeypatch.setattr(ha, "estados", lambda: [
        {"entity_id": "person.m", "attributes": {"user_id": "u1", "device_trackers": [ent]}},
        {"entity_id": "person.ana", "attributes": {"user_id": "u2"}}])
    monkeypatch.setattr(ha, "servicos", lambda: [])
    httpd = webapp.criar(m.motor, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def pede(rota, uid="", dados=None):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}{rota}",
                                     None if dados is None else json.dumps(dados).encode(),
                                     {"Content-Type": "application/json", "X-Remote-User-Id": uid})
        try:
            return 200, json.load(urllib.request.urlopen(req))
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    m.pede = pede
    yield m
    httpd.shutdown()
    httpd.server_close()


def test_a_tela_sabe_quem_abriu(casa):
    casa.agora = hora(12)
    quem = lambda uid: (casa.pede("/api/mapa", uid)[1]["eu"] or {}).get("id")      # noqa: E731
    assert [quem(u) for u in ("u1", "u2", "outro", "")] == ["m", "a", None, None]
    casa.cfg["pessoas"].pop()                          # com uma pessoa só, a tela é dela
    assert quem("outro") == "m"


def test_so_quem_viaja_responde_se_pegou(casa):
    casa.rodar(hora(6, 20), hora(6, 28), so_ate_passar(casa))
    for uid in ("u2", "outro", ""):
        for acao in ("PEGUEI", "NAOPEGUEI"):
            cod, r = casa.pede("/api/responder/t1", uid, {"acao": acao})
            assert cod == 403 and "Só quem viaja" in r["erro"]
        assert casa.pede("/api/parar/t1", uid, {})[0] == 403
    assert casa.motor.rastreios["t1"]["passou"] and not casa.motor.rastreios["t1"]["a_bordo"]
    assert casa.pede("/api/responder/t1", "u1", {"acao": "PEGUEI"})[0] == 200
    assert casa.motor.rastreios["t1"]["a_bordo"]


def test_so_quem_viaja_desce_e_volta(casa):
    casa.rodar(hora(6, 20), hora(6, 35), viagem_completa(casa, 60))
    assert casa.pede("/api/responder/t1", "u2", {"acao": "DESCI"})[0] == 403
    assert casa.motor.rastreios["t1"]["a_bordo"]
    assert casa.pede("/api/responder/t1", "u1", {"acao": "DESCI"})[0] == 200
    assert casa.pede("/api/mapa", "u2")[1]["encerrou"][0]["pessoa_id"] == "m"
    assert casa.pede("/api/responder/t1", "u2", {"acao": "VOLTAR"})[0] == 403 and not casa.motor.rastreios
    assert casa.pede("/api/responder/t1", "u1", {"acao": "VOLTAR"})[0] == 200
    assert casa.motor.rastreios["t1"]["a_bordo"]


def test_foi_de_onibus_e_estou_num_onibus_sao_de_quem_viaja(casa, monkeypatch):
    casa.agora = hora(12)
    monkeypatch.setattr(semgps, "perguntas", lambda: [
        {"id": "m-1", "quem": "m", "ts": time.time(), "de": time.time(), "linhas": {"001": {}}}])
    feitas = []
    monkeypatch.setattr(casa.motor.outro, "foi_onibus", lambda *a: feitas.append(a) or True)
    monkeypatch.setattr(casa.motor.outro, "era_onibus", lambda *a: feitas.append(a) or {"ok": True})
    for rota in ("/api/foi_onibus", "/api/era_onibus/t1"):
        assert casa.pede(rota, "u2", {"id": "m-1", "linha": "001"})[0] == 403 and not feitas
        assert casa.pede(rota, "u1", {"id": "m-1", "linha": "001"})[0] == 200 and feitas.pop()


def test_pontos_partem_de_quem_abriu(casa):
    casa.agora = hora(12)
    casa.pessoa(p(4000, 10))
    casa.estados["person.ana"] = {"state": "x", "attributes": {"latitude": p(8000)[0], "longitude": p(8000)[1]}}
    nome = lambda uid, q="": casa.pede("/api/pontos?pessoa=" + q, uid)[1]["pessoa"]     # noqa: E731
    dona = casa.cfg["pessoas"][0]["nome"]
    assert nome("u1") == dona and nome("u2") == "Ana"
    assert nome("u2", "m") == dona                     # escolhida na tela


@pytest.mark.skipif(not shutil.which("node"), reason="precisa do node")
def test_viagem_de_outra_pessoa_so_abre_com_um_toque():
    r = subprocess.run(["node", os.path.join(os.path.dirname(__file__), "cada_pessoa.js")], text=True, timeout=60,
                       capture_output=True)
    assert r.returncode == 0, r.stderr

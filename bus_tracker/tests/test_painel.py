import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from app.painel import webapp


class Motor:
    cfg = {}

    def quem_abriu(self, _):
        return None

    def estado_publico(self):
        return {"onibus": []}


def test_pagina_e_dados_informam_a_mesma_versao():
    httpd = webapp.criar(Motor(), 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        html = urllib.request.urlopen(base + "/?v=velha").read().decode()
        dados = json.load(urllib.request.urlopen(base + "/api/mapa?_=1"))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert "__PAINEL__" not in html
    assert "/*junta:" not in html
    for pasta, _, nomes in os.walk(os.path.join(webapp.DIR_WEB, "js")):      # nenhuma parte ficou de fora
        for nome in nomes:
            with open(os.path.join(pasta, nome), encoding="utf-8") as f:
                assert f.read().replace("__PAINEL__", dados["painel"]) in html, nome
    assert f'const PAINEL = "{dados["painel"]}"' in html


def test_desenho_do_onibus_so_aceita_os_que_existem():
    from app.base import store

    class Salva(Motor):
        cfg = store._padroes()

        def salvar(self, cfg):
            pass

        def registrar(self, *_):
            pass

    httpd = webapp.criar(Salva(), 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def mudar(v, chave="marcador_onibus"):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}/api/ajustes",
                                     json.dumps({chave: v}).encode(), {"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req))["ajustes"][chave]
    try:
        assert store._padroes()["ajustes"]["marcador_onibus"] == "seta"
        assert [mudar(v) for v in store.MARCADORES] == list(store.MARCADORES)
        assert mudar("foguete") == mudar(None) == store.MARCADORES[-1]
        assert store._padroes()["ajustes"]["marcador_pontos"] == "placa"
        assert mudar("gota", "marcador_pontos") == mudar("foguete", "marcador_pontos") == "gota"
        assert store._padroes()["ajustes"]["marcador_pessoas"] == "foto"
        assert mudar("cartao", "marcador_pessoas") == mudar("foguete", "marcador_pessoas") == "cartao"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_foto_da_pessoa_vem_do_home_assistant(monkeypatch):
    from app.base import ha
    from app.motor import engine
    foto, pedidos = "/api/image/serve/abc123/512x512", []

    class Resposta:
        status_code, headers, content = 200, {"Content-Type": "image/jpeg"}, b"jpg"

    class Fotos(Motor):
        cfg = {"pessoas": [{"id": "p1", "entidade": "device_tracker.celular"},
                           {"id": "p2", "entidade": "person.ana"}, {"id": "p3", "entidade": "person.fora"}]}
        _fotos = {"device_tracker.celular": foto, "person.fora": "https://exemplo.com/x.jpg"}
        foto_da_pessoa = engine.Motor.foto_da_pessoa

        def pessoas_ha(self, ttl=60):
            pass

    monkeypatch.setattr(ha, "_imagens", {})
    monkeypatch.setattr(ha.requests, "get", lambda url, **k: pedidos.append(url) or Resposta())
    httpd = webapp.criar(Fotos(), 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def codigo(pid):
        try:
            r = urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}/api/foto/{pid}?v=1")
            return r.status, r.headers["Content-Type"], r.read()
        except urllib.error.HTTPError as e:
            return e.code
    try:
        assert codigo("p1") == codigo("p1") == (200, "image/jpeg", b"jpg")
        # sem foto, foto de fora do HA ou pessoa que não existe: a tela usa a inicial
        assert [codigo(p) for p in ("p2", "p3", "p9")] == [404] * 3
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert pedidos == [ha._url("/image/serve/abc123/512x512")]
    assert ha.imagem("/api/image/serve/../states") is None


@pytest.mark.skipif(not shutil.which("node"), reason="precisa do node")
def test_menu_do_ha_esconde_mostra_e_lembra():
    r = subprocess.run(["node", os.path.join(os.path.dirname(__file__), "menu_ha.js")], text=True, timeout=60,
                       capture_output=True)
    assert r.returncode == 0, r.stderr

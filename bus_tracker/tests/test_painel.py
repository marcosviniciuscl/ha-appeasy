import json
import os
import sys
import threading
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import webapp


class Motor:
    cfg = {}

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
    assert f'const PAINEL = "{dados["painel"]}"' in html


def test_desenho_do_onibus_so_aceita_os_que_existem():
    import store

    class Salva(Motor):
        cfg = store._padroes()

        def salvar(self, cfg):
            pass

        def registrar(self, *_):
            pass

    httpd = webapp.criar(Salva(), 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def mudar(v):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}/api/ajustes",
                                     json.dumps({"marcador_onibus": v}).encode(), {"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req))["ajustes"]["marcador_onibus"]
    try:
        assert store._padroes()["ajustes"]["marcador_onibus"] == "seta"
        assert [mudar(v) for v in store.MARCADORES] == list(store.MARCADORES)
        assert mudar("foguete") == mudar(None) == store.MARCADORES[-1]
    finally:
        httpd.shutdown()
        httpd.server_close()

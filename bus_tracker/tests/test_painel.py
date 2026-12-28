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

#!/usr/bin/env python3
"""O processo da simulação (ver `simulacao.py`): o App de verdade, num mundo que já aconteceu.

Trocado aqui, e só aqui: o relógio, as posições dos ônibus, o celular da pessoa e o Home Assistant.
O resto é o mesmo código, sem um `if` de simulação no motor.

- Relógio: anda em passos de `PASSO_S`, a cada `PASSO_S / velocidade` segundos reais. O motor lê os
  ônibus a cada 30 s do relógio e confere as viagens a cada 15 s, como em `main.py`.
- Cidade: a posição de cada ônibus é a última que o HA gravou até a hora do relógio. Linhas, traçados
  e paradas saem do que está guardado. Previsão da cidade não existe: ninguém a gravou.
- Rede: `_so_ruas` recusa tudo que não seja o roteador a pé. A cidade e o celular não são alcançados
  nem por engano, e o processo nem recebe a chave do HA.
- Pessoa: `Celular`. Avisos: vão para `avisos`, que a tela mostra.

O processo termina quando o App fecha a entrada padrão ou `OCIOSO_S` depois do último pedido da tela.
"""

import datetime as _datetime
import json
import logging
import math
import os
import random
import sys
import threading
import time

log = logging.getLogger("bus_tracker.simulador")

PASSO_S = 5
LER_S, CONFERIR_S = 30, 15
VELOCIDADES = (1, 5, 20)
VEL_MAX = 1000                  # só os testes passam das velocidades da tela
OCIOSO_S = 600
PARADO_MAX_S = 25 * 60          # sem posição nova por mais que isso, o ônibus saiu do mapa
A_PE_M = 300                    # de onde a pessoa sai
VEL_PE = 1.2                    # m/s
CHEGA_ANTES_S, PERDE_POR_S = 180, 120
GPS_S = (60, 300)               # o iPhone em movimento manda uma posição neste intervalo
GPS_ERRO_M = 8
RESPOSTA_GPS_S = 2              # demora do celular a um pedido de posição

_agora = [time.time()]
_dormir = time.sleep


class Relogio(_datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(_agora[0], tz)


def _iso(ts):
    return _datetime.datetime.fromtimestamp(ts, _datetime.timezone.utc).isoformat()


class Onibus:
    """Onde cada ônibus estava, pelo que o HA gravou."""

    def __init__(self, pontos):
        self.pontos = pontos

    def em(self, cod_it, ts):
        """Como `api.veiculos_do_itinerario`."""
        saida = []
        for vid, ps in self.pontos.items():
            p = next((p for p in reversed(ps) if p[0] <= ts), None)
            if p and p[1] is not None and p[4] == cod_it and ts - p[0] <= PARADO_MAX_S:
                saida.append({"numVeicGestor": vid, "lat": p[1], "long": p[2], "flagAnimacao": "true" if p[3] else "false"})
        return saida

    def entre(self, vid, ts):
        """Posição estimada entre duas leituras: é onde está quem viaja nele."""
        ps = [p for p in self.pontos[vid] if p[1] is not None]
        for a, b in zip(ps, ps[1:]):
            if a[0] <= ts <= b[0]:
                k = (ts - a[0]) / ((b[0] - a[0]) or 1)
                return a[1] + k * (b[1] - a[1]), a[2] + k * (b[2] - a[2])
        return tuple((ps[0] if ts < ps[0][0] else ps[-1])[1:3])


class Celular:
    """A pessoa inventada: anda até o ponto, espera, embarca e desce, com o GPS no ritmo do iPhone.

    O sorteio tem semente fixa: a mesma simulação dá sempre as mesmas posições."""

    def __init__(self, ped, onibus, rota, geo):
        self.onibus, self.geo, self.vid, self.pega = onibus, geo, ped["veiculo"], ped["modo"] == "pega"
        self.sobe, self.desce = ((p["lat"], p["lon"]) for p in (ped["sobe"], ped["desce"]))
        self.embarca = self._quando(self.sobe, ped["sobe"]["ts"])
        self.salta = max(self._quando(self.desce, ped["desce"]["ts"]), self.embarca + 30)
        self.casa = max((self._a(self.sobe, A_PE_M, r) for r in range(0, 360, 45)), key=lambda p: rota.projetar(p)[1])
        self.chega = self.embarca + (-CHEGA_ANTES_S if self.pega else PERDE_POR_S)
        self.sai = self.chega - A_PE_M / VEL_PE
        self.sorte = random.Random(ped["ini"])
        self.fix, self.proximo, self.pedido = None, 0, None

    def _a(self, p, metros, rumo):
        lat, lon = self.geo.metros_por_grau(p[0])
        r = math.radians(rumo)
        return p[0] + metros * math.cos(r) / lat, p[1] + metros * math.sin(r) / lon

    def _quando(self, p, ts):
        """A hora em que o ônibus esteve mais perto da parada, em volta da que `voltas` gravou (em minutos)."""
        return min(range(int(ts) - 240, int(ts) + 241, 5), key=lambda t: self.geo.haversine(self.onibus.entre(self.vid, t), p))

    def a_bordo(self, ts):
        return self.pega and self.embarca <= ts <= self.salta

    def onde(self, ts):
        if self.pega and ts >= self.embarca:
            return self.onibus.entre(self.vid, min(ts, self.salta))
        k = min(1, max(0, (ts - self.sai) / (self.chega - self.sai)))
        return tuple(a + k * (b - a) for a, b in zip(self.casa, self.sobe))

    def pedir(self, ts):
        if self.pedido is None:
            self.pedido = ts + RESPOSTA_GPS_S

    def andar(self, ts):
        if ts >= self.proximo or (self.pedido is not None and ts >= self.pedido):
            p = self._a(self.onde(ts), abs(self.sorte.gauss(0, GPS_ERRO_M)), self.sorte.uniform(0, 360))
            vel = self.geo.haversine(self.onde(ts - 10), self.onde(ts)) / 10
            # o iPhone só diz a velocidade em cerca de metade das posições
            self.fix = {"ts": ts, "pos": p, "vel": round(vel, 1) if self.sorte.random() < .5 else None}
            self.proximo, self.pedido = ts + self.sorte.uniform(*GPS_S), None

    def estado(self):
        a = {"latitude": self.fix["pos"][0], "longitude": self.fix["pos"][1], "gps_accuracy": 12}
        if self.fix["vel"] is not None:
            a["speed"] = self.fix["vel"]
        return {"state": "not_home", "last_updated": _iso(self.fix["ts"]), "last_changed": _iso(self.fix["ts"]), "attributes": a}


class Mundo:
    def __init__(self, pasta):
        with open(os.path.join(pasta, "pedido.json"), encoding="utf-8") as f:
            self.ped = json.load(f)
        self.vel, self.pausado, self.acabou = VELOCIDADES[1], False, False
        self.avisos, self.pedidos = [], time.monotonic()
        _agora[0] = float(self.ped["ini"])
        # antes de qualquer módulo do App: cada um pega o relógio daqui ao ser importado
        time.time = lambda: _agora[0]
        time.sleep = lambda s: _dormir(min(s, .01))     # a pausa entre consultas poupa a cidade, que aqui não existe
        _datetime.datetime = Relogio
        self._montar()

    def _montar(self):
        import geo
        import ha
        import main
        import rotas
        import siumobile as api
        import store
        from engine import Motor
        ped = self.ped
        self._so_ruas(rotas)
        self.onibus = Onibus(ped["onibus"])
        cfg = store.carregar()
        store.salvar = lambda *_: True
        c = cfg["cidade"]
        api.configurar(cidade=c["chave"], base=c["base"], praca=c["praca"], pacote=c["pacote"])
        api.liberar(True)
        rotas.configurar(cfg["ajustes"].get("osrm_base"))
        api._get = self._sem_cidade
        api.veiculos_do_itinerario = lambda cod: self.onibus.em(int(cod), _agora[0])
        api.itinerarios_da_linha = lambda cod, sigla, amostras=5: ped["its"].get(
            api.norm_sigla(sigla), [])
        api.previsoes_da_parada = lambda *_: []
        main.carregar_dados()
        main.compartilhar.aplicar()

        self.pessoa = next(p for p in cfg["pessoas"] if p["id"] == ped["pessoa"])
        self.celular = None if ped["modo"] == "real" else Celular(
            ped, self.onibus, api.rota_do_itinerario(self._do_principal()), geo)
        self.zonas = {s["entity_id"]: s for s in ped["zonas"]}
        self.quando = ha.quando
        ha.estado = self._estado
        ha.estados = lambda: list(self.zonas.values())
        ha.servicos = lambda: []
        ha.painel_url = lambda: ""
        ha.chamar_servico = self._servico
        ha.definir_estado = lambda *_: 200
        ha.remover_estado = lambda *_: 200
        ha.historico_bruto = lambda *_: None
        ha.imagem = lambda *_: None

        self.motor = Motor(cfg, lambda *_: True)
        main.consultas.fuso = self.motor.fuso
        self.motor.pessoa_do_usuario = lambda _: self.pessoa      # a tela é a de quem viaja
        self.ler = self.conferir = _agora[0]
        self.passo(0)

    def _do_principal(self):
        ts = self.ped["sobe"]["ts"]
        return min((p for p in self.ped["onibus"][self.ped["veiculo"]] if p[4]), key=lambda p: abs(p[0] - ts))[4]

    # ------------------------------------------------------------ o que é de mentira
    @staticmethod
    def _so_ruas(rotas):
        import requests
        from urllib.parse import urlparse
        pedir = requests.sessions.Session.request

        def request(sessao, metodo, url, **k):
            if urlparse(url).hostname != urlparse(rotas._base).hostname:
                raise requests.ConnectionError("bloqueado na simulação")
            return pedir(sessao, metodo, url, **k)
        requests.sessions.Session.request = request

    @staticmethod
    def _sem_cidade(caminho):
        raise RuntimeError("a simulação não consulta a cidade")

    def _estado(self, entidade, ttl=0):
        if entidade in self.zonas and entidade.startswith("zone."):
            return self.zonas[entidade]
        if self.celular:
            return {"entity_id": entidade, **self.celular.estado()} if entidade == self.pessoa.get("entidade") else None
        return next((s for s in reversed(self.ped["celular"].get(entidade) or []) if self.quando(s) <= _agora[0]), None)

    def _servico(self, dominio, servico, dados):
        if dados.get("message") == "request_location_update":
            if self.celular:
                self.celular.pedir(_agora[0])
        elif dados.get("message") != "clear_notification":
            quem = next((p["nome"] for p in self.motor.cfg["pessoas"] if (p.get("notify") or "").endswith(servico)), "outro celular")
            som = ((dados.get("data") or {}).get("push") or {}).get("sound") != "none"
            self.avisos.append({"ts": _agora[0], "titulo": dados.get("title") or "", "texto": dados.get("message") or "",
                                "som": som, "quem": quem})
        return 200

    # ------------------------------------------------------------ relógio
    def passo(self, s=PASSO_S):
        _agora[0] += s
        ts = _agora[0]
        if self.celular:
            self.celular.andar(ts)
        if ts >= self.ler:
            self.ler = ts + LER_S
            self.motor.ciclo()
            self.motor.avaliar_trajetos()
        if ts >= self.conferir:
            self.conferir = ts + CONFERIR_S
            self.motor.tick_rastreios()
        if ts >= self.ped["fim"]:
            self.acabou = True

    def laco(self):
        while True:
            t0, vel = time.monotonic(), self.vel
            if self.pausado or self.acabou:
                _dormir(.1)
            else:
                try:
                    self.passo()
                except Exception as e:
                    self.motor.registrar(f"erro na simulação: {e}", "error")
                    log.exception("simulação")
                _dormir(max(0, PASSO_S / vel - (time.monotonic() - t0)))
            if time.monotonic() - self.pedidos > OCIOSO_S:
                os._exit(0)

    def tela(self):
        return {"ok": True, "agora": _agora[0], "ini": self.ped["ini"], "fim": self.ped["fim"], "vel": self.vel,
                "pausado": self.pausado, "acabou": self.acabou, "velocidades": VELOCIDADES,
                "pessoa": self.pessoa["nome"], "avisos": self.avisos}

    def mudar(self, corpo):
        if isinstance(corpo.get("pausado"), bool):
            self.pausado = corpo["pausado"]
        if isinstance(corpo.get("vel"), (int, float)):
            self.vel = min(VEL_MAX, max(1, corpo["vel"]))
        return self.tela()


def _esperar_o_app():
    sys.stdin.read()            # fecha junto com o App
    os._exit(0)


def abrir(pasta):
    mundo = Mundo(pasta)
    import webapp

    class Handler(webapp.Handler):
        def do_GET(self):
            mundo.pedidos = time.monotonic()
            if self.path.split("?")[0] == "/api/sim":
                return self._json(mundo.tela())
            return super().do_GET()

        def do_POST(self):
            mundo.pedidos = time.monotonic()
            if self.path.split("?")[0] == "/api/sim":
                return self._json(mundo.mudar(self._corpo()))
            return super().do_POST()

    httpd = webapp.criar(mundo.motor, 0, host="127.0.0.1", classe=Handler)
    threading.Thread(target=_esperar_o_app, daemon=True).start()
    threading.Thread(target=mundo.laco, daemon=True, name="relogio").start()
    print(json.dumps({"porta": httpd.server_address[1]}), flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    abrir(sys.argv[1])

"""Servidor web do App (painel do Home Assistant via ingress) + API JSON.

O painel roda DENTRO do ingress do HA, então todo caminho no HTML/JS precisa ser
relativo (o painel vive em /api/hassio_ingress/<token>/). Por isso o próprio
App também serve o Leaflet e as imagens do mapa (`/vendor/...` e
`/api/tile/...`), para o navegador não depender de CDN nem do servidor de tiles
— em rede com AdGuard/DNS filtrado, requisição externa do aparelho costuma
voltar como "Access blocked".
"""

import hashlib
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import requests

from app.base import clima, consultas, geo, guardado, ha, siumobile as api, store
from app.memoria import aprendizado, cidade, compartilhar, saidas, semgps
from app.painel import inicio, lugares, planejador, pontos
from app.rede import acertos, modelos, previsoes
from app.simulador import simulacao
from app.viagem import avisos, diario, embarque, rotina

log = logging.getLogger("bus_tracker.web")

DIR_WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
DIR_VENDOR = os.path.join(DIR_DADOS, "vendor")
DIR_TILES = os.path.join(DIR_DADOS, "tiles")

LEAFLET_VERSAO = "1.9.4"
UNPKG = f"https://unpkg.com/leaflet@{LEAFLET_VERSAO}/dist/"
VENDOR_PERMITIDO = {
    "leaflet.js", "leaflet.css",
    "images/layers.png", "images/layers-2x.png", "images/marker-icon.png",
    "images/marker-icon-2x.png", "images/marker-shadow.png",
}
UA_TILES = "BusTracker/3.0 (App Home Assistant; painel de onibus via SIUMobile)"
TILES_MAX = 8000
_tiles = {"n": 0, "falhas": 0}

TIPOS = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "bustracker/3.0"
    motor = None

    # ------------------------------------------------------------- utilidades
    def log_message(self, fmt, *args):
        log.debug("%s - %s", self.address_string(), fmt % args)

    def _json(self, dados, codigo=200):
        corpo = json.dumps(dados, ensure_ascii=False, default=str).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def _erro(self, msg, codigo=400):
        self._json({"ok": False, "erro": msg}, codigo)

    def _corpo(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if not n:
            return {}
        bruto = self.rfile.read(n)
        try:
            return json.loads(bruto or b"{}")
        except Exception:
            return {}

    def _usuario(self):
        return self.headers.get("X-Remote-User-Display-Name") or self.headers.get("X-Remote-User-Name") or ""

    def _usuario_id(self):
        """Quem abriu a tela, dito pelo ingress; nunca pelo corpo do pedido."""
        return self.headers.get("X-Remote-User-Id") or ""

    def _eu(self):
        """A pessoa do app que está vendo esta tela, ou None."""
        return self.motor.quem_abriu(self._usuario_id())

    def _de_outro(self, dono, o_que):
        """Só quem viaja responde pela própria viagem. True se o pedido foi recusado aqui."""
        eu = self._eu()
        if dono is None or (eu and eu["id"] == dono):
            return False
        nome = (self.motor._pessoa(dono) or {}).get("nome") or "outra pessoa"
        self.motor.registrar(f"{o_que} recusado: a viagem é de {nome}, e a tela é de "
                             f"{eu['nome'] if eu else 'um usuário que não reconheço'}", "warning")
        self._erro(f"Esta viagem é de {nome}. Só quem viaja pode responder.", 403)
        return True

    def _arquivo(self, caminho):
        alvo = os.path.normpath(os.path.join(DIR_WEB, caminho.lstrip("/")))
        if not alvo.startswith(DIR_WEB) or not os.path.isfile(alvo):
            return self._erro("não encontrado", 404)
        with open(alvo, "rb") as f:
            dados = f.read()
        ext = os.path.splitext(alvo)[1].lower()
        self.send_response(200)
        self.send_header("Content-Type", TIPOS.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(dados)

    # ------------------------------------------------- arquivos emprestados
    def _binario(self, caminho, tipo=None, cache=0):
        try:
            with open(caminho, "rb") as f:
                dados = f.read()
        except Exception as e:
            return self._erro(f"não li {caminho}: {e}", 500)
        self.send_response(200)
        self.send_header("Content-Type", tipo or TIPOS.get(os.path.splitext(caminho)[1].lower(),
                                                           "application/octet-stream"))
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", f"public, max-age={cache}" if cache else "no-store")
        self.end_headers()
        self.wfile.write(dados)

    def _baixar(self, url, destino, cabecalhos=None):
        """Baixa para o cache local (uma vez) e devolve o caminho."""
        if os.path.isfile(destino) and os.path.getsize(destino) > 0:
            return destino
        r = requests.get(url, headers=cabecalhos or {}, timeout=20)
        if r.status_code != 200 or not r.content:
            raise RuntimeError(f"HTTP {r.status_code} em {url}")
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "wb") as f:
            f.write(r.content)
        return destino

    def _vendor(self, nome):
        """Serve o Leaflet do próprio App (embutido no pacote ou baixado 1x)."""
        nome = nome.strip("/")
        if nome not in VENDOR_PERMITIDO:
            return self._erro("arquivo não permitido", 404)
        embutido = os.path.join(DIR_WEB, "vendor", nome)
        if os.path.isfile(embutido):
            return self._binario(embutido, cache=604800)
        try:
            caminho = self._baixar(UNPKG + nome, os.path.join(DIR_VENDOR, nome))
        except Exception as e:
            log.warning(f"vendor {nome}: {e}")
            return self._erro(f"não consegui obter {nome}", 502)
        return self._binario(caminho, cache=604800)

    def _tile(self, caminho):
        """Repassa as imagens do mapa pelo App (o aparelho não fala com o OSM)."""
        partes = caminho.strip("/").split("/")
        if len(partes) != 5:
            return self._erro("tile inválido", 404)
        _, _, z, x, y = partes
        if not (z.isdigit() and x.isdigit() and y.replace(".png", "").isdigit()):
            return self._erro("coordenadas inválidas", 400)
        y = y.replace(".png", "")
        destino = os.path.join(DIR_TILES, z, x, f"{y}.png")
        if not os.path.isfile(destino):
            try:
                self._baixar(f"https://tile.openstreetmap.org/{z}/{x}/{y}.png", destino,
                             {"User-Agent": UA_TILES, "Referer": "https://via-feira-tracker.local/"})
                _tiles["n"] += 1
                if _tiles["n"] % 300 == 0:
                    self._limpar_tiles()
            except Exception as e:
                _tiles["falhas"] += 1
                if _tiles["falhas"] == 1 or _tiles["falhas"] % 50 == 0:
                    log.warning(f"tile {z}/{x}/{y}: {e} (falhas: {_tiles['falhas']})")
                    self.motor.registrar(f"mapa: falha ao baixar imagem do OSM ({e})", "warning")
                # devolve um quadrado vazio para o mapa não travar
                return self._erro("tile indisponível", 502)
        return self._binario(destino, "image/png", cache=604800)

    def _foto(self, pessoa_id):
        """Foto da pessoa cadastrada, vinda do Home Assistant. Sem foto, a tela mostra a inicial."""
        pessoa = next((p for p in self.motor.cfg.get("pessoas", []) if p["id"] == pessoa_id), None)
        try:
            img = pessoa and ha.imagem(self.motor.foto_da_pessoa(pessoa))
        except Exception as e:
            log.debug(f"foto: {e}")
            img = None
        if not img:
            return self._erro("sem foto", 404)
        self.send_response(200)
        self.send_header("Content-Type", img[0])
        self.send_header("Content-Length", str(len(img[1])))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(img[1])

    def _limpar_tiles(self):
        try:
            arqs = []
            for raiz, _, nomes in os.walk(DIR_TILES):
                for n in nomes:
                    p = os.path.join(raiz, n)
                    arqs.append((os.path.getmtime(p), p))
            if len(arqs) > TILES_MAX:
                arqs.sort()
                for _, p in arqs[:len(arqs) - TILES_MAX]:
                    try:
                        os.remove(p)
                    except OSError:
                        pass
        except Exception as e:
            log.debug(f"limpeza de tiles: {e}")

    def _pagina(self):
        """O painel com a própria versão embutida, para ele saber quando mudou."""
        dados, versao = painel()
        dados = dados.replace(b"__PAINEL__", versao.encode())
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(dados)

    # ------------------------------------------------------------------ rotas
    def do_GET(self):
        caminho = self.path.split("?")[0]
        motor = self.motor
        if caminho.startswith("/sim/"):
            return self._repassar("GET")
        if caminho in ("/", "/index.html"):
            return self._pagina()
        if caminho.startswith("/static/"):
            return self._arquivo(caminho.replace("/static/", "", 1))
        if caminho.startswith("/vendor/"):
            return self._vendor(caminho[len("/vendor/"):])
        if caminho.startswith("/api/tile/"):
            return self._tile(caminho)
        if caminho.startswith("/api/foto/"):
            return self._foto(caminho.rsplit("/", 1)[-1])
        if caminho == "/api/estado":
            return self._json(self._estado())
        if caminho == "/api/inicio":
            return self._json(inicio.estado(motor, self._usuario_id()))
        if caminho == "/api/inicio/linhas":
            q = parse_qs(urlparse(self.path).query)
            um = lambda k: (q.get(k) or [""])[0]        # noqa: E731
            lugar = inicio._lugar({"lat": um("lat"), "lon": um("lon")})
            if not lugar:
                return self._erro("informe lat/lon")
            return self._json(inicio.linhas(motor, lugar, um("pedido")[:40], bool(um("de_novo"))))
        if caminho == "/api/mapa":
            eu = self._eu()
            return self._json({**motor.estado_publico(), "painel": painel()[1],
                               "eu": eu and {"id": eu["id"], "nome": eu["nome"]}})
        if caminho.startswith("/api/onibus/"):
            return self._json(motor.detalhes_onibus(caminho.rsplit("/", 1)[-1]))
        if caminho == "/api/paradas":
            q = parse_qs(urlparse(self.path).query)
            siglas = [s.strip() for s in (q.get("linha") or []) if s.strip()]
            if not siglas and q.get("linhas"):
                siglas = [s.strip() for s in q["linhas"][0].split(",") if s.strip()]
            paradas, vistos = [], set()
            for sigla in siglas:
                linha = api.linha_por_sigla(sigla)
                if not linha:
                    continue
                try:
                    for p in api.paradas_com_coordenadas(linha["cod"]):
                        chave = (p.get("cod"), round(p.get("lat", 0), 5), round(p.get("lon", 0), 5))
                        if chave in vistos:
                            continue
                        vistos.add(chave)
                        paradas.append(p)
                except Exception as e:
                    log.debug(f"paradas {sigla}: {e}")
            return self._json({"ok": True, "paradas": paradas})
        if caminho == "/api/paradas_proximas":
            q = parse_qs(urlparse(self.path).query)
            try:
                lat = float((q.get("lat") or [""])[0])
                lon = float((q.get("lon") or [""])[0])
            except (TypeError, ValueError):
                return self._erro("informe lat/lon")
            try:
                raio = int((q.get("raio") or [motor.cfg["ajustes"].get("raio_destino_m", 3000)])[0])
            except (TypeError, ValueError):
                raio = 3000
            raio = max(100, min(raio, 20000))
            centro = (lat, lon)
            paradas, vistos = [], set()

            def _add(p):
                if p.get("lat") is None or p.get("lon") is None:
                    return
                chave = (p.get("cod"), round(p["lat"], 5), round(p["lon"], 5))
                if chave in vistos:
                    return
                vistos.add(chave)
                paradas.append({"cod": p.get("cod"), "nome": p.get("nome"),
                                "lat": p["lat"], "lon": p["lon"],
                                "dist": round(geo.haversine(centro, (p["lat"], p["lon"])))})

            # 1) paradas próximas do ponto tocado (a API ignora o raio pedido,
            #    então serve só como ponto de partida)
            try:
                for p in cidade.perto(lat, lon, raio):
                    _add(p)
            except Exception as e:
                log.debug(f"paradas próximas: {e}")
            # 2) completa com as paradas das linhas monitoradas dentro do raio
            try:
                siglas = motor.linhas_observadas()[:40]
            except Exception:
                siglas = []
            for sigla in siglas:
                try:
                    linha = api.linha_por_sigla(sigla)
                    if not linha:
                        continue
                    for p in api.paradas_com_coordenadas(linha["cod"]):
                        if geo.haversine(centro, (p["lat"], p["lon"])) <= raio:
                            _add(p)
                except Exception:
                    continue
            paradas.sort(key=lambda x: x["dist"])
            return self._json({"ok": True, "raio": raio, "paradas": paradas})
        if caminho == "/api/previsto":
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            if not q.get("cod_it", "").isdigit():
                return self._erro("informe o itinerário")
            eta = q.get("eta", "")
            return self._json(pontos.previsto(
                motor, q.get("linha", ""), int(q["cod_it"]), q.get("id", ""), q.get("hora", ""), q.get("cod", ""),
                float(eta) if re.fullmatch(r"\d{1,3}(\.\d+)?", eta) else None))
        if caminho in ("/api/pontos", "/api/ponto", "/api/paradas_area", "/api/rota"):
            return self._pontos(caminho, parse_qs(urlparse(self.path).query))
        if caminho == "/api/lugares":
            q = parse_qs(urlparse(self.path).query)
            texto = (q.get("q") or [""])[0].strip()
            if not texto:
                return self._json({"ok": True, "lugares": lugares.salvos(motor)})
            if not q.get("buscar"):
                return self._json({"ok": True, "lugares": lugares.conhecidos(motor, texto),
                                   "linhas": cidade.linhas_com_nome(texto)})
            achados, falhou = lugares.buscar(texto, lugares.centro(motor, pontos._pessoa(motor, None)[0]))
            return self._json({"ok": not falhou, "lugares": achados})
        if caminho == "/api/rota_andamento":
            return self._json({"passos": planejador.andamento((parse_qs(urlparse(self.path).query).get(
                "pedido") or [""])[0])})
        if caminho.startswith("/api/simular"):
            return self._simular(caminho)
        if caminho == "/api/consultas":
            return self._json(consultas.tela())
        if caminho == "/api/compartilhar":
            return self._compartilhar()
        if caminho == "/api/exportar":
            pedidas = (parse_qs(urlparse(self.path).query).get("linhas") or [""])[0]
            try:
                nome, dados = compartilhar.exportar({api.norm_sigla(s) for s in pedidas.split(",") if s})
            except compartilhar.Recusado as e:
                return self._erro(str(e))
            motor.registrar(f"aprendizado exportado ({len(dados) // 1024 + 1} KB)")
            return self._baixar_como(nome, dados)
        if caminho == "/api/log":
            return self._json({"log": list(motor.log), "diag": list(motor.log_diag)})
        if caminho == "/api/embarque":
            vs = embarque.listar()
            return self._json({"resumo": embarque.resumir(vs), "viagens": vs})
        if caminho == "/api/diario":
            return self._json({"viagens": diario.listar(),
                               "resumo": avisos.resumir(diario.listar(), time.time())})
        if caminho == "/api/rotina":
            eu = motor.pessoa_do_usuario(self.headers.get("X-Remote-User-Id"))
            return self._json(rotina.tela(motor, time.time(), (eu or {}).get("id")))
        if caminho == "/api/rotina/mapa":
            q = parse_qs(urlparse(self.path).query)
            i = (q.get("viagem") or [""])[0]
            d = rotina.mapa(motor, (q.get("pessoa") or [""])[0], int(i)) if i.isdigit() else None
            return self._json(d) if d else self._erro("Esta viagem não está mais guardada.")
        if caminho == "/api/modelos":
            return self._json({**modelos.tela(previsoes.notas, previsoes.resumo(), time.time(),
                                              self.motor.fuso(), motor.sigla_exib), "clima": clima.tela(time.time())})
        if caminho == "/api/treino":
            return self._json(modelos.andamento())
        if caminho == "/api/rede":
            itens = aprendizado.itinerarios(motor.linhas_observadas(), motor.sigla_exib)
            nomes = {x["id"]: f"{x['linha']} para {x['para']}" + (f", {x['por']}" if x["por"] else "") for x in itens}
            return self._json(modelos.desenho(previsoes.chaves(), lambda k: nomes.get(
                k, f"{motor.sigla_exib(k.split('|')[0])} ({k.split('|')[-1]})")))
        if caminho == "/api/rede/notas":
            return self._json(acertos.tela(previsoes.notas(), **previsoes.para_a_tela(), agora=time.time(),
                                           tz=motor.fuso(), nome=motor.sigla_exib))
        if caminho == "/api/rede/nota":
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                a = previsoes.achar(int(q["ts"]), q["v"], int(q["m"]))
            except (KeyError, ValueError):
                a = None
            return self._json({"ok": True, **acertos.inteira(a)}) if a else self._erro("Não está mais guardada.", 404)
        if caminho == "/api/aprendizado":
            return self._aprendizado(parse_qs(urlparse(self.path).query))
        return self._erro("rota desconhecida", 404)

    def _simular(self, caminho):
        """A escolha da viagem a simular; quem roda a simulação é `simulador.py`."""
        if not self.motor.cfg["ajustes"].get("modo_dev"):
            return self._erro("Ligue o modo desenvolvedor.", 403)
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if caminho == "/api/simular":
            return self._json(simulacao.tela(self.motor, q.get("dia", ""), q.get("linha", "")))
        if caminho == "/api/simular/andamento":
            return self._json(simulacao.andamento())
        d = simulacao.uma(q.get("id", "")) if caminho == "/api/simular/viagem" else None
        return self._json(d) if d else self._erro("Esta viagem não está mais guardada.", 404)

    def _repassar(self, metodo):
        """O que a tela da simulação pede vai para o processo dela; nada toca neste App."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n > compartilhar.MAX_ENVIO:
            self.close_connection = True
            return self._erro("O pedido é grande demais.")
        corpo = self.rfile.read(n) if n else None
        r = simulacao.repassar(metodo, self.path[len("/sim"):], corpo, {
            k: v for k, v in self.headers.items() if k == "Content-Type" or k.startswith("X-Remote-User")})
        if not r:
            return self._json({"ok": False, "sem_simulacao": True, "erro": "A simulação terminou."}, 410)
        codigo, tipo, extras, dados = r
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extras.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(dados)

    def _compartilhar(self, **mais):
        d = compartilhar.tela()
        nome = self.motor.sigla_exib
        d["linhas"] = [{**x, "id": x["linha"], "linha": nome(x["linha"])} for x in d["linhas"]]
        d["importados"] = [self._importado(x) for x in d["importados"]]
        return self._json({**d, **mais})

    def _importado(self, x):
        nome = self.motor.sigla_exib
        x = {**x, "linhas": [{**li, "linha": nome(li["linha"])} for li in x["linhas"]]}
        if x.get("usadas"):
            x["usadas"] = {**x["usadas"], "mudou": [nome(s) for s in x["usadas"]["mudou"]]}
        return x

    def _baixar_como(self, nome, dados):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", f'attachment; filename="{nome}"')
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(dados)

    def _importar(self):
        """O corpo é o próprio arquivo. Com `conferir=1` só diz o que há nele."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if not 0 < n <= compartilhar.MAX_ENVIO:
            self.close_connection = True
            return self._erro("O arquivo está vazio ou é grande demais.")
        dados = self.rfile.read(n)
        try:
            if "conferir=1" in self.path:
                return self._json({"ok": True, "arquivo": self._importado(compartilhar.conferir(dados)[1])})
            r = compartilhar.importar(dados)
        except compartilhar.Recusado as e:
            return self._erro(str(e))
        self.motor.registrar(f"aprendizado importado: {r['viagens']} viagens e {r['comparacoes']} comparações")
        return self._compartilhar()

    def _pontos(self, caminho, q):
        def um(k):
            return (q.get(k) or [""])[0]
        try:
            lugar = (float(um("lat")), float(um("lon"))) if um("lat") else None
        except ValueError:
            return self._erro("informe lat/lon")
        pid = um("pessoa") or (self._eu() or {}).get("id")
        if caminho == "/api/pontos":
            return self._json(pontos.proximos(self.motor, pid, lugar))
        if not lugar:
            return self._erro("informe o lugar")
        if caminho == "/api/paradas_area":
            raio = int(um("raio")) if um("raio").isdigit() else 1000
            return self._json(pontos.na_area(self.motor, *lugar, max(200, min(raio, 6000))))
        if caminho == "/api/rota":
            sair = float(um("sair")) if re.fullmatch(r"\d{9,11}", um("sair")) else None
            return self._json(planejador.planejar(self.motor, lugar, pid=pid, sair=sair,
                                                  pedido=um("pedido")[:40]))
        cods = [c for c in um("cods").split(",") if c.isdigit()][:4]
        if not cods:
            return self._erro("informe o ponto")
        return self._json(pontos.ponto(self.motor, cods, *lugar, um("nome"), pid))

    def _aprendizado(self, q):
        motor = self.motor
        tz = motor.fuso()
        lista = aprendizado.itinerarios(motor.linhas_observadas(), motor.sigla_exib)
        k = (q.get("id") or [""])[0]
        if k not in {x["id"] for x in lista}:
            k = max(lista, key=lambda x: x["viagens"])["id"] if lista else ""
        tipo = (q.get("tipo") or [""])[0]
        tipo = int(tipo) if tipo in ("0", "1", "2") else saidas.tipo_do_dia(datetime.now(tz))
        return self._json({"ok": True, "itinerarios": lista, "tipo": tipo, "id": k,
                           "aprendendo": bool(motor.cfg["ajustes"].get("aprender_percurso", True)),
                           "detalhe": aprendizado.detalhe(k, tipo, tz) if k else None})

    def do_POST(self):
        caminho = self.path.split("?")[0]
        motor = self.motor
        if caminho.startswith("/sim/"):
            return self._repassar("POST")
        if caminho == "/api/importar":
            return self._importar()
        corpo = self._corpo()
        cfg = motor.cfg

        if caminho in ("/api/simular", "/api/simular/parar"):
            if caminho.endswith("/parar"):
                simulacao.parar()
            elif not cfg["ajustes"].get("modo_dev"):
                return self._erro("Ligue o modo desenvolvedor.", 403)
            else:
                simulacao.comecar(motor, corpo)
            return self._json({"ok": True})

        if caminho == "/api/ajustes":
            for chave, valor in (corpo or {}).items():
                if chave in cfg["ajustes"]:
                    padrao = cfg["ajustes"][chave]
                    if isinstance(padrao, bool):
                        valor = bool(valor)
                    elif isinstance(padrao, (int, float)) and not isinstance(padrao, bool):
                        try:
                            valor = int(valor) if isinstance(padrao, int) else float(valor)
                        except (TypeError, ValueError):
                            continue
                    elif chave == "clima" and not re.fullmatch(r"(weather\.\w+)?", str(valor)):
                        continue
                    elif chave == "marcador_onibus" and valor not in store.MARCADORES:
                        continue
                    elif chave == "marcador_pontos" and valor not in store.MARCADORES_PONTOS:
                        continue
                    elif chave == "marcador_pessoas" and valor not in store.MARCADORES_PESSOAS:
                        continue
                    cfg["ajustes"][chave] = valor
            motor.salvar(cfg)
            if not cfg["ajustes"].get("modo_dev"):
                simulacao.parar()
            motor.registrar("Ajustes atualizados")
            return self._json({"ok": True, "ajustes": cfg["ajustes"]})

        if caminho == "/api/renovar":
            guardado.renovar()
            motor._cand_cache.clear()
            motor.registrar("Linhas, traçados e pontos serão conferidos de novo na cidade")
            return self._json({"ok": True})

        if caminho == "/api/importados":
            if not compartilhar.remover(str(corpo.get("remover") or "")):
                return self._erro("Esse arquivo já não está aqui.")
            motor.registrar("aprendizado importado removido")
            return self._compartilhar()

        if caminho == "/api/inicio":
            erro = inicio.mudar(motor, corpo, self._usuario_id())
            return self._erro(erro) if erro else self._json(inicio.estado(motor, self._usuario_id()))

        if caminho == "/api/inicio/trajeto":
            ids, erro = inicio.salvar_trajetos(motor, corpo, self._limpa_trajeto)
            return self._erro(erro) if erro else self._json({"ok": True, "ids": ids, "volta_sem_linha": any(
                t.get("completar") for t in cfg["trajetos"] if t["id"] == ids.get("volta"))})

        if caminho == "/api/cidade":
            escolhida = str(corpo.get("cidade") or "").strip()
            base = str(corpo.get("api_base") or "").strip()
            praca = str(corpo.get("api_praca") or "").strip()
            pacote = str(corpo.get("app_package") or "").strip()
            if not escolhida and not base:
                return self._erro("informe a cidade")
            antes, solta = api.cidade_atual(), api.liberada()
            api.configurar(cidade=escolhida or None, base=base or None,
                           praca=praca or None, pacote=pacote or None)
            api.liberar(True)
            if corpo.get("conferir"):       # endereço digitado: só vale se responder com linhas
                try:
                    serve = bool(api.buscar_linhas())
                except Exception as e:
                    log.info(f"cidade digitada: {e}")
                    serve = False
                if not serve:
                    api.configurar(cidade=antes["chave"], base=antes["base"], praca=antes["praca"], pacote=antes["pacote"])
                    api.liberar(solta)
                    return self._erro("Esse endereço não respondeu com as linhas de ônibus.")
            atual = api.cidade_atual()
            cfg["cidade"] = atual
            motor.salvar(cfg)
            motor.reiniciar()
            cidade.acordar()
            compartilhar.aplicar()
            motor.registrar(f"Cidade alterada para {atual['nome']}")
            return self._json({"ok": True, "cidade": atual})

        if caminho == "/api/mapa":
            mapa = cfg.setdefault("mapa", {})
            for chave in ("onibus", "pessoas"):
                if chave in corpo:
                    mapa[chave] = sorted({str(x) for x in (corpo[chave] or [])})
            for sigla in mapa.get("onibus", []):
                rotina.acompanhar_de_novo(sigla)
            motor.salvar(cfg)
            return self._json({"ok": True, "mapa": mapa})

        if caminho == "/api/pessoas":
            pessoa = corpo.get("pessoa") or corpo
            pessoa = self._limpa_pessoa(pessoa)
            if not pessoa.get("nome"):
                return self._erro("informe o nome")
            if not pessoa.get("notify"):
                return self._erro("escolha o celular que recebe as notificações")
            if pessoa["ativo"] and motor.celular_existe(pessoa["notify"]) is False:
                return self._erro(f"o Home Assistant não tem o serviço {pessoa['notify']}; "
                                  "escolha um celular da lista")
            lista = cfg.setdefault("pessoas", [])
            for i, p in enumerate(lista):
                if p.get("id") == pessoa["id"]:
                    lista[i] = pessoa
                    break
            else:
                lista.append(pessoa)
            motor.salvar(cfg)
            if not pessoa["aprender"]:
                rotina.esquecer(pessoa["id"])
                semgps.esquecer(pessoa["id"])
            rotina.mudou()
            motor.registrar(f"Pessoa salva: {pessoa['nome']}")
            return self._json({"ok": True, "pessoa": pessoa})

        if caminho.startswith("/api/pessoas/"):
            pid = caminho.rsplit("/", 1)[-1]
            cfg["pessoas"] = [p for p in cfg.get("pessoas", []) if p.get("id") != pid]
            cfg.setdefault("mapa", {}).setdefault("pessoas", [])
            cfg["mapa"]["pessoas"] = [x for x in cfg["mapa"]["pessoas"] if x != pid]
            motor.salvar(cfg)
            rotina.esquecer(pid)
            semgps.esquecer(pid)
            return self._json({"ok": True})

        if caminho == "/api/trajetos":
            novo = corpo.get("trajeto") or corpo
            antes = next((x for x in cfg.get("trajetos", []) if x.get("id") == novo.get("id")), {})
            if all((novo.get("destino") or {}).get(k) == (antes.get("destino") or {}).get(k) for k in ("lat", "lon")):
                novo = {**novo, "completar": antes.get("completar")}     # a edição não manda este campo
            trajeto = self._limpa_trajeto(novo)
            if not trajeto.get("pessoa"):
                return self._erro("informe a pessoa")
            if trajeto["avisar"] and motor.celular_existe(trajeto["avisar"]["notify"]) is False:
                return self._erro("o celular escolhido em \"Avisar quando eu embarcar\" não existe "
                                  "no Home Assistant")
            lista = cfg.setdefault("trajetos", [])
            for i, x in enumerate(lista):
                if x.get("id") == trajeto["id"]:
                    lista[i] = trajeto
                    break
            else:
                lista.append(trajeto)
            motor.salvar(cfg)
            rotina.mudou()
            linhas_txt = ", ".join(trajeto["linhas"]) or "as monitoradas"
            motor.registrar(f"Trajeto salvo: {linhas_txt} · "
                            f"{len(trajeto['horarios'])} horário(s)")
            return self._json({"ok": True, "trajeto": trajeto})

        if caminho.startswith("/api/trajetos/"):
            tid = caminho.rsplit("/", 1)[-1]
            cfg["trajetos"] = [x for x in cfg.get("trajetos", []) if x.get("id") != tid]
            motor.salvar(cfg)
            rotina.mudou()
            motor.registrar("Trajeto removido")
            return self._json({"ok": True})

        if caminho == "/api/trajeto_teste":
            pessoa = motor._pessoa(str(corpo.get("pessoa") or ""))
            trajeto = next((x for x in cfg.get("trajetos", []) if x.get("id") == corpo.get("id")), None)
            if not pessoa or not trajeto:
                return self._erro("pessoa ou trajeto não encontrado", 404)
            info = motor.calcular_trajeto(trajeto)
            if not info:
                return self._erro("não achei ônibus perto de " + pessoa["nome"], 404)
            bus = info["onibus"][0] if info["onibus"] else {"id": "0", "eta_min": None,
                                                            "risco": "sem-previsao"}
            if not motor.enviar_saida(info, bus):
                return self._erro("o Home Assistant não entregou o aviso; confira o celular "
                                  "em Pessoas", 502)
            return self._json({"ok": True, "info": info})

        if caminho == "/api/trajeto_candidatos":
            trajeto = self._limpa_trajeto(corpo.get("trajeto") or corpo)
            if not trajeto.get("pessoa"):
                return self._erro("informe a pessoa")
            if not trajeto.get("destino", {}).get("lat"):
                return self._erro("escolha o destino")
            return self._json({"ok": True, "pontos": motor.candidatos_embarque(trajeto)})

        if caminho == "/api/ha/pessoas":
            pessoas, rastreadores, notificacoes = motor.pessoas_ha()
            return self._json({"pessoas": pessoas, "rastreadores": rastreadores, "notificacoes": notificacoes})

        if caminho.startswith("/api/parar/"):
            chave = caminho.rsplit("/", 1)[-1]
            if self._de_outro(motor.dono_da_viagem(chave), "Parar de acompanhar"):
                return
            return self._json({"ok": motor.parar_pelo_usuario(chave)})

        if caminho.startswith("/api/responder/"):
            acao = str(corpo.get("acao") or "")
            if acao not in ("PEGUEI", "NAOPEGUEI", "DESCI", "AVISAR", "VOLTAR", "DESCIMESMO"):
                return self._erro("resposta desconhecida")
            chave = caminho.rsplit("/", 1)[-1]
            if self._de_outro(motor.dono_da_viagem(chave), f"Botão {acao}"):
                return
            motor.tratar_acao(f"{acao}|{chave}")
            return self._json({"ok": True})

        if caminho == "/api/foi_onibus":
            linha = corpo.get("linha")
            dono = next((x["quem"] for x in semgps.perguntas() if x["id"] == str(corpo.get("id") or "")), None)
            if self._de_outro(dono, "Resposta \"foi de ônibus\""):
                return
            if not motor.outro.foi_onibus(str(corpo.get("id") or ""), None if linha is None else str(linha)):
                return self._erro("Esta pergunta já foi respondida.")
            return self._json({"ok": True})

        if caminho.startswith("/api/era_onibus/"):
            linha, chave = corpo.get("linha"), caminho.rsplit("/", 1)[-1]
            if self._de_outro(motor.dono_da_viagem(chave), "Botão \"Estou num ônibus\""):
                return
            return self._json(motor.outro.era_onibus(chave, None if linha is None else str(linha)))

        if caminho == "/api/rotina":
            vista = corpo.get("viagem")
            if not motor._pessoa(str(corpo.get("pessoa") or "")) or not rotina.responder(
                    str(corpo["pessoa"]), corpo.get("id"), corpo.get("acao"), cfg, time.time(), motor.fuso(),
                    linha=str(corpo.get("linha") or ""), vista=vista if isinstance(vista, int) else None):
                return self._erro("Esta rotina mudou. Abra a tela de novo.")
            return self._json({"ok": True})

        if caminho in ("/api/aqui", "/api/no_onibus"):
            pessoa = motor.pessoa_do_usuario(self.headers.get("X-Remote-User-Id"))
            if not pessoa:
                return self._json({"ok": True, "pessoa": None, "pergunta": None})
            if caminho == "/api/aqui":        # a tela aberta diz onde está e recebe a pergunta
                if isinstance(corpo.get("pos"), dict):
                    motor.no_onibus.posicao(pessoa["id"], corpo["pos"])
                motor.no_onibus.anotar_gps(pessoa, "ok" if corpo.get("pos") else str(corpo.get("gps") or ""))
                return self._json({"ok": True, "pessoa": pessoa["id"], "gps": motor.no_onibus.ler_gps(pessoa),
                                   "pergunta": motor.no_onibus.pergunta(pessoa)})
            if not corpo.get("sim"):
                motor.no_onibus.nao(pessoa, [str(x) for x in corpo.get("ids") or []][:5])
                return self._json({"ok": True})
            return self._json(motor.no_onibus.sim(pessoa, corpo.get("id"), corpo.get("trajeto"),
                                                  corpo.get("cod")))

        if caminho.startswith("/api/teste/"):
            pid = caminho.rsplit("/", 1)[-1]
            pessoas = {p["id"]: p for p in cfg.get("pessoas", [])}
            pessoa = pessoas.get(pid)
            if not pessoa:
                return self._erro("pessoa não encontrada", 404)
            ok = motor._notificar(
                pessoa,
                "🚌 Teste do Bus Tracker",
                "Se você está vendo isso, os avisos estão funcionando.",
                {"tag": "bustracker_teste",
                 "actions": [
                     {"action": "OK", "title": "Ok"},
                 ]},
            )
            if not ok:
                return self._erro("o Home Assistant não entregou o teste; confira o celular "
                                  "escolhido", 502)
            motor.registrar(f"Notificação de teste enviada a {pessoa['nome']}")
            return self._json({"ok": True})

        return self._erro("rota desconhecida", 404)

    # ------------------------------------------------------------- sanitização
    def _limpa_pessoa(self, pessoa):
        return {
            "id": str(pessoa.get("id") or uuid.uuid4().hex[:8]),
            "nome": str(pessoa.get("nome") or "").strip(),
            "ativo": bool(pessoa.get("ativo", True)),
            "notify": str(pessoa.get("notify") or "").strip(),
            "entidade": str(pessoa.get("entidade") or "").strip(),
            "atividade": str(pessoa.get("atividade") or "").strip(),
            "aprender": pessoa.get("aprender") is not False,
        }

    def _limpa_trajeto(self, t):
        horarios = []
        for h in (t.get("horarios") or []):
            h = str(h).strip()
            if re.match(r"^\d{1,2}:\d{2}$", h):
                hh, mm = h.split(":")
                horarios.append(f"{int(hh):02d}:{int(mm):02d}")
        dias = []
        for d in (t.get("dias") or []):
            try:
                d = int(d)
            except (TypeError, ValueError):
                continue
            if 0 <= d <= 6:
                dias.append(d)
        linhas = []
        for s in (t.get("linhas") or ([t.get("linha")] if t.get("linha") else [])):
            s = str(s or "").strip()
            if s and s not in linhas:
                linhas.append(s)
        destino = t.get("destino") or {}
        if not isinstance(destino, dict):
            destino = {"nome": str(destino)}
        lat, lon = destino.get("lat"), destino.get("lon")
        try:
            lat = float(lat) if lat not in (None, "") else None
            lon = float(lon) if lon not in (None, "") else None
        except (TypeError, ValueError):
            lat = lon = None
        tipo = str(t.get("tipo_horario") or "ponto").strip().lower()
        if tipo not in ("ponto", "liberado", "chegar"):
            tipo = "ponto"
        zona = str(t.get("zona_saida") or "").strip()
        return {
            "id": str(t.get("id") or uuid.uuid4().hex[:8]),
            "ativo": bool(t.get("ativo", True)),
            "pessoa": str(t.get("pessoa") or "").strip(),
            "linhas": linhas,
            "tipo_horario": tipo,
            "destino": {"cod": str(destino.get("cod") or "").strip(),
                        "nome": str(destino.get("nome") or "").strip(),
                        "lat": lat, "lon": lon},
            "ponto": self._ponto_embarque(t.get("ponto")),
            "zona_saida": zona if re.fullmatch(r"zone\.\w+", zona) else "",
            "dias": sorted(set(dias)) if dias else list(range(7)),
            "horarios": sorted(set(horarios)),
            "limite": self._hora(t.get("limite"), ""),
            "avisar": self._contato(t.get("avisar")),
            # sem linha ainda: o App põe quando conhecer (inicio.completar)
            "completar": t.get("completar") if not linhas and self._a_completar(t.get("completar")) else {},
        }

    @staticmethod
    def _a_completar(c):
        return isinstance(c, dict) and isinstance(c.get("desde"), (int, float)) and all(
            isinstance(c.get(k), list) and len(c[k]) == 2 and all(isinstance(x, (int, float)) for x in c[k])
            for k in ("de", "ate"))

    @staticmethod
    def _contato(c):
        """Quem recebe "embarcou, chega às X", ou {} para ninguém."""
        notify = str((c or {}).get("notify") or "").strip() if isinstance(c, dict) else ""
        if not re.fullmatch(r"(notify\.)?mobile_app_\w+", notify):
            return {}
        return {"notify": notify, "nome": str(c.get("nome") or "").strip() or notify,
                "modo": "sempre" if c.get("modo") == "sempre" else "perguntar"}

    def _ponto_embarque(self, p):
        """Ponto de embarque escolhido à mão (ou vazio = automático)."""
        if not isinstance(p, dict):
            return {"nome": "", "cod": "", "lat": None, "lon": None}
        try:
            plat = float(p.get("lat")) if p.get("lat") not in (None, "") else None
            plon = float(p.get("lon")) if p.get("lon") not in (None, "") else None
        except (TypeError, ValueError):
            plat = plon = None
        return {"nome": str(p.get("nome") or "").strip(),
                "cod": str(p.get("cod") or "").strip(),
                "lat": plat, "lon": plon}

    def _hora(self, valor, padrao):
        if isinstance(valor, str) and re.match(r"^\d{1,2}:\d{2}$", valor.strip()):
            h, m = valor.strip().split(":")
            return f"{int(h):02d}:{int(m):02d}"
        return padrao

    # ------------------------------------------------------------------ estado
    def _estado(self):
        motor = self.motor
        cfg = motor.cfg
        linhas = []
        try:
            for l in api.buscar_linhas() if api.liberada() else []:
                linhas.append({"sigla": l.get("sgl"), "nome": l.get("nom"), "cod": l.get("cod")})
        except Exception as e:
            motor.registrar(f"não consegui listar as linhas: {e}", "warning")
        pessoas_ha, rastreadores, notificacoes = motor.pessoas_ha()
        return {
            "ok": True,
            "ajustes": cfg["ajustes"],
            "pessoas": [{**p, "celular_ok": motor.celular_existe(p.get("notify"))}
                        for p in cfg.get("pessoas", [])],
            "trajetos": cfg.get("trajetos", []),
            "mapa": cfg.get("mapa", {}),
            "cidade": api.cidade_atual(),
            "cidades": api.cidades(),
            "linhas": linhas,
            "linhas_observadas": motor.linhas_observadas(),
            "ha": {"pessoas": pessoas_ha, "rastreadores": rastreadores, "notificacoes": notificacoes,
                   "zonas": motor._zonas},
            "status": {
                "ultimo_ciclo": motor.ultimo_ciclo,
                "erro": motor.erro_ciclo,
                "onibus": len(motor.onibus),
                "rastreios": len(motor.rastreios),
                "escutador": getattr(self.server, "escutador_conectado", lambda: False)(),
                "usuario": self._usuario(),
                "agora": time.time(),
            },
        }


def _web(nome):
    with open(os.path.join(DIR_WEB, nome), "rb") as f:
        return f.read()


def painel():
    """(página, versão). A página é o index.html com cada `/*junta:arquivo*/` trocado pelo arquivo; a versão
    muda junto com ela e com o rede.js, que ela carrega."""
    pagina = re.sub(rb"/\*junta:([\w./]+)\*/\n", lambda m: _web(m.group(1).decode()), _web("index.html"))
    return pagina, hashlib.sha256(pagina + _web("rede.js")).hexdigest()[:12]


def criar(motor, porta, escutador=None, host="0.0.0.0", classe=Handler):
    classe.motor = motor
    httpd = ThreadingHTTPServer((host, porta), classe)
    httpd.daemon_threads = True
    httpd.escutador_conectado = (lambda: bool(escutador and escutador.conectado)) if escutador else (lambda: False)
    return httpd

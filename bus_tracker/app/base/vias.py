"""O ponto fica numa via expressa? Responde com o tipo das ruas em volta dele no OpenStreetMap.

A busca (Nominatim, no máximo uma consulta por segundo) roda em segundo plano, para não segurar
a leitura dos ônibus: até ela acabar, `expressa` devolve None. Só a posição do ponto sai do App.
"""

import logging
import math
import queue
import threading
import time

import requests

from app.base import consultas, geo, guardado

log = logging.getLogger("bus_tracker.vias")

URL = "https://nominatim.openstreetmap.org/reverse"
UA = "BusTracker/3.0 (App Home Assistant)"
TIMEOUT = 10
TTL = 90 * guardado.DIA_S
AMOSTRAS_M = (0, 15, -15, 30, -30, 45, -45)     # atravessado na rua, a partir do ponto
EXPRESSAS = {"motorway", "motorway_link", "trunk", "trunk_link"}

_vez = threading.Lock()
_ultima = 0.0
_lock = threading.Lock()
_fila = queue.Queue()
_tentar = {}            # chave na fila ou que falhou -> quando pode tentar de novo
_trabalhador = None


def esperar_vez():
    """O Nominatim aceita uma consulta por segundo, somando tudo o que o App pergunta."""
    global _ultima
    with _vez:
        time.sleep(max(0.0, min(1.1, _ultima + 1.1 - time.time())))
        _ultima = time.time()


def _tipo(lat, lon):
    """Tipo da rua mais perto (`primary`, `trunk`...) ou "" se não há."""
    for tentativa in range(3):
        time.sleep(2 * tentativa)
        esperar_vez()
        consultas.contar("vias")
        r = requests.get(URL, timeout=TIMEOUT, headers={"User-Agent": UA}, params={
            "lat": f"{lat:.6f}", "lon": f"{lon:.6f}", "zoom": 17, "layer": "address",
            "format": "jsonv2"})
        # às vezes responde 629 sem motivo; recusa de verdade (4xx) não se repete
        if r.status_code == 200 or r.status_code < 500:
            break
    if r.status_code != 200:
        raise OSError(f"resposta {r.status_code}")
    d = r.json()
    return str(d.get("type") or "") if d.get("category") == "highway" else ""


def _procurar(ponto, rumo):
    """Olha a rua de um lado ao outro, para achar a pista expressa atrás da marginal."""
    m_lat, m_lon = geo.metros_por_grau(ponto[0])
    a = math.radians(rumo + 90)
    return any(_tipo(ponto[0] + d * math.cos(a) / m_lat, ponto[1] + d * math.sin(a) / m_lon)
               in EXPRESSAS for d in AMOSTRAS_M)


def _trabalhar():
    while True:
        chave, ponto, rumo = _fila.get()
        try:
            guardado.por("vias", chave, {"expressa": _procurar(ponto, rumo)})
        except Exception as e:
            log.debug("tipo da rua em %s: %s", chave, e)
        with _lock:
            _tentar[chave] = time.time() + guardado.TENTAR_S
        _fila.task_done()


def _pedir(chave, ponto, rumo):
    global _trabalhador
    with _lock:
        if time.time() < _tentar.get(chave, 0):
            return
        _tentar[chave] = float("inf")       # na fila
        if not _trabalhador:
            _trabalhador = threading.Thread(target=_trabalhar, daemon=True)
            _trabalhador.start()
    _fila.put((chave, ponto, rumo))


def expressa(ponto, tracados):
    """True, False ou None (ainda não sei). `tracados` dão a direção da rua no ponto."""
    chave = f"{ponto[0]:.5f}|{ponto[1]:.5f}"
    d, ts = guardado.pegar("vias", chave)
    if not d or time.time() - ts > TTL:
        s, rota = min(((*t.projetar(ponto), t) for t in tracados), key=lambda x: x[1],
                      default=(0, 0, None))[::2]
        rumo = rota.rumo_em(s, 40) if rota else None
        if rumo is not None:
            _pedir(chave, ponto, rumo)
    return d["expressa"] if d else None

"""A hora de um ônibus que ainda não entrou no traçado da linha.

Em algumas variações o desenho da cidade não começa onde o ônibus começa: ele vem de longe por
ruas que não estão nele. Projetar essa posição no traçado dá um lugar ao acaso e uma hora
errada. Aqui a conta tem duas partes: o tempo até entrar no traçado e onde ele entra ("s").

O tempo vem de viagens anteriores, quando `MIN_VIAGENS` delas passaram pelo mesmo lugar no mesmo
rumo: é a mediana do que faltou para cada uma entrar. Sem isso, é a distância pelas ruas até o
traçado, a `VEL_KMH`.

Persistência: `<DIR_DADOS>/acessos.json`, {"SIGLA|cod_it": [{"ts", "s", "p": [[lat, lon, segundos
que faltavam]]}]}.
"""

import json
import logging
import os
import statistics
import threading
import time

from app.base import geo, rotas, store
from app.memoria.voltas import chave

log = logging.getLogger("bus_tracker.acesso")

ARQ = os.path.join(os.environ.get("DIR_DADOS", "/data"), "acessos.json")

NA_ROTA_M = 60          # até aqui está na rua do traçado
FORA_M = 400            # além disso, sem ter entrado, ainda vem por fora
RUMO_MAX = 60           # diferença de rumo de quem anda no mesmo sentido
VEL_KMH = 18.0
FATOR_RETA = 1.3        # sem resposta do mapa de ruas
MESMO_LUGAR_M = 150     # uma viagem anterior passou por aqui
PARADO_M = 20
MIN_VIAGENS = 3
MAX_VIAGENS = 20        # por itinerário; as mais novas
MAX_S = 90 * 60         # mais que isso não é uma ida só
GUARDAR_S = 90 * 24 * 3600
PEDIR_S = 60            # entre dois pedidos ao mapa de ruas para o mesmo ônibus
PASSO_M = 25

_lock = threading.RLock()
_viagens = {}           # "SIGLA|cod_it" -> viagens terminadas
_abertas = {}           # veículo -> {"k", "p": [[lat, lon, ts]]}
_ruas = {}              # veículo -> {"k", "ts", "rota", "junta", "s"}


def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        limite = time.time() - GUARDAR_S
        with _lock:
            _viagens.clear()
            _viagens.update({k: [v for v in vs if v["ts"] > limite] for k, vs in d.items()})
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("acessos.json inválido (%s); recomeçando", e)


def limpar():
    with _lock:
        _viagens.clear()
        _abertas.clear()
        _ruas.clear()


def esquecer(vid):
    """O ônibus sumiu ou trocou de itinerário: a viagem dele não terminou de ser vista."""
    with _lock:
        _abertas.pop(vid, None)
        _ruas.pop(vid, None)


def no_sentido(rota, s, rumo):
    """True/False se o ônibus anda no sentido do traçado em `s`; None se não dá para saber."""
    r = rota.rumo_em(s, 100)
    return None if rumo is None or r is None else geo.diferenca_rumo(r, rumo) <= RUMO_MAX


# --------------------------------------------------------------- aprender
def registrar(vid, sigla, cod_it, pos, ts):
    """Uma posição por fora. Parado, vale a hora em que chegou ali."""
    k = chave(sigla, cod_it)
    with _lock:
        v = _abertas.get(vid)
        if not v or v["k"] != k or ts - v["p"][0][2] > MAX_S:
            v = _abertas[vid] = {"k": k, "p": []}
        if not v["p"] or geo.haversine(v["p"][-1][:2], pos) > PARADO_M:
            v["p"].append([round(pos[0], 5), round(pos[1], 5), round(ts)])


def entrou(vid, s, ts):
    """O ônibus chegou ao traçado, em `s`: agora se sabe quanto faltava em cada posição."""
    with _lock:
        _ruas.pop(vid, None)
        v = _abertas.pop(vid, None)
        if not v or len(v["p"]) < 2:
            return
        vs = _viagens.setdefault(v["k"], [])
        vs.append({"ts": round(ts), "s": round(s),
                   "p": [[a, b, round(ts - t)] for a, b, t in v["p"]]})
        del vs[:-MAX_VIAGENS]
        texto = json.dumps(_viagens, separators=(",", ":"))
    store._gravar(ARQ, texto)


def _medido(k, pos, rumo):
    """(segundos, s da entrada) pela mediana das viagens que passaram por aqui, ou None."""
    with _lock:
        vs = [v for v in _viagens.get(k, ()) if v["ts"] > time.time() - GUARDAR_S]
    faltas, entradas = [], []
    for v in vs:
        melhor = None
        for a, b in zip(v["p"], v["p"][1:]):
            if rumo is not None and geo.diferenca_rumo(geo.bearing(a[:2], b[:2]), rumo) > RUMO_MAX:
                continue
            t, d = geo._proj_seg(pos, a[:2], b[:2])
            if d <= MESMO_LUGAR_M and (melhor is None or d < melhor[0]):
                melhor = d, a[2] + t * (b[2] - a[2])
        if melhor:
            faltas.append(melhor[1])
            entradas.append(v["s"])
    if len(faltas) < MIN_VIAGENS:
        return None
    return statistics.median(faltas), statistics.median(entradas)


# --------------------------------------------------------------- pelas ruas
def _onde_junta(caminho, rota):
    """(metros andados, s) em que um caminho pelas ruas passa a seguir o traçado, ou None."""
    m = 0
    while m <= caminho.comprimento:
        s, longe = rota.projetar(caminho.ponto_em(m))
        if longe <= NA_ROTA_M / 2 and no_sentido(rota, s, caminho.rumo_em(m, 100)):
            return m, s
        m += PASSO_M
    return None


def _pelas_ruas(vid, k, rota, pos, agora):
    """(metros, s da entrada, caminho) pelo mapa de ruas, ou None.

    O caminho é pedido até o meio do traçado, e vale o ponto em que ele encontra o traçado no
    sentido certo. Enquanto o ônibus segue por ele, não há pedido novo.
    """
    with _lock:
        c = _ruas.get(vid)
    if c and c["k"] == k:
        if c["rota"]:
            m, longe = c["rota"].projetar(pos)
            if longe <= NA_ROTA_M and m <= c["junta"]:
                return c["junta"] - m, c["s"], _corte(c["rota"], m, c["junta"])
        if agora - c["ts"] < PEDIR_S:
            return _reta(pos, rota, c["s"])
    pts = rotas.de_carro(pos, rota.ponto_em(rota.comprimento / 2))
    caminho = geo.Rota(pts) if pts else None
    x = _onde_junta(caminho, rota) if caminho else None
    antes = c["s"] if c and c["k"] == k else None
    with _lock:
        _ruas[vid] = {"k": k, "ts": agora, "rota": caminho if x else None,
                      "junta": x and x[0], "s": x[1] if x else antes}
    return (x[0], x[1], _corte(caminho, 0, x[0])) if x else _reta(pos, rota, antes)


def _reta(pos, rota, s):
    """Sem caminho novo, a entrada que já se conhecia, em linha reta com folga."""
    return None if s is None else (geo.haversine(pos, rota.ponto_em(s)) * FATOR_RETA, s, [])


def _corte(caminho, a, b):
    return [caminho.ponto_em(a)] + [q for q, m in zip(caminho.pts, caminho.acum) if a < m < b] \
        + [caminho.ponto_em(b)]


def prever(vid, sigla, cod_it, rota, pos, rumo, agora):
    """{"s", "seg", "dist", "medido", "caminho"} de quem ainda vem por fora do traçado."""
    k = chave(sigla, cod_it)
    m = _medido(k, pos, rumo)
    if m:
        seg, s = m
        return {"s": s, "seg": seg, "dist": geo.haversine(pos, rota.ponto_em(s)) * FATOR_RETA,
                "medido": True, "caminho": []}
    r = _pelas_ruas(vid, k, rota, pos, agora)
    if r:
        dist, s, caminho = r
    else:
        s, longe = rota.projetar(pos)
        dist, caminho = longe * FATOR_RETA, []
    return {"s": s, "seg": dist / 1000 / VEL_KMH * 3600, "dist": dist, "medido": False,
            "caminho": caminho}

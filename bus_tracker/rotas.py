"""Rotas de caminhada por ruas (OSRM) com cache e fallback para linha reta.

O roteamento é feito pelo próprio App (servidor), então o celular não precisa
falar com o OSRM. Se o OSRM estiver fora do ar, cai para linha reta com fator
de rota.
"""

import logging

import requests

import consultas
import geo
import guardado
import vias

log = logging.getLogger("bus_tracker.rotas")

OSRM_BASE = "https://routing.openstreetmap.de/routed-foot"
TIMEOUT = 8
MAX_PONTOS = 10         # o encaixe em ruas recusa mais que isso ("TooBig")
FATOR_FALLBACK = 1.3
TTL = 30 * guardado.DIA_S
PERTO_M = 150           # daqui em diante, cada passo conta
DESVIO_M = 150          # rota absurda: passa da linha reta por mais que isso
DESVIO_X = 2.5          # ... e por mais que este fator
LADO_M, LADO_MAX_M = 25, 60     # até aqui da rota do ônibus, a pessoa está na mesma rua
TRAVESSIA_MIN = 1.5     # esperar e atravessar a avenida
GPS_MIN_M, GPS_MAX_M = 20, 50   # margem do GPS: nem o melhor acerta o lado da rua

_base = OSRM_BASE


def configurar(base=None):
    global _base
    if base:
        _base = base.strip().rstrip("/")


def _perfil():
    # o roteador a pé (FOSSGIS routed-foot) ignora o perfil na URL; o project-osrm
    # só tem "driving". Então escolhe pelo servidor configurado.
    return "foot" if "routed-foot" in _base else "driving"


def _origem(a, b):
    """Origem arredondada para ~25 m (~10 m perto do ponto), para a rota guardada servir de novo."""
    grade = 10000 if geo.haversine(a, b) < PERTO_M else 4000
    return tuple(round(x * grade) / grade for x in a)


def _osrm(origem, destino):
    # OSRM espera lon,lat. Usa roteamento a pé (distância/geometria por ruas,
    # muito melhor que "driving" para caminhada).
    coords = f"{origem[1]},{origem[0]};{destino[1]},{destino[0]}"
    url = f"{_base}/route/v1/{_perfil()}/{coords}?overview=full&geometries=geojson"
    consultas.contar("caminhada")
    r = requests.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    d = r.json()
    if d.get("code") != "Ok" or not d.get("routes"):
        return None
    rota = d["routes"][0]
    dist = float(rota.get("distance") or 0)
    pts = [[c[1], c[0]] for c in (rota.get("geometry", {}).get("coordinates") or [])]
    if dist <= 0 or len(pts) < 2:
        return None
    return {"dist_m": dist, "pontos": pts, "fonte": "ruas"}


def de_carro(origem, destino):
    """[[lat, lon]] do caminho de carro entre dois pontos, ou None. Só para o ônibus fora do traçado."""
    base = _base.replace("routed-foot", "routed-car")
    coords = f"{origem[1]:.5f},{origem[0]:.5f};{destino[1]:.5f},{destino[0]:.5f}"
    consultas.contar("desenho")
    try:
        r = requests.get(f"{base}/route/v1/driving/{coords}", timeout=TIMEOUT,
                         params={"overview": "full", "geometries": "geojson"})
        r.raise_for_status()
        pts = [[c[1], c[0]] for c in r.json()["routes"][0]["geometry"]["coordinates"]]
        return pts if len(pts) > 1 else None
    except Exception as e:
        log.debug(f"caminho de carro falhou: {e}")
        return None


def encaixe(pontos, raios=None, **params):
    """A resposta crua do encaixe em ruas (match), no perfil de carro. No máximo `MAX_PONTOS`."""
    base = _base.replace("routed-foot", "routed-car")
    coords = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in pontos)
    consultas.contar("desenho")
    r = requests.get(f"{base}/match/v1/driving/{coords}", timeout=TIMEOUT, params={
        "geometries": "geojson", "gaps": "ignore", "radiuses": ";".join(str(x) for x in raios or [25] * len(pontos)), **params})
    if r.status_code == 400 and r.json().get("code") in ("NoMatch", "NoSegment"):
        return {}                       # respondeu: não há rua ali
    r.raise_for_status()
    return r.json()


def pelas_ruas(pontos):
    """[[lat, lon]] do caminho de carro que passa pelas posições de um ônibus, ou None."""
    if len(pontos) > MAX_PONTOS:
        n = len(pontos) - 1
        pontos = [pontos[round(i * n / (MAX_PONTOS - 1))] for i in range(MAX_PONTOS)]
    try:
        partes = encaixe(pontos, overview="full").get("matchings") or []
        if len(partes) != 1:            # aos pedaços: não é um caminho só
            return None
        return [[round(c[1], 5), round(c[0], 5)] for c in partes[0]["geometry"]["coordinates"]]
    except Exception as e:
        log.debug(f"encaixe nas ruas falhou: {e}")
        return None


def caminhada(origem, destino):
    """{dist_m, pontos:[[lat,lon]], fonte}. Guardado em disco; a linha reta de uma falha, não."""
    if not origem or not destino:
        return None
    a, b = _origem(origem, destino), (round(destino[0], 5), round(destino[1], 5))

    def buscar():
        try:
            return _osrm(a, b)
        except Exception as e:
            log.debug(f"OSRM falhou ({a}->{b}): {e}")
            return None
    info = guardado.lembrar("caminhada", f"{_base}|{a}|{b}", TTL, buscar)
    if info:
        return info
    return {"dist_m": geo.haversine(origem, destino) * FATOR_FALLBACK,
            "pontos": [list(origem), list(destino)], "fonte": "reta"}


def _mesma_rua(a, b, tracados, lado, reta):
    """A pessoa está na rua por onde o ônibus passa, no trecho da parada?"""
    for t in tracados:
        for s_a, _ in t.projecoes(a, lado):
            if any(abs(s_a - s_b) <= reta * 1.5 + 50 for s_b, _ in t.projecoes(b, 100)):
                return True
    return False


def ate_parada(origem, parada, tracados=(), precisao=None):
    """`caminhada` até uma parada, desconfiando do mapa: {..., extra_min}.

    Falta muita travessia no OpenStreetMap, e o roteador então manda dar a volta no
    quarteirão para chegar ao outro lado da avenida. Dois casos usam a linha reta com folga:
    - a parada está dentro da margem do GPS: não dá para saber de que lado a pessoa está;
    - a volta é absurda e a pessoa está na mesma rua do ônibus (soma o tempo de atravessar).
    Com via expressa junto ao ponto, ou sem saber se há uma, vale a rota do mapa.
    """
    info = caminhada(origem, parada)
    if not info:
        return None
    info = {**info, "extra_min": 0.0}
    reta = geo.haversine(origem, parada)
    if info["fonte"] == "reta" or info["dist_m"] <= reta * FATOR_FALLBACK + 10:
        return info
    margem = min(max(precisao or 0, GPS_MIN_M), GPS_MAX_M)
    no_gps = reta <= margem
    volta = info["dist_m"] - reta > DESVIO_M and info["dist_m"] > DESVIO_X * reta
    if not no_gps and not (volta and _mesma_rua(
            origem, parada, tracados, min(LADO_M + margem, LADO_MAX_M), reta)):
        return info
    # nem a 17 m: no Contorno há pontos assim em lados opostos
    if vias.expressa(parada, tracados) is not False:
        return info
    return {"dist_m": reta * FATOR_FALLBACK, "pontos": [list(origem), list(parada)],
            "fonte": "travessia", "extra_min": 0.0 if no_gps else TRAVESSIA_MIN}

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

log = logging.getLogger("bus_tracker.rotas")

OSRM_BASE = "https://routing.openstreetmap.de/routed-foot"
TIMEOUT = 8
FATOR_FALLBACK = 1.3
TTL = 30 * guardado.DIA_S
PERTO_M = 150           # daqui em diante, cada passo conta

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


def pelas_ruas(pontos):
    """[[lat, lon]] do caminho de carro que passa pelas posições de um ônibus, ou None.

    Usa o encaixe em ruas (match) do mesmo serviço da caminhada, no perfil de carro.
    """
    base = _base.replace("routed-foot", "routed-car")
    coords = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in pontos)
    consultas.contar("desenho")
    try:
        r = requests.get(f"{base}/match/v1/driving/{coords}", timeout=TIMEOUT, params={
            "overview": "full", "geometries": "geojson", "gaps": "ignore",
            "radiuses": ";".join("25" for _ in pontos)})
        r.raise_for_status()
        partes = r.json().get("matchings") or []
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

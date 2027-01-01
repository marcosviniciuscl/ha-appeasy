"""Destinos da rota: zonas do HA, pontos conhecidos e busca de endereço.

O endereço digitado só sai do App quando a pessoa pede a busca: vai para o Nominatim, do
OpenStreetMap, que pede no máximo uma consulta por segundo e nada a cada letra.
"""

import logging
import re
import threading
import time
import unicodedata

import requests

from app.base import consultas, geo, guardado, ha, siumobile as api, vias
from app.memoria import cidade
from app.painel import pontos

log = logging.getLogger("bus_tracker.lugares")

URL = "https://nominatim.openstreetmap.org/search"
UA = "BusTracker/3.0 (App Home Assistant; planejador de rota de onibus)"
TIMEOUT = 10
AREA_GRAUS = 0.35           # em volta do centro da cidade
CIDADE_M = 13000
_NUMERO = re.compile(r"\d+\s*$")
TTL = 30 * guardado.DIA_S
_lock = threading.Lock()


def _simples(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _lugar(nome, lat, lon, tipo, sub=""):
    try:
        return {"nome": str(nome), "sub": sub, "lat": float(lat), "lon": float(lon), "tipo": tipo}
    except (TypeError, ValueError):
        return None


def salvos(motor):
    """Zonas do HA e destinos dos trajetos."""
    saida = []
    try:
        for s in ha.estados():
            if s.get("entity_id", "").startswith("zone."):
                a = s.get("attributes", {})
                casa = s["entity_id"] == "zone.home"
                if casa and motor.posicao_casa():      # a pessoa pode ter movido a casa só no App
                    a = {**a, **dict(zip(("latitude", "longitude"), motor.posicao_casa()))}
                saida.append(_lugar("Casa" if casa else a.get("friendly_name") or s["entity_id"][5:],
                                    a.get("latitude"), a.get("longitude"), "casa" if casa else "zona"))
    except Exception as e:
        log.debug(f"zonas: {e}")
    for t in motor.cfg.get("trajetos", []):
        d = t.get("destino") or {}
        saida.append(_lugar(pontos._nome(d.get("nome")), d.get("lat"), d.get("lon"), "ponto"))
    unicos = []
    for x in sorted((x for x in saida if x and x["nome"]), key=lambda x: x["tipo"] != "casa"):
        if all(geo.haversine((x["lat"], x["lon"]), (y["lat"], y["lon"])) > 60 for y in unicos):
            unicos.append(x)
    return unicos


def conhecidos(motor, q):
    """Lugares salvos e pontos das linhas acompanhadas que casam com o texto."""
    termos = _simples(q).split()
    if not termos:
        return []
    serve = lambda nome: all(t in _simples(nome) for t in termos)          # noqa: E731
    # as paradas da cidade já estão guardadas; sem elas, as das linhas acompanhadas
    paradas = cidade.paradas() or [p for li in pontos._linhas(motor) for p in li["paradas"]]
    paradas = pontos._por_codigo([p for p in paradas if serve(p["nome"])][:200])
    achados = [x for x in salvos(motor) if serve(x["nome"])]
    for x in (_lugar(p["nome"], p["lat"], p["lon"], "ponto", "Ponto de ônibus") for p in paradas):
        # os dois lados da mesma rua são o mesmo destino
        if x and not any(y["nome"] == x["nome"] and geo.haversine((x["lat"], x["lon"]), (y["lat"], y["lon"])) < 300
                         for y in achados):
            achados.append(x)
    return achados[:6]


def buscar(q, centro):
    """Endereços no OpenStreetMap perto de `centro`. (lista, falhou?)"""
    q = " ".join(str(q or "").split())[:200]
    if len(q) < 3 or not centro:
        return [], False
    chave = f"{_simples(q)}|{centro[0]:.1f}|{centro[1]:.1f}"
    with _lock:
        salvo, ts = guardado.pegar("endereco", chave)
        if salvo and time.time() - ts < TTL:
            return salvo, False
        lat, lon = centro
        params = {
            "q": q, "format": "jsonv2", "limit": 15, "countrycodes": "br", "bounded": 1,
            "accept-language": "pt-BR", "addressdetails": 1, "viewbox":
            f"{lon - AREA_GRAUS},{lat + AREA_GRAUS},{lon + AREA_GRAUS},{lat - AREA_GRAUS}"}
        try:
            for tentativa in (0, 1):
                time.sleep(2 * tentativa)
                vias.esperar_vez()
                consultas.contar("endereco")
                r = requests.get(URL, timeout=TIMEOUT, headers={"User-Agent": UA}, params=params)
                # às vezes responde 629 sem motivo; recusa de verdade (4xx) não se repete
                if r.status_code == 200 or r.status_code < 500:
                    break
            if r.status_code != 200:
                raise OSError(f"resposta {r.status_code}")
            bruto = r.json()
        except Exception as e:
            log.warning(f"busca de endereço falhou: {type(e).__name__} {e if type(e) is OSError else ''}".rstrip())
            return [], True
        saida = []
        for x in bruto:
            a = x.get("address") or {}
            rua = " ".join(filter(None, [a.get("road"), a.get("house_number")]))
            nome = x.get("name") or rua or str(x.get("display_name", "")).split(",")[0]
            sub = ", ".join(dict.fromkeys(v for v in (
                rua if rua != nome else "", a.get("suburb") or a.get("neighbourhood"),
                a.get("city") or a.get("town") or a.get("municipality")) if v))
            if a.get("road") and not a.get("house_number") and nome == a["road"] and _NUMERO.search(q):
                sub = ", ".join(filter(None, [sub, "sem o número no mapa"]))
            novo = _lugar(nome, x.get("lat"), x.get("lon"), "endereco", sub)
            # a mesma rua ou loja vem em vários pedaços
            if novo and not any(y["nome"] == novo["nome"] and (y["sub"] == novo["sub"] or geo.haversine(
                    (y["lat"], y["lon"]), (novo["lat"], novo["lon"])) < 300) for y in saida):
                saida.append(novo)
        # primeiro a cidade, depois as vizinhas
        saida = sorted(saida, key=lambda y: geo.haversine(centro, (y["lat"], y["lon"])) > CIDADE_M)[:6]
        if saida:
            guardado.por("endereco", chave, saida)
        return saida, False


def centro(motor, pos):
    return api.cidade_atual().get("centro") or pos

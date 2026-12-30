"""De quanto em quanto tempo perguntar por um itinerário sem ônibus.

Trata o aparecimento de ônibus como um processo de Poisson. Em cada itinerário, hora e
tipo de dia (útil, sábado, domingo ou feriado):

    taxa = (ônibus que apareceram + 0,5) / (horas olhadas + 1)      [ônibus por hora]
    espera = -ln(1 - CHANCE) / taxa                                  [horas]

ou seja, o tempo em que a chance de aparecer algum é CHANCE. O 0,5 e o 1 evitam concluir
"nunca passa" com pouco dado. A espera fica entre MIN_S e MAX_S.

Só lê: os aparecimentos vêm do começo das viagens de `voltas`, e as horas olhadas, das
consultas contadas em `consultas`. Usa só o que este app viu, nunca o importado.
"""

import math
import threading
from datetime import date, datetime, timedelta

import consultas
import saidas
import voltas

CHANCE = 0.10
MIN_S, MAX_S = 60, 300
DIAS_MIN = 3            # dias parecidos olhados naquela hora; com menos, espera o mínimo

_lock = threading.Lock()
_cache = {}             # (k, dia, hora) -> (taxa ou None)
_viagens = {"n": -1, "por": {}, "desde": {}}


def limpar():
    with _lock:
        _cache.clear()
        _viagens.update(n=-1, por={}, desde={})


def _contar(tz):
    """{k: {(dia, hora): aparecimentos}} e o primeiro dia de cada linha; refaz se há viagem nova."""
    todas = voltas.minhas()
    if len(todas) == _viagens["n"]:
        return
    por, desde = {}, {}
    for v in todas:
        t = datetime.fromtimestamp(v["i"], tz)
        c = por.setdefault(v["k"], {})
        d = t.date().isoformat()
        c[d, t.hour] = c.get((d, t.hour), 0) + 1
        s = v["k"].split("|")[0]
        desde[s] = min(desde.get(s, d), d)
    _viagens.update(n=len(todas), por=por, desde=desde)
    _cache.clear()


def taxa(k, dt):
    """Ônibus por hora que costumam aparecer em `k` na hora de `dt`, ou None se faltam dias."""
    hoje = dt.date()
    chave = (k, hoje.isoformat(), dt.hour)
    with _lock:
        _contar(dt.tzinfo)
        if chave in _cache:
            return _cache[chave]
        if len(_cache) > 3000:
            _cache.clear()
        desde = _viagens["desde"].get(k.split("|")[0])
        tipo, limite = saidas.tipo_do_dia(hoje), (hoje - timedelta(days=saidas.JANELA_DIAS)).isoformat()
        dias = [d for d in consultas.dias_olhados(dt.hour)
                if desde and max(desde, limite) <= d < chave[1] and saidas.tipo_do_dia(date.fromisoformat(d)) == tipo]
        r = None
        if len(dias) >= DIAS_MIN:
            vistos = _viagens["por"].get(k, {})
            r = (sum(vistos.get((d, dt.hour), 0) for d in dias) + 0.5) / (len(dias) + 1)
        _cache[chave] = r
        return r


def espera(k, dt):
    """(segundos até perguntar de novo, taxa por hora ou None)."""
    # perto da virada vale a hora mais movimentada: a espera longa entraria nela
    taxas = [taxa(k, x) for x in {dt.replace(minute=0, second=0, microsecond=0),
                                  (dt + timedelta(seconds=MAX_S)).replace(minute=0, second=0, microsecond=0)}]
    if None in taxas:
        return MIN_S, None
    t = max(taxas)
    return min(MAX_S, max(MIN_S, -math.log(1 - CHANCE) / t * 3600)), t

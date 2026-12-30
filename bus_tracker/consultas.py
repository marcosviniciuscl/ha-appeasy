"""Conta o que o App pergunta a outros servidores, por tipo e por hora.

Persistência: `<DIR_DADOS>/consultas.json`, {"AAAA-MM-DD": {tipo: [24 contagens]}}.
"""

import json
import logging
import os
import threading
import time
from datetime import datetime

import store

log = logging.getLogger("bus_tracker.consultas")

ARQ = os.path.join(os.environ.get("DIR_DADOS", "/data"), "consultas.json")
GUARDAR_DIAS = 30
SALVAR_S = 300
OLHOU_MIN = 6           # consultas na hora para dizer que o App olhava
# servidores que não são o da cidade
FORA = {"caminhada", "desenho", "endereco", "vias"}
# caminho da API -> tipo
TIPOS = {
    "retornaVeiculosMapa": "posicao",
    "buscarPrevisoes": "previsao",
    "buscarLinhas": "linhas",
    "buscarItinerario": "tracado",
    "buscarParadasPorItiComCoordenadas": "paradas",
    "buscarParadasPorLinha": "paradas",
    "buscarParadasPorLinhaComCoordenadas": "paradas",
    "buscarParadasProximas": "paradas",
    "retornaLinhasQueAtendemParada": "paradas",
}

_lock = threading.Lock()
_dias = {}
_sujo, _salvo = False, 0.0
fuso = lambda: None         # noqa: E731  (o Motor põe o da cidade)


def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        with _lock:
            _dias.clear()
            _dias.update({dia: {t: list(h) for t, h in tipos.items() if len(h) == 24}
                          for dia, tipos in d.items()})
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("consultas.json inválido: %s", e)


def salvar(force=False):
    global _sujo, _salvo
    with _lock:
        if not _sujo or (not force and time.time() - _salvo < SALVAR_S):
            return
        for dia in sorted(_dias)[:-GUARDAR_DIAS]:
            del _dias[dia]
        texto = json.dumps(_dias, separators=(",", ":"))
        _sujo, _salvo = False, time.time()
    store._gravar(ARQ, texto)


def _agora():
    return datetime.fromtimestamp(time.time(), fuso())


def contar(tipo):
    global _sujo
    dt = _agora()
    with _lock:
        horas = _dias.setdefault(dt.date().isoformat(), {}).setdefault(tipo, [0] * 24)
        horas[dt.hour] += 1
        _sujo = True


def da_cidade(caminho):
    partes = [x for x in caminho.split("/") if x and x != "V3"]
    contar(TIPOS.get(partes[0], "outras") if partes else "outras")


def dias_olhados(hora):
    """Dias em que o App consultou a cidade naquela hora."""
    with _lock:
        return [d for d, tipos in _dias.items()
                if sum(tipos[t][hora] for t in ("posicao", "previsao") if t in tipos) >= OLHOU_MIN]


def tela():
    """Os últimos 7 dias, do mais novo ao mais velho; o dia de hoje ainda está incompleto."""
    with _lock:
        dias = [(d, {t: list(h) for t, h in _dias[d].items()}) for d in sorted(_dias, reverse=True)[:7]]
    saida = []
    for d, tipos in dias:
        cidade = {t: h for t, h in tipos.items() if t not in FORA}
        saida.append({"dia": d, "total": sum(map(sum, cidade.values())),
                      "tipos": {t: sum(h) for t, h in tipos.items()},
                      "horas": [sum(h[i] for h in cidade.values()) for i in range(24)]})
    return {"ok": True, "hoje": _agora().date().isoformat(), "dias": saida}

"""Diário das viagens: o que o app previu e o que aconteceu (`/data/diario.json`).

Serve para conferir se uma mudança melhorou mesmo os avisos. A viagem em andamento
fica em `rastreio["diario"]`, que é gravado junto com as viagens; ao terminar, vem
para cá. Horários em timestamp; nenhuma posição da pessoa é guardada.
"""

import json
import logging
import os
import tempfile
import threading
import time

from app.base import geo

log = logging.getLogger("bus_tracker.diario")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ = os.path.join(DIR_DADOS, "diario.json")
GUARDAR = 60              # viagens
MAX_ITENS = 60            # previsões por ônibus e avisos por viagem
MUDOU_S = 60              # previsão que mudou menos que isso não vira registro novo

_lock = threading.Lock()
_viagens = []


def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            dados = json.load(f)
        with _lock:
            _viagens[:] = [v for v in dados if isinstance(v, dict)][-GUARDAR:]
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("diario.json inválido (%s); recomeçando", e)


def _salvar():
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=DIR_DADOS, prefix=".diario-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(_viagens, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, ARQ)
    except Exception as e:
        log.warning("não salvei diario.json: %s", e)


def limpar():
    with _lock:
        _viagens.clear()


def listar():
    """Viagens terminadas, da mais nova para a mais antiga."""
    with _lock:
        return [dict(v) for v in reversed(_viagens)]


def nova(pessoa, trajeto_id, destino):
    return {"inicio": time.time(), "pessoa": pessoa, "trajeto": str(trajeto_id),
            "destino": destino, "onibus": [], "avisos": [], "sem_sinal": [],
            "embarque": None, "fim": None, "resultado": ""}


def no_ponto(d, ponto, ts):
    """Guarda quando a pessoa chegou ao ponto; outro ponto recomeça a conta."""
    ant = d.get("no_ponto")
    if ts and (not ant or ant[1] != ponto or ts < ant[0]):
        d["no_ponto"] = [ts, ponto]


def _limitar(lista):
    if len(lista) > MAX_ITENS:
        del lista[1]          # a primeira conta: é a que fez a pessoa sair


def onibus(d, bus_id, linha, ponto=None):
    """Registro do ônibus na viagem; cria se é a primeira vez dele."""
    b = next((x for x in d["onibus"] if x["id"] == bus_id), None)
    if not b:
        b = {"id": bus_id, "linha": linha, "ponto": ponto, "previsoes": [], "passou": None}
        d["onibus"].append(b)
    elif ponto and b["ponto"] != ponto:
        b.update(ponto=ponto, previsoes=[], passou=None)      # outro ponto, outra previsão
    return b


def previsao(b, passa_ts, fonte):
    ult = b["previsoes"][-1] if b["previsoes"] else None
    if not ult or abs(ult[1] - passa_ts) >= MUDOU_S:
        b["previsoes"].append([time.time(), passa_ts, fonte or ""])
        _limitar(b["previsoes"])


def aviso(d, texto, tocou):
    d["avisos"].append([time.time(), bool(tocou), texto])
    _limitar(d["avisos"])


def sinal(d, desde):
    """`desde` = quando a posição do ônibus parou de mudar; None = está normal."""
    ult = d["sem_sinal"][-1] if d["sem_sinal"] else None
    if desde is None:
        if ult and ult[1] is None:
            ult[1] = time.time()
    elif not ult or ult[1] is not None:
        d["sem_sinal"].append([desde, None])
        _limitar(d["sem_sinal"])


def passagem(trilha, rota, s_ponto):
    """(depois de, antes de): entre quando o ônibus passou no ponto, ou None.

    Com a posição congelada o intervalo fica largo, em vez de dar uma hora errada.
    """
    achou = desde = ref = None
    for ts, lat, lon in trilha:
        if ref is None or geo.haversine(ref, (lat, lon)) > 20:
            if ref is not None and rota.projetar(ref)[0] < s_ponto <= rota.projetar((lat, lon))[0]:
                achou = [desde, ts]
            ref, desde = (lat, lon), ts
    return achou


def desceu(trajeto_id):
    """A pessoa tocou em "Já desci" depois do fim da viagem: anota a hora real."""
    with _lock:
        v = next((v for v in reversed(_viagens) if v.get("trajeto") == str(trajeto_id)), None)
        if v and not v.get("desceu") and time.time() - (v.get("fim") or 0) < 1800:
            v["desceu"] = time.time()
            _salvar()


def reabrir(d):
    """A viagem encerrada sem querer continua: sai do diário até terminar de novo."""
    with _lock:
        _viagens[:] = [v for v in _viagens
                       if (v.get("inicio"), v.get("trajeto")) != (d["inicio"], d["trajeto"])]
        _salvar()


def fechar(d, resultado):
    sinal(d, None)
    d.update(fim=time.time(), resultado=resultado)
    with _lock:
        _viagens.append(d)
        del _viagens[:-GUARDAR]
        _salvar()

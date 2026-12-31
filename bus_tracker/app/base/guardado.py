"""O que a cidade quase nunca muda, guardado em disco: linhas, traçados, paradas e caminhadas.

Cada item é um arquivo pequeno, escrito só quando muda. Se a consulta falha ou volta vazia,
vale o que já estava guardado, e a próxima tentativa espera alguns minutos.

Persistência: `<DIR_DADOS>/guardado/<grupo>/<chave>.json`.
"""

import hashlib
import json
import logging
import os
import threading
import time

from app.base import store

log = logging.getLogger("bus_tracker.guardado")

DIR = os.path.join(os.environ.get("DIR_DADOS", "/data"), "guardado")
DIA_S = 24 * 3600
TENTAR_S = 300          # depois de uma falha ou resposta vazia
MAX_ARQS = {"caminhada": 2000, "endereco": 300, "perto": 500}
MAX_PADRAO = 3000

_lock = threading.Lock()
_mem = {}               # (grupo, chave) -> {"ts", "v", "tentar"}
_escritos = {}          # grupo -> gravações desde a última limpeza
_desde = 0.0            # o que é mais velho que isso deve ser conferido de novo


def limpar():
    """Esquece só a memória; o disco continua."""
    with _lock:
        _mem.clear()


def _arq(grupo, chave):
    return os.path.join(DIR, grupo, hashlib.sha1(chave.encode()).hexdigest()[:20] + ".json")


def _ler(grupo, chave):
    try:
        with open(_arq(grupo, chave), encoding="utf-8") as f:
            d = json.load(f)
        if d["k"] == chave:
            return {"ts": float(d["ts"]), "v": d["v"], "tentar": 0}
    except FileNotFoundError:
        pass
    except Exception as e:
        log.debug("guardado %s/%s: %s", grupo, chave, e)
    return None


def _podar(grupo):
    pasta, maximo = os.path.join(DIR, grupo), MAX_ARQS.get(grupo, MAX_PADRAO)
    try:
        arqs = sorted((e.stat().st_mtime, e.path) for e in os.scandir(pasta))
        for _, caminho in arqs[:max(0, len(arqs) - maximo)]:
            os.remove(caminho)
    except OSError as e:
        log.debug("limpeza de %s: %s", grupo, e)


def por(grupo, chave, valor):
    chave, agora = str(chave), time.time()
    with _lock:
        if len(_mem) > 5000:
            _mem.clear()
        _mem[grupo, chave] = {"ts": agora, "v": valor, "tentar": 0}
        _escritos[grupo] = _escritos.get(grupo, 0) + 1
        limpeza = _escritos[grupo] % 100 == 1
    arq = _arq(grupo, chave)
    try:
        os.makedirs(os.path.dirname(arq), exist_ok=True)
    except OSError as e:
        log.debug("pasta de %s: %s", grupo, e)
        return
    store._gravar(arq, json.dumps({"k": chave, "ts": agora, "v": valor}, ensure_ascii=False,
                                  separators=(",", ":")))
    if limpeza:
        _podar(grupo)


def pegar(grupo, chave):
    """(valor, quando foi guardado) ou (None, 0)."""
    chave = str(chave)
    with _lock:
        c = _mem.get((grupo, chave))
    if c is None:
        c = _ler(grupo, chave)
        if c:
            with _lock:
                c = _mem.setdefault((grupo, chave), c)
    return (c["v"], c["ts"]) if c else (None, 0)


def lembrar(grupo, chave, ttl, buscar):
    """O valor guardado, se tem menos que `ttl` segundos; senão, o de `buscar()`.

    Só levanta o erro de `buscar` quando não há nada guardado.
    """
    chave = str(chave)
    velho, ts = pegar(grupo, chave)
    agora = time.time()
    with _lock:
        c = _mem.get((grupo, chave))
        if c and (agora < c["tentar"] or (agora - ts < ttl and ts >= _desde)):
            return c["v"]
    try:
        novo = buscar()
    except Exception as e:
        if not velho:
            raise
        log.debug("uso o guardado de %s/%s: %s", grupo, chave, e)
        novo = None
    if novo:
        por(grupo, chave, novo)
        return novo
    valor = velho or novo
    with _lock:
        _mem[grupo, chave] = {"ts": ts, "v": valor, "tentar": agora + TENTAR_S}
    return valor


def renovar():
    """Confere tudo de novo na próxima vez que for usado, sem apagar o que há."""
    global _desde
    with _lock:
        _desde = time.time()
        for c in _mem.values():
            c["tentar"] = 0

"""Compara o que o app prevê com o que acontece, para medir o erro e treinar os modelos.

De tempos em tempos, para cada ônibus na rua, anota quanto a conta atual acha que ele leva
até alguns pontos adiante. Quando ele passa lá, grava a hora real ao lado. A previsão é
sempre anotada antes do resultado: por isso o erro medido aqui é honesto, também para os
modelos, que são anotados junto sem mudar nada na tela.

Persistência: `<DIR_DADOS>/previsoes.jsonl`, uma comparação por linha.
"""

import json
import logging
import math
import os
import statistics
import threading
import time
from collections import deque

from app.base import clima
from app.memoria import saidas
from app.rede import acertos, modelos

log = logging.getLogger("bus_tracker.previsoes")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ = os.path.join(DIR_DADOS, "previsoes.jsonl")

ARQ_FORA = os.path.join(DIR_DADOS, "previsoes_fora.jsonl")     # importadas: só para o treino

ALVOS_M = (1000, 2500, 5000, 8000)
A_CADA_S = 180          # anota de novo no mesmo ônibus
INICIO_M = 300          # antes disso está no terminal
FIM_M = 150
PARADO_M = 20
RECUO_M = 150
SUMIU_S = 300
VEL_MAX_MS = 25.0
SALTO_M = 750           # voltou de um congelamento já longe: a hora em que passou é incerta
CONGELOU_S = 180
RITMO_S = 900
RITMO_MIN_M = 500
VIZINHO_S = 3600
GUARDAR_S = 90 * 24 * 3600
CHUVA_X = round(math.log1p(clima.CHUVA_MIN), 4)
MAX_ARQ = 60000         # comparações no disco
NOTAS_S = 30 * 24 * 3600

_lock = threading.RLock()
_bus = {}               # veículo -> estado da viagem em andamento
_notas = []             # [(ts, viagem, chave, real_s, base_s, arvore_s, rede_s, dist_m)]
_recentes = {}          # chave -> [(ts, veículo, log(real/base))]
_abrir = deque(maxlen=300)      # as últimas comparações inteiras, para a tela da rede
_vistos = {"daqui": acertos.Vistos(), "de_fora": acertos.Vistos()}
_fora = {"n": 0, "viagens": set(), "dias": set()}
_total = {"n": 0, "desde": None, "viagens": set(), "dias": set()}
_chuva = {"daqui": set(), "de_fora": set()}      # (dia, viagem) com chuva


def limpar():
    with _lock:
        _bus.clear()
        _abrir.clear()
        _vistos.update(daqui=acertos.Vistos(), de_fora=acertos.Vistos())
        _recentes.clear()
        _notas.clear()
        _total.update(n=0, desde=None, viagens=set(), dias=set())
        _fora.update(n=0, viagens=set(), dias=set())
        _chuva.update(daqui=set(), de_fora=set())


def _contar(a):
    _total["n"] += 1
    _total["desde"] = min(_total["desde"] or a["ts"], a["ts"])
    _total["viagens"].add(a["v"])
    _total["dias"].add(a["d"])
    x = converter(a.get("x") or [])
    if choveu(x):
        _chuva["daqui"].add((a["d"], a["v"]))
    if len(x) == len(modelos.ENTRADAS):
        _vistos["daqui"].contar(a["k"], a["m"], x)
        _abrir.append({**a, "x": x})
    _notas.append((a["ts"], a["v"], a["k"], a["r"], a["b"], a.get("a"), a.get("n"), a["m"]))


def carregar():
    limite, linhas, total = time.time() - GUARDAR_S, [], 0
    try:
        with open(ARQ, encoding="utf-8") as f:
            for linha in f:
                total += 1
                try:
                    a = json.loads(linha)
                    if a["ts"] > limite:
                        linhas.append((linha if linha.endswith("\n") else linha + "\n",
                                       {k: a.get(k) for k in "ts v k r b a n m d x".split()}))
                except (ValueError, KeyError, TypeError):
                    continue            # linha cortada por queda de energia
    except FileNotFoundError:
        return
    except Exception as e:
        log.warning("não li previsoes.jsonl: %s", e)
        return
    linhas = linhas[-MAX_ARQ:]
    with _lock:
        limpar()
        for _, a in linhas:
            _contar(a)
        _podar(time.time())
    if len(linhas) < total:
        try:
            with open(ARQ + ".novo", "w", encoding="utf-8") as f:
                f.writelines(x for x, _ in linhas)
            os.replace(ARQ + ".novo", ARQ)
        except Exception as e:
            log.warning("não limpei previsoes.jsonl: %s", e)


def _gravar(amostras):
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        with open(ARQ, "a", encoding="utf-8") as f:
            f.writelines(json.dumps(a, separators=(",", ":")) + "\n" for a in amostras)
    except Exception as e:
        log.warning("não gravei as previsões: %s", e)


def _podar(agora):
    if _notas and _notas[0][0] < agora - NOTAS_S - 86400:
        _notas[:] = [x for x in _notas if x[0] >= agora - NOTAS_S]


def notas():
    with _lock:
        return list(_notas)


def para_a_tela():
    """O que a tela da rede mostra além de `notas`: as últimas, inteiras, e o que o app já viu."""
    with _lock:
        return {"ultimas": list(_abrir), "vistos": acertos.juntar(*_vistos.values())}


def achar(ts, v, m):
    """Uma comparação antiga, inteira. Lê o disco: só quando a pessoa abre uma."""
    for a in do_disco():
        if a["ts"] == ts and a["v"] == v and a["m"] == m:
            return {**a, "x": converter(a["x"])}
    return None


def chaves():
    with _lock:
        return {x[2] for x in _notas}


def resumo():
    """O que há para treinar, com as importadas; `de_fora` é a parte delas."""
    with _lock:
        return {"comparacoes": _total["n"] + _fora["n"], "desde": _total["desde"],
                "viagens": len(_total["viagens"]) + len(_fora["viagens"]),
                "dias": len(_total["dias"] | _fora["dias"]), "de_fora": _fora["n"],
                "dias_chuva": len({d for d, _ in _chuva["daqui"] | _chuva["de_fora"]}),
                "viagens_chuva": len({v for _, v in _chuva["daqui"] | _chuva["de_fora"]})}


def do_disco():
    """Todas as comparações deste app, uma a uma."""
    try:
        with open(ARQ, encoding="utf-8") as f:
            for linha in f:
                try:
                    a = json.loads(linha)
                    if a["ts"] and a["v"] and a["k"]:
                        yield a
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        return


def por_de_fora(amostras):
    """Entrega ao treino. Nunca entram em `notas`: aprovar modelo é só com o que se mediu aqui."""
    try:
        if amostras:
            with open(ARQ_FORA + ".novo", "w", encoding="utf-8") as f:
                f.writelines(json.dumps(a, separators=(",", ":")) + "\n" for a in amostras)
            os.replace(ARQ_FORA + ".novo", ARQ_FORA)
        elif os.path.exists(ARQ_FORA):
            os.remove(ARQ_FORA)
    except OSError as e:
        log.warning("não gravei as previsões importadas: %s", e)
        return
    with _lock:
        _fora.update(n=len(amostras), viagens={a["v"] for a in amostras}, dias={a["d"] for a in amostras})
        _chuva["de_fora"] = {(a["d"], a["v"]) for a in amostras if choveu(a["x"])}
        _vistos["de_fora"] = v = acertos.Vistos()
        for a in amostras:
            v.contar(a["k"], a["m"], converter(a["x"]))


# ------------------------------------------------------------ o que o modelo vê
def converter(x):
    """Até a 0.557 a chuva era sim ou não e não havia pista molhada (13 entradas)."""
    if len(x) != 13:
        return x
    return [*x[:11], round(math.log1p(clima.TIPICA["rainy"]), 4) if x[11] else 0.0, x[12], 0.0]


def choveu(x):
    x = converter(x or [])
    return len(x) == len(modelos.ENTRADAS) and max(x[i] for i in modelos.CLIMA) >= CHUVA_X


def _entrada(c, s0, s1, base, aprendido):
    dist = s1 - s0
    return [round(x, 4) for x in (
        math.sin(2 * math.pi * c["hora"] / 24), math.cos(2 * math.pi * c["hora"] / 24),
        float(c["tipo"] == 1), float(c["tipo"] == 2),
        min(dist, ALVOS_M[-1]) / 1000,
        math.log(max(base, 1) / (dist / 5.0)),              # 5 m/s: ônibus urbano médio
        s0 / c["comprimento"], s1 / c["comprimento"],
        min(c["vel"], 80) / 30, c["ritmo"], c["vizinho"], math.log1p(clima.no_caminho(c["ts"], base)),
        float(aprendido), math.log1p(clima.molhada(c["ts"])))]


def _corta(x):
    return max(-1.0, min(1.0, x))


def _contexto(v, vid, k, s, comprimento, ts, dt, base_fn, vel):
    ritmo = 0.0
    while len(v["hist"]) > 1 and ts - v["hist"][0][0] > RITMO_S:
        v["hist"].pop(0)
    t0, s_antes = v["hist"][0]
    if s - s_antes >= RITMO_MIN_M and ts > t0:
        ritmo = _corta(math.log((ts - t0) / max(1.0, base_fn(s_antes, s)[0])))
    outros = [x for t, o, x in _recentes.get(k, []) if o != vid and ts - t <= VIZINHO_S][-8:]
    return {"ts": ts, "hora": dt.hour + dt.minute / 60, "tipo": saidas.tipo_do_dia(dt), "vel": vel or 0.0,
            "comprimento": comprimento, "ritmo": ritmo,
            "vizinho": _corta(statistics.median(outros)) if outros else 0.0}


# --------------------------------------------------------------------- medir
def registrar(vid, k, s, comprimento, ts, dt, base_fn, vel=0.0, anotar=True):
    """Leitura do ônibus em `s` (m). `base_fn(s0, s1)` -> (segundos, aprendido?) da conta atual.

    Com `anotar` falso (dentro de um desvio) só marca onde ele está, sem prever nada."""
    with _lock:
        v = _bus.get(vid)
        if v and s - v["s"] < PARADO_M and s >= v["s"] - RECUO_M and v["k"] == k \
                and ts - v["visto"] <= SUMIU_S:
            v["visto"] = ts                     # parado ou posição repetida
            return
        if not v or v["k"] != k or ts - v["visto"] > SUMIU_S or s < v["s"] - RECUO_M \
                or (s - v["s"]) / max(1.0, ts - v["visto"]) > VEL_MAX_MS:
            _bus[vid] = v = {"k": k, "id": f"{vid}|{int(ts)}", "s": s, "ts": ts, "visto": ts,
                             "hist": [(ts, s)], "anotou": 0, "abertas": [], "ctx": None}
        else:
            _fechar(vid, v, s, ts)
            v.update(s=s, ts=ts, visto=ts)
            v["hist"].append((ts, s))
        if s < INICIO_M:
            v["hist"] = [(ts, s)]               # tempo no terminal não é ritmo
            v["ctx"] = None
            return
        v["ctx"] = _contexto(v, vid, k, s, comprimento, ts, dt, base_fn, vel)
        if not anotar or ts - v["anotou"] < A_CADA_S:
            return
        for m in ALVOS_M:
            s1 = s + m
            if s1 > comprimento - FIM_M:
                break
            base, aprendido = base_fn(s, s1)
            if base <= 0:
                continue
            x = _entrada(v["ctx"], s, s1, base, aprendido)
            p = modelos.prever(k, x)
            v["abertas"].append({"ts": round(ts), "v": v["id"], "k": k, "m": m, "s1": s1,
                                 "d": dt.date().isoformat(), "b": round(base, 1), "x": x, "w": clima.instante(ts),
                                 "a": p and round(base * p["arvore"], 1),
                                 "n": p and round(base * p["rede"], 1)})
            v["anotou"] = ts


def _fechar(vid, v, s, ts):
    passou = [a for a in v["abertas"] if a["s1"] <= s]
    if not passou:
        return
    v["abertas"] = [a for a in v["abertas"] if a["s1"] > s]
    if v["visto"] - v["ts"] > CONGELOU_S and s - v["s"] > SALTO_M:
        return
    prontas = []
    for a in passou:
        t = v["visto"] + (ts - v["visto"]) * (a["s1"] - v["s"]) / (s - v["s"])
        real = t - a["ts"]
        if real <= 0:
            continue
        a = {**{c: x for c, x in a.items() if c != "s1"}, "r": round(real, 1)}
        prontas.append(a)
        _contar(a)
        _recentes.setdefault(v["k"], []).append((ts, vid, math.log(real / a["b"])))
        del _recentes[v["k"]][:-40]
    _podar(ts)
    _gravar(prontas)


def corrigir(vid, s, s1, base, aprendido):
    """Segundos até `s1` pelo modelo aprovado, ou `base` se não há um em uso."""
    if not modelos.usos() or s1 - s < ALVOS_M[0] / 2:
        return base
    with _lock:
        v = _bus.get(vid)
        if not v or not v["ctx"] or abs(v["s"] - s) > RECUO_M:
            return base
        k, x = v["k"], _entrada(v["ctx"], s, s1, base, aprendido)
    uso = modelos.em_uso(k)
    if not uso:
        return base                     # a linha ainda não aprovou nenhum
    p = modelos.prever(k, x)
    return base * p[uso] if p else base

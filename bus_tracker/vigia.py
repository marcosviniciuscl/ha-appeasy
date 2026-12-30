"""Percebe quando a previsão de uma linha está aprendida e quando volta a errar (CUSUM).

Cada viagem de ônibus terminada vira um número `e`: a média, em minutos, do quanto a previsão
em uso errou nela. A linha tem dois estados:

- aprendendo: junta viagens. Com DIAS dias e VIAGENS viagens, guarda a média (mu) e o desvio
  padrão (sigma) de `e` e passa a estável;
- estável: a cada viagem, S = max(0, S + min(e, mu + 3 sigma) - mu - 0,5 sigma). Uma viagem ruim
  quase não mexe; várias seguidas somam. Com S > LIMITE sigma, alarme: volta a aprender.

Por enquanto só observa. `sugere` diz a leitura que usaria (30, 60 ou 90 s), e nada no app a
obedece: ligar depende do dono.

Persistência: `<DIR_DADOS>/vigia.json`.
"""

import json
import logging
import math
import os
import threading
from datetime import datetime

import modelos
import store

log = logging.getLogger("bus_tracker.vigia")

ARQ = os.path.join(os.environ.get("DIR_DADOS", "/data"), "vigia.json")

DIAS, VIAGENS = modelos.DIAS_USO, modelos.VIAGENS_USO
FOLGA, LIMITE, TETO = 0.5, 8.0, 3.0     # em sigmas; com 5, o acaso dava alarme a cada ~300 viagens
SIGMA_MIN = 0.1                         # minutos
TERMINOU_S = 3600                       # sem previsão nova há isso: a viagem acabou
CALMA_S = 7 * 86400                     # estável há isso: poderia ler mais devagar ainda
A_CADA_S = 300

_lock = threading.RLock()
_linhas = {}            # linha -> estado, no formato de `_nova`
_ate = 0.0              # fim da última viagem contada
_vez = 0.0


def limpar():
    global _ate, _vez
    with _lock:
        _linhas.clear()
        _ate = _vez = 0.0


def _nova(ts, modelo=None):
    return {"fase": "aprendendo", "desde": ts, "modelo": modelo, "n": 0, "dias": [], "soma": 0.0, "quad": 0.0,
            "mu": None, "sigma": None, "S": 0.0, "alarmes": []}


def carregar():
    global _ate
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        with _lock:
            _linhas.clear()
            _linhas.update({s: {**_nova(0), **x} for s, x in d["linhas"].items()})
            _ate = float(d["ate"])
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("vigia.json inválido (%s); recomeçando", e)
        limpar()


def _viagens(notas, agora):
    """[(fim, linha, [notas])] das viagens terminadas e ainda não contadas, em ordem."""
    grupos = {}
    for x in notas:
        grupos.setdefault((x[1], x[2]), []).append(x)
    feitas = ((max(x[0] for x in xs), k[1], xs) for k, xs in grupos.items())
    return sorted((f, modelos.linha(k), xs) for f, k, xs in feitas if _ate < f <= agora - TERMINOU_S)


def _erro(xs, modelo):
    """Minutos de erro médio da viagem, com o modelo em uso ou, sem ele, a conta atual."""
    coluna = {"arvore": 5, "rede": 6}.get(modelo, 4)
    return sum(abs((x[coluna] if x[coluna] is not None else x[4]) - x[3]) for x in xs) / len(xs) / 60


def _contar(s, d, fim, e, dia):
    """Soma uma viagem ao estado da linha; devolve o recado, se ele mudou."""
    if d["fase"] == "aprendendo":
        d["n"] += 1
        d["soma"] += e
        d["quad"] += e * e
        if dia not in d["dias"]:
            d["dias"].append(dia)
        if d["n"] < VIAGENS or len(d["dias"]) < DIAS:
            return None
        mu = d["soma"] / d["n"]
        sigma = max(SIGMA_MIN, math.sqrt(max(0.0, (d["quad"] - d["n"] * mu * mu) / (d["n"] - 1))))
        d.update(fase="estavel", desde=fim, mu=mu, sigma=sigma, S=0.0)
        return f"linha {{}}: previsão aprendida, erra {mu:.1f} min em média", "info"
    d["n"] += 1
    d["S"] = max(0.0, d["S"] + min(e, d["mu"] + TETO * d["sigma"]) - d["mu"] - FOLGA * d["sigma"])
    if d["S"] <= LIMITE * d["sigma"]:
        return None
    mu, alarmes = d["mu"], (d["alarmes"] + [fim])[-10:]
    d.update({**_nova(fim, d["modelo"]), "alarmes": alarmes})
    return f"linha {{}}: a previsão passou a errar mais que os {mu:.1f} min de costume; medindo de novo", "warning"


def atualizar(notas_fn, agora, tz):
    """Conta as viagens terminadas desde a última vez. Devolve [(linha, texto, nível)]."""
    global _ate, _vez
    with _lock:
        if 0 <= agora - _vez < A_CADA_S:
            return []
        _vez = agora
        recados = []
        novas = _viagens(notas_fn(), agora)
        for fim, s, xs in novas:
            uso = modelos.usos().get(s)
            d = _linhas.setdefault(s, _nova(fim, uso))
            if d["modelo"] != uso:          # outro modelo erra diferente: a régua antiga não serve
                d.update({**_nova(fim, uso), "alarmes": d["alarmes"]})
            r = _contar(s, d, fim, _erro(xs, uso), datetime.fromtimestamp(fim, tz).date().isoformat())
            if r:
                recados.append((s, *r))
            _ate = fim
        if novas:
            store._gravar(ARQ, json.dumps({"ate": _ate, "linhas": _linhas}, separators=(",", ":")))
        return recados


def tela(s, agora):
    """O estado de uma linha para a tela."""
    with _lock:
        d = _linhas.get(s) or _nova(agora)
        estavel = d["fase"] == "estavel"
        sugere = 30 if not estavel else 60 if agora - d["desde"] < CALMA_S else 90
        return {"fase": d["fase"], "desde": round(d["desde"]), "viagens": d["n"], "dias": len(d["dias"]),
                "alvo": {"viagens": VIAGENS, "dias": DIAS}, "sugere": sugere,
                "mu": round(d["mu"], 1) if estavel else None,
                "nivel": round(d["S"] / (LIMITE * d["sigma"]), 2) if estavel else None,
                "alarme": round(d["alarmes"][-1]) if d["alarmes"] else None}

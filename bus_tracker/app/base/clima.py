"""Chuva, nuvens, temperatura e vento, hora a hora, da entidade de clima do Home Assistant.

É previsão, não medição: vale para a casa, e uma pancada noutro bairro pode não aparecer.
Guarda as horas que já passaram (a pista continua molhada) com o último valor previsto
para elas. Nada aqui consulta a cidade.

Persistência: `<DIR_DADOS>/clima.json`, para a chuva de há pouco sobreviver a um reinício.
"""

import json
import logging
import math
import os
import threading
from datetime import datetime

from app.base import ha

log = logging.getLogger("bus_tracker.clima")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ = os.path.join(DIR_DADOS, "clima.json")

LER_A_CADA_S = 1800
TENTAR_DE_NOVO_S = 300
GUARDAR_H = 3                # horas passadas
VALE_S = 6 * 3600            # sem leitura nova há mais que isso, não sabemos o tempo
CHUVA_MIN = 0.1              # mm/h: o menor passo da previsão do met.no
TIPICA = {"rainy": 0.3, "lightning-rainy": 1.0, "pouring": 4.0}      # mm/h, quando só há o estado
POR_HORA = 2                 # bit de supported_features: a entidade tem previsão por hora
MM = {"in": 25.4, "in/h": 25.4, "cm": 10.0}

_lock = threading.RLock()
_horas = {}                  # hora cheia (ts // 3600) -> [mm, nuvens %, temperatura, vento]
_leitura = {"ts": 0, "entidade": "", "nome": "", "estado": "", "por_hora": False}
_tentar = 0


def limpar():
    global _tentar
    with _lock:
        _horas.clear()
        _leitura.update(ts=0, entidade="", nome="", estado="", por_hora=False)
        _tentar = 0


def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        horas = {int(h): [_num(x) for x in v][:4] for h, v in d["horas"].items() if len(v) >= 4}
        with _lock:
            _horas.clear()
            _horas.update(horas)
            _leitura.update({c: d["leitura"][c] for c in _leitura if c in d["leitura"]})
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("clima.json inválido: %s", e)


def _salvar():
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        with open(ARQ + ".novo", "w", encoding="utf-8") as f:
            json.dump({"horas": _horas, "leitura": _leitura}, f)
        os.replace(ARQ + ".novo", ARQ)
    except Exception as e:
        log.warning("não salvei o clima: %s", e)


def _num(x):
    try:
        x = float(x)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------- ler
def atualizar(agora, escolhida=""):
    """Lê a previsão por hora a cada 30 min. Falha não apaga o que já se sabia."""
    global _tentar
    if agora < _tentar and (not escolhida or escolhida == _leitura["entidade"]):
        return
    _tentar = agora + TENTAR_DE_NOVO_S
    try:
        climas = {e["entity_id"]: e for e in ha.estados() if e.get("entity_id", "").startswith("weather.")}
        e = climas.get(escolhida) or next(iter(climas.values()), None)
        if not e or e.get("state") in (None, "unavailable", "unknown"):
            return
        at = e.get("attributes") or {}
        tem = int(at.get("supported_features") or 0) & POR_HORA
        horas = _por_hora(e["entity_id"], MM.get(at.get("precipitation_unit"), 1.0)) if tem else {}
        if tem and not horas:
            return                              # falhou agora: vale a previsão que já se tinha
    except Exception as erro:
        log.debug("clima: %s", erro)
        return
    h = int(agora // 3600)
    with _lock:
        if e["entity_id"] != _leitura["entidade"]:
            _horas.clear()
        for velha in [x for x in _horas if x < h - GUARDAR_H or x > h]:
            del _horas[velha]
        if horas:
            _horas.update({x: v for x, v in horas.items() if x >= h})
        if h not in horas:                      # só há o estado de agora: vale também para a próxima hora
            _horas[h] = _horas[h + 1] = horas.get(h + 1) or [TIPICA.get(e["state"], 0.0), _num(at.get("cloud_coverage")),
                         _num(at.get("temperature")), _num(at.get("wind_speed"))]
        _leitura.update(ts=round(agora), entidade=e["entity_id"], estado=e["state"], por_hora=bool(horas),
                        nome=str(at.get("friendly_name") or e["entity_id"]))
        _salvar()
    _tentar = agora + LER_A_CADA_S


def _por_hora(entidade, fator):
    horas = {}
    for p in ha.previsao_por_hora(entidade):
        try:
            quando = datetime.fromisoformat(str(p["datetime"]).replace("Z", "+00:00"))
            mm = _num(p.get("precipitation"))
            if mm is None:
                mm = TIPICA.get(p.get("condition"), 0.0) / fator
            horas[int(quando.timestamp() // 3600)] = [max(0.0, mm * fator), _num(p.get("cloud_coverage")),
                                                      _num(p.get("temperature")), _num(p.get("wind_speed"))]
        except (KeyError, ValueError, TypeError):
            continue
    return horas


# ---------------------------------------------------------------------- usar
def _soma(t0, t1):
    """mm de chuva entre dois instantes; a de cada hora cai por igual dentro dela."""
    total = 0.0
    for h in range(int(t0 // 3600), int(t1 // 3600) + 1):
        mm = (_horas.get(h) or [0.0])[0] or 0.0
        total += mm * max(0.0, min(t1, (h + 1) * 3600) - max(t0, h * 3600)) / 3600
    return total


def _sabe(ts):
    return abs(ts - _leitura["ts"]) <= VALE_S


def no_caminho(ts, segundos):
    """Chuva média (mm/h) de agora até o ônibus chegar, daqui a `segundos`."""
    with _lock:
        s = max(60.0, segundos)
        return _soma(ts, ts + s) * 3600 / s if _sabe(ts) else 0.0


def molhada(ts):
    """Chuva da última hora mais metade da hora anterior, em mm: a pista molhada."""
    with _lock:
        return _soma(ts - 3600, ts) + 0.5 * _soma(ts - 7200, ts - 3600) if _sabe(ts) else 0.0


def instante(ts):
    """[mm/h, nuvens %, temperatura, vento] da hora, ou None. Só para gravar."""
    with _lock:
        v = _horas.get(int(ts // 3600)) if _sabe(ts) else None
        return v and [None if x is None else round(x, 1) for x in v]


def tela(agora):
    with _lock:
        if not _leitura["ts"]:
            return {"entidade": "", "nome": "", "agora": None}
        return {**_leitura, "agora": instante(agora), "molhada": round(molhada(agora), 1),
                "horas": [[h * 3600, *_horas[h]] for h in sorted(_horas) if 0 <= h - agora // 3600 < 12]}

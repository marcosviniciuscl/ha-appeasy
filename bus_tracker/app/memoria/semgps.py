"""Ônibus que a cidade não mostrou no mapa, mas em que alguém disse que estava.

Cada passagem guarda linha, ponto e hora, nunca o caminho do GPS. Serve para duas coisas: o dia
deixa de contar como "não passou" em `chance`, e o ponto ganha um "talvez passe", à parte do que
foi visto pelo GPS dos ônibus. Nenhum aviso sai daqui, e nada consulta a cidade.
"""

import json
import logging
import os
import statistics
import threading
import time
from datetime import datetime, timedelta

from app.base import geo, store
from app.base.siumobile import norm_sigla
from app.memoria import chance, cidade, saidas

log = logging.getLogger("bus_tracker.semgps")

ARQ = os.path.join(os.environ.get("DIR_DADOS", "/data"), "semgps.json")
DIA = 86400
PERGUNTA_S = 12 * 3600    # depois disso ninguém lembra
MESMO_PONTO_M = 80
PONTO_M = 300             # da pessoa até uma parada da linha
NO_PONTO_M = 100
MPM = 300                 # metros por minuto (18 km/h), a média usada sem tempo aprendido
CURVAS = 1.2              # rua sobre linha reta
VISTO_MIN = 20            # ônibus com GPS a menos que isto: era ele
CONFERE_S = 600

_lock = threading.RLock()
_d = {"cidade": None, "passagens": [], "perguntas": []}
_com_gps = {}             # (linha, itinerário, ts) -> (quando conferiu, um ônibus com GPS passou junto?)


# ------------------------------------------------------------------- disco
def limpar():
    with _lock:
        _d.update(cidade=None, passagens=[], perguntas=[])
        _com_gps.clear()


def _conferir_cidade():
    c = cidade._cidade()
    with _lock:
        if _d["cidade"] != c:
            limpar()
            _d["cidade"] = c


def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        with _lock:
            limpar()
            _d.update(cidade=d["cidade"], passagens=list(d["passagens"]), perguntas=list(d["perguntas"]))
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("semgps.json inválido (%s); recomeçando", e)
        limpar()


def _salvar():
    corte = time.time() - saidas.GUARDAR_DIAS * DIA
    with _lock:
        _d["passagens"] = [x for x in _d["passagens"] if x["ts"] > corte]
        _d["perguntas"] = [x for x in _d["perguntas"] if x["ts"] > time.time() - PERGUNTA_S]
        texto = json.dumps(_d, ensure_ascii=False, separators=(",", ":"))
    store._gravar(ARQ, texto)


def esquecer(pid):
    """Apaga o que veio de uma pessoa."""
    with _lock:
        n = len(_d["passagens"]) + len(_d["perguntas"])
        for k in ("passagens", "perguntas"):
            _d[k] = [x for x in _d[k] if x["quem"] != str(pid)]
        if n == len(_d["passagens"]) + len(_d["perguntas"]):
            return
    _salvar()


# ----------------------------------------------------------------- a subida
def subida(fixes, desde, no_ponto, sigla, cod_it, rota, paradas):
    """Onde e quando a pessoa teria subido nesta linha, ou None.

    A hora fica entre a última posição no ponto (`de`) e a primeira longe dele (`ate`): desconta da
    segunda o tempo que o ônibus leva até lá. `no_ponto` é onde ela esperava, se o app sabe; sem
    isso, vale a posição de `desde`, a última antes de andar.
    """
    aqui = no_ponto and (no_ponto["lat"], no_ponto["lon"])
    i = max((i for i, f in enumerate(fixes) if aqui and geo.haversine((f.lat, f.lon), aqui)
             <= NO_PONTO_M + min(f.acc or 0, 50)), default=None)
    if i is None:
        i = max((i for i, f in enumerate(fixes) if f.ts <= desde), default=None)
        if i is None:
            return None
        aqui = (fixes[i].lat, fixes[i].lon)
    if i + 1 >= len(fixes):
        return None
    a, b = fixes[i], fixes[i + 1]
    s_b, fora = rota.projetar((b.lat, b.lon))
    perto = [(geo.haversine(aqui, (p["lat"], p["lon"])), p) for p in paradas
             if p.get("lat") is not None and p.get("lon") is not None]
    # o mesmo lugar pode ter paradas dos dois sentidos: serve a que vem antes de onde ela apareceu
    perto = [(d, p, rota.projetar((p["lat"], p["lon"]))[0]) for d, p in perto if d <= PONTO_M]
    perto = [x for x in perto if x[2] < s_b]
    if not perto or fora > PONTO_M:
        return None
    _, p, s = min(perto, key=lambda x: x[0])
    anda = 60 * CURVAS * geo.haversine((p["lat"], p["lon"]), (b.lat, b.lon)) / MPM
    return {"l": norm_sigla(sigla), "it": cod_it, "s": round(s), "nome": p.get("nome") or "",
            "lat": p["lat"], "lon": p["lon"], "ts": round(min(b.ts, max(a.ts, b.ts - anda))),
            "de": round(a.ts), "ate": round(b.ts)}


def guardar(pid, passagem):
    """A pessoa confirmou que era ônibus."""
    _conferir_cidade()
    with _lock:
        x = {**passagem, "quem": str(pid)}
        # o mesmo ônibus contado duas vezes (a mesma pessoa de novo, ou duas juntas) é uma passagem só
        if any(y["l"] == x["l"] and y["quem"] == x["quem"] and abs(y["ts"] - x["ts"]) < 60 * chance.FOLGA_MIN
               for y in _d["passagens"]):
            return
        _d["passagens"].append(x)
    _salvar()


# ------------------------------------------------- pergunta depois da chegada
def perguntar(pid, linhas, de, ate):
    """`linhas`: {sigla: passagem} das que fazem o caminho que a pessoa fez."""
    _conferir_cidade()
    with _lock:
        _d["perguntas"] = [x for x in _d["perguntas"] if x["quem"] != str(pid)] + [
            {"id": f"{pid}-{round(ate)}", "quem": str(pid), "ts": round(ate), "de": round(de), "linhas": linhas}]
    _salvar()


def perguntas():
    with _lock:
        return [dict(x) for x in _d["perguntas"] if x["ts"] > time.time() - PERGUNTA_S]


def responder(pergunta, linha):
    """`linha` None: era outro transporte. Devolve a pergunta respondida, ou None se ela já saiu."""
    with _lock:
        x = next((x for x in _d["perguntas"] if x["id"] == pergunta), None)
        if not x or (linha is not None and linha not in x["linhas"]):
            return None
        _d["perguntas"].remove(x)
    if linha is None:
        _salvar()
    else:
        guardar(x["quem"], x["linhas"][linha])
        _salvar()
    return x


# ------------------------------------------------------------------- contas
def minutos(sigla, cod_it, s, tz):
    """[(dia, minuto)] em que um ônibus sem GPS deve ter passado em `s`, pela média de 18 km/h."""
    saida = []
    with _lock:
        xs = [x for x in _d["passagens"] if x["l"] == norm_sigla(sigla) and x["it"] == cod_it]
    for x in xs:
        dt = datetime.fromtimestamp(x["ts"] + 60 * (s - x["s"]) / MPM, tz)
        saida.append((dt.date().isoformat(), dt.hour * 60 + dt.minute))
    return saida


def _tinha_gps(x, tz):
    """A cidade mostrou um ônibus da linha ali na mesma hora? Então a passagem já está em `chance`."""
    k, agora = (x["l"], x["it"], x["ts"]), time.time()
    if k not in _com_gps or agora - _com_gps[k][0] > CONFERE_S:
        dt = datetime.fromtimestamp(x["ts"], tz)
        certas = chance.passagens(x["l"], [(x["it"], x["s"])], tz).get(dt.date().isoformat(), ([], []))[0]
        _com_gps[k] = (agora, any(abs(m - dt.hour * 60 - dt.minute) <= VISTO_MIN for m in certas))
    return _com_gps[k][1]


def talvez(lat, lon, agora, ate_min, siglas=None, ja=None):
    """O que talvez passe num ponto: [{linha, min, em_min, vezes, quem}], do mais cedo ao mais tarde.

    Junta as passagens a até 10 min uma da outra em dias do mesmo tipo (útil, sábado, domingo).
    `ja` são {linha: [minutos até passar]} do que se sabe por GPS: ali o talvez não acrescenta nada.
    """
    _conferir_cidade()
    ja = ja or {}
    with _lock:
        xs = [x for x in _d["passagens"] if (siglas is None or x["l"] in siglas)
              and geo.haversine((lat, lon), (x["lat"], x["lon"])) <= MESMO_PONTO_M]
    if not xs:
        return []
    xs, tz, saida = [x for x in xs if not _tinha_gps(x, agora.tzinfo)], agora.tzinfo, []
    base = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    for dia in (base, base + timedelta(days=1)):
        tipo = saidas.tipo_do_dia(dia.date())
        limite = dia.date() - timedelta(days=saidas.JANELA_DIAS if tipo == 0 else saidas.GUARDAR_DIAS)
        por_linha = {}
        for x in xs:
            dt = datetime.fromtimestamp(x["ts"], tz)
            if limite <= dt.date() < dia.date() and saidas.tipo_do_dia(dt.date()) == tipo:
                por_linha.setdefault(x["l"], []).append((dt.hour * 60 + dt.minute, dt.date(), x["quem"]))
        for sigla, ps in por_linha.items():
            while ps:
                junto = max(([q for q in ps if abs(q[0] - p[0]) <= chance.FOLGA_MIN] for p in ps), key=len)
                ps = [q for q in ps if q not in junto]
                m = round(statistics.median(q[0] for q in junto))
                em = (dia + timedelta(minutes=m) - agora).total_seconds() / 60
                if not -5 <= em <= ate_min or any(abs(em - e) <= chance.FOLGA_MIN for e in ja.get(sigla, [])):
                    continue
                saida.append({"linha": sigla, "min": m, "em_min": round(em), "quem": sorted({q[2] for q in junto}),
                              "vezes": len({q[1] for q in junto})})
    return sorted(saida, key=lambda x: x["em_min"])


def na_tela(motor, lat, lon, siglas=None, ja=None, ate_min=240):
    """`talvez` com os nomes das pessoas e da linha como a tela mostra."""
    agora = datetime.fromtimestamp(time.time(), motor.fuso())
    return [{**x, "linha": motor.sigla_exib(x["linha"]),
             "quem": [p["nome"] for p in map(motor._pessoa, x["quem"]) if p]}
            for x in talvez(lat, lon, agora, ate_min, siglas, ja)][:3]

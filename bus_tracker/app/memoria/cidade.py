"""Todas as linhas da cidade: por onde cada itinerário passa, também das linhas não acompanhadas.

A cidade não tem uma lista de itinerários: o código de cada um só aparece quando há previsão.
Por isso o App consulta as linhas aos poucos, uma de cada vez, e guarda o que viu. Depois de
conhecer uma linha, só confere uma vez por semana (pedido do dono). Serve para
saber que linha vai a um lugar mesmo quando nenhum ônibus dela está previsto.

Persistência: `<DIR_DADOS>/linhas_cidade.json`.
"""

import json
import logging
import os
import threading
import time
import unicodedata

from app.base import geo, siumobile as api, store
from app.base.siumobile import norm_sigla
from app.memoria import calcadas

log = logging.getLogger("bus_tracker.cidade")

ARQ = os.path.join(os.environ.get("DIR_DADOS", "/data"), "linhas_cidade.json")
REVER_S = 7 * 24 * 3600     # confere de novo a mesma linha
CONFERIR_S = 24 * 3600      # nas primeiras vezes, para achar também o outro sentido
CONFERIR_VEZES = 3
VAZIA_S = 2 * 3600          # sem previsão agora: tenta em outro horário
VAZIA_VEZES = 6             # depois disso, uma vez por dia
TRACADO_S = 7 * 24 * 3600
ESQUECER_S = 45 * 24 * 3600
SALVAR_S = 600
PAUSA_S, PAUSA_DEPOIS_S = 4, 60     # na primeira volta e depois dela
MADRUGADA = range(0, 5)             # sem ônibus, a consulta não acha nada

_lock = threading.RLock()
_acorda = threading.Event()
_its = {}           # cod_it -> {s: sigla, ts: visto, geo: ts, c: comprimento, r: "lat,lon;...", p: [[cod, nome, lat, lon, s]]}
_olhou = {}         # sigla -> [quando consultar de novo, vezes que achou, vezes vazia]
_frente = []        # siglas pedidas por uma busca
_chave = None
_sujo, _salvo = False, 0.0


def limpar():
    global _chave, _sujo, _salvo
    with _lock:
        _its.clear()
        _olhou.clear()
        _frente.clear()
        _chave, _sujo, _salvo = None, False, 0.0
    calcadas.limpar()


def _cidade():
    c = api.cidade_atual()
    return f"{c['base']}|{c['praca']}"


def _conferir_cidade():
    """Trocou de cidade: os códigos são outros."""
    global _chave
    with _lock:
        if _chave != _cidade():
            limpar()
            _chave = _cidade()


def carregar():
    global _chave
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        with _lock:
            limpar()
            _chave = d["cidade"]
            _its.update({int(k): v for k, v in d["its"].items() if v["ts"] > time.time() - ESQUECER_S})
            _olhou.update(d["olhou"])
            for c, x in _its.items():
                _anotar(c, x)
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("linhas_cidade.json inválido: %s", e)
        limpar()


def _anotar(cod_it, d):
    if d.get("p"):
        calcadas.anotar(d["s"], cod_it, _RotaGuardada(d["r"], d["c"]),
                        [{"cod": p[0], "nome": p[1], "lat": p[2], "lon": p[3]} for p in d["p"]])


def salvar(force=False):
    global _sujo, _salvo
    with _lock:
        if not _sujo or (not force and time.time() - _salvo < SALVAR_S):
            return
        texto = json.dumps({"cidade": _chave, "its": _its, "olhou": _olhou}, ensure_ascii=False,
                           separators=(",", ":"))
        _sujo, _salvo = False, time.time()
    store._gravar(ARQ, texto)


def ver(sigla, cod_it):
    """Um itinerário apareceu numa previsão."""
    global _sujo
    try:
        cod_it = int(cod_it)
    except (TypeError, ValueError):
        return
    if not cod_it or not sigla:
        return
    _conferir_cidade()
    with _lock:
        d = _its.setdefault(cod_it, {"s": norm_sigla(sigla), "geo": 0})
        d["ts"], _sujo = round(time.time()), True


# --------------------------------------------------------------- consultar aos poucos
def _tracar(cod_it):
    """Busca o traçado e as paradas de um itinerário."""
    global _sujo
    rota, paradas = api.rota_do_itinerario(cod_it), api.paradas_do_itinerario(cod_it)
    with _lock:
        d = _its.get(cod_it)
        if not d:
            return
        # sem resposta útil: tenta de novo amanhã, sem perder o que já havia
        d["geo"], _sujo = round(time.time() - (0 if rota and paradas else TRACADO_S - 86400)), True
    if rota and paradas:
        ps = sorted(([p["cod"], p["nome"], round(p["lat"], 6), round(p["lon"], 6),
                      round(rota.projetar((p["lat"], p["lon"]))[0])] for p in paradas), key=lambda p: p[4])
        with _lock:
            d.update(c=round(rota.comprimento), p=ps, r=";".join(f"{a:.5f},{b:.5f}" for a, b in rota.pts))
            _anotar(cod_it, d)


def passo():
    """Consulta uma coisa da cidade. Devolve a pausa até a próxima, em segundos."""
    global _sujo
    _conferir_cidade()
    agora = time.time()
    with _lock:
        sem = [c for c, d in _its.items() if agora - d["geo"] > TRACADO_S]
    if sem:
        _tracar(sem[0])
        return PAUSA_S / 2
    linhas = {norm_sigla(li["sgl"]): li["cod"] for li in api.buscar_linhas() if li.get("sgl")}
    with _lock:
        while _frente and _frente[0] not in linhas:
            _frente.pop(0)
        sigla = _frente.pop(0) if _frente else min(linhas, key=lambda s: _olhou.get(s, [0])[0], default=None)
        if sigla is None or (_olhou.get(sigla, [0])[0] > agora):
            return PAUSA_DEPOIS_S
    try:
        cods = api.itinerarios_da_linha(linhas[sigla], sigla)
    except Exception as e:          # uma linha com erro não pode travar a fila
        log.debug("linha %s: %s", sigla, e)
        cods = []
    for c in cods:
        ver(sigla, c)
    with _lock:
        _, achou, vazia = _olhou.get(sigla, (0, 0, 0))
        achou, vazia = (achou + 1, 0) if cods else (achou, vazia + 1)
        espera = (CONFERIR_S if achou < CONFERIR_VEZES else REVER_S) if cods else \
            VAZIA_S if vazia <= VAZIA_VEZES else CONFERIR_S
        _olhou[sigla], _sujo = [round(agora + espera), achou, vazia], True
        falta = any(s not in _olhou for s in linhas)
    return PAUSA_S if falta or _frente else PAUSA_DEPOIS_S


def laco(hora):
    while True:
        try:
            pausa = PAUSA_DEPOIS_S if not api.liberada() or (hora() in MADRUGADA and not _frente) else passo()
            salvar()
        except Exception as e:
            log.debug("linhas da cidade: %s", e)
            pausa = PAUSA_DEPOIS_S
        _acorda.wait(pausa)          # uma busca não espera a pausa longa
        _acorda.clear()


# ------------------------------------------------------------------------ usar
def _simples(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def linhas_com_nome(texto):
    """Siglas das linhas com o texto no nome ("UEFS"), que passam na frente da fila."""
    termos = _simples(texto).split()
    if not termos or len("".join(termos)) < 3:
        return []
    try:
        achadas = [str(li["sgl"]) for li in api.buscar_linhas() if li.get("sgl")
                   and all(t in _simples(li.get("nom")) for t in termos)]
    except Exception:
        return []
    with _lock:
        for s in map(norm_sigla, achadas):
            if s not in _olhou and s not in _frente:
                _frente.append(s)
                _acorda.set()
    return achadas


def sem_caminho():
    """Siglas das linhas da cidade sem nenhum itinerário guardado."""
    try:
        siglas = {norm_sigla(li["sgl"]) for li in api.buscar_linhas() if li.get("sgl")}
    except Exception:
        return set()
    _conferir_cidade()      # caminhos de outra cidade não valem
    with _lock:
        return siglas - {d["s"] for d in _its.values() if d.get("p")}


def priorizar(siglas):
    """Passa linhas para a frente da fila. As já consultadas esperam a vez delas, para não
    repetir a consulta de uma linha que está sem ônibus."""
    _conferir_cidade()
    agora = time.time()
    with _lock:
        novas = [s for s in siglas if s not in _frente and _olhou.get(s, [0])[0] <= agora]
        _frente.extend(novas)
    if novas:
        _acorda.set()


def acordar():
    """A cidade acabou de ser confirmada: começa já, sem esperar a pausa longa."""
    _acorda.set()


def andamento():
    """Quantas linhas já foram consultadas, para a tela dizer que ainda pode faltar alguma."""
    try:
        siglas = {norm_sigla(li["sgl"]) for li in api.buscar_linhas() if li.get("sgl")}
    except Exception:
        return {"vistas": 0, "total": 0}
    with _lock:
        return {"vistas": len(siglas & set(_olhou)), "total": len(siglas)}


def perto(lat, lon, raio):
    """Paradas em volta de um lugar. Pergunta à cidade só se ainda falta conhecer linhas
    ou se nada guardado fica ali."""
    aqui = [p for p in paradas() if geo.haversine((lat, lon), (p["lat"], p["lon"])) <= raio]
    n = andamento()
    if aqui and n["total"] and n["vistas"] >= n["total"]:
        return aqui
    try:
        return aqui + api.paradas_proximas(lat, lon, raio)
    except Exception:
        if not aqui:
            raise
        return aqui


def paradas():
    """Paradas de toda a cidade, sem repetir."""
    with _lock:
        return [{"cod": c, "nome": n, "lat": a, "lon": o} for c, n, a, o in
                {p[0]: tuple(p[:4]) for d in _its.values() for p in d.get("p", ())}.values()]


class _RotaGuardada:
    """`geo.Rota` montada só se alguém pedir o traçado: são centenas de itinerários."""

    def __init__(self, texto, comprimento):
        self._texto, self.comprimento, self._rota = texto, comprimento, None

    def __getattr__(self, nome):
        if nome.startswith("__"):
            raise AttributeError(nome)
        if self._rota is None:
            self._rota = geo.Rota([p.split(",") for p in self._texto.split(";")])
        return getattr(self._rota, nome)

    def __len__(self):
        return len(self.pts)


def linhas(destino_fn, cods=None, perto=None, raio=0):
    """Itinerários guardados, no formato de `pontos._linhas`: os de `cods` e os que têm parada
    a até `raio` de algum lugar de `perto`."""
    with _lock:
        guardados = [(c, dict(d)) for c, d in _its.items() if d.get("p")]
    grau = raio / 111000
    saida = []
    for c, d in guardados:
        if c not in (cods or ()) and not any(
                abs(p[2] - a) <= grau and geo.haversine((p[2], p[3]), (a, b)) <= raio
                for a, b in perto or () for p in d["p"]):
            continue
        ps = [{**p, "s": round(p["s"])} for p in calcadas.lista(d["s"], c) or ()] or [
            {"cod": p[0], "nome": p[1], "lat": p[2], "lon": p[3], "s": p[4]} for p in d["p"]]
        saida.append({"sigla": d["s"], "cod_it": c, "rota": _RotaGuardada(d["r"], d["c"]), "paradas": ps,
                      "destino": destino_fn(d["s"], ps), "minha": False, "vista": d["ts"]})
    return saida


def destino(cod_it, destino_fn):
    """Para onde vai um itinerário, ou "" se ainda não é conhecido."""
    with _lock:
        d = _its.get(cod_it)
        if not d or not d.get("p"):
            return ""
        s, ps = d["s"], [{"nome": p[1]} for p in d["p"]]
    return destino_fn(s, ps)

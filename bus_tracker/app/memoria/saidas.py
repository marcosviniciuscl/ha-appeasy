"""Aprende a que horas os ônibus saem de verdade do terminal.

O quadro oficial lista horários que não acontecem. Aqui fica o que foi visto: a hora
de cada saída e as horas do dia em que o app estava olhando. Uma saída só vale como
habitual se apareceu em pelo menos metade dos dias parecidos (útil, sábado, domingo)
em que o app olhava naquela hora.

Persistência: `<DIR_DADOS>/saidas.json`.
"""

import json
import logging
import os
import statistics
import tempfile
import threading
import time
from datetime import date, timedelta

from app.base import feriados

log = logging.getLogger("bus_tracker.saidas")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ = os.path.join(DIR_DADOS, "saidas.json")

TERMINAL_M = 300       # até aqui o ônibus ainda está no terminal
SAIU_M = 800           # daqui em diante a saída está confirmada
VISTO_TARDE_M = 1500   # apareceu no mapa já rodando: estima a saída até aqui
VEL_MS = 5.0           # 18 km/h, para essa estimativa
ESPERA_MAX_S = 1200    # entre a última leitura no terminal e a confirmação
FOLGA_MIN = 10         # saídas a até isso uma da outra são o mesmo horário
DIAS_MIN = 3           # dias parecidos observados para confiar
FREQ_MIN = 0.5
JANELA_DIAS = 35       # o que ainda vale para o horário de dia útil
GUARDAR_DIAS = 120     # sábados e domingos são poucos: precisam de mais semanas
SALVAR_A_CADA = 300
MESMA_MIN = 4          # vista por dois apps, a mesma saída difere em poucos minutos

_lock = threading.RLock()
_dados = {}       # "SIGLA|cod_it" -> {"AAAA-MM-DD": {"s": [minutos], "h": [horas olhadas]}}
_fora = []        # importados: [{"linhas": como _dados, "olhadas": {dia: [horas]}, "voltas": ts}]
_partida = {}     # veículo -> (chave, ts da partida provável, já contou)
_ultimo_salvo = 0.0
_sujo = False


def _chave(sigla, cod_it):
    return f"{(sigla or '').upper().lstrip('0') or '0'}|{int(cod_it)}"


def tipo_do_dia(dia):
    """0 útil, 1 sábado, 2 domingo ou feriado."""
    return 2 if feriados.eh_feriado(dia) else min(max(dia.weekday() - 4, 0), 2)


def carregar():
    global _dados
    try:
        with open(ARQ, encoding="utf-8") as f:
            bruto = json.load(f)
        with _lock:
            _dados = {k: {d: {"s": list(x["s"]), "h": list(x["h"])} for d, x in v.items()}
                      for k, v in bruto.items()}
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("saidas.json inválido (%s); recomeçando", e)


def salvar(force=False):
    global _sujo, _ultimo_salvo
    with _lock:
        if not (_sujo or force):
            return
        texto = json.dumps(_dados, separators=(",", ":"))
        _sujo, _ultimo_salvo = False, time.time()
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=DIR_DADOS, prefix=".saidas-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(tmp, ARQ)
    except Exception as e:
        log.warning("não salvei saidas.json: %s", e)


def limpar():
    with _lock:
        _dados.clear()
        _fora.clear()
        _partida.clear()


def minhas():
    with _lock:
        return {k: {d: {"s": list(x["s"]), "h": list(x["h"])} for d, x in v.items()} for k, v in _dados.items()}


def por_de_fora(fontes):
    with _lock:
        _fora[:] = fontes


def _juntos(chave, so_minhas=False):
    """{dia: {"s", "h"}} daqui e dos importados; a saída vista pelos dois entra uma vez."""
    dias = dict(_dados.get(chave, {}))
    for f in () if so_minhas else _fora:
        for d, x in f["linhas"].get(chave, {}).items():
            meu = dias.get(d, {"s": [], "h": []})
            dias[d] = {"s": meu["s"] + [m for m in x["s"] if all(abs(m - n) > MESMA_MIN for n in meu["s"])],
                       "h": sorted({*meu["h"], *x["h"]})}
    return dias


def _dia(chave, dt):
    global _sujo
    dias = _dados.setdefault(chave, {})
    nome = dt.date().isoformat()
    if nome not in dias:
        limite = (dt.date() - timedelta(days=GUARDAR_DIAS)).isoformat()
        for d in [d for d in dias if d < limite]:
            del dias[d]
        dias[nome] = {"s": [], "h": []}
        _sujo = True
    return dias[nome]


def olhou(sigla, cod_it, dt):
    """O app leu este itinerário nesta hora, com ou sem ônibus."""
    global _sujo
    with _lock:
        d = _dia(_chave(sigla, cod_it), dt)
        if dt.hour not in d["h"]:
            d["h"].append(dt.hour)
            _sujo = True
        vencido = _sujo and time.time() - _ultimo_salvo > SALVAR_A_CADA
    if vencido:
        salvar()


def registrar(veiculo, sigla, cod_it, s, dt):
    """Recebe a posição `s` (m) do ônibus na rota; `dt` é a hora local."""
    global _sujo
    chave, ts = _chave(sigla, cod_it), dt.timestamp()
    with _lock:
        ant = _partida.get(veiculo)
        if s <= TERMINAL_M:
            _partida[veiculo] = (chave, ts, False)
            return
        if not ant or ant[0] != chave:
            # já apareceu rodando: perto do começo dá para estimar a saída
            ant = (chave, ts - s / VEL_MS, s > VISTO_TARDE_M)
            _partida[veiculo] = ant
        if ant[2] or s < SAIU_M:
            return
        _partida[veiculo] = (chave, ant[1], True)
        if ts - ant[1] > ESPERA_MAX_S:
            return
        saida = dt - timedelta(seconds=ts - ant[1])
        _dia(chave, saida)["s"].append(saida.hour * 60 + saida.minute)
        _sujo = True


def _parecidos(chave, dia):
    limite = (dia - timedelta(days=JANELA_DIAS)).isoformat()
    hoje = dia.isoformat()
    for nome, d in _juntos(chave).items():
        if limite <= nome < hoje and tipo_do_dia(dia.fromisoformat(nome)) == tipo_do_dia(dia):
            yield d


def _grupos(dias, so_habituais=False):
    """[(minuto, dias em que aconteceu, dias olhados)] das saídas, sem repetir horário."""
    grupos = []
    for m in {x for s, _ in dias for x in s}:
        olhados = [s for s, h in dias if m // 60 in h]
        perto = [min(v, key=lambda x: abs(x - m)) for v in
                 ([x for x in s if abs(x - m) <= FOLGA_MIN] for s in olhados) if v]
        if perto and (not so_habituais or _habitual(len(perto), len(olhados))):
            grupos.append((-len(perto), sum(abs(x - m) for x in perto), m,
                           int(statistics.median(perto)), len(olhados)))
    saida, usados = [], []
    for n, _, m, mediana, olhados in sorted(grupos):
        if all(abs(m - u) > FOLGA_MIN for u in usados):
            usados.append(m)
            saida.append((mediana, -n, olhados))
    return sorted(saida)


def _habitual(vezes, olhados):
    return olhados >= DIAS_MIN and vezes >= FREQ_MIN * olhados


def habituais(sigla, cod_it, dia):
    """[minuto do dia] das saídas que costumam acontecer em dias como `dia`."""
    with _lock:
        dias = [(list(d["s"]), set(d["h"])) for d in _parecidos(_chave(sigla, cod_it), dia)]
    return [m for m, _, _ in _grupos(dias, so_habituais=True)]


def vistas(sigla, cod_it, tipo, minhas=False):
    """Todas as saídas gravadas num tipo de dia; `minhas` deixa de fora as importadas."""
    with _lock:
        todos = _juntos(_chave(sigla, cod_it), minhas)
        limite = (date.fromisoformat(max(todos)) - timedelta(days=JANELA_DIAS)).isoformat() if todos else ""
        dias = [(list(d["s"]), set(d["h"])) for nome, d in todos.items()
                if nome >= limite and tipo_do_dia(date.fromisoformat(nome)) == tipo]
    return [{"min": m, "dias": n, "olhados": o, "habitual": _habitual(n, o)}
            for m, n, o in _grupos(dias)]


def horas_olhadas(sigla):
    """{"AAAA-MM-DD": {horas}} em que o app lia a cidade, desde que acompanha a linha.

    Vale a leitura de qualquer linha: um itinerário sem ônibus some da resposta da
    cidade, e essa ausência também conta como dia em que ele não passou.
    """
    prefixo = _chave(sigla, 0).split("|")[0] + "|"
    with _lock:
        desde = min((d for k, dias in _dados.items() if k.startswith(prefixo) for d in dias),
                    default=None)
        horas = {}
        for dias in _dados.values():
            for d, x in dias.items():
                if desde and d >= desde:
                    horas.setdefault(d, set()).update(x["h"])
    return horas


def olhadas_de_fora(sigla):
    """[(início das viagens gravadas, {dia: {horas}})] de cada importado que acompanha a linha.

    Cada um tem a própria conta: o que um app olhou não prova nada sobre o que o outro viu.
    """
    prefixo = _chave(sigla, 0).split("|")[0] + "|"
    saida = []
    with _lock:
        for f in _fora:
            desde = min((d for k, dias in f["linhas"].items() if k.startswith(prefixo) for d in dias), default=None)
            if desde:
                saida.append((f["voltas"], {d: set(h) for d, h in f["olhadas"].items() if d >= desde}))
    return saida


def do_itinerario(sigla, cod_it, minhas=False):
    """{"AAAA-MM-DD": [minutos]} das saídas do terminal vistas."""
    with _lock:
        return {d: list(x["s"]) for d, x in _juntos(_chave(sigla, cod_it), minhas).items()}


def chaves():
    with _lock:
        return set(_dados)

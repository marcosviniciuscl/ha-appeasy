"""Aprende quanto tempo os ônibus levam de verdade em cada trecho da linha.

Cada itinerário é dividido em trechos de 250 m. Quando um ônibus avança, o tempo
gasto (com paradas, semáforos e desvios) é somado aos trechos por onde passou,
separado por faixa de 2 h. A previsão soma os trechos entre dois pontos.

Desvio já confirmado (`desvios`) tem o tempo medido à parte: ele sai dos trechos vizinhos
e entra inteiro na soma de quem passa por ele ("x": [[início, fim, segundos]]).

Grava por itinerário e lê somando os de traçado idêntico (`variacoes`).

Persistência: `<DIR_DADOS>/tempos.json`.
"""

import json
import logging
import os
import tempfile
import threading
import time

from app.memoria import variacoes

log = logging.getLogger("bus_tracker.tempos")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ = os.path.join(DIR_DADOS, "tempos.json")

TRECHO_M = 250
FAIXA_H = 2
AVANCO_MIN_M = 150         # só mede depois de o ônibus andar isso
TERMINAL_M = 150           # parado no início da linha não é tempo de viagem
PARADO_MAX_S = 900         # mais que isso é intervalo do motorista, não trânsito
VEL_MAX_MS = 25.0          # salto maior que isso é erro de GPS ou de projeção
MEMORIA_M = 40 * TRECHO_M  # ~40 passagens por trecho; depois as antigas pesam menos
MIN_FAIXA_M = 2 * TRECHO_M # passagens na mesma faixa de horário para confiar nela
COBERTURA_MIN = 0.6        # parte do caminho que precisa ter tempo medido
PERTO_DESVIO_M = 500       # até aqui o tempo do desvio vazava para os trechos vizinhos
TTL_S = 90 * 24 * 3600
SALVAR_A_CADA = 300

_lock = threading.RLock()
_dados = {}       # "SIGLA|cod_it" -> {"ts": ts, "t": {"trecho|faixa": [metros, segundos]}, "x": desvios}
_fora = {}        # "SIGLA|cod_it" -> {"trecho|faixa": [metros, segundos]} dos importados
_ancoras = {}     # veículo -> (chave, s, ts)
_ultimo_salvo = 0.0
_sujo = False


def _chave(sigla, cod_it):
    return f"{(sigla or '').upper().lstrip('0') or '0'}|{cod_it}"


def carregar():
    global _dados
    try:
        with open(ARQ, encoding="utf-8") as f:
            bruto = json.load(f)
        limite = time.time() - TTL_S
        with _lock:
            _dados = {k: v for k, v in bruto.items()
                      if isinstance(v, dict) and isinstance(v.get("t"), dict)
                      and v.get("ts", 0) > limite}
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("tempos.json inválido (%s); recomeçando", e)


def salvar(force=False):
    global _sujo, _ultimo_salvo
    with _lock:
        if not (_sujo or force):
            return
        texto = json.dumps(_dados, separators=(",", ":"))
        _sujo = False
        _ultimo_salvo = time.time()
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=DIR_DADOS, prefix=".tempos-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(tmp, ARQ)
    except Exception as e:
        log.warning("não salvei tempos.json: %s", e)


def limpar():
    """Esquece tudo o que está na memória (usado nos testes)."""
    with _lock:
        _dados.clear()
        _fora.clear()
        _ancoras.clear()


def minhas():
    """Para exportar. Perto de um desvio o tempo daqui não o inclui, então não serve a outro app."""
    with _lock:
        return {k: {"ts": d["ts"], "t": {c: list(x) for c, x in d["t"].items()
                                         if not _vizinho(d, int(c.split("|")[0]))}}
                for k, d in _dados.items() if d["t"]}


def _vizinho(d, i):
    """O trecho `i` fica perto de um desvio medido à parte?"""
    return any(a - PERTO_DESVIO_M < (i + 1) * TRECHO_M and i * TRECHO_M < b + PERTO_DESVIO_M
               for a, b, _ in d.get("x") or ())


def desvios(sigla, cod_it, lista):
    """Define os desvios com tempo à parte: [(início, fim, segundos)] em metros da rota.

    Quando um entra ou sai, os trechos em volta são medidos de novo: antes o tempo do
    desvio caía neles, e somar os dois contaria a mesma volta duas vezes. Devolve a lista
    como ficou. Vale para todas as variações de traçado idêntico.
    """
    global _sujo
    with _lock:
        iguais = variacoes.iguais(_chave(sigla, cod_it))
        antes = next((x for c in iguais if (x := (_dados.get(c) or {}).get("x"))), [])
        novos = []
        for a, b, seg in lista:
            igual = next((x for x in antes if _mesmo(x, (a, b))), None)
            novos.append([*(igual[:2] if igual else (round(a), max(round(b), round(a) + 1))), round(seg)])
        for c in iguais:
            d = _dados.get(c)
            if not d:
                if not novos:
                    continue
                d = _dados[c] = {"ts": time.time(), "t": {}}
            tinha = d.get("x") or []
            if tinha == novos:
                continue
            mudou = [x for x in novos if not any(_mesmo(x, y) for y in tinha)] \
                + [x for x in tinha if not any(_mesmo(x, y) for y in novos)]
            for t in [t for t in d["t"] if _vizinho({"x": mudou}, int(t.split("|")[0]))]:
                del d["t"][t]
            d["x"] = [list(x) for x in novos]
            _sujo = True
        return novos


def _mesmo(x, y):
    return abs(x[0] - y[0]) <= 150 and abs(x[1] - y[1]) <= 150


def _daqui(chave):
    """Os trechos medidos por este app, somando as variações de traçado idêntico."""
    fontes = [t for c in variacoes.iguais(chave) if (t := (_dados.get(c) or {}).get("t"))]
    return _juntar(fontes)


def _juntar(fontes):
    if len(fontes) < 2:
        return fontes[0] if fontes else None
    soma = {}
    for t in fontes:
        for c, (m, seg) in t.items():
            x = soma.setdefault(c, [0.0, 0.0])
            x[0] += m
            x[1] += seg
    return soma


def _partes(chave, s0, s1):
    """([(trecho, metros)], segundos nos desvios) entre dois pontos da rota.

    Dentro de um desvio, o `s` diz que parte dele já foi feita (`desvios.situar`)."""
    fatias, extra, s = [], 0.0, s0
    for a, b, seg in sorted((_dados.get(chave) or {}).get("x") or ()):
        ini, fim = max(s, a), min(b, s1)
        if ini < fim:
            fatias += _fatias(s, ini)
            extra += seg * (fim - ini) / (b - a)
            s = fim
    return fatias + _fatias(s, s1), extra


def _de_fora(chave):
    """Os trechos importados, sem os vizinhos de um desvio que aqui é medido à parte."""
    t = _juntar([t for c in variacoes.iguais(chave) if (t := _fora.get(c))])
    d = _dados.get(chave) or {}
    if not t or not d.get("x"):
        return t
    return {c: x for c, x in t.items() if not _vizinho(d, int(c.split("|")[0]))}


def por_de_fora(trechos):
    with _lock:
        _fora.clear()
        _fora.update(trechos)


def _somar(t, faixa=None):
    """{trecho: [metros, segundos]} de uma faixa, ou de todas juntas."""
    soma = {}
    for k, (m, seg) in t.items():
        i, f = (int(x) for x in k.split("|"))
        if faixa is None or f == faixa:
            c = soma.setdefault(i, [0.0, 0.0])
            c[0] += m
            c[1] += seg
    return soma


def esquecer(veiculo):
    with _lock:
        _ancoras.pop(veiculo, None)


def _fatias(s0, s1):
    """[(trecho, metros)] cobertos entre s0 e s1."""
    saida, s = [], max(0.0, s0)
    while s < s1:
        i = int(s // TRECHO_M)
        fim = min(s1, (i + 1) * TRECHO_M)
        saida.append((i, fim - s))
        s = fim
    return saida


def registrar(veiculo, sigla, cod_it, s, ts, hora):
    """Recebe a posição `s` (m) do ônibus na rota e mede o que ele avançou."""
    global _sujo
    chave = _chave(sigla, cod_it)
    with _lock:
        ant = _ancoras.get(veiculo)
        if not ant or ant[0] != chave or ant[1] < TERMINAL_M or s < ant[1] - 100 \
                or ts - ant[2] > PARADO_MAX_S:
            _ancoras[veiculo] = (chave, s, ts)
            return
        ds, dt = s - ant[1], ts - ant[2]
        if ds < AVANCO_MIN_M or dt <= 0:
            return
        _ancoras[veiculo] = (chave, s, ts)
        if ds / dt > VEL_MAX_MS:
            return
        if any(ant[1] <= a and b <= s for a, b, _ in (_dados.get(chave) or {}).get("x") or ()):
            return                  # passou por um desvio, cujo tempo é medido à parte
        d = _dados.setdefault(chave, {"ts": ts, "t": {}})
        d["ts"] = ts
        for i, m in _fatias(ant[1], s):
            c = d["t"].setdefault(f"{i}|{int(hora) // FAIXA_H}", [0.0, 0.0])
            c[0] += m
            c[1] += m * dt / ds
            if c[0] > MEMORIA_M:
                f = MEMORIA_M / c[0]
                c[0], c[1] = c[0] * f, c[1] * f
            c[0], c[1] = round(c[0], 1), round(c[1], 1)
        _sujo = True
        vencido = time.time() - _ultimo_salvo > SALVAR_A_CADA
    if vencido:
        salvar()


def segundos(sigla, cod_it, s0, s1, hora):
    """Tempo esperado (s) de s0 a s1, ou None se ainda há pouca medição.

    O tempo importado só completa o trecho que este app ainda não mediu.
    """
    if s1 <= s0:
        return 0.0
    faixa = int(hora) // FAIXA_H
    with _lock:
        chave = _chave(sigla, cod_it)
        fontes = [(t, _somar(t)) for t in (_daqui(chave), _de_fora(chave)) if t]
        if not fontes:
            return None
        total = medido = falta = 0.0
        fatias, extra = _partes(chave, max(0.0, s0), s1)
        for i, m in fatias:
            c = None
            for t, geral in fontes:
                na_faixa = t.get(f"{i}|{faixa}")
                c = na_faixa if na_faixa and na_faixa[0] >= MIN_FAIXA_M else geral.get(i)
                if c and c[0] >= TRECHO_M / 2:
                    break
            if c and c[0] >= TRECHO_M / 2:
                total += m * c[1] / c[0]
                medido += m
            else:
                falta += m
        if extra and medido + falta < 1:
            return extra            # só o desvio
        if not medido or medido < COBERTURA_MIN * (medido + falta):
            return None
        return total * (medido + falta) / medido + extra


def medido(sigla, cod_it, s0, s1, faixa=None):
    """(segundos, passagens) só do que foi medido numa faixa de 2 h, ou None.

    Sem `faixa`, soma todas. Diferente de `segundos`, não completa com outro horário.
    """
    with _lock:
        chave = _chave(sigla, cod_it)
        somas = [_somar(t, faixa) for t in (_daqui(chave), _de_fora(chave)) if t]
        fatias, extra = _partes(chave, max(0.0, s0), s1)
    if s1 <= s0:
        return None
    # o daqui; o importado, só se este app ainda não mediu o bastante
    return next((r for r in (_medido(soma, fatias, extra) for soma in somas) if r), None)


def _medido(soma, fatias, extra):
    total = coberto = passagens = 0.0
    for i, m in fatias:
        c = soma.get(i)
        if c and c[0] >= TRECHO_M / 2:
            total += m * c[1] / c[0]
            coberto += m
            passagens += m * c[0] / TRECHO_M
    metros = sum(m for _, m in fatias)
    if not coberto or coberto < COBERTURA_MIN * metros:
        return None
    return total * metros / coberto + extra, max(1, round(passagens / coberto))


def chaves():
    with _lock:
        return {k for k, d in _dados.items() if d["t"]}

"""Aprende quanto tempo os ônibus levam de verdade em cada trecho da linha.

Cada itinerário é dividido em trechos de 250 m. Quando um ônibus avança, o tempo
gasto (com paradas, semáforos e desvios) é somado aos trechos por onde passou,
separado por faixa de 2 h. A previsão soma os trechos entre dois pontos.

Persistência: `<DIR_DADOS>/tempos.json`.
"""

import json
import logging
import os
import tempfile
import threading
import time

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
TTL_S = 90 * 24 * 3600
SALVAR_A_CADA = 300

_lock = threading.RLock()
_dados = {}       # "SIGLA|cod_it" -> {"ts": ts, "t": {"trecho|faixa": [metros, segundos]}}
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
        _ancoras.clear()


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
    """Tempo esperado (s) de s0 a s1, ou None se ainda há pouca medição."""
    if s1 <= s0:
        return 0.0
    faixa = int(hora) // FAIXA_H
    with _lock:
        d = _dados.get(_chave(sigla, cod_it))
        if not d:
            return None
        geral = {}                      # trecho -> [m, s] somando todas as faixas
        for k, (m, seg) in d["t"].items():
            c = geral.setdefault(int(k.split("|")[0]), [0.0, 0.0])
            c[0] += m
            c[1] += seg
        total = medido = falta = 0.0
        for i, m in _fatias(s0, s1):
            na_faixa = d["t"].get(f"{i}|{faixa}")
            c = na_faixa if na_faixa and na_faixa[0] >= MIN_FAIXA_M else geral.get(i)
            if c and c[0] >= TRECHO_M / 2:
                total += m * c[1] / c[0]
                medido += m
            else:
                falta += m
        if medido < COBERTURA_MIN * (s1 - s0):
            return None
        return total * (medido + falta) / medido


def medido(sigla, cod_it, s0, s1, faixa=None):
    """(segundos, passagens) só do que foi medido numa faixa de 2 h, ou None.

    Sem `faixa`, soma todas. Diferente de `segundos`, não completa com outro horário.
    """
    with _lock:
        d = _dados.get(_chave(sigla, cod_it))
        if not d or s1 <= s0:
            return None
        soma = {}
        for k, (m, seg) in d["t"].items():
            i, f = (int(x) for x in k.split("|"))
            if faixa is None or f == faixa:
                c = soma.setdefault(i, [0.0, 0.0])
                c[0] += m
                c[1] += seg
    total = coberto = passagens = 0.0
    for i, m in _fatias(s0, s1):
        c = soma.get(i)
        if c and c[0] >= TRECHO_M / 2:
            total += m * c[1] / c[0]
            coberto += m
            passagens += m * c[0] / TRECHO_M
    if coberto < COBERTURA_MIN * (s1 - s0):
        return None
    return total * (s1 - s0) / coberto, max(1, round(passagens / coberto))


def chaves():
    with _lock:
        return set(_dados)

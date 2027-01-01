"""Aprende o percurso real dos ônibus.

Os motoristas nem sempre seguem o traçado oficial. Este módulo guarda, com o
tempo, as posições dos veículos por linha/itinerário numa grelha (~22 m) com
contagem de visitas.

Como o percurso real é montado
-----------------------------
Vale o traçado oficial, menos nos trechos em que os ônibus quase não passam por
ele e passam por outro lugar perto. Só esses trechos são trocados pelo caminho
visitado. Sem indício de desvio, o real é igual ao oficial.

Persistência: `<DIR_DADOS>/percursos.json`.
"""

import json
import logging
import math
import os
import tempfile
import threading
import time

from app.base import geo
from app.memoria import tracado, variacoes

log = logging.getLogger("bus_tracker.percurso")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ = os.path.join(DIR_DADOS, "percursos.json")

CELULA_GRAUS = 0.0002            # ~22 m por célula
TTL_AMOSTRA = 45 * 24 * 3600     # descarta células sem visita em 45 dias
MAX_CELULAS = 6000               # por linha/itinerário
SALVAR_A_CADA = 300              # segundos

_lock = threading.RLock()
_dados = {}                      # "SIGLA|cod_it" -> {"i,j": [n, ts]}
_fora = {}                       # o mesmo formato, dos importados
_ultimo_salvo = 0.0
_sujo = False
_real_cache = {}                 # "SIGLA|cod_it" -> (ts, info|None)


def _norm(s):
    return (s or "").upper().lstrip("0") or "0"


def _chave(sigla, cod_it):
    return f"{_norm(sigla)}|{cod_it}"


def _cel(lat, lon):
    return int(round(lat / CELULA_GRAUS)), int(round(lon / CELULA_GRAUS))


def carregar():
    """Carrega as amostras salvas (chamado uma vez ao iniciar o App)."""
    global _dados
    try:
        with open(ARQ, encoding="utf-8") as f:
            bruto = json.load(f)
        if isinstance(bruto, dict):
            with _lock:
                _dados = {k: v for k, v in bruto.items() if isinstance(v, dict)}
            total = sum(len(v) for v in _dados.values())
            log.info("percurso real: %d linha(s), %d célula(s)", len(_dados), total)
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("percursos.json inválido (%s); recomeçando", e)


def registrar(sigla, cod_it, lat, lon):
    """Conta uma visita do veículo à célula em que ele está."""
    global _sujo
    try:
        i, j = _cel(float(lat), float(lon))
    except (TypeError, ValueError):
        return
    agora = time.time()
    chave = _chave(sigla, cod_it)
    with _lock:
        celulas = _dados.setdefault(chave, {})
        c = celulas.get(f"{i},{j}")
        if c:
            c[0] += 1
            c[1] = agora
        else:
            celulas[f"{i},{j}"] = [1, agora]
        if len(celulas) > MAX_CELULAS:
            _podar(celulas, MAX_CELULAS)
        _sujo = True
    _talvez_salvar()


def _podar(celulas, limite):
    """Remove as células menos visitadas/mais antigas quando estoura o limite."""
    itens = sorted(celulas.items(), key=lambda kv: (kv[1][0], kv[1][1]))
    for k, _ in itens[:max(0, len(celulas) - limite)]:
        celulas.pop(k, None)


def _talvez_salvar():
    global _sujo, _ultimo_salvo
    if not _sujo or (time.time() - _ultimo_salvo) < SALVAR_A_CADA:
        return
    salvar()


def salvar(force=False):
    global _sujo, _ultimo_salvo
    with _lock:
        if not (_sujo or force):
            return
        _limpar()
        dados = json.loads(json.dumps(_dados))
        _sujo = False
        _ultimo_salvo = time.time()
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=DIR_DADOS, prefix=".percursos-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, ARQ)
    except Exception as e:
        log.warning("não salvei percursos.json: %s", e)


def _limpar():
    """Descarta células sem visita há mais de TTL_AMOSTRA."""
    limite = time.time() - TTL_AMOSTRA
    for chave in list(_dados):
        celulas = _dados.get(chave) or {}
        for k, c in list(celulas.items()):
            if c[1] < limite:
                celulas.pop(k, None)
        if not celulas:
            _dados.pop(chave, None)


def _celulas(chave):
    with _lock:
        juntas = {}
        for fonte in (_dados, _fora):
            for c in variacoes.iguais(chave):
                for k, (n, ts) in fonte.get(c, {}).items():
                    meu = juntas.get(k, (0, 0))
                    juntas[k] = [meu[0] + n, max(meu[1], ts)]
        return juntas


def minhas():
    with _lock:
        return {k: {c: list(x) for c, x in v.items()} for k, v in _dados.items()}


def por_de_fora(celulas):
    global _fora
    with _lock:
        _fora = celulas
        _real_cache.clear()


def limpar_cache():
    with _lock:
        _real_cache.clear()


def resumo():
    """Quantas amostras há por linha/itinerário (para diagnóstico)."""
    with _lock:
        return {k: {"celulas": len(v), "amostras": sum(c[0] for c in v.values())}
                for k, v in _dados.items()}


PASSO_M = 40                     # passo ao percorrer o traçado oficial
NA_ROTA_M = 60                   # visita até aqui conta como "no traçado"
DESVIO_MAX_M = 400               # mais longe que isso não é desvio desta linha
DESVIO_MIN_PASSOS = 4            # desvio menor que ~160 m é ruído de GPS


def percurso_real(rota, sigla, cod_it, min_amostras=200, ttl=1200):
    """Percurso que os ônibus fazem de verdade, ou None sem amostras suficientes.

    Devolve `{"pontos": [(s, lat, lon)], "desvios": [(s_ini, s_fim)], "amostras"}`,
    com `s` em metros no traçado oficial (`rota`). Cache de 20 min.
    """
    if rota is None or len(rota) < 2:
        return None
    chave = _chave(sigla, cod_it)
    cache = _real_cache.get(chave)
    if cache and (time.time() - cache[0]) < ttl:
        return cache[1]
    info = _reconstruir(rota, _celulas(chave), min_amostras)
    _real_cache[chave] = (time.time(), info)
    return info


def _reconstruir(rota, celulas, min_amostras):
    amostras = sum(c[0] for c in celulas.values())
    if amostras < min_amostras:
        return None
    m_lat, m_lon = geo.metros_por_grau(rota.pts[0][0])
    n = int(rota.comprimento // PASSO_M) + 1
    passos = [rota.ponto_em(i * PASSO_M) for i in range(n)]
    grade = {}
    for i, (lat, lon) in enumerate(passos):
        x, y = lon * m_lon, lat * m_lat
        grade.setdefault((int(x // DESVIO_MAX_M), int(y // DESVIO_MAX_M)), []).append((i, x, y))

    na_rota = [0] * n                    # visitas em cima do traçado, por passo
    fora = [[] for _ in range(n)]        # (distância, visitas, lat, lon), por passo
    for k, c in celulas.items():
        try:
            lat, lon = (int(v) * CELULA_GRAUS for v in k.split(","))
        except ValueError:
            continue
        x, y = lon * m_lon, lat * m_lat
        gx, gy = int(x // DESVIO_MAX_M), int(y // DESVIO_MAX_M)
        perto = [(math.hypot(x - px, y - py), i)
                 for ax in (-1, 0, 1) for ay in (-1, 0, 1)
                 for i, px, py in grade.get((gx + ax, gy + ay), ())]
        if not perto:
            continue
        d, i = min(perto)
        if d <= NA_ROTA_M:
            # rota que passa duas vezes na mesma rua: a visita vale para as duas
            for dj, j in perto:
                if dj <= NA_ROTA_M:
                    na_rota[j] += c[0]
        elif d <= DESVIO_MAX_M:
            fora[i].append((d, c[0], lat, lon))

    visitados = sorted(v for v in na_rota if v)
    if not visitados:
        return None
    tipico = visitados[len(visitados) // 2]
    media = [sum(na_rota[max(0, i - 1):i + 2]) / len(na_rota[max(0, i - 1):i + 2])
             for i in range(n)]
    trocas, i = [], 0
    while i < n:
        if media[i] >= 0.15 * tipico:
            i += 1
            continue
        ini = i
        while i < n and media[i] < 0.15 * tipico:
            i += 1
        pts = _desvio(fora, ini, i - 1, tipico)
        if pts:
            trocas.append((ini * PASSO_M, min((i - 1) * PASSO_M, rota.comprimento), pts))

    pontos = [(s, p[0], p[1]) for s, p in zip(rota.acum, rota.pts)
              if not any(a <= s <= b for a, b, _ in trocas)]
    for _, _, pts in trocas:
        pontos.extend(pts)
    pontos.sort(key=lambda p: p[0])      # estável: mantém a ordem dentro do passo
    return {"pontos": pontos, "desvios": [(a, b) for a, b, _ in trocas],
            "amostras": amostras}


def _desvio(fora, ini, fim, tipico):
    """Caminho visitado fora do traçado entre dois passos, ou [] se não convence."""
    tam = fim - ini + 1
    if tam < DESVIO_MIN_PASSOS:
        return []
    visitas = sum(c[1] for i in range(ini, fim + 1) for c in fora[i])
    com_dados = sum(1 for i in range(ini, fim + 1) if fora[i])
    if visitas < 0.15 * tipico * tam or com_dados < max(3, 0.4 * tam):
        return []
    pts = []
    for i in range(ini, fim + 1):
        # as pernas do desvio são perpendiculares ao traçado e caem todas no
        # mesmo passo: separa por distância, saindo no começo e voltando no fim
        faixas = {}
        for d, v, lat, lon in fora[i]:
            f = faixas.setdefault(int(d // PASSO_M), [0, 0.0, 0.0])
            f[0] += v
            f[1] += v * lat
            f[2] += v * lon
        if not faixas:
            continue
        maior = max(f[0] for f in faixas.values())
        for _, (v, lat, lon) in sorted(faixas.items(), reverse=i > (ini + fim) / 2):
            if v >= 0.25 * maior:
                pts.append((i * PASSO_M, round(lat / v, 6), round(lon / v, 6)))
    return pts


def trecho(info, rota, s_ini, s_fim):
    """[[lat, lon]] do percurso real (ou do oficial, sem `info`) entre dois pontos, para
    desenhar: fora dos desvios, a linha vai pelas ruas (`tracado.forma`)."""
    if rota is None or s_ini is None or s_fim is None:
        return []
    a, b = max(0.0, float(s_ini)), min(rota.comprimento, float(s_fim))
    if b <= a:
        return []
    linha = tracado.forma(rota)
    pontos, desvios = linha.pontos, info["desvios"] if info else []
    if desvios:
        dentro = lambda s: any(x <= s <= y for x, y in desvios)         # noqa: E731
        pontos = sorted([p for p in pontos if not dentro(p[0])]
                        + [p for p in info["pontos"] if dentro(p[0])], key=lambda p: p[0])
    meio = [(p[1], p[2]) for p in pontos if a < p[0] < b]
    # as pontas saem da rota, menos dentro de um desvio
    if not any(x <= a <= y for x, y in desvios):
        meio.insert(0, linha.ponto_em(a))
    if not any(x <= b <= y for x, y in desvios):
        meio.append(linha.ponto_em(b))
    return [[round(p[0], 5), round(p[1], 5)] for p in meio]


def atende(info, s, pos, tol_m=120):
    """False se a parada fica num trecho que os ônibus pulam."""
    if not info or not any(a <= s <= b for a, b in info["desvios"]):
        return True
    perto = [(p[1], p[2]) for p in info["pontos"] if abs(p[0] - s) <= 600]
    return any(geo._proj_seg(pos, p, q)[1] <= tol_m for p, q in zip(perto, perto[1:]))

"""A linha da rota em cima das ruas, só para o desenho.

O traçado da cidade tem poucos pontos: corta esquinas e passa metros ao lado da rua. Aqui ele é
encaixado uma vez nas ruas do OpenStreetMap e guardado. Cada ponto da linha nova leva o `s` do
traçado oficial, e as contas (`voltas`, `tempos`, `chance`, previsão) seguem no oficial.

O encaixe roda em segundo plano, em blocos: até acabar, vale o traçado da cidade. Pedaço que se
afasta demais ou dá uma volta que não existe também fica como a cidade mandou.
"""

import bisect
import hashlib
import logging
import queue
import threading
import time

from app.base import geo, guardado, rotas

log = logging.getLogger("bus_tracker.tracado")

VERSAO = 1              # mude ao mudar a conta: refaz todas as linhas
BLOCO = rotas.MAX_PONTOS
PASSO = BLOCO - 3       # blocos vizinhos dividem 3 pontos, para emendar onde concordam
RAIO_M, RAIO_PRESO_M = 25, 5
LONGE_M = 30            # a rua não pode ficar mais longe que isso do traçado
VOLTA_X, VOLTA_M = 1.25, 30
SOBRA_M = 0.7           # ponto que muda a linha menos que isso é jogado fora
TTL = 180 * guardado.DIA_S
PAUSA_S = 1.0           # entre consultas, para não pesar no serviço
TENTAR_S = 3600

_lock = threading.Lock()
_formas = {}            # chave -> (quando foi guardado, Forma)
_tentar = {}            # chave na fila ou que falhou -> quando pode tentar de novo
_fila = queue.Queue()
_trabalhador = None


class Forma:
    """Linha nas ruas, indexada pelos metros do traçado oficial."""

    def __init__(self, pontos):
        self.pontos = [tuple(p) for p in pontos]
        self._s = [p[0] for p in self.pontos]

    def ponto_em(self, s):
        i = bisect.bisect_right(self._s, s)
        if i <= 0 or i >= len(self._s):
            return self.pontos[0 if i <= 0 else -1][1:]
        (s0, *a), (s1, *b) = self.pontos[i - 1:i + 1]
        t = (s - s0) / (s1 - s0) if s1 > s0 else 0.0
        return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def oficial(rota):
    return Forma([(s, *p) for s, p in zip(rota.acum, rota.pts)])


# ----------------------------------------------------------------- encaixe
def _blocos(n):
    i = 0
    while True:
        yield i, min(n, i + BLOCO)
        if i + BLOCO >= n:
            return
        i += PASSO


def _pernas(resposta, inicio, pts):
    """{ponto de saída: (ponto de chegada, geometria)} das pernas boas de um bloco."""
    onde = {(t["matchings_index"], t["waypoint_index"]): inicio + k
            for k, t in enumerate(resposta.get("tracepoints") or []) if t}
    saida = {}
    for mi, m in enumerate(resposta.get("matchings") or []):
        for li, perna in enumerate(m["legs"]):
            geom = [(c[1], c[0]) for passo in perna["steps"] for c in passo["geometry"]["coordinates"]]
            i, j = onde[mi, li], onde[mi, li + 1]
            if len(geom) > 1 and _serve(geom, geo.Rota(pts[i:j + 1])):
                saida[i] = (j, geom)
    return saida


def _serve(geom, oficial_):
    """A perna segue o traçado, sem se afastar e sem dar volta?"""
    if geo.Rota(geom).comprimento > VOLTA_X * oficial_.comprimento + VOLTA_M:
        return False
    return all(oficial_.projetar(p)[1] <= LONGE_M for p in geom)


def _emenda(antes, depois, comuns):
    """Onde trocar de um bloco para o outro: com menos pernas perdidas, no ponto em que concordam."""
    fins = {b: g[-1] for b, g in antes.values()}

    def custo(i):
        perdidas = sum(j not in (antes if j < i else depois) for j in comuns[:-1])
        junto = i in fins and i in depois
        return perdidas, geo.haversine(fins[i], depois[i][1][0]) if junto else 1e9
    return min(comuns, key=custo)


def _enxugar(pontos):
    """Tira os pontos que não mudam a linha (Douglas-Peucker)."""
    fica, pilha = {0, len(pontos) - 1}, [(0, len(pontos) - 1)]
    while pilha:
        a, b = pilha.pop()
        d, i = max(((geo._proj_seg(pontos[i][1:], pontos[a][1:], pontos[b][1:])[1], i)
                    for i in range(a + 1, b)), default=(0, 0))
        if d > SOBRA_M:
            fica.add(i)
            pilha += [(a, i), (i, b)]
    return [pontos[i] for i in sorted(fica)]


def encaixar(rota, consultar):
    """([(s, lat, lon)], fração do caminho que ficou nas ruas). `consultar(pontos, raios)`
    devolve o encaixe de um bloco, com o raio de busca de cada ponto."""
    pts, acum, blocos = rota.pts, rota.acum, []
    for a, b in _blocos(len(pts)):
        # começa na pista em que o bloco anterior terminou: senão pula da marginal para a avenida
        fins = {j: g[-1] for j, g in blocos[-1][2].values()} if blocos else {}
        resposta = consultar([fins.get(i, pts[i]) for i in range(a, b)],
                             [RAIO_PRESO_M if i in fins else RAIO_M for i in range(a, b)])
        blocos.append((a, b, _pernas(resposta, a, pts)))
    cortes = [0] + [_emenda(p0, p1, list(range(a1, b0))) for (_, b0, p0), (a1, _, p1) in zip(blocos, blocos[1:])]
    saida, tocados, nas_ruas = [], set(), 0.0
    for n, (_, _, pernas) in enumerate(blocos):
        fim = cortes[n + 1] if n + 1 < len(cortes) else len(pts)
        for i, (j, geom) in sorted(pernas.items()):
            if i < cortes[n] or j > fim:
                continue
            linha = geo.Rota(geom)
            for s, p in zip(linha.acum, linha.pts):
                f = s / linha.comprimento if linha.comprimento else 0
                saida.append((acum[i] + f * (acum[j] - acum[i]), *p))
            tocados.update(range(i, j + 1))
            nas_ruas += acum[j] - acum[i]
    saida += [(acum[i], *pts[i]) for i in range(len(pts)) if i not in tocados]
    saida.sort(key=lambda p: p[0])      # estável: mantém a ordem dentro da perna
    saida = [p for n, p in enumerate(saida) if not n or p[1:] != saida[n - 1][1:]]
    return ([(round(s, 1), round(la, 6), round(lo, 6)) for s, la, lo in _enxugar(saida)],
            nas_ruas / rota.comprimento if rota.comprimento else 0.0)


# ------------------------------------------------------------ segundo plano
def _trabalhar():
    prontos = {}                        # blocos já respondidos, se a linha falhar no meio

    def consultar(pontos, raios):
        k = tuple(pontos)
        for tentativa in range(3):
            if k in prontos:
                break
            time.sleep(PAUSA_S * (1 + 2 * tentativa))
            try:
                prontos[k] = rotas.encaixe(pontos, raios, steps="true", overview="false")
            except Exception as e:
                if tentativa == 2:
                    raise
                log.debug("bloco do encaixe: %s", e)
        return prontos[k]

    while True:
        chave, rota = _fila.get()
        espera = TENTAR_S
        try:
            pontos, parte = encaixar(rota, consultar)
            guardado.por("ruas", chave, pontos)
            prontos.clear()
            log.info("rota de %d m encaixada nas ruas: %d%%", rota.comprimento, round(100 * parte))
            espera = 0
        except Exception as e:
            log.info("rota de %d m ainda sem encaixe nas ruas: %s", rota.comprimento, e)
        with _lock:
            if len(prontos) > 500:
                prontos.clear()
            _tentar[chave] = time.time() + espera
        _fila.task_done()


def _pedir(chave, rota):
    global _trabalhador
    with _lock:
        if time.time() < _tentar.get(chave, 0):
            return
        _tentar[chave] = float("inf")   # na fila
        if not _trabalhador:
            _trabalhador = threading.Thread(target=_trabalhar, daemon=True)
            _trabalhador.start()
    _fila.put((chave, rota))


def _chave(rota):
    c = getattr(rota, "chave_ruas", None)
    if not c:
        c = rota.chave_ruas = f"{VERSAO}|" + hashlib.sha1(repr(rota.pts).encode()).hexdigest()
    return c


def pronta(rota):
    """A linha já está em cima das ruas? (se não, `forma` a põe na fila)"""
    forma(rota)
    return bool(guardado.pegar("ruas", _chave(rota))[0])


def forma(rota):
    """A linha para desenhar: nas ruas, ou o traçado da cidade enquanto não há encaixe."""
    chave = _chave(rota)
    pontos, ts = guardado.pegar("ruas", chave)
    if not pontos or time.time() - ts > TTL:
        _pedir(chave, rota)
    with _lock:
        c = _formas.get(chave)
        if not c or c[0] != ts:
            if len(_formas) > 300:
                _formas.clear()
            c = _formas[chave] = (ts, Forma(pontos) if pontos else oficial(rota))
    return c[1]

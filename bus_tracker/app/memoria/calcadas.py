"""As paradas em que cada variação da linha para de verdade, na calçada certa.

A cidade erra o cadastro de algumas variações: repete nelas as paradas do sentido contrário ou deixa
paradas de fora. O ônibus anda pela direita, então o lado da parada no traçado mostra o erro, e as
outras variações da mesma linha dizem quais são as certas. Para cada variação:

1. Lista trocada: das paradas a `CONTA_M` ou mais do traçado (e até `LADO_MAX_M`), se há `CONTA_MIN` e
   `CONTA_FRACAO` delas estão à esquerda.
2. A parada com outra à direita, a até `LADO_MAX_M`, numa variação de mesmo rumo vira essa outra.
3. Da lista trocada sai a parada que uma variação sã usa no sentido oposto, se há uma sã no mesmo
   sentido passando ali (é ela que traz a parada certa).
4. Entram as paradas das sãs a até `EMPRESTA_M` do traçado, à direita e no mesmo rumo.

Lista trocada nunca serve de referência. Usa o que `cidade` guardou e o cadastro dos
itinerários da linha, que fica em disco. Fica só na memória.
"""

import logging
import math
import threading

from app.base import geo, siumobile as api
from app.base.siumobile import norm_sigla
from app.memoria import desvios
from app.memoria.voltas import chave

log = logging.getLogger("bus_tracker.calcadas")

LADO_MAX_M = 60         # dois pontos mais perto que isso são os dois lados da rua
LADO_MIN_M = 6          # e um está à direita do outro com pelo menos isso
EMPRESTA_M = 15         # a variação passa rente a um ponto que só outra da linha tem
CONTA_M = 3             # mais perto que isso não dá para dizer o lado
CONTA_MIN, CONTA_FRACAO = 5, .7
MESMA_RUA_M = 40        # o traçado de outra variação na mesma avenida
MESMO_RUMO, RUMO_OPOSTO = 45, 135
CONTROLE_M = 600        # ponto de controle sai do embarque se há parada comum a até isto, na mesma rota
CADASTRO_M = 300        # a parada do cadastro que responde pela certa
CELULA = .001           # ~110 m

_lock = threading.RLock()
_linhas = {}            # sigla -> {cod_it: _It}
_versao = {}            # sigla -> quantas vezes mudou
_prontas = {}           # (sigla, cod_it) -> (versão, desvios, lista)


def rumo_curto(rota, s):
    return geo.bearing(rota.ponto_em(max(0, s - 30)), rota.ponto_em(min(rota.comprimento, s + 30)))


def _pos(p):
    return p["lat"], p["lon"]


def _a_direita(de, para, rumo):
    """Metros que `para` está à direita de quem anda no `rumo` em `de`; negativo à esquerda."""
    return geo.haversine(de, para) * math.sin(math.radians(geo.bearing(de, para) - rumo))


class _It:
    """Um itinerário como a cidade o cadastrou. As contas só são feitas se alguém pedir."""

    def __init__(self, cod_it, rota, paradas):
        self.cod_it, self.rota, self.paradas = cod_it, rota, paradas
        self.cods = {p.get("cod") for p in paradas}
        self.assinatura = round(rota.comprimento), tuple(sorted(map(str, self.cods)))
        self.com_cor = any("cor" in p for p in paradas)
        self._xs = self._trocada = self._celulas = None

    @property
    def xs(self):
        """[(parada, s, rumo)] na ordem da rota."""
        if self._xs is None:
            ss = [(self.rota.projetar(_pos(p))[0], p) for p in self.paradas]
            self._xs = sorted(((p, s, rumo_curto(self.rota, s)) for s, p in ss), key=lambda x: x[1])
        return self._xs

    @property
    def trocada(self):
        if self._trocada is None:
            lados = [_a_direita(self.rota.ponto_em(s), _pos(p), r) for p, s, r in self.xs]
            lados = [x for x in lados if CONTA_M <= abs(x) <= LADO_MAX_M]
            self._trocada = len(lados) >= CONTA_MIN and sum(x < 0 for x in lados) >= CONTA_FRACAO * len(lados)
        return self._trocada

    def perto(self, pos):
        """Falso se a rota certamente não passa ali; poupa a projeção."""
        if self._celulas is None:
            self._celulas = {(int(a // CELULA), int(b // CELULA)) for a, b in (
                self.rota.ponto_em(m) for m in range(0, int(self.rota.comprimento) + 50, 50))}
        i, j = int(pos[0] // CELULA), int(pos[1] // CELULA)
        return any((i + a, j + b) in self._celulas for a in (-1, 0, 1) for b in (-1, 0, 1))


# --------------------------------------------------------------- o que se conhece
def limpar():
    with _lock:
        _linhas.clear()
        _versao.clear()
        _prontas.clear()


def anotar(sigla, cod_it, rota, paradas):
    """Registra o cadastro de um itinerário."""
    paradas = [p for p in paradas or () if p.get("lat") is not None and p.get("lon") is not None]
    if not rota or not paradas:
        return
    sigla, novo = norm_sigla(sigla), _It(int(cod_it), rota, paradas)
    with _lock:
        its = _linhas.setdefault(sigla, {})
        velho = its.get(novo.cod_it)
        if velho and velho.assinatura == novo.assinatura and (velho.com_cor or not novo.com_cor):
            return
        its[novo.cod_it] = novo
        _versao[sigla] = _versao.get(sigla, 0) + 1


# --------------------------------------------------------------- a conta
def _gemea(p, rumo, outros):
    """A parada do outro lado da rua, à direita desta, numa variação de mesmo rumo."""
    certa, longe = None, LADO_MAX_M
    for o in outros:
        for q, _, r in o.xs:
            if q.get("cod") == p.get("cod") or abs(q["lat"] - p["lat"]) > .001 \
                    or abs(q["lon"] - p["lon"]) > .001 or geo.diferenca_rumo(rumo, r) > MESMO_RUMO:
                continue
            d = geo.haversine(_pos(p), _pos(q))
            if d < longe and _a_direita(_pos(p), _pos(q), rumo) >= LADO_MIN_M:
                certa, longe = q, d
    return certa


def _do_sentido_oposto(p, rumo, outros):
    """Uma sã usa a parada no sentido oposto, e outra sã passa ali neste sentido?"""
    if not any(q.get("cod") == p.get("cod") and geo.diferenca_rumo(rumo, r) >= RUMO_OPOSTO
               for o in outros if p.get("cod") in o.cods for q, _, r in o.xs):
        return False
    return any(geo.diferenca_rumo(rumo, rumo_curto(o.rota, s)) <= MESMO_RUMO
               for o in outros if o.perto(_pos(p)) for s, _ in o.rota.projecoes(_pos(p), MESMA_RUA_M))


def _cabe(it, k, pos, rumos):
    """`s` em que a variação passa por uma parada que não está na lista dela, ou None."""
    aqui = []
    if it.perto(pos):
        aqui = [(s, longe, rumo_curto(it.rota, s), it.rota.ponto_em(s)) for s, longe in it.rota.projecoes(pos, EMPRESTA_M)]
    no_desvio = desvios.situar_ponto(k, it.rota, pos, EMPRESTA_M)
    for s, longe, rumo, na_rua in aqui + ([no_desvio] if no_desvio else []):
        # em cima da linha não dá para dizer o lado
        if (longe < 1 or _a_direita(na_rua, pos, rumo) > 0) and any(
                geo.diferenca_rumo(rumo, r) <= MESMO_RUMO for r in rumos):
            return s
    return None


def _corrigir(it, outros, k):
    """As paradas de `it`, na ordem da rota, com "s". As que não estão no cadastro levam
    `cod_cidade`, a parada pela qual a cidade responde (ou None), e `cidade_m`, quanto antes ela fica."""
    sas = [o for o in outros if not o.trocada]
    fica, novas, tirei = {}, {}, []
    for p, s, r in it.xs:
        certa = _gemea(p, r, sas)
        if certa:
            novas[certa.get("cod")] = certa, it.rota.projetar(_pos(certa))[0]
            tirei.append((p, s))
        elif it.trocada and _do_sentido_oposto(p, r, sas):
            tirei.append((p, s))
        else:
            fica[p.get("cod") or _pos(p)] = p, s
    novas = {c: x for c, x in novas.items() if c not in fica}
    tem = [_pos(p) for p, _ in [*fica.values(), *novas.values()]]
    donas = {}
    for o in sas:
        for q, _, r in o.xs:
            donas.setdefault(q.get("cod") or _pos(q), (q, []))[1].append(r)
    emprestadas = {}
    for c, (q, rumos) in donas.items():
        pos = _pos(q)
        if c in fica or c in novas or any(geo.haversine(pos, x) <= LADO_MAX_M for x in tem):
            continue
        s = _cabe(it, k, pos, rumos)
        if s is not None:
            emprestadas[c] = q, s
    saida = [{**p, "s": s} for p, s in fica.values()]
    for p, s in [*novas.values(), *emprestadas.values()]:
        do_cadastro = min(tirei, key=lambda x: abs(x[1] - s), default=None)
        if do_cadastro and abs(do_cadastro[1] - s) > CADASTRO_M:
            do_cadastro = None
        saida.append({**p, "s": s, "cod_cidade": do_cadastro[0].get("cod") if do_cadastro else None,
                      "cidade_m": s - do_cadastro[1] if do_cadastro else 0})
    return sorted(saida, key=lambda p: p["s"])


# --------------------------------------------------------------- quem usa
def lista(sigla, cod_it):
    """As paradas certas de um itinerário já anotado, ou None se ele não é conhecido."""
    sigla, cod_it = norm_sigla(sigla), int(cod_it)
    k = chave(sigla, cod_it)
    dele = tuple((g["a"], g["b"]) for g in desvios.certos(k))
    with _lock:
        its, versao = dict(_linhas.get(sigla, {})), _versao.get(sigla)
        pronta = _prontas.get((sigla, cod_it))
    if cod_it not in its:
        return None
    if not pronta or pronta[:2] != (versao, dele):
        pronta = versao, dele, _corrigir(its[cod_it], [o for c, o in its.items() if c != cod_it], k)
        with _lock:
            _prontas[(sigla, cod_it)] = pronta
    return [dict(p) for p in pronta[2]]


def para_embarcar(paradas):
    """As paradas de um itinerário em que o App pode mandar alguém subir.

    Sai o ponto de controle ("PC ...") que tem uma parada comum a até `CONTROLE_M` dele, em metros da
    rota: não há prova de que o ônibus pare ali. Sem outra perto, ele fica. `paradas` levam "s".
    """
    comuns = [p["s"] for p in paradas if not api.ponto_de_controle(p.get("nome"))]
    return [p for p in paradas if not api.ponto_de_controle(p.get("nome"))
            or not any(abs(p["s"] - s) <= CONTROLE_M for s in comuns)]


def conhecer(sigla, cods):
    """Lê o cadastro dos itinerários que faltam. Fica guardado por um dia; quase nunca vai à cidade."""
    with _lock:
        tem = set(_linhas.get(norm_sigla(sigla), {}))
    for c in set(cods) - tem:
        try:
            anotar(sigla, c, api.rota_do_itinerario(c), api.paradas_do_itinerario(c))
        except Exception as e:
            log.debug(f"itinerário {c}: {e}")


def paradas(motor, sigla, cod_it, rota):
    """As paradas de um itinerário em uso, com "s" se há traçado."""
    cadastro = api.paradas_do_itinerario(cod_it)
    if not rota or not cadastro or not sigla:
        return cadastro
    anotar(sigla, cod_it, rota, cadastro)
    conhecer(sigla, [c for c, _ in list(motor.itinerarios.get(norm_sigla(sigla), {}).get("its", []))])
    return lista(sigla, cod_it) or cadastro


def fora_daqui(sigla, cod_it, cod):
    """O cadastro diz que a variação para em `cod`, mas ela passa do outro lado da rua."""
    with _lock:
        it = _linhas.get(norm_sigla(sigla), {}).get(cod_it)
    return bool(it) and str(cod) in {str(c) for c in it.cods} \
        and str(cod) not in {str(p.get("cod")) for p in lista(sigla, cod_it)}


def pelo_cadastro(siglas, cods):
    """Onde perguntar à cidade pelas variações que param aqui e estão cadastradas noutra parada.

    (parada, {cod_it: metros até aqui}); a que responde por mais variações, ou (None, {}).
    """
    achados = {}
    with _lock:
        pares = [(s, c) for s in {norm_sigla(x) for x in siglas} for c in _linhas.get(s, {})]
    for sigla, cod_it in pares:
        for p in lista(sigla, cod_it) or ():
            if str(p.get("cod")) in cods and p.get("cod_cidade") is not None and str(p["cod_cidade"]) not in cods:
                achados.setdefault(p["cod_cidade"], {})[cod_it] = p["cidade_m"]
    return max(achados.items(), key=lambda x: len(x[1]), default=(None, {}))

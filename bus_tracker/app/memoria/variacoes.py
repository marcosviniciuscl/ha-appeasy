"""Variações da linha com o traçado idêntico, que aprendem juntas.

A cidade divide a mesma viagem em vários itinerários (um por horário ou quadro), com o mesmo
desenho. Separados, cada um demora a ter viagens que bastem. A gravação continua por itinerário;
quem lê `tempos`, `percurso` e `desvios` soma os iguais. O que depende da hora de cada um
(`saidas`, `chance`) continua separado.

Só vale traçado igual ponto a ponto: aí o `s` de um é o `s` do outro. Fica só na memória, refeito
a cada leitura dos ônibus.
"""

import threading

_lock = threading.RLock()
_desenho = {}           # "SIGLA|cod_it" -> (sigla, pontos)
_grupos = {}            # (sigla, pontos) -> [chaves]


def limpar():
    with _lock:
        _desenho.clear()
        _grupos.clear()


def anotar(k, rota):
    """Registra o traçado de um itinerário."""
    if not rota:
        return
    pontos = getattr(rota, "pontos_5", None)
    if not pontos:
        pontos = rota.pontos_5 = tuple((round(a, 5), round(b, 5)) for a, b in rota.pts)
    d = (k.split("|")[0], pontos)
    with _lock:
        antes = _desenho.get(k)
        if antes == d:
            return
        if antes:
            _grupos[antes].remove(k)
        _desenho[k] = d
        _grupos.setdefault(d, []).append(k)


def iguais(k):
    """As chaves que aprendem com `k`, com ela na frente."""
    with _lock:
        d = _desenho.get(k)
        return [k] + [x for x in _grupos[d] if x != k] if d else [k]

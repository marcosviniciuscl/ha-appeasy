"""O que a tela Rede neural mostra das comparações já gravadas. Só lê; não muda nada.

As contas (médias, de que lado erra, por hora) usam todas as comparações dos últimos 14 dias; só o
gráfico de pontos leva uma parte delas, espalhada por igual, para a resposta não ficar grande.
"""

import math
from datetime import datetime

from app.rede import modelos

PONTOS = 3000
RECENTES = 24                           # previsões que dá para abrir sem ler o disco
LADO_MIN, LADOS = 5, 20                 # erro com sinal: de -5 a +5 min, em 20 barras
HORA_H = 2
COLUNAS = {"base": 4, "arvore": 5, "rede": 6}

# o que se pode arrastar na tela, com os limites; `Vistos` conta nas mesmas faixas
FAIXAS = {"hora": (5, 22), "dist": (500, 8000), "conta": (-.7, .7), "lugar": (0, .9), "vel": (0, 60),
          "ritmo": (-.5, .5), "frente": (-.5, .5), "chuva": (0, 8)}
BARRAS = 34


def _valores(x):
    """As entradas do modelo de volta ao que a pessoa entende (o contrário de `previsoes._entrada`)."""
    return {"hora": math.atan2(x[0], x[1]) * 12 / math.pi % 24, "dist": x[4] * 1000, "conta": x[5], "lugar": x[6],
            "vel": x[8] * 30, "ritmo": x[9], "frente": x[10], "chuva": math.expm1(x[11])}


class Vistos:
    """Quantas comparações caem em cada faixa de cada informação, e o comprimento de cada itinerário."""

    def __init__(self):
        self.n, self.dia, self.medido, self.linhas, self.comp = 0, [0, 0, 0], [0, 0], {}, {}
        self.faixas = {n: [0] * BARRAS for n in FAIXAS}

    def contar(self, k, m, x):
        self.n += 1
        self.dia[1 if x[2] else 2 if x[3] else 0] += 1
        self.medido[1 if x[12] else 0] += 1
        self.linhas[k] = self.linhas.get(k, 0) + 1
        if x[7] > x[6] and m >= self.comp.get(k, (0,))[0]:      # o alvo mais longe arredonda menos
            self.comp[k] = (m, round(m / (x[7] - x[6])))
        for nome, v in _valores(x).items():
            a, b = FAIXAS[nome]
            if a <= v <= b:
                self.faixas[nome][min(BARRAS - 1, int((v - a) / (b - a) * BARRAS))] += 1


def juntar(*todos):
    def soma(f):
        return [sum(x) for x in zip(*(f(v) for v in todos))]
    linhas = {}
    for v in todos:
        for k, n in v.linhas.items():
            linhas[k] = linhas.get(k, 0) + n
    return {"n": sum(v.n for v in todos), "dia": soma(lambda v: v.dia), "medido": soma(lambda v: v.medido),
            "linha": linhas, "comp": {k: c for v in reversed(todos) for k, (_, c) in v.comp.items()},
            **{n: soma(lambda v, n=n: v.faixas[n]) for n in FAIXAS}}


def _resumo(notas, coluna):
    erros = [(x[coluna] - x[3]) / 60 for x in notas]
    abso = [abs(e) for e in erros]
    lado = [0] * LADOS
    for e in erros:
        lado[max(0, min(LADOS - 1, math.floor((e + LADO_MIN) * LADOS / (2 * LADO_MIN))))] += 1
    return {"media": round(sum(abso) / len(abso), 3), "p90": round(modelos._p90(abso), 2),
            "ate1": round(sum(e < 1 for e in abso) / len(abso), 4), "lado": lado}


def _grupos(notas, chave, nomes):
    grupos = {}
    for x in notas:
        grupos.setdefault(chave(x), []).append(x)
    return [{"nome": g, "n": len(xs),
             **{n: round(sum(abs(x[c] - x[3]) for x in xs) / len(xs) / 60, 3) for n, c in nomes.items()}}
            for g, xs in sorted(grupos.items())]


def _bloco(notas, nomes, tz):
    quando = {x[0]: datetime.fromtimestamp(x[0], tz) for x in notas}
    return {"n": len(notas), "modelos": {n: _resumo(notas, c) for n, c in nomes.items()},
            "dist": _grupos(notas, lambda x: x[7], nomes),
            "hora": _grupos(notas, lambda x: quando[x[0]].hour // HORA_H * HORA_H, nomes),
            "dia": _grupos(notas, lambda x: quando[x[0]].date().isoformat(), nomes)}


def tela(notas, ultimas, vistos, agora, tz, nome=str):
    notas = [x for x in notas if x[0] >= agora - modelos.JANELA_S]
    com = [x for x in notas if x[5] is not None and x[6] is not None]
    nomes = COLUNAS if com else {"base": 4}
    usadas = com or notas               # havendo modelo, os três nas mesmas previsões
    linhas = {}
    for x in usadas:
        linhas.setdefault(modelos.linha(x[2]), []).append(x)
    chaves = sorted({x[2] for x in usadas})
    indice = {k: i for i, k in enumerate(chaves)}
    passo = max(1.0, len(usadas) / PONTOS)
    pontos = [usadas[int(i * passo)] for i in range(min(len(usadas), PONTOS))]
    blocos = [("", "Todas", usadas)] + [(s, nome(s), xs) for s, xs in sorted(linhas.items())] if usadas else []
    return {"ok": True, "faixas": FAIXAS, "vistos": vistos, "janela_dias": modelos.JANELA_S // 86400, "chaves": chaves,
            "blocos": [{"id": s, "nome": n, **_bloco(xs, nomes, tz)} for s, n, xs in blocos],
            "pontos": [[x[0], x[1], indice[x[2]], x[7], x[4], x[3], x[5], x[6]] for x in pontos],
            "recentes": [inteira(a) for a in ultimas[-RECENTES:][::-1]],
            "amostras": [[a["k"], a["x"]] for a in ultimas]}


def inteira(a):
    return {c: a.get(c) for c in ("ts", "v", "k", "m", "b", "r", "a", "n", "x")}

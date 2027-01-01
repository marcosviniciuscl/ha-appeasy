"""Treina as árvores e a rede neural. Roda sozinho, num processo à parte (`modelos._treinar`).

Lê `previsoes.jsonl` e as importadas, aprende log(tempo real / conta atual) e escreve `modelos.json.treinado`.
Antes, `provar_clima` decide se a chuva entra; sem prova, as entradas dela ficam em zero.
Os últimos dias encerrados ficam de fora do treino para medir o erro (o "ensaio"); depois os modelos são
refeitos com tudo. Quem decide se um modelo entra em uso não é o ensaio, é `modelos.avaliar`.
"""

import json
import os
import time

import numpy as np

from app.rede import modelos, previsoes

ENTRADAS = ["hora", "hora", "dia", "dia", "distância", "conta atual", "lugar na linha", "lugar na linha",
            "velocidade", "ritmo do ônibus", "ônibus da frente", "chuva", "trecho já medido", "chuva"]
HUBER = 0.3                 # erro maior que isso (em log) pesa menos: viagem fora do comum
ARVORES, PROFUNDIDADE, TAXA, FOLHA_MIN, CAIXAS = 200, 3, 0.07, 30, 32
OCULTAS, EPOCAS, PACIENCIA, LOTE, PASSO, DECAI, REDES = (24, 12), 80, 10, 256, 3e-3, 1e-3, 3
# para a chuva entrar
DIAS_CHUVA, VIAGENS_CHUVA, PROVAS, ARVORES_PROVA, PROVA_MAX = 5, 40, 10, 60, 20000
GANHO_MIN = 0.02            # menos que isso não vale uma entrada a mais
SECO_TOLERA = 1.01          # o erro sem chuva pode oscilar 1%: menos que isso é ruído do treino
QUADROS = 14                # do filme do treino, para a tela


def ler(arq):
    linhas = []
    with open(arq, encoding="utf-8") as f:
        for linha in f:
            try:
                a = json.loads(linha)
                a["x"] = previsoes.converter(a["x"])
                if len(a["x"]) == len(ENTRADAS) and a["r"] > 0 and a["b"] > 0:
                    linhas.append(a)
            except (ValueError, KeyError, TypeError):
                continue
    return linhas[-previsoes.MAX_ARQ:]


def ler_tudo():
    """As daqui e, no espaço que sobrar, as importadas mais novas."""
    minhas = ler(previsoes.ARQ)
    vagas = previsoes.MAX_ARQ - len(minhas)
    if not vagas or not os.path.exists(previsoes.ARQ_FORA):
        return minhas
    return sorted(ler(previsoes.ARQ_FORA), key=lambda a: a["ts"])[-vagas:] + minhas


def _avisar(etapa, detalhe="", feito=0.0, curva=None, **mais):
    """Uma linha por passo: `modelos._rodar_treino` lê e mostra na tela."""
    print(json.dumps({"p": etapa, "d": detalhe, "f": round(feito, 3), **({"c": curva} if curva else {}), **mais}),
          flush=True)


# ------------------------------------------------------------------- árvores
def _arvore(B, g, idx, cortes, prof):
    """Um nó: [entrada, corte, esquerda, direita] ou [valor]. `B` são as entradas em caixas."""
    folha = [float(TAXA * g[idx].sum() / (len(idx) + 5.0))]
    if prof == 0 or len(idx) < 2 * FOLHA_MIN:
        return folha
    total, n, melhor = g[idx].sum(), len(idx), (1e-9, None, None)
    for j, c in enumerate(cortes):
        if not len(c):
            continue
        b = B[idx, j]
        soma = np.cumsum(np.bincount(b, g[idx], len(c) + 1))[:-1]
        cont = np.cumsum(np.bincount(b, minlength=len(c) + 1))[:-1]
        ganho = soma ** 2 / (cont + 5.0) + (total - soma) ** 2 / (n - cont + 5.0) - total ** 2 / (n + 5.0)
        ganho[(cont < FOLHA_MIN) | (n - cont < FOLHA_MIN)] = -1
        k = int(np.argmax(ganho))
        if ganho[k] > melhor[0]:
            melhor = (ganho[k], j, k)
    _, j, k = melhor
    if j is None:
        return folha
    esq = B[idx, j] <= k
    return [j, float(cortes[j][k]), _arvore(B, g, idx[esq], cortes, prof - 1),
            _arvore(B, g, idx[~esq], cortes, prof - 1)]


def _responde(no, X):
    if len(no) == 1:
        return np.full(len(X), no[0])
    esq, r = X[:, no[0]] <= no[1], np.empty(len(X))
    r[esq], r[~esq] = _responde(no[2], X[esq]), _responde(no[3], X[~esq])
    return r


def treinar_arvores(X, y, Xv=None, yv=None, quantas=ARVORES, avisar=None):
    cortes = [np.unique(np.quantile(X[:, j], np.linspace(0, 1, CAIXAS + 1)[1:-1])) for j in range(X.shape[1])]
    cortes = [c[c < X[:, j].max()] for j, c in enumerate(cortes)]
    B = np.stack([np.searchsorted(c, X[:, j], side="left") for j, c in enumerate(cortes)], 1)
    ini = float(np.median(y))
    p, todos, arvores, curva = np.full(len(y), ini), np.arange(len(y)), [], []
    pv = np.full(len(yv), ini) if yv is not None else None
    for n in range(quantas):
        if avisar and n % 10 == 0:
            avisar(n, quantas)
        no = _arvore(B, np.clip(y - p, -HUBER, HUBER), todos, cortes, PROFUNDIDADE)
        arvores.append(no)
        p += _responde(no, X)
        if yv is not None:
            pv += _responde(no, Xv)
            curva.append(float(np.abs(yv - pv).mean()))
    if curva:
        arvores = arvores[:int(np.argmin(curva)) + 1]
    return {"ini": ini, "arvores": arvores}


def usar_arvores(m, X):
    return m["ini"] + sum((_responde(a, X) for a in m["arvores"]), np.zeros(len(X)))


# --------------------------------------------------------------------- rede
def _frente(ws, Z):
    ativ = [Z]
    for n, (W, b) in enumerate(ws):
        a = ativ[-1] @ W.T + b
        ativ.append(np.tanh(a) if n < len(ws) - 1 else a)
    return ativ


def treinar_rede(Z, y, semente, Zv=None, yv=None, epocas=EPOCAS, filme=None, avisar=None):
    """(pesos, curva [(treino, teste)], melhor época). Adam, com parada antecipada se há teste.
    `filme` (lista) recebe [época, pesos] ao longo do treino, para o desenho da tela."""
    rng = np.random.default_rng(semente)
    tam = [Z.shape[1], *OCULTAS, 1]
    ws = [[rng.normal(0, np.sqrt(1 / a), (b, a)), np.zeros(b)] for a, b in zip(tam, tam[1:])]
    ws[-1][0] *= 0.1                    # começa quase igual à conta atual
    m1 = [[np.zeros_like(p) for p in c] for c in ws]
    m2 = [[np.zeros_like(p) for p in c] for c in ws]
    curva, melhor, passo = [], (np.inf, ws, 0), 0
    if filme is not None:
        filme.append([0, _lista(ws, 3)])
    for ep in range(1, epocas + 1):
        if avisar:
            avisar(ep, epocas, curva[-1] if curva else None)
        ordem = rng.permutation(len(y))
        for i in range(0, len(y), LOTE):
            ix = ordem[i:i + LOTE]
            ativ = _frente(ws, Z[ix])
            delta = (np.clip(ativ[-1][:, 0] - y[ix], -HUBER, HUBER) / len(ix))[:, None]
            passo += 1
            for n in range(len(ws) - 1, -1, -1):
                grads = (delta.T @ ativ[n] + DECAI * ws[n][0] / 10, delta.sum(0))
                if n:
                    delta = (delta @ ws[n][0]) * (1 - ativ[n] ** 2)
                for q, g in enumerate(grads):
                    m1[n][q] = 0.9 * m1[n][q] + 0.1 * g
                    m2[n][q] = 0.999 * m2[n][q] + 0.001 * g * g
                    ws[n][q] = ws[n][q] - PASSO * (m1[n][q] / (1 - 0.9 ** passo)) / (
                        np.sqrt(m2[n][q] / (1 - 0.999 ** passo)) + 1e-8)
        if yv is None:
            continue
        et = float(np.abs(_frente(ws, Z)[-1][:, 0] - y).mean())
        ev = float(np.abs(_frente(ws, Zv)[-1][:, 0] - yv).mean())
        curva.append([round(et, 4), round(ev, 4)])
        if filme is not None:
            filme.append([ep, _lista(ws, 3)])
        if ev < melhor[0]:
            melhor = (ev, [[W.copy(), b.copy()] for W, b in ws], ep)
        elif ep - melhor[2] >= PACIENCIA:
            break
    return (melhor[1], curva, melhor[2]) if yv is not None else (ws, [], epocas)


def _lista(ws, casas):
    return [[W.round(casas).tolist(), b.round(casas).tolist()] for W, b in ws]


def _resumir_filme(filme, melhor):
    """Poucos quadros, mais juntos no começo, onde a rede muda mais; o último é o melhor."""
    ate = [q for q in filme if q[0] <= melhor]
    ficam = {round((len(ate) - 1) * (i / (QUADROS - 1)) ** 1.6) for i in range(QUADROS)}
    return [q for i, q in enumerate(ate) if i in ficam]


def usar_redes(redes, Z):
    return np.mean([_frente(ws, Z)[-1][:, 0] for ws in redes], 0)


# -------------------------------------------------------------------- chuva
def provar_clima(X, y, real, base, dia, viagem):
    """A chuva ajuda em dias de chuva que o modelo não viu?

    Para cada dia de chuva (os 10 últimos), treina as árvores sem ele e sem um dia seco, com e sem as
    entradas do clima, e mede as duas nesses dias. O ganho precisa ser de 2% ou mais, positivo em 97,5% dos
    sorteios de dias inteiros, e o erro no tempo seco não pode subir. Sorteia dias, e não viagens:
    as viagens de um dia atrasam juntas, e isso aprovava a chuva à toa em 14% das simulações."""
    clima = list(modelos.CLIMA)
    molhado = X[:, clima].max(1) >= previsoes.CHUVA_X
    dias = sorted(set(dia[molhado]))
    r = {"usa": False, "dias": len(dias), "viagens": len(set(viagem[molhado])),
         "alvo_dias": DIAS_CHUVA, "alvo_viagens": VIAGENS_CHUVA, "prova": None}
    if r["dias"] < DIAS_CHUVA or r["viagens"] < VIAGENS_CHUVA:
        return r
    secos, dias = sorted(set(dia) - set(dias))[-PROVAS:], dias[-PROVAS:]
    sem_clima = X.copy()
    sem_clima[:, clima] = 0.0
    rng = np.random.default_rng(0)
    na_chuva, no_seco = [], []              # por dia: (erro médio sem o clima, com ele)
    for n, d in enumerate(dias):
        _avisar(1, f"dia de chuva {n + 1} de {len(dias)}", n / len(dias))
        fora = np.isin(dia, [d, *secos[n:n + 1]])
        dentro = np.flatnonzero(~fora)
        if len(dentro) > PROVA_MAX:
            dentro = rng.choice(dentro, PROVA_MAX, replace=False)
        erros = []
        for M in (sem_clima, X):
            p = usar_arvores(treinar_arvores(M[dentro], y[dentro], quantas=ARVORES_PROVA), M[fora])
            fator = np.exp(np.clip(p, -modelos.CORRECAO_MAX, modelos.CORRECAO_MAX))
            erros.append(np.abs(base[fora] * fator - real[fora]) / 60)
        for quais, lista in ((molhado[fora], na_chuva), (~molhado[fora], no_seco)):
            if quais.any():
                lista.append([float(e[quais].mean()) for e in erros])
    ganho = np.array([a - b for a, b in na_chuva])
    medias = np.sort(ganho[rng.integers(0, len(ganho), (modelos.SORTEIOS, len(ganho)))].mean(1))
    faixa = [float(medias[int(len(medias) * q)]) for q in (0.025, 0.975)]
    chuva, seco = np.mean(na_chuva, 0).tolist(), np.mean(no_seco, 0).tolist() if no_seco else None
    seco_ok = not seco or seco[1] <= SECO_TOLERA * seco[0]
    r["usa"] = faixa[0] > 0 and seco_ok and chuva[1] <= (1 - GANHO_MIN) * chuva[0]
    r["prova"] = {"dias": len(dias), "dias_melhor": int((ganho > 0).sum()), "seco_ok": seco_ok,
                  "chuva": [round(x, 2) for x in chuva], "seco": seco and [round(x, 2) for x in seco],
                  "ganho": [round(x, 2) for x in faixa]}
    return r


# --------------------------------------------------------------------- tudo
def separar(dias, hoje=""):
    """Os dias encerrados viram (ensinam, dizem quando parar, medem o erro), nesta ordem no tempo:
    20% para cada um dos dois últimos grupos, no mínimo um. `hoje` ainda não acabou: de madrugada
    tem um punhado de comparações e mediria só sorte. Sem 3 dias encerrados, ele entra mesmo assim."""
    fechados = [d for d in dias if d != hoje]
    if len(fechados) < 3:
        fechados = dias
    n = max(1, round(0.2 * len(fechados)))
    return fechados[:-2 * n], fechados[-2 * n:-n], fechados[-n:]


def treinar(linhas, hoje=""):
    t0 = time.time()
    _avisar(0, f"{len(linhas)} comparações de {len({a['v'] for a in linhas})} viagens")
    chaves = sorted({a["k"] for a in linhas})
    X = np.array([a["x"] + [float(a["k"] == c) for c in chaves] for a in linhas], float)
    real, base = np.array([a["r"] for a in linhas]), np.array([a["b"] for a in linhas])
    y = np.clip(np.log(real / base), -1.5, 1.5)
    dia = np.array([a["d"] for a in linhas])
    _avisar(1)
    clima = provar_clima(X, y, real, base, dia, np.array([a["v"] for a in linhas]))
    if not clima["usa"]:
        X[:, list(modelos.CLIMA)] = 0.0
    p = clima["prova"]
    _avisar(1, f"com {clima['dias']} de {DIAS_CHUVA} dias e {clima['viagens']} de {VIAGENS_CHUVA} viagens na chuva, "
               "ainda é cedo" if not p else ("a chuva ajuda" if clima["usa"] else "a chuva não ajudou, fica de fora")
               + f": erro de {p['chuva'][0]} min sem ela e {p['chuva'][1]} min com ela", 1.0)
    dias = sorted(set(dia))
    partes = separar(dias, hoje)
    treino, parada, ensaio = (np.isin(dia, p) for p in partes)
    aberto = hoje if hoje in dias and not any(hoje in p for p in partes) else ""

    media, desvio = X[treino].mean(0), X[treino].std(0)
    desvio[desvio < 1e-6] = 1.0
    Z = (X - media) / desvio
    arv = treinar_arvores(X[treino], y[treino], X[parada], y[parada],
                          avisar=lambda n, de: _avisar(2, f"{n} de até {de}", n / de))
    _avisar(2, f"{len(arv['arvores'])} árvores escolhidas de {ARVORES}", 1.0)
    filme = []

    regua = {"chaves": chaves, "media": media.round(6).tolist(), "desvio": desvio.round(6).tolist()}
    _avisar(3, regua=regua)             # para a tela refazer a conta com os pesos do meio do treino

    def rede(s):
        return lambda ep, _, c: _avisar(3, f"rede {s + 1} de {REDES}, época {ep}", (s + min(1, ep / 40)) / REDES,
                                        None if s else c, **({} if s else {"w": filme[-1]}))

    feitas = [treinar_rede(Z[treino], y[treino], s, Z[parada], y[parada], filme=None if s else filme,
                           avisar=rede(s))
              for s in range(REDES)]
    redes = [f[0] for f in feitas]

    _avisar(4, f"{int(ensaio.sum())} comparações que os modelos não viram")

    def erro(p, q=ensaio):
        fator = np.exp(np.clip(p, -modelos.CORRECAO_MAX, modelos.CORRECAO_MAX))
        return float(np.abs(base[q] * fator - real[q]).mean() / 60)

    e_arv, e_rede = erro(usar_arvores(arv, X[ensaio])), erro(usar_redes(redes, Z[ensaio]))
    # quanto o erro sobe ao embaralhar cada informação
    grupos = {}
    for j in range(X.shape[1]):
        grupos.setdefault(ENTRADAS[j] if j < len(ENTRADAS) else "linha e sentido", []).append(j)
    rng, pesa = np.random.default_rng(0), []
    if not clima["usa"]:
        grupos.pop("chuva")
    for nome, js in grupos.items():
        Xe = X[ensaio].copy()
        Xe[:, js] = Xe[rng.permutation(len(Xe))][:, js]
        pesa.append({"nome": nome, "arvore": round(erro(usar_arvores(arv, Xe)) - e_arv, 3),
                     "rede": round(erro(usar_redes(redes, (Xe - media) / desvio)) - e_rede, 3)})

    _avisar(5, "árvores")
    # versão final: tudo o que há, com o tamanho que funcionou no ensaio
    media, desvio = X.mean(0), X.std(0)
    desvio[desvio < 1e-6] = 1.0
    Z = (X - media) / desvio
    arv_f = treinar_arvores(X, y, quantas=len(arv["arvores"]))
    redes_f = []
    for s, f in enumerate(feitas):
        _avisar(5, f"rede {s + 1} de {REDES}", (s + 1) / (REDES + 1))
        redes_f.append(treinar_rede(Z, y, s, epocas=max(1, f[2]))[0])
    return {
        "chaves": chaves, "entradas": len(ENTRADAS), "clima": clima["usa"], "media": media.tolist(), "desvio": desvio.tolist(),
        "arvore": arv_f,
        "redes": [_lista(ws, 6) for ws in redes_f], "filme": _resumir_filme(filme, feitas[0][2]),
        "regua_filme": regua,
        "relatorio": {
            "clima": clima,
            "ts": round(time.time()), "durou_s": round(time.time() - t0, 1), "amostras": len(linhas),
            "viagens": len({a["v"] for a in linhas}), "dias": len(dias), "datas": dias,
            "ensaio": {"dias": len(partes[2]), "aberto": aberto, "n": int(ensaio.sum()), "base": round(erro(np.zeros(ensaio.sum())), 2),
                       "arvore": round(e_arv, 2), "rede": round(e_rede, 2)},
            "arvores": len(arv_f["arvores"]), "camadas": [X.shape[1], *OCULTAS, 1], "redes": REDES,
            "curva": feitas[0][1], "epoca": feitas[0][2],
            "pesa": sorted(pesa, key=lambda x: -max(x["arvore"], x["rede"]))},
    }


def main():
    try:
        os.nice(15)                     # o app e o Home Assistant vêm primeiro
    except OSError:
        pass
    m = treinar(ler_tudo(), os.environ.get("HOJE", ""))
    with open(modelos.ARQ + ".treinado", "w", encoding="utf-8") as f:
        json.dump(m, f, separators=(",", ":"))


if __name__ == "__main__":
    main()

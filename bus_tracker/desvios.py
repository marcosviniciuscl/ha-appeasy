"""O caminho que os ônibus fazem fora do traçado da cidade, e em quantas viagens.

`voltas` guarda cada saída da rota. Aqui as parecidas viram um desvio só, com:

- quantas viagens fizeram, entre as que foram vistas ali. Viagem sem leitura não conta
  para nenhum lado;
- a forma, encaixada nas ruas uma vez (`rotas.pelas_ruas`) e guardada;
- o tempo que leva, da saída à volta.

Mostrar no mapa exige pouco (`MOSTRAR_*`). Mudar a previsão exige mais (`USO_*`) e só vale
com viagens vistas por este app: aí o tempo do desvio vai para `tempos.desvios`.

Variações da linha com o traçado idêntico (`variacoes`) somam as viagens e dividem os mesmos
desvios. E `provar` confirma um desvio para o desenho quando ele segue ruas em que outra variação
da linha já anda, com um desvio confirmado no meio.

Persistência: `<DIR_DADOS>/desvios.json`, só a forma e o estado; o resto sai de `voltas`.
"""

import json
import logging
import os
import statistics
import threading
import time
from datetime import datetime

import geo
import rotas
import saidas
import store
import tempos
import tracado
import variacoes
import voltas

log = logging.getLogger("bus_tracker.desvios")

ARQ = os.path.join(os.environ.get("DIR_DADOS", "/data"), "desvios.json")

NA_RUA_M = 60           # posição até aqui está na forma encaixada nas ruas
NA_RETA_M = 150         # o mesmo, para a forma que só liga os pontos
FOLGA_M = 30            # mais longe que isso do traçado, já é desvio
FIM_M = 300             # projeção a menos disso do fim: ele passou do ponto final
CORTE_M = 1200          # nas viagens antigas, salto que separa duas saídas da rota
VEL_MS = 7.0            # ônibus em avenida, enquanto não há tempo medido
MOSTRAR_VIAGENS = 3
MOSTRAR_PCT = 0.10
DIAS_MIN = 3            # antes disso, "aprendendo"
USO_VIAGENS = 10
USO_MEDIDAS = 5
USO_PCT = 0.80
SAI_PCT = 0.60          # só deixa de usar abaixo disto, para não ficar trocando
MEDIDAS = 20            # viagens recentes que valem para o tempo
TENTAR_S = 12 * 3600    # encaixe que falhou
CONFERIR_S = 6 * 3600
EMENDA_M = 80           # até aqui a forma é ligada à linha da rota
JUNTO_M = 5             # no desenho, começa onde se separa da linha da rota mais que isso
RABO_M = 400            # quanto o desenho pode ir além da forma
PROVA_M = 30            # mesma rua que a outra variação
PROVA_PARTE = 0.9       # quanto do desvio precisa estar nas ruas dela
VOLTOU_S = 300          # depois do desvio, tempo para passar de novo pela saída dele
ENTRANDO_M = 300        # começo do desvio, ainda perto da rota
PONTO_M = 15            # ponto de ônibus na calçada do desvio

_lock = threading.RLock()
_grupos = {}            # chave -> [desvio]
_feito = {}             # chave -> (assinatura das viagens, ts)
_provar = False         # há conta nova desde a última `provar`


# ------------------------------------------------------------------ disco
def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        with _lock:
            _grupos.clear()
            for k, lista in d.items():
                _grupos[k] = [_novo(g["p"], g["c"], g["a"], g["b"], ruas=g["r"], tentou=g["t"],
                                    uso=g["u"], seg=g["s"], des=g.get("d")) for g in lista]
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("desvios.json inválido (%s); recomeçando", e)


def _salvar():
    with _lock:
        d = {k: [{"p": g["pts"], "c": g["c"], "a": g["a"], "b": g["b"], "r": g["ruas"], "t": g["tentou"],
                  "u": g["uso"], "s": g["seg"], "d": g["des"]} for g in lista if g["foi"] >= MOSTRAR_VIAGENS]
             for k, lista in _grupos.items()}
    store._gravar(ARQ, json.dumps({k: v for k, v in d.items() if v}, separators=(",", ":")))


def limpar():
    with _lock:
        _grupos.clear()
        _feito.clear()


def _novo(pts, c, a, b, ruas=False, tentou=0, uso=False, seg=None, des=None, prova=False):
    """`pts` é a parte longe da rota, a das contas; `des`, a do desenho, desde onde as pistas se separam.
    `prova`: outra variação confirma. `certo`: já dá para tratar como o caminho normal."""
    return {"des": des, "prova": prova, "certo": False, "pts": pts, "forma": geo.Rota(pts), "c": c, "a": a, "b": b, "ruas": ruas, "tentou": tentou,
            "uso": uso, "seg": seg, "foi": 0, "obs": []}


# ------------------------------------------------------- saídas de cada viagem
def _saidas(v, rota):
    """[{"pts", "s0", "s1", "dt0", "dt1"}] das saídas em que ele voltou à rota, e se passou do fim."""
    if "x" in v:
        cruas = [{"pts": [(p[0], p[1]) for p in pts], "s0": s0, "s1": s1, "dt0": t0, "dt1": t1}
                 for s0, s1, t0, t1, pts in v["x"]]
    else:                       # gravada antes da 0.533.0: só as posições, sem hora
        cruas, ant = [], None
        for p in v.get("d") or []:
            p = (p[0], p[1])
            if ant is None or geo.haversine(ant, p) > CORTE_M:
                cruas.append({"pts": [], "s0": None, "s1": -1, "dt0": None, "dt1": None})
            cruas[-1]["pts"].append(p)
            ant = p
    boas, passou_do_fim = [], False
    for x in cruas:
        if not x["pts"]:
            continue
        if rota.projetar(x["pts"][0])[0] >= rota.comprimento - FIM_M:
            passou_do_fim = True
        elif x["s1"] is not None:
            x["longe"] = max(rota.projetar(p)[1] for p in x["pts"])
            boas.append(x)
    return boas, passou_do_fim


def _distancia(g, pts):
    """Distância média das posições à forma, ou None se não são do mesmo caminho."""
    d = sorted(g["forma"].projetar(p)[1] for p in pts)
    if len(d) >= 5:
        d = d[:-1]              # um erro de GPS não separa a viagem
    return sum(d) / len(d) if d[-1] <= (NA_RUA_M if g["ruas"] else NA_RETA_M) else None


def _reto(v, a, b):
    """Há prova de que ele passou entre a e b sem sair da rota? (só com leitura dos dois lados)"""
    t, ia, ib = v["t"], int(a // voltas.PASSO_M) - 1, int(b // voltas.PASSO_M) + 1
    antes = next((i for i in range(ia, max(-1, ia - 8), -1) if i < len(t) and t[i] is not None), None)
    depois = next((i for i in range(ib, min(len(t), ib + 8)) if t[i] is not None), None)
    if antes is None or depois is None or t[antes] < 0 or t[depois] < 0:
        return False
    if any(g0 <= b and g1 >= a for g0, g1 in v.get("g") or ()):
        return False
    # sem dar tempo de ter ido e voltado sem ninguém ver
    return t[depois] - t[antes] <= 2 + (depois - antes) * voltas.PASSO_M / 240


def _ancorar(pts, rota, s0, s1):
    """Onde a forma sai e volta ao traçado: (s da saída, s da volta)."""
    def perto(p, alvo):
        cands = rota.projecoes(p, voltas.FORA_M) or [rota.projetar(p)]
        return min((s for s, _ in cands), key=lambda s: abs(s - alvo))
    a, b = perto(pts[0], s0), perto(pts[-1], s1)
    return min(a, b), max(a, b)


def _limites(x, rota):
    """s de antes de sair e de depois de voltar, perto o bastante para pedir o caminho."""
    p0, p1 = rota.projetar(x["pts"][0])[0], rota.projetar(x["pts"][-1])[0]
    s0 = max(x["s0"], p0 - 600) if x["s0"] is not None and x["s0"] <= p0 + 50 else p0 - 300
    s1 = min(x["s1"], p1 + 600) if x["dt1"] is not None and x["s1"] >= p1 - 50 else p1 + 300
    return max(0.0, min(s0, s1)), min(rota.comprimento, max(s0, s1))


def _reta(x, rota):
    """Desvio provisório: liga as posições, saindo e voltando pelo ponto mais perto da rota."""
    s0, s1 = _limites(x, rota)
    ini, fim = (rota.ponto_em(rota.projetar(x["pts"][i])[0]) for i in (0, -1))
    pts = [[round(p[0], 5), round(p[1], 5)] for p in (ini, *x["pts"], fim)]
    return _novo(pts, rota.comprimento, *_ancorar(pts, rota, s0, s1))


def _cortar(pts, rota):
    """(só a parte da forma que está fora do traçado, a parte que se separa da linha desenhada)

    A segunda é None enquanto a rota não está encaixada nas ruas: aí a linha dela passa ao lado da rua,
    e não dá para ver onde as pistas se separam."""
    forma = geo.Rota(pts)
    n = max(1, int(forma.comprimento // 10))
    passos = [forma.ponto_em(i * forma.comprimento / n) for i in range(n + 1)]
    fora = [i for i, p in enumerate(passos) if rota.projetar(p)[1] > FOLGA_M]
    if len(fora) < 5:
        return None, None

    def parte(i, j):
        s0, s1 = (forma.comprimento * x / n for x in (i, j))
        return [list(forma.ponto_em(s0)), *[list(p) for s, p in zip(forma.acum, forma.pts) if s0 < s < s1],
                list(forma.ponto_em(s1))]
    i, j = max(0, fora[0] - 2), min(n, fora[-1] + 2)
    if not tracado.pronta(rota):
        return parte(i, j), None
    linha = geo.Rota([p[1:] for p in tracado.forma(rota).pontos])
    limite = int(RABO_M * n / forma.comprimento)

    def separa(de, passo):
        """Anda da forma para a rota até as duas se juntarem; se não se juntam, fica onde estava."""
        x = de
        while 0 <= x <= n and abs(x - de) <= limite:
            rumo = forma.rumo_em(x * forma.comprimento / n, 30)
            # no mesmo rumo: cruzar a rota não é juntar-se a ela
            if any(rumo is None or (r := linha.rumo_em(s, 30)) is None or geo.diferenca_rumo(r, rumo) <= 25
                   for s, _ in linha.projecoes(passos[x], JUNTO_M)):
                return x
            x += passo
        return de
    return parte(i, j), parte(separa(i, -1), separa(j, 1))


def _encaixar(g, xs, rota):
    """Troca a forma provisória pela das ruas, se ela combina com o que foi visto."""
    g["tentou"] = time.time()
    x = max(xs, key=lambda x: (len(x["pts"]) >= 2, x["longe"] // 50, len(x["pts"])))
    s0, s1 = _limites(x, rota)
    perto = [rota.ponto_em(s0), *x["pts"], rota.ponto_em(s1)]
    # começa antes: a pista certa (viaduto ou marginal) se escolhe na bifurcação, não na esquina
    bruto = rotas.pelas_ruas([rota.ponto_em(max(0.0, s0 - RABO_M)), *perto, rota.ponto_em(s1 + RABO_M)]) \
        or rotas.pelas_ruas(perto)
    pts, des = _cortar(bruto, rota) if bruto and len(bruto) > 1 else (None, None)
    if not pts:
        return
    novo = _novo([[round(p[0], 5), round(p[1], 5)] for p in pts], g["c"], *_ancorar(pts, rota, s0, s1),
                 ruas=True, tentou=g["tentou"], des=des and [[round(p[0], 5), round(p[1], 5)] for p in des])
    vistos = sum(_distancia(novo, x["pts"]) is not None for x in xs)
    if vistos < 0.8 * len(xs) or novo["forma"].comprimento > 1.6 * g["forma"].comprimento + 400:
        log.info("encaixe recusado: %d de %d viagens, %d m", vistos, len(xs), novo["forma"].comprimento)
        return
    g.update({c: novo[c] for c in ("pts", "forma", "a", "b", "ruas", "des")})


# ---------------------------------------------------------------- aprender
def atualizar(k, rota, tz):
    """Refaz os desvios de um itinerário, se há viagem nova. Devolve recados para o log.

    As variações de traçado idêntico entram juntas: quem vier depois já encontra pronto."""
    global _provar
    agora = time.time()
    iguais = variacoes.iguais(k)
    n = int(rota.comprimento // voltas.PASSO_M) + 1
    minhas = [v for c in iguais for v in voltas.listar(c, minhas=True) if len(v["t"]) == n]
    # a importada sem "x" não diz se saiu da rota: não prova nada
    todas = [(v, True) for v in minhas] + [
        (v, False) for c in iguais for v in voltas.listar(c) if len(v["t"]) == n and "x" in v
        and not any(v is m for m in minhas)]
    sinal = (len(todas), max((v["i"] for v, _ in todas), default=0), round(rota.comprimento))
    feito = _feito.get(k)
    if feito and feito[0] == sinal and agora - feito[1] < CONFERIR_S:
        return []
    for c in iguais:
        _feito[c] = (sinal, agora)
    _provar = True

    with _lock:
        # juntou agora: segue de quem já usa o desvio na previsão, ou de quem tem mais
        antes = max((_grupos.get(c, []) for c in iguais), key=lambda gs: (any(g["uso"] for g in gs), len(gs)))
        grupos = [_novo(g["pts"], g["c"], g["a"], g["b"], g["ruas"], g["tentou"], g["uso"], g["seg"],
                        g["des"], g["prova"])
                  for g in antes if abs(g["c"] - rota.comprimento) <= voltas.PASSO_M]
    usava = {id(g) for g in grupos if g["uso"]}
    por_viagem = [(v, minha, _saidas(v, rota)) for v, minha in todas]
    soltas = sorted(((x, i) for i, (_, _, (xs, _)) in enumerate(por_viagem) for x in xs),
                    key=lambda p: (-(p[0]["longe"] // 50), -len(p[0]["pts"])))
    donos = {}                  # id do grupo -> {índice da viagem: saída}
    for x, i in soltas:
        perto = [(d, n) for n, g in enumerate(grupos) if (d := _distancia(g, x["pts"])) is not None]
        if perto:
            g = grupos[min(perto)[1]]
        else:
            g = _reta(x, rota)
            grupos.append(g)
        donos.setdefault(id(g), {}).setdefault(i, x)

    prontos, consultou = [], False
    for g in grupos:
        feitas = donos.get(id(g), {})
        if not feitas:
            continue
        falta = not g["ruas"] or (not g["des"] and tracado.pronta(rota))
        if len(feitas) >= MOSTRAR_VIAGENS and falta and not consultou and agora - g["tentou"] > TENTAR_S:
            consultou = True
            _encaixar(g, list(feitas.values()), rota)
        _contar(g, por_viagem, feitas, tz)
        prontos.append(g)
    recados = []
    for g in prontos:
        if g["uso"] != (id(g) in usava):
            recados.append(f"desvio de {round(g['forma'].comprimento)} m "
                           + (f"entrou na previsão: {g['foi']} de {len(g['obs'])} viagens, {round(g['seg'])} s"
                              if g["uso"] else "saiu da previsão"))
    prontos.sort(key=lambda g: -g["foi"])
    sigla, cod = k.split("|")
    em_uso = [g for g in prontos if g["uso"]]
    for g, (a, b, _) in zip(em_uso, tempos.desvios(sigla, cod, [(g["a"], g["b"], g["seg"]) for g in em_uso])):
        g["a"], g["b"] = a, b           # as duas contas precisam concordar em metros
    with _lock:
        for c in iguais:
            _grupos[c] = prontos
    _salvar()
    return recados


def _contar(g, por_viagem, feitas, tz):
    obs, medidas, longo = [], [], g["forma"].comprimento
    for i, (v, minha, _) in enumerate(por_viagem):
        x = feitas.get(i)
        if not x and not _reto(v, g["a"], g["b"]):
            continue
        m = v["t"][min(int(g["a"] // voltas.PASSO_M), len(v["t"]) - 1)]
        obs.append((v["i"] + (x["dt0"] if x and x["dt0"] is not None else 60 * m if m and m > 0 else 0),
                    bool(x), minha))
        if x and minha and x["dt1"] is not None and x["dt1"] > x["dt0"]:
            # as leituras são a cada 30 s: tira a parte andada ainda na rota
            na_rota = max(0, g["a"] - x["s0"]) + max(0, x["s1"] - g["b"])
            medidas.append((v["i"], (x["dt1"] - x["dt0"]) * longo / (longo + na_rota)))
    g["obs"], g["foi"] = obs, sum(o[1] for o in obs)
    if medidas:
        g["seg"] = statistics.median(s for _, s in sorted(medidas)[-MEDIDAS:])
    meus = [o for o in obs if o[2]]
    foi = sum(o[1] for o in meus)
    dias = len({datetime.fromtimestamp(o[0], tz).date() for o in meus})
    pct = foi / len(meus) if meus else 0
    g["dias"] = len({datetime.fromtimestamp(o[0], tz).date() for o in obs})
    _certeza(g)
    if g["uso"]:
        g["uso"] = pct >= SAI_PCT
    else:
        g["uso"] = (dias >= DIAS_MIN and foi >= USO_VIAGENS and pct >= USO_PCT
                    and len(medidas) >= USO_MEDIDAS)


def _certeza(g):
    g["certo"] = bool(g["foi"] >= MOSTRAR_VIAGENS and g["foi"] >= USO_PCT * len(g["obs"])
                      and (g["dias"] >= DIAS_MIN or g["prova"]))


def provar(rotas_, tz):
    """Procura, para os desvios com poucos dias, a confirmação em outra variação da mesma linha.

    `rotas_` = {chave: Rota}. A cada 25 m, o desvio precisa cair numa rua por onde a outra anda no mesmo
    sentido: um desvio que ela confirmou com viagens próprias, ou um trecho da rota dela com `USO_VIAGENS`
    passagens em `DIAS_MIN` dias. Vale com `PROVA_PARTE` do caminho assim e ao menos um pedaço no desvio dela.
    """
    global _provar
    if not _provar:
        return []
    _provar, recados, vistos = False, [], set()
    with _lock:
        todos = {k: list(_grupos.get(k, [])) for k in rotas_}
    for k, gs in todos.items():
        for g in gs:
            if id(g) in vistos or g["prova"] or g["dias"] >= DIAS_MIN or g["foi"] < MOSTRAR_VIAGENS:
                continue
            vistos.add(id(g))
            passos = [(g["forma"].ponto_em(m), g["forma"].rumo_em(m, 40))
                      for m in range(0, int(g["forma"].comprimento) + 1, 25)]
            iguais = variacoes.iguais(k)
            for k2, rota in rotas_.items():
                if k2 in iguais or k2.split("|")[0] != k.split("|")[0]:
                    continue
                dela = [x for x in todos[k2] if x["uso"] or (
                    x["certo"] and x["dias"] >= DIAS_MIN and x["foi"] >= USO_VIAGENS)]
                if dela and _segue(passos, dela, rota, k2, tz):
                    g["prova"] = True
                    _certeza(g)
                    recados.append((k, f"desvio de {round(g['forma'].comprimento)} m confirmado por outra variação"))
                    break
    return recados


def _segue(passos, dela, rota, k, tz):
    dias = {}                   # trecho -> [dias em que passaram]
    for c in variacoes.iguais(k):
        for v in voltas.listar(c, minhas=True):
            d = datetime.fromtimestamp(v["i"], tz).date()
            for i, m in enumerate(v["t"]):
                if m is not None and m >= 0:
                    dias.setdefault(i, []).append(d)
            # da última leitura na rota até a saída do desvio, e da volta à primeira leitura
            for s0, s1, _, _, _ in v.get("x") or ():
                for g in dela if s1 is not None else ():
                    if s0 <= g["a"] + 50 and s1 >= g["b"] - 50:
                        for i in [*range(int(s0 // voltas.PASSO_M) + 1, int(g["a"] // voltas.PASSO_M) + 1),
                                  *range(int(g["b"] // voltas.PASSO_M), int(s1 // voltas.PASSO_M))]:
                            dias.setdefault(i, []).append(d)

    def junto(linha, p, rumo):
        return [s for s, _ in linha.projecoes(p, PROVA_M)
                if (r := linha.rumo_em(s, 40)) is None or rumo is None or geo.diferenca_rumo(r, rumo) <= 45]
    no_desvio = na_rota = 0
    for p, rumo in passos:
        if any(junto(x["forma"], p, rumo) for x in dela):
            no_desvio += 1
        elif any(len(ds := dias.get(int(s // voltas.PASSO_M), [])) >= USO_VIAGENS and len(set(ds)) >= DIAS_MIN
                 for s in junto(rota, p, rumo)):
            na_rota += 1
    return no_desvio >= 0.2 * len(passos) and no_desvio + na_rota >= PROVA_PARTE * len(passos)


# ------------------------------------------- posição e distância pelo caminho real
def certos(k):
    """Os desvios que já são o caminho normal, na ordem da rota, sem um em cima do outro."""
    with _lock:
        gs = sorted((g for g in _grupos.get(k, []) if g["certo"] and g["b"] > g["a"]), key=lambda g: (g["a"], -g["foi"]))
    saida = []
    for g in gs:
        if not saida or g["a"] >= saida[-1]["b"]:
            saida.append(g)
    return saida


def metros(k, s0, s1):
    """Metros que o ônibus anda de verdade de `s0` a `s1`; negativo se `s1` ficou para trás.

    Dentro de um desvio confirmado, o `s` é proporcional: `a` na saída, `b` na volta à rota."""
    if s1 < s0:
        return -metros(k, s1, s0)
    m = s1 - s0
    for g in certos(k):
        dentro = min(s1, g["b"]) - max(s0, g["a"])
        if dentro > 0:
            m += dentro * (g["forma"].comprimento / (g["b"] - g["a"]) - 1)
    return m


def sem_tempo(k, s0, s1):
    """Segundos até um ponto que fica dentro de um desvio ainda sem tempo na previsão."""
    for g in certos(k):
        if g["a"] < s1 < g["b"] and not g["uso"]:
            parte = (s1 - max(s0, g["a"])) / (g["b"] - g["a"])
            return max(0.0, parte) * (g["seg"] or g["forma"].comprimento / VEL_MS)
    return 0.0


def situar_ponto(k, rota, pos, tol_m=PONTO_M):
    """(s, distância, rumo da rua) de um ponto de ônibus que só o desvio atende, ou None."""
    melhor = None
    for g in certos(k):
        m, longe = g["forma"].projetar(pos)
        if longe <= tol_m and (melhor is None or longe < melhor[1]):
            melhor = (_no_s(g, m), longe, geo.bearing(g["forma"].ponto_em(max(0, m - 30)),
                                                       g["forma"].ponto_em(m + 30)), g["forma"].ponto_em(m))
    return melhor if melhor and rota.projetar(pos)[1] > voltas.NA_ROTA_M else None


def onde_para(k, rota, pos):
    """`s` de um ponto de ônibus: na rota ou, se ele só existe por causa do desvio, dentro dele."""
    x = situar_ponto(k, rota, pos)
    return x[0] if x else rota.projetar(pos)[0]


def _no_s(g, m):
    return g["a"] + (g["b"] - g["a"]) * m / g["forma"].comprimento


def situar(k, novo, antigo, agora):
    """(s do ônibus, "voltou") levando em conta os desvios confirmados.

    Saindo e voltando, ele passa rente à rota no mesmo lugar, e a projeção não diz se o desvio está por
    fazer ou já foi feito. `voltou` = [a, b, até quando] lembra que já foi.
    """
    d, s = novo.get("desvio"), novo["s"]
    if d:
        return (d["s"], None) if d["certo"] else (s, None)
    antes = (antigo or {}).get("desvio") or {}
    voltou = (antigo or {}).get("voltou")
    if antes.get("certo") and antes["s"] - antes["a"] > 0.5 * (antes["b"] - antes["a"]):
        voltou = [antes["a"], antes["b"], agora + VOLTOU_S]
    if voltou:
        if agora <= voltou[2] and voltou[0] - RABO_M <= s < voltou[1]:
            return voltou[1], voltou
        return s, None
    if not antigo or antigo.get("s") is None:
        return s, None
    pos = (novo["lat"], novo["lon"])
    for g in certos(k):
        if antigo["s"] <= g["a"] + 1 and g["a"] - 50 <= s <= g["b"] + 100:
            m, longe = min(((m, d) for m, d in g["forma"].projecoes(pos, NA_RUA_M) if m <= ENTRANDO_M),
                           key=lambda x: x[1], default=(0, 1e9))
            if longe < novo["offset"]:
                return _no_s(g, m), None
    return s, None


def pelo_caminho(k, rota, s0, s1, trecho):
    """O desenho de `s0` a `s1` com os desvios confirmados no lugar da rota. `trecho(a, b)` desenha a rota."""
    pts, onde = [], s0
    for g in certos(k):
        ini, fim = max(s0, g["a"]), min(s1, g["b"])
        if ini >= fim:
            continue
        todo, sai, volta = _emendar(g, rota)
        if sai is None:
            continue
        forma = geo.Rota(todo)
        # as pontas dentro do desvio cortam a forma dele no lugar certo
        m0 = forma.projetar(g["forma"].ponto_em((ini - g["a"]) / (g["b"] - g["a"]) * g["forma"].comprimento))[0] \
            if s0 > g["a"] else 0.0
        m1 = forma.projetar(g["forma"].ponto_em((fim - g["a"]) / (g["b"] - g["a"]) * g["forma"].comprimento))[0] \
            if s1 < g["b"] else forma.comprimento
        if s0 <= g["a"]:
            pts += trecho(onde, max(onde, sai))
        pts += [[round(c, 5) for c in p] for p in (
            forma.ponto_em(m0), *(p for m, p in zip(forma.acum, forma.pts) if m0 < m < m1), forma.ponto_em(m1))]
        onde = volta if s1 >= g["b"] else s1
    return pts + trecho(onde, s1)


# ------------------------------------------------------------- ônibus na rua
def agora_em(saida):
    """O desvio em que o ônibus está, a partir de `voltas.fora_agora`, ou None.

    {"b": s da volta à rota, "rumo": graus, "resto": segundos até voltar}. `resto` é None
    enquanto o desvio não foi confirmado para a previsão.
    """
    if not saida:
        return None
    pts = [p for _, p in saida["pts"]]
    with _lock:
        perto = [(d, n, g) for n, g in enumerate(_grupos.get(saida["k"], []))
                 if g["foi"] >= MOSTRAR_VIAGENS and saida["s0"] <= g["b"] + 100
                 and (d := _distancia(g, pts)) is not None]
    if not perto:
        return None
    g = min(perto)[2]
    forma, longo = g["forma"], g["forma"].comprimento
    vel = longo / g["seg"] if g["seg"] else VEL_MS
    onde, ts0, pos0 = min(0.0, saida["s0"] - g["a"]), saida["t0"], saida["pos0"]
    for ts, pos in saida["pts"]:
        rumo = geo.bearing(pos0, pos) if geo.haversine(pos0, pos) > 45 else None    # no retorno, engana
        espera = onde + (ts - ts0) * vel
        # avenida de duas pistas: a forma passa duas vezes pertinho, em sentidos opostos
        cands = [(abs(s - espera) + (400 if rumo is not None and onde > 0 and geo.diferenca_rumo(
                     forma.rumo_em(s, 40) or 0, rumo) > 100 else 0), s)
                 for s, _ in forma.projecoes(pos, NA_RETA_M if not g["ruas"] else NA_RUA_M)
                 if s >= onde - 60]
        if cands:
            onde = max(0.0, min(cands)[1])
        ts0, pos0 = ts, pos
    onde = min(max(onde, 0.0), longo)
    rumo = forma.rumo_em(onde, 60)
    return {"b": g["b"], "a": g["a"], "seg": g["seg"], "s": _no_s(g, onde) if longo else g["a"], "certo": g["certo"],
            "rumo": None if rumo is None else round(rumo) % 360,
            "resto": g["seg"] * (1 - onde / longo) if g["uso"] and longo else None}


# ------------------------------------------------------------------- telas
def _conta(obs, tz):
    dias = len({datetime.fromtimestamp(o[0], tz).date() for o in obs})
    foi = sum(o[1] for o in obs)
    return {"foi": foi, "total": len(obs), "dias": dias, "aprendendo": dias < DIAS_MIN,
            "pct": round(100 * foi / len(obs)) if obs else 0}


def _emendar(g, rota):
    """(desvio ligado à linha desenhada da rota, s de onde sai, s de onde volta)"""
    pts, a, b = g["des"] or g["pts"], g["a"], g["b"]
    folga = 150 + (RABO_M if g["des"] else 0)
    linha = tracado.forma(rota)
    def perto(p, de, ate):
        ss = [de + 2 * i for i in range(int((ate - de) // 2) + 1)] + [q[0] for q in linha.pontos if de <= q[0] <= ate]
        return min((geo.haversine(linha.ponto_em(s), p), s) for s in ss)
    d0, s0 = perto(pts[0], max(0.0, a - folga), min(rota.comprimento, b + 150))
    d1, s1 = perto(pts[-1], s0, max(s0, min(rota.comprimento, b + folga)))
    if max(d0, d1) > EMENDA_M:
        return pts, None, None
    p0, p1 = ([round(c, 6) for c in linha.ponto_em(s)] for s in (s0, s1))
    return [p0, *pts, p1], s0, s1


def _publico(g, rota):
    """`liga`: metros da rota entre a saída e a volta, na linha desenhada. `mais_s`: tempo a mais que o mesmo trecho em linha reta pela rota, por alto."""
    mais = g["seg"] - (g["b"] - g["a"]) / VEL_MS if g["seg"] else None
    pts, s0, s1 = _emendar(g, rota)
    return {"pts": pts, "liga": None if s0 is None else [s0, s1], "a": round(g["a"]), "b": round(g["b"]), "m": round(g["forma"].comprimento),
            "mais_s": round(mais) if mais and mais > 0 else None, "uso": g["uso"], "prova": g["prova"]}


def do_mapa(k, tz, rota):
    """Os desvios que valem a pena mostrar no ônibus escolhido."""
    with _lock:
        lista = [{**_publico(g, rota), **(c := _conta(g["obs"], tz)),
                  "aprendendo": c["aprendendo"] and not g["prova"]} for g in _grupos.get(k, [])
                 if g["foi"] >= MOSTRAR_VIAGENS]
    return [x for x in lista if x["pct"] >= 100 * MOSTRAR_PCT]


def partir(caminhos, comprimento):
    """([(s, s)] da rota que os ônibus fazem, [(s, s)] que quase ninguém faz mais)

    Só um desvio confirmado (`DIAS_MIN` dias ou `provar`, e `USO_PCT` das viagens) apaga o trecho oficial.
    """
    fora = sorted(x["liga"] for x in caminhos
                  if x["liga"] and not x["aprendendo"] and x["pct"] >= 100 * USO_PCT)
    usa, pula, onde = [], [], 0.0
    for a, b in fora:
        a = max(a, onde)
        if b <= a:
            continue
        usa.append((onde, a))
        pula.append((a, b))
        onde = b
    return [x for x in usa + [(onde, comprimento)] if x[1] > x[0]], pula


def da_memoria(k, tipo, tz, faixa_h, rota):
    """Todos os desvios vistos num tipo de dia, com a conta de cada faixa de horário."""
    saida = []
    with _lock:
        grupos = list(_grupos.get(k, []))
    for g in grupos:
        faixas = {"": []}
        for o in g["obs"]:
            dt = datetime.fromtimestamp(o[0], tz)
            if saidas.tipo_do_dia(dt) == tipo:
                faixas[""].append(o)
                faixas.setdefault(str(dt.hour // faixa_h), []).append(o)
        conta = {f: _conta(o, tz) for f, o in faixas.items() if o}
        if conta.get("", {}).get("foi"):
            saida.append({**_publico(g, rota), "faixas": conta})
    return sorted(saida, key=lambda x: (-x["faixas"][""]["pct"], -x["faixas"][""]["foi"]))


def depois_do_fim(viagens, rota):
    """(viagens que seguiram além do ponto final, viagens vistas chegando nele)"""
    seguiu = [_saidas(v, rota)[1] for v in viagens]
    n = int(voltas.CAUDA_M // voltas.PASSO_M)
    chegou = [s or any(m is not None and m >= 0 for m in v["t"][-n:]) for v, s in zip(viagens, seguiu)]
    return sum(seguiu), sum(chegou)

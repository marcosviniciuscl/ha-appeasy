"""O caminho que os ônibus fazem fora do traçado da cidade, e em quantas viagens.

`voltas` guarda cada saída da rota. Aqui as parecidas viram um desvio só, com:

- quantas viagens fizeram, entre as que foram vistas ali. Viagem sem leitura não conta
  para nenhum lado;
- a forma, encaixada nas ruas uma vez (`rotas.pelas_ruas`) e guardada;
- o tempo que leva, da saída à volta.

Mostrar no mapa exige pouco (`MOSTRAR_*`). Mudar a previsão exige mais (`USO_*`) e só vale
com viagens vistas por este app: aí o tempo do desvio vai para `tempos.desvios`.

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

_lock = threading.RLock()
_grupos = {}            # chave -> [desvio]
_feito = {}             # chave -> (assinatura das viagens, ts)


# ------------------------------------------------------------------ disco
def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        with _lock:
            _grupos.clear()
            for k, lista in d.items():
                _grupos[k] = [_novo(g["p"], g["c"], g["a"], g["b"], ruas=g["r"], tentou=g["t"],
                                    uso=g["u"], seg=g["s"]) for g in lista]
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("desvios.json inválido (%s); recomeçando", e)


def _salvar():
    with _lock:
        d = {k: [{"p": g["pts"], "c": g["c"], "a": g["a"], "b": g["b"], "r": g["ruas"], "t": g["tentou"],
                  "u": g["uso"], "s": g["seg"]} for g in lista if g["foi"] >= MOSTRAR_VIAGENS]
             for k, lista in _grupos.items()}
    store._gravar(ARQ, json.dumps({k: v for k, v in d.items() if v}, separators=(",", ":")))


def limpar():
    with _lock:
        _grupos.clear()
        _feito.clear()


def _novo(pts, c, a, b, ruas=False, tentou=0, uso=False, seg=None):
    return {"pts": pts, "forma": geo.Rota(pts), "c": c, "a": a, "b": b, "ruas": ruas, "tentou": tentou,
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
    """Só a parte da forma que está fora do traçado."""
    forma = geo.Rota(pts)
    n = max(1, int(forma.comprimento // 10))
    passos = [forma.ponto_em(i * forma.comprimento / n) for i in range(n + 1)]
    fora = [i for i, p in enumerate(passos) if rota.projetar(p)[1] > FOLGA_M]
    if len(fora) < 5:
        return None
    s0, s1 = (forma.comprimento * i / n for i in (max(0, fora[0] - 2), min(n, fora[-1] + 2)))
    return [list(forma.ponto_em(s0)), *[list(p) for s, p in zip(forma.acum, forma.pts) if s0 < s < s1],
            list(forma.ponto_em(s1))]


def _encaixar(g, xs, rota):
    """Troca a forma provisória pela das ruas, se ela combina com o que foi visto."""
    g["tentou"] = time.time()
    x = max(xs, key=lambda x: (len(x["pts"]) >= 2, x["longe"] // 50, len(x["pts"])))
    s0, s1 = _limites(x, rota)
    bruto = rotas.pelas_ruas([rota.ponto_em(s0), *x["pts"], rota.ponto_em(s1)])
    pts = _cortar(bruto, rota) if bruto and len(bruto) > 1 else None
    if not pts:
        return
    novo = _novo([[round(p[0], 5), round(p[1], 5)] for p in pts], g["c"], *_ancorar(pts, rota, s0, s1),
                 ruas=True, tentou=g["tentou"])
    vistos = sum(_distancia(novo, x["pts"]) is not None for x in xs)
    if vistos < 0.8 * len(xs) or novo["forma"].comprimento > 1.6 * g["forma"].comprimento + 400:
        log.info("encaixe recusado: %d de %d viagens, %d m", vistos, len(xs), novo["forma"].comprimento)
        return
    g.update({c: novo[c] for c in ("pts", "forma", "a", "b", "ruas")})


# ---------------------------------------------------------------- aprender
def atualizar(k, rota, tz):
    """Refaz os desvios de um itinerário, se há viagem nova. Devolve recados para o log."""
    agora = time.time()
    n = int(rota.comprimento // voltas.PASSO_M) + 1
    minhas = [v for v in voltas.listar(k, minhas=True) if len(v["t"]) == n]
    # a importada sem "x" não diz se saiu da rota: não prova nada
    todas = [(v, True) for v in minhas] + [
        (v, False) for v in voltas.listar(k) if len(v["t"]) == n and "x" in v
        and not any(v is m for m in minhas)]
    sinal = (len(todas), max((v["i"] for v, _ in todas), default=0), round(rota.comprimento))
    feito = _feito.get(k)
    if feito and feito[0] == sinal and agora - feito[1] < CONFERIR_S:
        return []
    _feito[k] = (sinal, agora)

    with _lock:
        grupos = [_novo(g["pts"], g["c"], g["a"], g["b"], g["ruas"], g["tentou"], g["uso"], g["seg"])
                  for g in _grupos.get(k, []) if abs(g["c"] - rota.comprimento) <= voltas.PASSO_M]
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
        if len(feitas) >= MOSTRAR_VIAGENS and not g["ruas"] and not consultou and agora - g["tentou"] > TENTAR_S:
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
        _grupos[k] = prontos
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
    if g["uso"]:
        g["uso"] = pct >= SAI_PCT
    else:
        g["uso"] = (dias >= DIAS_MIN and foi >= USO_VIAGENS and pct >= USO_PCT
                    and len(medidas) >= USO_MEDIDAS)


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
        rumo = geo.bearing(pos0, pos) if geo.haversine(pos0, pos) > 30 else None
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
    return {"b": g["b"], "a": g["a"], "seg": g["seg"], "rumo": None if rumo is None else round(rumo) % 360,
            "resto": g["seg"] * (1 - onde / longo) if g["uso"] and longo else None}


# ------------------------------------------------------------------- telas
def _conta(obs, tz):
    dias = len({datetime.fromtimestamp(o[0], tz).date() for o in obs})
    foi = sum(o[1] for o in obs)
    return {"foi": foi, "total": len(obs), "dias": dias, "aprendendo": dias < DIAS_MIN,
            "pct": round(100 * foi / len(obs)) if obs else 0}


def _emendar(pts, a, b, rota):
    """(forma ligada à linha desenhada da rota, s de onde sai, s de onde volta)"""
    linha = tracado.forma(rota)
    def perto(p, de, ate):
        ss = [de + 2 * i for i in range(int((ate - de) // 2) + 1)] + [q[0] for q in linha.pontos if de <= q[0] <= ate]
        return min((geo.haversine(linha.ponto_em(s), p), s) for s in ss)
    d0, s0 = perto(pts[0], max(0.0, a - 150), min(rota.comprimento, b + 150))
    d1, s1 = perto(pts[-1], s0, max(s0, min(rota.comprimento, b + 150)))
    if max(d0, d1) > EMENDA_M:
        return pts, None, None
    p0, p1 = ([round(c, 6) for c in linha.ponto_em(s)] for s in (s0, s1))
    return [p0, *pts, p1], s0, s1


def _publico(g, rota):
    """`liga`: metros da rota entre a saída e a volta, na linha desenhada. `mais_s`: tempo a mais que o mesmo trecho em linha reta pela rota, por alto."""
    mais = g["seg"] - (g["b"] - g["a"]) / VEL_MS if g["seg"] else None
    pts, s0, s1 = _emendar(g["pts"], g["a"], g["b"], rota)
    return {"pts": pts, "liga": None if s0 is None else [s0, s1], "a": round(g["a"]), "b": round(g["b"]), "m": round(g["forma"].comprimento),
            "mais_s": round(mais) if mais and mais > 0 else None, "uso": g["uso"]}


def do_mapa(k, tz, rota):
    """Os desvios que valem a pena mostrar no ônibus escolhido."""
    with _lock:
        lista = [{**_publico(g, rota), **_conta(g["obs"], tz)} for g in _grupos.get(k, [])
                 if g["foi"] >= MOSTRAR_VIAGENS]
    return [x for x in lista if x["pct"] >= 100 * MOSTRAR_PCT]


def partir(caminhos, comprimento):
    """([(s, s)] da rota que os ônibus fazem, [(s, s)] que quase ninguém faz mais)

    Só um desvio confirmado (`DIAS_MIN` dias e `USO_PCT` das viagens) apaga o trecho oficial.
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

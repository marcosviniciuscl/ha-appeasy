"""Chance de a pessoa ter embarcado, por estados (modelo oculto de Markov).

Roda em paralelo às regras de `viagem.py` e não começa viagem nenhuma: grava o que decidiria,
para comparar numa viagem real (`/data/embarque.jsonl`, `/api/embarque`). Com o app aberto, a
certeza dele também faz aparecer a pergunta "Você está neste ônibus?" (`no_onibus`).

Estados: parado, andando, outro veículo e um por ônibus. Cada posição do celular multiplica a
chance de cada estado pela probabilidade daquela leitura nele. A conta é refeita do começo a
cada vez, porque a posição do ônibus pode chegar depois do GPS que ela explica.

No disco ficam só distâncias, tempos e chances: nenhuma posição da pessoa.
"""

import json
import logging
import math
import os
import threading
import time

from app.base import geo
from app.viagem import viagem

log = logging.getLogger("bus_tracker.embarque")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ = os.path.join(DIR_DADOS, "embarque.jsonl")
GUARDAR = 300             # viagens

CONFIRMA = 0.95           # daqui para cima confirmaria sozinho
PERGUNTA = 0.60           # entre os dois, perguntaria
EMBARCA = 0.5             # chance de embarcar quando o ônibus passa pela pessoa
AINDA_EMBARCA = 0.05      # nas leituras seguintes da mesma passagem: é uma chance só, não uma por leitura
PASSOU_PERTO_M = 120      # mais a imprecisão do GPS
CARONA_MIN = 0.01         # chance por minuto de entrar em outro veículo
DESCE_S = 1500            # tempo médio dentro de um veículo
A_PE_MS = 1.3
VEICULO_MS = 8.0
ONIBUS_M = 50             # erro da posição do ônibus, sem contar o atraso dela
ACC_M = 30                # precisão suposta quando o celular não diz
PISO = 1e-9               # leitura absurda não pode zerar um estado
SEM_RASTRO = 1e-8         # não se sabe onde o ônibus estava naquele instante

PEDIR_APOS_S = (45, 150)  # depois que o ônibus passou, quando pedir a posição
PEDIDOS_HORA = 3          # a Apple recomenda não passar de 2 ou 3 por hora
AFASTOU_M = 150           # o ônibus passou de verdade quando se afastou isto

FORA = ("parado", "andando", "outro")
# Peso baixo de propósito: numa viagem real o iPhone disse "Walking" dentro do ônibus.
ATIVIDADE = {
    "automotive": {"parado": .05, "andando": .05, "outro": .4, None: .4},
    "walking": {"parado": .2, "andando": .4, "outro": .1, None: .15},
    "stationary": {"parado": .4, "andando": .15, "outro": .15, None: .2},
}
ATIVIDADE["in_vehicle"] = ATIVIDADE["driving"] = ATIVIDADE["automotive"]
ATIVIDADE["still"] = ATIVIDADE["stationary"]
ATIVIDADE["on_foot"] = ATIVIDADE["walking"]

_lock = threading.Lock()
_viagens = []


# ------------------------------------------------------------------ filtro
def _gauss(d, sigma):
    """Densidade (1/m²) de uma posição a `d` metros do lugar esperado."""
    return math.exp(-d * d / (2 * sigma * sigma)) / (2 * math.pi * sigma * sigma)


def _dist(a, b):
    return geo.haversine((a.lat, a.lon), (b.lat, b.lon))


def _acc(f):
    return ACC_M if f.acc is None else f.acc


def _raio(f):
    return PASSOU_PERTO_M + min(_acc(f), 50)


def _passou_por(trilha, desde, ate):
    """O ônibus passou perto da posição `desde` entre ela e o instante `ate`?"""
    pos = (desde.lat, desde.lon)
    return any(desde.ts - 90 <= q[0] <= ate and geo.haversine(q[1:3], pos) <= _raio(desde)
               for q in trilha)


def _transicao(p, ant, fix, perto, novos):
    """`perto`: ônibus que passaram pela pessoa neste intervalo; `novos`: os que acabaram de chegar."""
    dt = max(fix.ts - ant.ts, 1)
    pesos = {b: EMBARCA if b in novos else AINDA_EMBARCA for b in perto}
    embarca = max(pesos.values(), default=0.0)
    carona = min(.05, CARONA_MIN * dt / 60)
    desce = 1 - math.exp(-dt / DESCE_S)
    q = dict.fromkeys(p, 0.0)
    for e, chance in p.items():
        if e in ("parado", "andando"):
            for b, peso in pesos.items():
                q[b] += chance * embarca * peso / sum(pesos.values())
            q["outro"] += chance * carona
            resto, fica = chance * (1 - embarca - carona), .8 if e == "parado" else .3
            q["parado"] += resto * fica
            q["andando"] += resto * (1 - fica)
        else:
            q[e] += chance * (1 - desce)
            q["andando"] += chance * desce
    return q


def _leitura(e, ant, fix, trilhas, atividade):
    """Probabilidade desta posição se a pessoa estivesse no estado `e`."""
    dt, d, erro = max(fix.ts - ant.ts, 1), _dist(ant, fix), math.hypot(_acc(fix), _acc(ant))
    if e == "parado":
        v = _gauss(d, erro + 15)
    elif e == "andando":
        v = _gauss(d, math.hypot(erro, A_PE_MS * dt) + 15)
    elif e == "outro":
        v = _gauss(d, math.hypot(_acc(fix), VEICULO_MS * min(dt, 600)) + 30)
    else:
        longe = viagem.dist_ao_rastro(trilhas[e], fix)
        if longe is None:
            v = SEM_RASTRO
        else:
            # posição repetida pela cidade: o ônibus de verdade já pode estar adiante
            desde = viagem.parado_desde([q for q in trilhas[e] if q[0] <= fix.ts]) or fix.ts
            sigma = math.sqrt(_acc(fix) ** 2 + ONIBUS_M ** 2 + (3 * min(fix.ts - desde, 60)) ** 2)
            # nunca mais estreita que a de "parado": com a pessoa e o ônibus no mesmo lugar, a
            # leitura não diz se ela subiu, e repeti-la não pode ir virando certeza
            v = _gauss(longe, max(sigma, erro + 15))
    # o Android manda velocidade 0 quase sempre: só vale quando diz que há movimento
    ms = (fix.vel_kmh or 0) / 3.6
    if ms >= 1:
        if e == "parado":
            v *= math.exp(-1.5 * ms)
        elif e == "andando":
            v *= math.exp(-1.5 * max(0, ms - 1.5))
        elif ms < 3:
            v *= .35
    tabela = ATIVIDADE.get(atividade or "")
    if tabela:
        v *= tabela.get(e, tabela[None])
    return max(v, PISO)


def estimar(fixes, trilhas, atividades=()):
    """{"p": {estado: chance}, "embarcou": soma dos ônibus, "bus": mais provável, "p_bus"}.

    `atividades` é [(ts, estado)] do sensor do celular, em ordem; pode vir vazia.
    None se ainda não há posição.
    """
    if not fixes:
        return None
    p = {"parado": .9, "andando": .08, "outro": .02, **dict.fromkeys(trilhas, 0.0)}
    antes = set()
    for ant, fix in zip(fixes, fixes[1:]):
        perto = {b for b, t in trilhas.items() if _passou_por(t, ant, fix.ts)}
        ativ = next((a for ts, a in reversed(atividades) if ts <= fix.ts + 15), "")
        q = _transicao(p, ant, fix, perto, perto - antes)
        antes = perto
        q = {e: v * _leitura(e, ant, fix, trilhas, ativ) for e, v in q.items()}
        total = sum(q.values())
        p = {e: v / total for e, v in q.items()}
    onibus = {e: v for e, v in p.items() if e not in FORA}
    bus = max(onibus, key=onibus.get) if onibus else None
    soma = sum(onibus.values())
    return {"p": p, "embarcou": soma, "bus": bus if soma > 0 else None,
            "p_bus": onibus.get(bus, 0.0)}


# ---------------------------------------------------------- pedido de posição
def passagens(fix, trilhas):
    """{ônibus: ts} dos que passaram pela última posição da pessoa e já se afastaram."""
    pos, saida = (fix.lat, fix.lon), {}
    for b, trilha in trilhas.items():
        ds = [(geo.haversine(q[1:3], pos), q[0]) for q in trilha if q[0] >= fix.ts - 90]
        if not ds:
            continue
        d, ts = min(ds)
        if d <= _raio(fix) and ds[-1][0] >= d + AFASTOU_M and ds[-1][1] > ts:
            saida[b] = max(t for x, t in ds if x <= _raio(fix) and t <= ds[-1][1])
    return saida


def hora_de_pedir(fix, trilhas, pedidos, agora):
    """Vale pedir a posição ao celular agora? `pedidos` são os ts dos já feitos na hora."""
    if len([t for t in pedidos if agora - t < 3600]) >= PEDIDOS_HORA:
        return False
    for ts in passagens(fix, trilhas).values():
        if fix.ts > ts + 30:
            continue              # já chegou posição depois da passagem
        if _na_hora(ts, pedidos, agora):
            return True
    return False


def _na_hora(ts, pedidos, agora):
    for n, espera in enumerate(PEDIR_APOS_S):
        fim = PEDIR_APOS_S[n + 1] if n + 1 < len(PEDIR_APOS_S) else espera + 120
        if ts + espera <= agora < ts + fim and not any(t >= ts + espera for t in pedidos):
            return True
    return False


def hora_de_conferir(ts, pedidos, agora):
    """Pedir a posição na dúvida se ela subiu no ônibus que chegou em `ts`?

    Pede mesmo que já tenha chegado uma: se ela bastasse, a viagem já estaria confirmada.
    """
    return len([t for t in pedidos if agora - t < 3600]) < PEDIDOS_HORA and _na_hora(ts, pedidos, agora)


# ------------------------------------------------------------------ registro
def novo():
    """Estado do filtro numa viagem; vai junto com ela para o disco, então só JSON."""
    return {"ids": [], "confirmou": None, "maior": 0.0, "agora": 0.0, "visto": 0.0,
            "leituras": [], "pedidos": [], "respostas": []}


def anotar(f, fixes, trilhas, est, agora):
    """Atualiza o registro `f`. Devolve True na hora em que o filtro confirma o embarque."""
    f["agora"] = round(est["embarcou"], 3)
    f["maior"] = max(f["maior"], f["agora"])
    for ped in f["pedidos"]:
        if ped[1] is None:
            resp = next((x.ts for x in fixes if ped[0] - 2 <= x.ts <= ped[0] + 90), None)
            if resp is not None:
                ped[1] = round(max(0.0, resp - ped[0]), 1)
    # cada posição é medida 1 min depois, quando já se sabe por onde o ônibus foi
    for ant, fix in zip([None] + fixes, fixes):
        if fix.ts <= f["visto"] or agora - fix.ts < viagem.FOLGA_S:
            continue
        f["visto"] = fix.ts
        ds = {b: viagem.dist_ao_rastro(t, fix) for b, t in trilhas.items()}
        f["leituras"].append({
            "ts": round(fix.ts), "acc": round(_acc(fix)), "andou": round(_dist(ant, fix)) if ant else 0,
            "d": {b: round(d) for b, d in ds.items() if d is not None}})
        del f["leituras"][:-80]
    if f["confirmou"] or est["embarcou"] < CONFIRMA:
        return False
    f["confirmou"] = [round(agora), est["bus"], round(est["embarcou"], 3), round(est["p_bus"], 3)]
    return True


def gabarito(f):
    """Em que ônibus a pessoa foi, visto depois da viagem: {"bus", "entre", "fonte"} ou None.

    Exige três posições seguidas junto do mesmo ônibus, com 1,5 km andados. A resposta da
    pessoa vale mais que essa conta.
    """
    achado = None
    for b in {b for x in f["leituras"] for b in x["d"]}:
        n = andou = 0
        inicio = ant = None
        for x in f["leituras"]:
            if b in x["d"] and x["d"][b] <= viagem.JUNTO_M + min(x["acc"], 50):
                if n == 0:
                    inicio = [ant, x["ts"]]
                else:
                    andou += x["andou"]
                n += 1
                if n >= 3 and andou >= 1500 and (not achado or andou > achado[0]):
                    achado = (andou, b, inicio)
            else:
                n = andou = 0
            ant = x["ts"]
    sim = next((x for x in reversed(f["respostas"]) if x[1]), None)
    if sim:
        return {"bus": sim[2], "entre": achado[2] if achado and achado[1] == sim[2] else None,
                "fonte": "resposta"}
    if achado:
        return {"bus": achado[1], "entre": achado[2], "fonte": "trajeto"}
    if f["respostas"]:
        return {"bus": None, "entre": None, "fonte": "resposta"}
    return None


def fechar(f, r, resultado):
    """Guarda a comparação da viagem que terminou: regras de hoje x filtro x gabarito."""
    emb = (r.get("diario") or {}).get("embarque")
    v = {"inicio": round(r.get("inicio") or 0), "fim": round(time.time()),
         "pessoa": r.get("pessoa_id"), "trajeto": r.get("trajeto_id"), "resultado": resultado,
         "regras": [round(emb[0]), emb[1]] if emb else None, "filtro": f["confirmou"],
         "maior": f["maior"], "gabarito": gabarito(f), "pedidos": f["pedidos"],
         "respostas": f["respostas"], "leituras": f["leituras"]}
    with _lock:
        _viagens.append(v)
        del _viagens[:-GUARDAR]
    _gravar(v)
    return v


def _mesma(v):
    return v.get("inicio"), v.get("trajeto"), v.get("pessoa")


def reabrir(r):
    """A viagem continua: vale só o registro de quando terminar (no arquivo, o último)."""
    k = (round(r.get("inicio") or 0), r.get("trajeto_id"), r.get("pessoa_id"))
    with _lock:
        _viagens[:] = [v for v in _viagens if _mesma(v) != k]


def _gravar(v):
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        with open(ARQ, "a", encoding="utf-8") as arq:
            arq.write(json.dumps(v, separators=(",", ":")) + "\n")
    except Exception as e:
        log.warning("não gravei embarque.jsonl: %s", e)


def carregar():
    lidas, total = [], 0
    try:
        with open(ARQ, encoding="utf-8") as arq:
            for linha in arq:
                total += 1
                try:
                    v = json.loads(linha)
                    if isinstance(v, dict) and "filtro" in v:
                        lidas.append(v)
                except ValueError:
                    continue          # linha cortada por queda de energia
    except FileNotFoundError:
        return
    except Exception as e:
        log.warning("não li embarque.jsonl: %s", e)
        return
    lidas = list({_mesma(v): v for v in lidas}.values())      # reaberta: vale a última
    with _lock:
        _viagens[:] = lidas[-GUARDAR:]
    if total > GUARDAR * 2:
        try:
            with open(ARQ + ".novo", "w", encoding="utf-8") as arq:
                arq.writelines(json.dumps(v, separators=(",", ":")) + "\n" for v in _viagens)
            os.replace(ARQ + ".novo", ARQ)
        except Exception as e:
            log.warning("não limpei embarque.jsonl: %s", e)


def limpar():
    with _lock:
        _viagens.clear()


def listar():
    with _lock:
        return [dict(v) for v in reversed(_viagens)]


def _placar(vs, qual):
    """Acertos e atraso de quem decidiu (`regras` ou `filtro`), contra o gabarito."""
    atrasos, s = [], {"certos": 0, "onibus_errado": 0, "falsos": 0, "perdidos": 0}
    for v in vs:
        g, x = v["gabarito"], v[qual]
        if x and not g["bus"]:
            s["falsos"] += 1
        elif g["bus"] and not x:
            s["perdidos"] += 1
        elif x:
            s["certos" if x[1] == g["bus"] else "onibus_errado"] += 1
            if g["entre"]:
                atrasos.append(x[0] - g["entre"][1])
    atrasos.sort()
    s["atraso_s"] = atrasos[len(atrasos) // 2] if atrasos else None
    return s


def resumir(viagens):
    """Placar das regras e do filtro nas viagens com gabarito, e resposta dos celulares."""
    com = [v for v in viagens if v["gabarito"]]
    ped = [p for v in viagens for p in v["pedidos"]]
    resp = sorted(p[1] for p in ped if p[1] is not None)
    return {"viagens": len(viagens), "com_gabarito": len(com),
            "embarques": sum(1 for v in com if v["gabarito"]["bus"]),
            "regras": _placar(com, "regras"), "filtro": _placar(com, "filtro"),
            "pedidos_gps": {"feitos": len(ped), "respondidos": len(resp),
                            "demora_s": resp[len(resp) // 2] if resp else None}}

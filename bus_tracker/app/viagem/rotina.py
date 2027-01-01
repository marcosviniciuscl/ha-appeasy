"""Aprende de onde para onde cada pessoa vai de ônibus e sugere o trajeto.

Lê o GPS que o Home Assistant já guarda e roda depois da chegada, sem nenhuma consulta à cidade:

1. separa os deslocamentos (saltos de mais de 250 m, com menos de 15 min entre eles);
2. compara cada um com os itinerários guardados em `cidade`, pelo alinhamento local de
   Smith-Waterman (`alinhar`);
3. separa ônibus de carro pela espera ao lado do ponto, com a regra de Bayes (`chance`);
4. junta as viagens parecidas e mede a regularidade pelo limite inferior de Wilson (`rotinas`).

Não é preciso saber em que linha a pessoa entrou: todas as que passam onde ela sobe e depois onde
ela desce servem (`servem`). Quem segue uma linha de carro não fica anotado como certo: sem espera
vista, a tela pergunta. O trajeto só nasce do toque da pessoa.

Persistência: `<DIR_DADOS>/rotina.json`, só com pontos, horas e a chance de cada viagem. O rastro
do GPS não é gravado, e nada disto entra no arquivo de `compartilhar`.
"""

import hashlib
import json
import logging
import math
import os
import statistics
import threading
import time
from datetime import datetime, timedelta

from app.base import geo, ha, siumobile as api, store
from app.base.siumobile import norm_sigla
from app.memoria import cidade, saidas, tempos, voltas
from app.viagem import viagem

log = logging.getLogger("bus_tracker.rotina")

ARQ = os.path.join(os.environ.get("DIR_DADOS", "/data"), "rotina.json")
DIA = 24 * 3600

# ler
LER_S = 900                 # entre duas leituras do histórico do HA
VOLTAR_S = 4 * 3600         # relê isto: a espera no ponto vem antes do deslocamento
HISTORICO_DIAS = 10         # o que o HA guarda por padrão
FIM_S = 900                 # sem sair do lugar por isto, o deslocamento acabou
SALTO_M = 250
PRECISAO_M = 150
MINIMO_M = 1500

# caminho
SIGMA_M = 35.0
FUNDO = 1 / 1000            # fora da linha, qualquer rua numa faixa de 1 km
NOTA_MIN = -5.0
PULO = 2.0                  # cada leitura ruim pulada
PULOS = 2
MESMO_LUGAR_M = 200         # menos que isto não é prova nova
VEL_MAX = 22.0              # m/s
SEGUE_NOTA, SEGUE_M, SEGUE_COBRE = 8.0, 1000, .55
A_PE_M = 1000               # da ponta do deslocamento até um ponto da linha

# espera
NO_PONTO_M = 70
ESPERA_S = 120
LUGAR_S = 3600              # parado mais que isto é um lugar (casa, trabalho), não uma espera

# [com a pista, total] de ônibus e de carro no ensaio com 10 dias reais, com 1 a mais em cada lado
BASE = {"segue": (20, 23, 8, 29), "espera": (18, 23, 4, 29)}
CERTA, DUVIDA = .90, .40

# mapa da viagem
PICO_S = 20                 # menos que isto entre duas leituras e o erro do GPS vira velocidade
JUNTO_S, JUNTO_N, JUNTO_M = 120, 3, 1000
VIU_S = 3600                # a linha tinha ônibus gravado a até isto da viagem?
RITMO = (.7, 1.5)           # vezes o tempo que a linha costuma levar

# rotina
JANELA_DIAS = 35
GUARDAR_DIAS = 60
MESMO_PONTO_M = 300
FAIXA_MIN = 60              # diferença até a mediana
DIAS_MIN = 3
WILSON_Z, WILSON_MIN = 1.28, .30
SEM_USO_DIAS = 30
RECUSA_DIAS = 60
MESMO_DESTINO_M = 400
NA_ROTA_M = 60
VALE_S = 60                 # por quanto tempo a conta das rotinas serve

_lock = threading.RLock()
_d = {"cidade": None, "pessoas": {}, "fora": []}
_conta = {}                 # pessoa -> (ts, rotinas)


# ------------------------------------------------------------------- disco
def limpar():
    with _lock:
        _d.clear()
        _d.update(cidade=None, pessoas={}, fora=[])
        _conta.clear()


def _conferir_cidade():
    """Trocou de cidade: os pontos e as linhas são outros."""
    c = cidade._cidade()
    with _lock:
        if _d["cidade"] != c:
            limpar()
            _d["cidade"] = c


def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        for v in (v for p in d["pessoas"].values() for v in p["viagens"]):
            if v["i"] - v["ponto"] >= LUGAR_S:       # guardada antes da 0.573.0, que passou a ver a saída
                v.update(espera=0, ponto=v["i"])
        with _lock:
            limpar()
            _d.update(cidade=d["cidade"], pessoas=d["pessoas"], fora=d["fora"])
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("rotina.json inválido (%s); recomeçando", e)
        limpar()


def _salvar():
    with _lock:
        _conta.clear()
        texto = json.dumps(_d, ensure_ascii=False, separators=(",", ":"))
    store._gravar(ARQ, texto)


def _pessoa(pid):
    return _d["pessoas"].setdefault(str(pid), {"lido": 0, "ate": 0, "dias": [], "viagens": [], "respostas": []})


def esquecer(pid):
    """Apaga o que se aprendeu de uma pessoa."""
    with _lock:
        if _d["pessoas"].pop(str(pid), None) is None:
            return
    _salvar()


def _em_outro(p, v):
    """Mais da metade da viagem `v` foi num trecho que o app viu em outro transporte?"""
    return any(min(v["f"], f) - max(v["i"], i) > (v["f"] - v["i"]) / 2 for i, f in p.get("fora", []))


def fora_do_onibus(pid, ini, fim):
    """De `ini` a `fim` a pessoa estava em outro transporte: não ensina linha nenhuma."""
    _conferir_cidade()
    with _lock:
        p = _pessoa(pid)
        p["fora"] = [x for x in p.get("fora", []) if x[1] > fim - GUARDAR_DIAS * DIA] + [[round(ini), round(fim)]]
        p["viagens"] = [v for v in p["viagens"] if not _em_outro(p, v)]
    _salvar()


def era_onibus(pid, ini, fim):
    """A pessoa disse que aquele trecho era ônibus: volta a valer, e a viagem é lida de novo."""
    with _lock:
        p = _pessoa(pid)
        p["fora"] = [x for x in p.get("fora", []) if min(x[1], fim) <= max(x[0], ini)]
        p.update(ate=min(p["ate"], round(ini)), lido=min(p["lido"], round(ini)))
    _salvar()


# --------------------------------------------------------- 1. deslocamentos
def limpos(fixes):
    """Leituras utilizáveis, em ordem, sem repetir o lugar."""
    saida = []
    for f in sorted(fixes, key=lambda f: f.ts):
        if (f.acc or 0) > PRECISAO_M or (saida and (f.lat, f.lon) == (saida[-1].lat, saida[-1].lon)):
            continue
        saida.append(f)
    return saida


def _dist(a, b):
    return geo.haversine((a.lat, a.lon), (b.lat, b.lon))


def deslocamentos(u):
    """[(índice da saída, índice da chegada)] de cada deslocamento."""
    saida = []
    for i, (a, b) in enumerate(zip(u, u[1:])):
        if _dist(a, b) <= SALTO_M + (a.acc or 0) + (b.acc or 0):
            continue
        if b.ts - a.ts > LUGAR_S:
            continue                             # o celular sumiu: não se sabe quando a pessoa foi
        if saida and a.ts - u[saida[-1][1]].ts < FIM_S:
            saida[-1][1] = i + 1
        else:
            saida.append([i, i + 1])
    return [tuple(x) for x in saida]


# --------------------------------------------------------------- 2. caminho
def nota(d, acc):
    """ln(chance de ler a `d` metros da rota estando nela / estando em qualquer rua)."""
    s = math.hypot(SIGMA_M, min(acc or 0, 100))
    return max(NOTA_MIN, -d * d / (2 * s * s) - math.log(s * math.sqrt(2 * math.pi) * FUNDO))


def alinhar(fixes, rota):
    """(nota, [(índice da leitura, metros na rota)]) do trecho que melhor segue a rota.

    Alinhamento local: a caminhada das pontas fica de fora, e só vale andar para a frente.
    """
    tab, melhor = [], (0.0, None)
    for i, f in enumerate(fixes):
        col = []
        for s, d in rota.projecoes((f.lat, f.lon), 300):
            e = nota(d, f.acc)
            b = (e, None)
            for j in range(max(0, i - 1 - PULOS), i):
                dt = max(f.ts - fixes[j].ts, 1)
                for q, (sj, vj, _) in enumerate(tab[j]):
                    ds = s - sj
                    if ds < -NA_ROTA_M or ds / dt > VEL_MAX:
                        continue
                    v = vj + (e if ds >= MESMO_LUGAR_M or e < 0 else 0) - PULO * (i - j - 1)
                    if v > b[0]:
                        b = (v, (j, q))
            col.append((s, *b))
            if b[0] > melhor[0]:
                melhor = (b[0], (i, len(col) - 1))
        tab.append(col)
    caminho, x = [], melhor[1]
    while x:
        s, _, antes = tab[x[0]][x[1]]
        caminho.append((x[0], s))
        x = antes
    return melhor[0], caminho[::-1]


# ---------------------------------------------------------------- 3. espera
def esperou(u, i, li, s):
    """(parada, segundos, desde quando) da espera mais longa junto de um ponto da linha, ou None.

    `i` é a última leitura antes de andar e `s`, onde ela cai na rota.
    """
    melhor = None
    for p in li["paradas"]:
        if not s - 700 <= p["s"] <= s + 500:
            continue

        def perto(f):
            return geo.haversine((f.lat, f.lon), (p["lat"], p["lon"])) <= NO_PONTO_M + min(f.acc or 0, 50)
        fim = next((k for k in range(min(i + 1, len(u) - 1), -1, -1)
                    if u[i].ts - u[k].ts <= LUGAR_S and perto(u[k])), None)
        if fim is None:
            continue
        ini = fim
        while ini and perto(u[ini - 1]):
            ini -= 1
        dur = u[fim].ts - u[ini].ts
        # o GPS pode calar com a pessoa ali: o que diz se é um lugar é da chegada até a saída
        if max(dur, u[i].ts - u[ini].ts) < LUGAR_S and (melhor is None or dur > melhor[1]):
            melhor = (p, dur, u[ini].ts)
    return melhor


def _contagem(p):
    """`BASE` mais as viagens que a pessoa confirmou ou negou."""
    com_bus, bus, com_carro, carro = BASE["espera"]
    for v in p["viagens"]:
        r = _resposta(p, v)
        if r == "sim":
            com_bus, bus = com_bus + (v["espera"] >= ESPERA_S), bus + 1
        elif r == "nao":
            com_carro, carro = com_carro + (v["espera"] >= ESPERA_S), carro + 1
    return com_bus / bus, com_carro / carro


def chance(espera_s, contagem=None):
    """Chance de ter ido de ônibus, para um caminho que segue uma linha."""
    a, na, b, nb = BASE["segue"]
    pb, pc = contagem or (BASE["espera"][0] / BASE["espera"][1], BASE["espera"][2] / BASE["espera"][3])
    odds = (a / na) / (b / nb) * (pb / pc if espera_s >= ESPERA_S else (1 - pb) / (1 - pc))
    return odds / (1 + odds)


# ------------------------------------------------------- linhas que servem
def servem(a, b, its, tamanho=None):
    """Siglas que passam em `a` e depois em `b`, no sentido certo e sem dar uma volta muito maior."""
    achadas = {}
    for li in its:
        r = li["rota"]
        # basta uma variação da linha ter o ponto na lista: a cidade às vezes o esquece nas outras
        tem = [any(geo.haversine((x[0], x[1]), (p["lat"], p["lon"])) <= NA_ROTA_M for p in li["paradas"])
               for x in (a, b)]
        passa = [sb - sa for sa, _ in r.projecoes(a, NA_ROTA_M) for sb, _ in r.projecoes(b, NA_ROTA_M)
                 if sb - sa >= SEGUE_M and (tamanho is None or sb - sa <= 1.5 * tamanho)]
        x = achadas.setdefault(li["sigla"], [False, False, False])
        x[:] = x[0] or tem[0], x[1] or tem[1], x[2] or bool(passa)
    return sorted(s for s, x in achadas.items() if all(x))


def _saiu(c):
    """(índice, metros) da última leitura antes de andar, num caminho de `alinhar`."""
    return next((a for a, b in zip(c, c[1:]) if b[1] - a[1] > SALTO_M), c[0])


def reconhecer(u, ia, ib, its):
    """O deslocamento `u[ia]..u[ib]` como viagem numa linha, ou None se não segue nenhuma."""
    andou = sum(_dist(a, b) for a, b in zip(u[ia:ib], u[ia + 1:ib + 1]))
    if andou < MINIMO_M:
        return None
    de = max(0, ia - 2)
    fx = u[de:ib + 2]
    pontas = [(u[ia].lat, u[ia].lon), (u[ib].lat, u[ib].lon)]
    melhores = []
    for li in its:
        if not all(any(geo.haversine(x, (p["lat"], p["lon"])) <= A_PE_M for p in li["paradas"]) for x in pontas):
            continue
        n, c = alinhar(fx, li["rota"])
        if n >= SEGUE_NOTA and c[-1][1] - c[0][1] >= SEGUE_M and (c[-1][1] - c[0][1]) / andou >= SEGUE_COBRE:
            melhores.append((n, c, li))
    if not melhores:
        return None
    n, c, li = max(melhores, key=lambda x: x[0])
    k, s0 = _saiu(c)
    esperas = [esperou(u, de + k, outra, dict(d).get(k, d[0][1])) for _, d, outra in melhores]
    esp = max((x for x in esperas if x), key=lambda x: x[1], default=None)
    sobe = esp[0] if esp and esp[1] >= ESPERA_S else min(li["paradas"], key=lambda p: abs(p["s"] - s0))
    fim = c[-1][1]
    desce = min((p for p in li["paradas"] if s0 + SEGUE_M / 2 < p["s"] <= fim + SALTO_M), default=None,
                key=lambda p: geo.haversine((p["lat"], p["lon"]), pontas[1]))
    if not desce:
        return None
    pt = lambda p: {q: p[q] for q in ("cod", "nome", "lat", "lon")}      # noqa: E731
    a, b = (sobe["lat"], sobe["lon"]), (desce["lat"], desce["lon"])
    anda = fx[k].ts
    return {"i": round(anda), "f": round(u[ib].ts), "ponto": round(esp[2] if esp and esp[1] >= ESPERA_S else anda),
            "espera": round(esp[1]) if esp else 0, "nota": round(n, 1), "km": round((fim - s0) / 1000, 1),
            "a": pt(sobe), "b": pt(desce), "vel": velocidades(fx, c),
            "linhas": servem(a, b, its, fim - s0) or [li["sigla"]]}


# ------------------------------------------------------- mapa de uma viagem
def _andando(c):
    """O caminho da saída à primeira leitura já no fim: sem a espera e sem o tempo parado lá."""
    k, _ = _saiu(c)
    fim = next(i for i, s in c if s >= c[-1][1] - MESMO_LUGAR_M)
    return [(i, s) for i, s in c if k <= i <= fim]


def velocidades(fx, c):
    """[média km/h, pico km/h, minutos] entre a subida e a descida, ou None."""
    c = _andando(c)
    if len(c) < 2:
        return None
    dt = fx[c[-1][0]].ts - fx[c[0][0]].ts
    if dt <= 0:
        return None
    media = (c[-1][1] - c[0][1]) / dt
    trechos = [(s2 - s1) / (fx[j].ts - fx[i].ts) for (i, s1), (j, s2) in zip(c, c[1:]) if fx[j].ts - fx[i].ts >= PICO_S]
    return [round(3.6 * media), round(3.6 * max([media, *trechos])), max(1, round(dt / 60))]


def _hora_do_onibus(v, s):
    """Quando o ônibus da viagem `v` (de `voltas`) passou em `s`, ou None se não foi visto ali."""
    x = s / voltas.PASSO_M - .5
    i = math.floor(x)
    a, b = (v["t"][j] if 0 <= j < len(v["t"]) else None for j in (i, i + 1))
    a, b = (None if m is None or m < 0 else m for m in (a, b))
    if a is None and b is None:
        return None
    m = b if a is None else a if b is None else a + (b - a) * (x - i)
    return v["i"] + 60 * m


def _separados(v, s, ts):
    """Segundos entre a pessoa em `s` e o ônibus de `v` ali, ou None. Parado no ponto, ele fica
    minutos no mesmo trecho: vale de quando chegou até quando saiu."""
    hs = [h for h in (_hora_do_onibus(v, s + d) for d in (-voltas.PASSO_M, 0, voltas.PASSO_M)) if h is not None]
    return max(min(hs) - ts, ts - max(hs), 0) if hs else None


def junto(fx, c, viagens):
    """(viagem, maior diferença em s) do ônibus que fez o caminho junto com a pessoa, ou None.

    As pontas ficam de fora: na primeira leitura ela ainda espera, e na última já pode ter descido.
    """
    achados = []
    for v in viagens:
        ds = [(s, d) for i, s in c[1:-1] for d in [_separados(v, s, fx[i].ts)] if d is not None]
        if len(ds) >= JUNTO_N and ds[-1][0] - ds[0][0] >= JUNTO_M and max(d for _, d in ds) <= JUNTO_S:
            achados.append((v, max(d for _, d in ds)))
    return min(achados, key=lambda x: x[1], default=None)


def mapa(motor, pid, vista):
    """O caminho de uma viagem lido agora do HA, as velocidades e os sinais. O rastro não é gravado.

    None se a viagem não existe mais.
    """
    with _lock:
        v = next((dict(x) for x in _d["pessoas"].get(str(pid), {}).get("viagens", []) if x["i"] == vista), None)
    pessoa = motor._pessoa(str(pid))
    if not v or not pessoa:
        return None
    a, b = ((v[q]["lat"], v[q]["lon"]) for q in "ab")
    lido = ha.historico(pessoa.get("entidade"), v["i"] - 60, v["f"] + 60)
    fx = limpos([viagem.Fix(*x, None) for x in lido or []])
    siglas = {norm_sigla(s) for s in v["linhas"]}
    its = [li for li in _its_perto([a, b]) if norm_sigla(li["sigla"]) in siglas]
    feitos = []
    for li in its:
        n, c = alinhar(fx, li["rota"])
        if c and c[-1][1] - c[0][1] >= SEGUE_M / 2:
            feitos.append((n, _andando(c), li))
    feitos.sort(key=lambda x: -x[0])
    saida = {"ok": True, "gps": [], "rota": [], "vel": v.get("vel"), "sobe": a, "desce": b, "i": v["i"], "f": v["f"],
             "espera": v["espera"], "junto": None, "ritmo": None, "sem_gps": "" if feitos else "fora" if lido is None else "velho"}
    if feitos:
        _, c, li = feitos[0]
        saida["gps"] = [[round(f.lat, 5), round(f.lon, 5)] for f in fx[c[0][0]:c[-1][0] + 1]]
        saida["vel"] = velocidades(fx, c) or v.get("vel")
        if saida["vel"] and not v.get("vel"):
            with _lock:                          # reconhecida antes de o app guardar a velocidade
                for x in _d["pessoas"].get(str(pid), {}).get("viagens", []):
                    if x["i"] == vista:
                        x["vel"] = saida["vel"]
            _salvar()
        s0, s1, r = c[0][1], c[-1][1], li["rota"]
    else:
        # sem o GPS, a rota de uma linha que passa nos dois pontos
        s0, s1, r = next(((sa, sb, li["rota"]) for li in its for sa, _ in li["rota"].projecoes(a, NA_ROTA_M)
                          for sb, _ in li["rota"].projecoes(b, NA_ROTA_M) if sb - sa >= SEGUE_M), (0, 0, None))
    if r is not None:
        n = max(1, round((s1 - s0) / 40))
        saida["rota"] = [[round(x, 5) for x in r.ponto_em(s0 + (s1 - s0) * k / n)] for k in range(n + 1)]
    vistas, achados = set(), []
    for _, c, li in feitos:
        vs = [x for x in voltas.listar(voltas.chave(li["sigla"], li["cod_it"]), minhas=True)
              if x["i"] < v["f"] + VIU_S and x["f"] > v["i"] - VIU_S]
        if vs:
            vistas.add(motor.sigla_exib(li["sigla"]))
        x = junto(fx, c, vs)
        if x:
            achados.append((x[1], x[0]["v"], motor.sigla_exib(li["sigla"])))
    if achados:
        d, veiculo, sigla = min(achados)
        saida["junto"] = {"id": veiculo, "linha": sigla, "min": max(1, math.ceil(d / 60))}
    saida["vistas"] = sorted(vistas)
    if feitos and saida["vel"]:
        faixa = datetime.fromtimestamp(v["i"], motor.fuso()).hour // tempos.FAIXA_H
        for _, c, li in feitos:
            m = tempos.medido(li["sigla"], li["cod_it"], c[0][1], c[-1][1], faixa)
            if m:
                q = saida["vel"][2] * 60 / m[0]
                saida["ritmo"] = {"linha": motor.sigla_exib(li["sigla"]), "min": max(1, round(m[0] / 60)),
                                  "ok": RITMO[0] <= q <= RITMO[1]}
                break
    return saida


# ----------------------------------------------------- ler do Home Assistant
def _its_perto(lugares):
    return cidade.linhas(lambda s, ps: "", perto=lugares, raio=A_PE_M)


def ler(pessoa, agora, tz):
    """Lê o histórico novo de uma pessoa e guarda as viagens que terminaram. Devolve quantas."""
    _conferir_cidade()
    pid = str(pessoa["id"])
    with _lock:
        p = _pessoa(pid)
        lido, ate = p["lido"], p["ate"]
    ini, fixes = max(agora - HISTORICO_DIAS * DIA, min(lido, agora) - VOLTAR_S), []
    while ini < agora:                       # um dia por vez, para a resposta não ser grande demais
        fim = min(ini + DIA, agora)
        parte = ha.historico(pessoa.get("entidade"), ini, fim)
        if parte is None:
            return 0                         # HA fora do ar: tenta de novo na próxima
        fixes += [viagem.Fix(*x, None) for x in parte]
        ini = fim
    u, novas = limpos(fixes), []
    for ia, ib in deslocamentos(u):
        if u[ib].ts <= ate or agora - u[ib].ts < FIM_S:
            continue
        v = reconhecer(u, ia, ib, _its_perto([(u[ia].lat, u[ia].lon), (u[ib].lat, u[ib].lon)]))
        ate = max(ate, u[ib].ts)
        if v:
            novas.append(v)
        time.sleep(.05)                      # as outras contas do app vêm primeiro
    velho = agora - GUARDAR_DIAS * DIA
    with _lock:
        if _d["pessoas"].get(pid) is not p:
            return 0                         # desligou o aprendizado enquanto lia
        novas = [v for v in novas if not _em_outro(p, v)]
        dias = {datetime.fromtimestamp(f.ts, tz).date().isoformat() for f in fixes}
        corte = datetime.fromtimestamp(velho, tz).date().isoformat()
        p.update(lido=round(agora), ate=ate, dias=sorted(d for d in dias | set(p["dias"]) if d >= corte),
                 # um deslocamento que continuou depois de uma pausa no GPS troca o pedaço já anotado
                 viagens=[v for v in p["viagens"] if v["f"] > velho and not any(
                     v["i"] <= x["f"] and x["i"] <= v["f"] for x in novas)] + novas)
    _salvar()
    return len(novas)


def pronta():
    """Já conhece o caminho de quase todas as linhas? Antes disso, uma viagem lida seria perdida."""
    if not api.liberada():
        return False
    n = cidade.andamento()
    return bool(n["total"]) and n["vistas"] >= .95 * n["total"]


def laco(motor):
    while True:
        try:
            for pessoa in list(motor.cfg.get("pessoas", [])) if pronta() else []:
                # desligada ou apagada enquanto lia as outras: não volta
                if pessoa in motor.cfg["pessoas"] and pessoa.get("aprender", True) and pessoa.get("entidade"):
                    n = ler(pessoa, time.time(), motor.fuso())
                    if n:
                        motor.registrar(f"{pessoa['nome']}: {n} " + (
                            "viagem reconhecida pelo GPS" if n == 1 else "viagens reconhecidas pelo GPS"))
        except Exception as e:
            log.warning("rotinas: %s", e)
        time.sleep(LER_S)


# --------------------------------------------------------------- 4. rotina
def wilson(k, n, z=WILSON_Z):
    """Limite inferior de Wilson para `k` em `n`."""
    if not n:
        return 0.0
    p, z2 = k / n, z * z
    return (p + z2 / (2 * n) - z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))) / (1 + z2 / n)


def _mesmo(a, b):
    return geo.haversine((a["lat"], a["lon"]), (b["lat"], b["lon"])) <= MESMO_PONTO_M


def _mesma_ida(x, y):
    return _mesmo(x["a"], y["a"]) and _mesmo(x["b"], y["b"])


def _desta(q, v):
    """A resposta `q` foi dada para a viagem `v`? Por sobreposição, porque reler o GPS muda os segundos."""
    return "i" in q and min(q["f"], v["f"]) - max(q["i"], v["i"]) > (v["f"] - v["i"]) / 2


def _da_viagem(p, v):
    """A resposta dada só para esta viagem: "sim", "nao", "nada" (desfeita) ou None."""
    return next((q["r"] for q in reversed(p["respostas"]) if _desta(q, v)), None)


def _resposta(p, v):
    """O que a pessoa já disse: "sim", "nao" ou None. A da viagem ganha da do caminho.

    Até a 0.572.0 a resposta de uma viagem era guardada no caminho, com `min` 0: vale só para o que já tinha acontecido.
    """
    r = _da_viagem(p, v)
    if r:
        return None if r == "nada" else r
    return next((q["r"] for q in reversed(p["respostas"]) if "i" not in q and q["r"] in ("sim", "nao")
                 and _mesma_ida(q, v) and (q["min"] or v["i"] <= q["ts"])), None)


def _grupos(viagens):
    """Viagens com as mesmas pontas e a até `FAIXA_MIN` da mediana, das mais repetidas para as menos."""
    pares = []
    for v in viagens:
        g = next((g for g in pares if _mesma_ida(g[0], v)), None)
        if g:
            g.append(v)
        else:
            pares.append([v])
    saida = []
    for g in pares:
        while g:
            # a faixa de duas horas com mais dias diferentes
            junto = max(([w for w in g if 0 <= w["min"] - v["min"] <= 2 * FAIXA_MIN] for v in g),
                        key=lambda x: (len({w["dia"] for w in x}), len(x)))
            meio = statistics.median(w["min"] for w in junto)
            junto = [w for w in junto if abs(w["min"] - meio) <= FAIXA_MIN]
            if not junto:
                break
            saida.append(junto)
            g = [w for w in g if w not in junto]
    return saida


def _regular(g, dias, agora):
    """(dias da semana, k, n, limite de Wilson) do melhor conjunto de dias, ou None."""
    meus, meio = {w["dia"] for w in g}, statistics.median(w["min"] for w in g)
    vistos = {d for d in dias if min(meus) <= d <= agora.date()}
    if agora.hour * 60 + agora.minute < meio + FAIXA_MIN:
        vistos.discard(agora.date())             # hoje ainda pode acontecer
    vistos |= meus
    tipo = saidas.tipo_do_dia

    def medir(serve):
        k, n = sum(map(serve, meus)), sum(map(serve, vistos))
        return k, n, wilson(k, n)
    k, n, w = medir(lambda d: tipo(d) == 0)
    if k >= DIAS_MIN and w >= WILSON_MIN:
        # dia da semana visto duas vezes e nunca usado fica de fora
        uteis = [x for x in range(5) if any(d.weekday() == x for d in meus) or sum(
            d.weekday() == x and tipo(d) == 0 for d in vistos) < 2]
        return uteis, k, n, w
    achados = []
    for x in range(7):
        t = max(0, x - 4)
        r = medir(lambda d: tipo(d) == 2 if x == 6 else d.weekday() == x and tipo(d) == t)
        if r[0] >= DIAS_MIN and r[2] >= WILSON_MIN:
            achados.append((x, *r))
    if achados:
        return ([x[0] for x in achados], sum(x[1] for x in achados), sum(x[2] for x in achados),
                min(x[3] for x in achados))
    return None


def _hhmm(m):
    return "%02d:%02d" % divmod(int(m) % 1440, 60)


def _hora_livre(g):
    """Hora para "fico livre às": um pouco antes das chegadas mais cedo ao ponto."""
    xs = sorted(w["chega"] for w in g)
    return max(0, int(xs[len(xs) // 4] - 10) // 10 * 10)


def _trajeto_que_cobre(trajetos, pid, b, dias, minuto, margem):
    """O trajeto da pessoa que já serve a esta rotina, mesmo desligado, ou None."""
    base = datetime(2000, 1, 1)
    alvo = base + timedelta(minutes=minuto)
    for t in trajetos:
        d = t.get("destino") or {}
        if str(t.get("pessoa")) != pid or d.get("lat") is None:
            continue
        if geo.haversine((d["lat"], d["lon"]), (b["lat"], b["lon"])) > MESMO_DESTINO_M:
            continue
        if not set(dias) & set(t.get("dias") or range(7)):
            continue
        for h in map(viagem._hhmm, t.get("horarios") or []):
            if h is None:
                continue
            ini, fim = viagem.janela(t.get("tipo_horario") or "ponto", base + timedelta(minutes=h), margem,
                                     bool(t.get("zona_saida")))
            if ini - timedelta(hours=1) <= alvo <= fim + timedelta(hours=1):
                return t
    return None


def rotinas(pid, cfg, agora_ts, tz):
    """As rotinas de uma pessoa, cada uma com o `estado`:

    "juntando" (faltam dias), "perguntar" (repete, mas pode ser carro), "sugerir", "trajeto" (já
    existe) ou "recusada".
    """
    _conferir_cidade()
    pid = str(pid)
    with _lock:
        p = json.loads(json.dumps(_pessoa(pid))) if pid in _d["pessoas"] else None
        fora = set(_d["fora"])
    if not p:
        return []
    agora = datetime.fromtimestamp(agora_ts, tz)
    corte = (agora - timedelta(days=JANELA_DIAS)).date()
    dias = {d for d in (datetime.fromisoformat(x).date() for x in p["dias"]) if d >= corte}
    peso, vs = _contagem(p), []
    for v in p["viagens"]:
        t, c, r = datetime.fromtimestamp(v["i"], tz), datetime.fromtimestamp(v["ponto"], tz), _resposta(p, v)
        if t.date() < corte or r == "nao":
            continue
        minuto = t.hour * 60 + t.minute
        vs.append({**v, "dia": t.date(), "min": minuto, "p": 1.0 if r == "sim" else chance(v["espera"], peso),
                   "chega": minuto - (v["i"] - v["ponto"]) // 60 if c.date() == t.date() else 0})
    margem, saida = float(cfg["ajustes"].get("janela_saida_min", 30)), []
    certas = _grupos([v for v in vs if v["p"] >= CERTA])
    achadas = [(g, _regular(g, dias, agora), True) for g in certas]
    # o que se repete mas não dá para saber se é ônibus
    achadas += [(g, r, False) for g in _grupos([v for v in vs if v["p"] >= DUVIDA]) for r in [_regular(g, dias, agora)]
                if r and any(v["p"] < CERTA for v in g) and not any(
                    r2 and _mesma_ida(g2[0], g[0]) and g2[0] in g for g2, r2, _ in achadas)]
    for g, r, certa in achadas:
        if not r and any(not c and _mesma_ida(g2[0], g[0]) and any(w["i"] == g[0]["i"] for w in g2)
                         for g2, _, c in achadas):
            continue                             # a pergunta já fala deste caminho
        ult = max(g, key=lambda w: w["i"])
        if agora_ts - ult["i"] > SEM_USO_DIAS * DIA:
            continue
        meio = statistics.median(w["min"] for w in g)
        linhas = sorted({s for w in sorted(g, key=lambda w: -w["i"])[:5] for s in w["linhas"]
                         if norm_sigla(s) not in fora})
        x = {"a": ult["a"], "b": ult["b"], "min": round(meio), "linhas": linhas, "ultima": ult["i"],
             "k": r[1] if r else len({w["dia"] for w in g}), "n": r[2] if r else None,
             "w": round(r[3], 2) if r else None, "dias": r[0] if r else [], "hora": _hhmm(_hora_livre(g))}
        t = _trajeto_que_cobre(cfg.get("trajetos", []), pid, x["b"], r[0] if r else range(7), meio, margem)
        recusa = any(q["r"] == "recusada" and _mesma_ida(q, x) and abs(q["min"] - meio) <= 2 * FAIXA_MIN
                     and agora_ts - q["ts"] < RECUSA_DIAS * DIA for q in p["respostas"])
        x["estado"] = "trajeto" if t else "juntando" if not r else "perguntar" if not certa else \
            "recusada" if recusa else "sugerir"
        x["trajeto"] = {"id": t["id"], "escolheu": bool(t.get("linhas")), "ativo": t.get("ativo", True)} if t else None
        x["id"] = hashlib.sha256(f"{pid}|{x['a']['cod']}|{x['b']['cod']}|{x['min'] // 30}|{certa}".encode()).hexdigest()[:10]
        if x["estado"] != "juntando" or r or x["k"] >= 2:
            saida.append(x)
    ordem = ("perguntar", "sugerir", "trajeto", "juntando", "recusada")
    return sorted(saida, key=lambda x: (ordem.index(x["estado"]), -x["k"]))


def _guardadas(pid, cfg, agora_ts, tz):
    """`rotinas`, refeitas no máximo uma vez por minuto."""
    with _lock:
        c = _conta.get(str(pid))
    if not c or not 0 <= agora_ts - c[0] < VALE_S:
        c = (agora_ts, rotinas(pid, cfg, agora_ts, tz))
        with _lock:
            _conta[str(pid)] = c
    return c[1]


def _aprende(cfg):
    return [p for p in cfg.get("pessoas", []) if p.get("aprender", True)]


def _acompanha(r):
    """A rotina faz o app acompanhar linhas? Com trajeto, só se ele não escolheu as dele."""
    t = r["trajeto"]
    return r["estado"] == "sugerir" or bool(t and r["n"] and t["ativo"] and not t["escolheu"])


def linhas_agora(cfg, agora_ts, tz):
    """Siglas das linhas aprendidas que estão na hora da rotina: fora dela, não há consulta."""
    if not _d["pessoas"]:
        return set()
    agora, saida = datetime.fromtimestamp(agora_ts, tz), set()
    dia = 6 if saidas.tipo_do_dia(agora.date()) == 2 else agora.weekday()
    minuto = agora.hour * 60 + agora.minute
    for p in _aprende(cfg):
        for r in _guardadas(p["id"], cfg, agora_ts, tz):
            if _acompanha(r) and dia in r["dias"] and abs(minuto - r["min"]) <= FAIXA_MIN:
                saida |= {norm_sigla(s) for s in r["linhas"]}
    return saida


# ----------------------------------------------------------- tela e respostas
def mudou():
    """Trajeto ou pessoa salva: a próxima leitura refaz a conta."""
    with _lock:
        _conta.clear()


def responder(pid, rid, acao, cfg, agora_ts, tz, linha=None, vista=None):
    """"sim"/"nao" (é de ônibus?), "recusada" (não quero o trajeto), "desfazer" (uma viagem) ou "tirar" (uma linha).

    `rid` é a rotina, e a resposta vale para o caminho; `vista`, a hora de uma viagem, e vale só para ela.
    """
    if acao == "tirar":
        if not linha:
            return False
        s = norm_sigla(linha)
        with _lock:
            if s not in _d["fora"]:
                _d["fora"].append(s)
        _salvar()
        return True
    if vista is not None:
        if acao not in ("sim", "nao", "desfazer"):
            return False
        with _lock:
            p = _d["pessoas"].get(str(pid), {})
            v = next((v for v in p.get("viagens", []) if v["i"] == vista), None)
            if not v:
                return False
            p["respostas"] = [q for q in p["respostas"] if not _desta(q, v)
                              and q.get("i", agora_ts) > agora_ts - GUARDAR_DIAS * DIA]
            if acao != "desfazer" or _resposta(p, v):      # desfeita, mas o caminho ainda tem resposta
                p["respostas"].append({"r": "nada" if acao == "desfazer" else acao, "a": v["a"], "b": v["b"], "min": 0,
                                       "i": v["i"], "f": v["f"], "ts": round(agora_ts)})
        _salvar()
        return True
    r = next((x for x in rotinas(pid, cfg, agora_ts, tz) if x["id"] == rid), None)
    if not r or acao not in ("sim", "nao", "recusada"):
        return False
    with _lock:
        p = _pessoa(pid)
        p["respostas"] = [q for q in p["respostas"] if "i" in q or not (
            _mesma_ida(q, r) and (q["r"] == "recusada") == (acao == "recusada")
            and (acao != "recusada" or abs(q["min"] - r["min"]) <= FAIXA_MIN))]
        p["respostas"].append({"r": acao, "a": r["a"], "b": r["b"], "min": r["min"], "ts": round(agora_ts)})
    _salvar()
    return True


def acompanhar_de_novo(sigla):
    """A pessoa marcou a linha à mão: ela pode voltar a ser aprendida."""
    s = norm_sigla(sigla)
    with _lock:
        if s not in _d["fora"]:
            return
        _d["fora"].remove(s)
    _salvar()


def tela(motor, agora_ts, quem=None):
    """Rotinas e viagens reconhecidas de cada pessoa. `quem` é a pessoa que abriu a tela."""
    cfg, tz, nome = motor.cfg, motor.fuso(), motor.sigla_exib
    minhas, saida = {norm_sigla(s) for s in motor.linhas_marcadas()}, []
    for p in _aprende(cfg):
        rs = _guardadas(p["id"], cfg, agora_ts, tz)
        with _lock:
            d = json.loads(json.dumps(_d["pessoas"].get(str(p["id"])) or {}))
        peso = _contagem(d) if d else None
        vs = []
        for v in sorted(d.get("viagens", []), key=lambda v: -v["i"])[:20]:
            r = _resposta(d, v)
            vs.append({**v, "linhas": [nome(s) for s in v["linhas"]], "resposta": r, "so_esta": bool(r and _da_viagem(d, v)),
                       "chance": round(100 * (1 if r == "sim" else 0 if r == "nao" else chance(v["espera"], peso)))})
        saida.append({"id": p["id"], "nome": p["nome"], "eu": p["id"] == quem, "lido": d.get("lido") or None,
                      "dias": len(d.get("dias", [])), "viagens": vs, "rotinas": [
            {**r, "horario": _hhmm(r["min"]), "linhas": [nome(s) for s in r["linhas"]],
             "aprendidas": [nome(s) for s in r["linhas"] if _acompanha(r) and norm_sigla(s) not in minhas]}
            for r in rs]})
    return {"ok": True, "pessoas": saida, "dias_min": DIAS_MIN, "certa": round(CERTA * 100),
            "sem_cidade": not pronta()}

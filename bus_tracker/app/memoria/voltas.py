"""Guarda cada viagem dos ônibus: por onde passou, o que pulou e a que horas.

`percurso` e `tempos` somam tudo e por isso não dizem se a linha deixa de ir a um
lugar em certo horário. Aqui cada viagem é um registro separado, com a rota dividida
em trechos de 100 m. Cada trecho fica com um de três valores:

- passou: o ônibus foi visto nele, ou logo antes e logo depois;
- pulou: há prova de que não foi (andou por fora da rota, voltou antes do fim ou
  reapareceu adiante cedo demais para ter feito o caminho);
- sem leitura: a posição ficou congelada ou o ônibus sumiu. Nunca vira "pulou".

Também guarda cada saída da rota ("x": onde saiu, onde voltou, quando e por onde) e os
trechos em que ficou sem leitura ("g"), que é de onde `desvios` tira o caminho real.

Persistência: `<DIR_DADOS>/voltas.jsonl`, uma viagem por linha.
"""

import json
import logging
import os
import threading
import time

from app.base import geo

log = logging.getLogger("bus_tracker.voltas")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ = os.path.join(DIR_DADOS, "voltas.jsonl")

PASSO_M = 100
NA_ROTA_M = 60          # até aqui está na rua da rota
FORA_M = 120            # daqui em diante está por fora; entre os dois, não prova nada
RECUO_M = 150           # GPS para trás até isso é ruído
CONTINUO_M = 750        # avanço que cabe entre duas leituras
CONTINUO_S = 120
VEL_MAX_MS = 25.0       # mais rápido que isso não fez o caminho
VEL_VOLTA_MS = 15.0
ATALHO_M = 300          # quanto o caminho pulado precisa ser maior que a reta
CAUDA_M = 600           # faltando menos que isso, chegou ao fim
CONFIRMA_M = 500        # quanto precisa andar na viagem nova para confirmar a volta
SUMIU_S = 1800
MIN_M = 1000            # viagem vista por menos que isso não é gravada
GUARDAR_S = 120 * 24 * 3600
JANELA_S = 45 * 24 * 3600
MAX_DESVIO = 80         # posições fora da rota guardadas por viagem
MAX_SAIDAS = 12         # saídas da rota por viagem

_lock = threading.RLock()
_viagens = []           # terminadas: {"k","v","i","f","c","t","d","x","g"}
_fora = {}              # chave -> viagens importadas (`compartilhar`); nunca vão para o disco daqui
_abertas = {}           # veículo -> viagem em andamento
_pendentes = {}         # veículo -> viagem que parou antes do fim, à espera de prova


def chave(sigla, cod_it):
    return f"{(sigla or '').upper().lstrip('0') or '0'}|{int(cod_it)}"


# ------------------------------------------------------------------ disco
def carregar():
    limite, lidas, total = time.time() - GUARDAR_S, [], 0
    try:
        with open(ARQ, encoding="utf-8") as f:
            for linha in f:
                total += 1
                try:
                    v = json.loads(linha)
                    if v["i"] > limite and isinstance(v["t"], list):
                        lidas.append(v)
                except (ValueError, KeyError, TypeError):
                    continue        # linha cortada por queda de energia
    except FileNotFoundError:
        return
    except Exception as e:
        log.warning("não li voltas.jsonl: %s", e)
        return
    with _lock:
        _viagens[:] = lidas
    if len(lidas) < total:
        try:
            with open(ARQ + ".novo", "w", encoding="utf-8") as f:
                f.writelines(json.dumps(v, separators=(",", ":")) + "\n" for v in lidas)
            os.replace(ARQ + ".novo", ARQ)
        except Exception as e:
            log.warning("não limpei voltas.jsonl: %s", e)


def _gravar(v):
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        with open(ARQ, "a", encoding="utf-8") as f:
            f.write(json.dumps(v, separators=(",", ":")) + "\n")
    except Exception as e:
        log.warning("não gravei a viagem: %s", e)


def limpar():
    with _lock:
        _viagens.clear()
        _fora.clear()
        _abertas.clear()
        _pendentes.clear()


def fechar_todas():
    """Grava o que está em andamento, como foi visto até agora (ao desligar)."""
    with _lock:
        for v in list(_pendentes.values()) + list(_abertas.values()):
            _guardar(v)
        _abertas.clear()
        _pendentes.clear()


def listar(k, janela_s=JANELA_S, minhas=False):
    """As viagens de um itinerário; `minhas` deixa de fora as importadas."""
    limite = time.time() - janela_s
    with _lock:
        return [v for v in _viagens if v["k"] == k and v["i"] > limite] + (
            [] if minhas else [v for v in _fora.get(k, ()) if v["i"] > limite])


def minhas():
    with _lock:
        return list(_viagens)


def por_de_fora(viagens):
    with _lock:
        _fora.clear()
        for v in viagens:
            _fora.setdefault(v["k"], []).append(v)


def desde():
    """Início (ts) da viagem mais antiga guardada por este app, ou None."""
    with _lock:
        return min((v["i"] for v in _viagens), default=None)


def chaves():
    with _lock:
        return {v["k"] for v in _viagens}


# --------------------------------------------------------------- gravação
def _abrir(veiculo, k, rota, pos, ts):
    v = {"k": k, "v": str(veiculo), "rota": rota, "s": None,
         "cand": rota.projecoes(pos, NA_ROTA_M), "pos": pos,
         "desde": ts,           # quando chegou nesta posição
         "ts": ts,              # última leitura nela
         "marcas": {}, "fora": [], "desvio": [], "recuo": None,
         "sol": [],             # posições a mais de NA_ROTA_M desde que saiu da rota
         "x": [], "g": []}
    _abertas[veiculo] = v
    _depois_da_pendente(veiculo, pos, ts)
    return v


def _depois_da_pendente(veiculo, pos, ts):
    if veiculo in _pendentes:
        _pendentes[veiculo]["fora"].append((ts, pos))


def varrer(agora):
    """Grava as viagens de ônibus que saíram do mapa."""
    with _lock:
        for grupo in (_pendentes, _abertas):
            for vid in [x for x, v in grupo.items() if agora - v["ts"] > SUMIU_S]:
                _guardar(grupo.pop(vid))


def _marcar(v, a, b, ta, tb, passou, pontas=True):
    """Trechos entre a e b (m), com a hora estimada de cada um."""
    ia, ib = int(a // PASSO_M), int(b // PASSO_M)
    if not pontas:
        ia, ib = ia + 1, ib - 1
    for i in range(ia, ib + 1):
        if i in v["marcas"]:
            continue
        x = min(max((i + 0.5) * PASSO_M, a), b)
        v["marcas"][i] = (ta + (tb - ta) * ((x - a) / (b - a) if b > a else 0), passou)


def _fechar_saida(v, s1=None, ts1=None):
    """Guarda a saída da rota em andamento; sem `s1`, ele não foi visto voltando."""
    if v["fora"] and v["sol"] and v["s"] is not None and len(v["x"]) < MAX_SAIDAS:
        v["x"].append((v["s"], s1, v["ts"], ts1, v["sol"]))
    v["sol"] = []


def fora_agora(veiculo):
    """Saída da rota em andamento: {"k", "s0", "t0", "pos0", "pts": [(ts, pos)]}, ou None."""
    with _lock:
        v = _abertas.get(veiculo)
        if not v or v["s"] is None or not v["sol"]:
            return None
        return {"k": v["k"], "s0": v["s"], "t0": v["ts"], "pos0": v["pos"], "pts": list(v["sol"])}


def _guardar(v):
    _fechar_saida(v)
    vistos = [i for i, (_, passou) in v["marcas"].items() if passou]
    if v["s"] is None or (max(vistos) - min(vistos)) * PASSO_M < MIN_M:
        return
    ini = min(v["marcas"][i][0] for i in vistos)
    n = int(v["rota"].comprimento // PASSO_M) + 1
    t = [None] * n
    for i, (ts, passou) in v["marcas"].items():
        if 0 <= i < n:
            m = max(0, round((ts - ini) / 60))
            t[i] = m if passou else -1 - m
    feita = {"k": v["k"], "v": v["v"], "i": round(ini),
             "f": round(max(v["marcas"][i][0] for i in vistos)),
             "c": round(v["rota"].comprimento), "t": t}
    if v["desvio"]:
        feita["d"] = v["desvio"]
    # sempre presente, mesmo vazio: diz que esta viagem foi gravada com as saídas da rota
    feita["x"] = [[round(s0), None if s1 is None else round(s1), round(t0 - ini),
                   None if t1 is None else round(t1 - ini),
                   [[round(p[0], 5), round(p[1], 5), round(ts - ini)] for ts, p in pts]]
                  for s0, s1, t0, t1, pts in v["x"]]
    feita["g"] = [[round(a), round(b)] for a, b in v["g"]]
    _viagens.append(feita)
    _gravar(feita)


def _encerrar(veiculo, v, esperar):
    """Fecha a viagem; se parou antes do fim, espera ver o que o ônibus faz."""
    if v["s"] is None or v["s"] - v["ini"][0] < CONFIRMA_M:
        return                      # curta demais; a pendente segue à espera
    velha = _pendentes.pop(veiculo, None)
    if velha:
        _guardar(velha)
    if esperar:
        _pendentes[veiculo] = v
    else:
        _guardar(v)


def _confirmar(veiculo, v):
    """A viagem nova andou o bastante: decide se a anterior voltou antes do fim."""
    ant = _pendentes.pop(veiculo, None)
    if not ant:
        return
    falta = ant["rota"].comprimento - ant["s"]
    ini_s, ini_pos, ini_ts = v["ini"]
    # maior intervalo sem ver o ônibus andar, entre a rota antiga e a viagem nova
    horas = [ant["desde"]] + [ts for ts, _ in ant["fora"] if ts < ini_ts] + [ini_ts]
    espera = max(b - a for a, b in zip(horas, horas[1:]))
    seguiu = any(s > ant["s"] + RECUO_M for pos in [p for _, p in ant["fora"]] + [v["pos"]]
                 for s, _ in ant["rota"].projecoes(pos, NA_ROTA_M))
    # não deu tempo de ir ao fim e voltar, nem está mais adiante na rota antiga
    if falta > CAUDA_M and not seguiu and espera < 2 * falta / VEL_VOLTA_MS:
        _marcar(ant, ant["s"], ant["rota"].comprimento + PASSO_M, ant["ts"], ant["ts"], False, False)
        if ini_s > CAUDA_M and geo.haversine(ini_pos, ant["pos"]) <= CONFIRMA_M:
            for i in range(int(ini_s // PASSO_M)):
                v["marcas"].setdefault(i, (ini_ts, False))
    _guardar(ant)


def registrar(veiculo, sigla, cod_it, rota, pos, ts):
    """Recebe cada leitura do ônibus. Posição repetida não é informação nova."""
    k = chave(sigla, cod_it)
    with _lock:
        v = _abertas.get(veiculo)
        if v and (v["k"] != k or ts - v["ts"] > SUMIU_S or v["rota"].comprimento != rota.comprimento):
            _encerrar(veiculo, v, ts - v["ts"] <= SUMIU_S)
            v = None
        if not v:
            _abrir(veiculo, k, rota, pos, ts)
            return
        if geo.haversine(v["pos"], pos) <= 20:
            v["ts"] = ts
            return
        _avancar(veiculo, v, pos, ts)


def _avancar(veiculo, v, pos, ts):
    cands = v["rota"].projecoes(pos, NA_ROTA_M)
    if v["s"] is None:
        # rua com ida e volta: só a segunda posição diz em qual das passagens ele está
        pares = [(b - a, a, b) for a, _ in v["cand"] for b, _ in cands if 30 < b - a <= 2000]
        if pares:
            _, a, b = min(pares)
            v["ini"] = (a, v["pos"], v["ts"])
            v["s"] = a
            _passo(v, b, pos, ts)
        else:
            v.update(cand=cands, pos=pos, desde=ts, ts=ts)
            _depois_da_pendente(veiculo, pos, ts)
        return
    if not cands:
        if len(v["sol"]) < MAX_DESVIO and (not v["sol"] or geo.haversine(v["sol"][-1][1], pos) > 20):
            v["sol"].append((ts, pos))
        if v["rota"].projetar(pos)[1] >= FORA_M:
            v["fora"].append((ts, pos))
            if len(v["desvio"]) < MAX_DESVIO:
                v["desvio"].append([round(pos[0], 5), round(pos[1], 5)])
        return
    frente = [s for s, _ in cands if s >= v["s"] - RECUO_M]
    if not frente:
        if v["recuo"] is None:
            v["recuo"] = (pos, ts)          # pode ser um erro de GPS isolado
            return
        # voltou para trás de verdade: é outra viagem
        (p0, t0) = v["recuo"]
        _encerrar(veiculo, v, True)
        nova = _abrir(veiculo, v["k"], v["rota"], p0, t0)
        _avancar(veiculo, nova, pos, ts)
        return
    _passo(v, max(min(frente), v["s"]), pos, ts)
    if v["s"] - v["ini"][0] >= CONFIRMA_M:
        _confirmar(veiculo, v)


def _passo(v, s, pos, ts):
    a, ds, dt = v["s"], s - v["s"], max(1.0, ts - v["desde"])
    reta = geo.haversine(v["pos"], pos)
    fora = v["fora"]
    if fora:
        _fechar_saida(v, s, ts)
        # saiu da rota e voltou adiante; com sinal contínuo nas pontas, pulou
        if len(fora) >= 2 and fora[0][0] - v["ts"] <= CONTINUO_S and ts - fora[-1][0] <= CONTINUO_S:
            _marcar(v, a, s, v["ts"], ts, False, False)
    elif ds / dt > VEL_MAX_MS:
        if ds - reta > ATALHO_M and reta / dt <= VEL_MAX_MS:
            _marcar(v, a, s, v["ts"], ts, False, False)
    elif ds <= CONTINUO_M or dt <= CONTINUO_S:
        _marcar(v, a, s, v["ts"], ts, True)
    if not fora and ts - v["desde"] > CONTINUO_S:
        v["g"].append((a, s))       # não dá para dizer por onde andou neste intervalo
    v["sol"] = []
    # as pontas foram vistas
    v["marcas"].setdefault(int(a // PASSO_M), (v["ts"], True))
    v["marcas"].setdefault(int(s // PASSO_M), (ts, True))
    v.update(s=s, pos=pos, desde=ts, ts=ts, fora=[], recuo=None)

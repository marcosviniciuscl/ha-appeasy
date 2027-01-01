"""Quanto falta a pé e em que ritmo, pelo contador de passos do celular.

Andando com o celular no bolso, o iPhone fica 10 min ou mais sem mandar GPS, mas o contador de
metros (`sensor.<celular>_distance`) continua chegando. A conta:

- metros que faltam, R: GPS de até `GPS_NOVO_S` vale a distância pelas ruas. Com GPS mais velho,
  ou ainda no local de saída,
  R = L - m, onde L é a mediana dos metros que a pessoa andou daquele local até aquele ponto
  (com `MIN_CAMINHADAS` gravadas) e m é o que já andou. Sem L, é uma faixa: entre a distância da
  última posição menos o que andou desde ela e a distância inteira.
  A leitura do contador também atrasa: andando, o melhor caso desconta v vezes esse atraso.
- ritmo: (metros dos últimos `JANELA_S` + v0 * `PESO_S`) / (segundos medidos + `PESO_S`), com v0
  sendo o ritmo habitual. Parada, vale v0.
- tempo: os próximos `JANELA_S` nesse ritmo e o resto do caminho em v0. Uma parada no começo da
  caminhada, levada até o fim dela, chegou a errar 10 min.

Só responde às entidades (`entidades.py`): avisos e tela usam `Motor._a_pe`.

Persistência: `<DIR_DADOS>/caminhadas.json`, com metros, segundos, ponto e nome do local de saída.
Nenhuma posição é guardada, e nada daqui vai no arquivo de compartilhar.
"""

import json
import logging
import os
import statistics
import threading
import time

from app.base import store

log = logging.getLogger("bus_tracker.caminhada")

ARQ = os.path.join(os.environ.get("DIR_DADOS", "/data"), "caminhadas.json")

GPS_NOVO_S = 60
JANELA_S = 300
PESO_S = 120
MIN_CAMINHADAS = 3
MAX_CAMINHADAS = 10       # por local e ponto; as mais novas
ANDANDO_M = 50            # menos que isso na janela é estar parado
FOLGA_L = 1.15            # andou mais que isso de L: foi por outro caminho
CORRIGE_M = 50
ATRASO_S = 300            # o contador pode ficar uns 4 min sem chegar com a pessoa andando
CHEGOU_M = 15             # o fim da caminhada é quando faltavam só estes metros
MIN_M, MAX_M = 150, 5000
CURVAS = (0.8, 2.5)       # metros andados sobre a linha reta; fora disso não foi a pé
VEL = (0.5, 2.5)          # m/s de quem anda; fora disso o ritmo não é aprendido
MAX_S = 2 * 3600          # uma saída mais velha que isso não é desta caminhada
AMOSTRAS_S = 90 * 60
GRAVAR_S = 60

_lock = threading.RLock()
_pessoas = {}             # pessoa_id -> {"total", "bruto", "amostras", "saida", "feitas"}
_gravado = {"ts": 0.0, "txt": ""}


def limpar():
    with _lock:
        _pessoas.clear()
        _gravado.update(ts=0.0, txt="")


def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
        with _lock:
            _pessoas.clear()
            for pid, p in d.items():
                _pessoas[pid] = {"total": float(p["total"]), "bruto": p["bruto"],
                                 "amostras": [[float(t), float(m)] for t, m in p["amostras"]],
                                 "saida": p["saida"], "feitas": list(p["feitas"])}
    except FileNotFoundError:
        pass
    except Exception as e:
        with _lock:
            _pessoas.clear()
        log.warning("caminhadas.json inválido (%s); recomeçando", e)


def salvar(force=False):
    with _lock:
        if not force and time.time() - _gravado["ts"] < GRAVAR_S:
            return
        txt = json.dumps(_pessoas, separators=(",", ":"))
        if txt != _gravado["txt"] and store._gravar(ARQ, txt):
            _gravado["txt"] = txt
        _gravado["ts"] = time.time()


def esquecer_fora(ids):
    """Apaga o que é de quem saiu da lista de pessoas."""
    with _lock:
        for pid in [p for p in _pessoas if p not in ids]:
            del _pessoas[pid]


def _de(pid):
    return _pessoas.setdefault(str(pid), {"total": 0.0, "bruto": None, "amostras": [],
                                          "saida": None, "feitas": []})


def contar(pid, ts, metros):
    """Leitura do contador do dia, que volta a zero à meia-noite."""
    with _lock:
        p = _de(pid)
        am = p["amostras"]
        if am and ts <= am[-1][0]:
            return
        ant = p["bruto"]
        if ant is not None:
            # o iPhone às vezes corrige 1 ou 2 m para baixo; queda grande é a virada do dia
            p["total"] += metros if metros < ant - CORRIGE_M else metros - ant
        p["bruto"] = metros
        am.append([ts, p["total"]])
        while am[0][0] < ts - AMOSTRAS_S:
            am.pop(0)


def _total_em(am, ts):
    """Metros acumulados no instante, entre as duas leituras vizinhas."""
    ant = am[0]
    for x in am:
        if x[0] >= ts:
            if x[0] == ant[0]:
                return x[1]
            return ant[1] + (x[1] - ant[1]) * max(0.0, ts - ant[0]) / (x[0] - ant[0])
        ant = x
    return ant[1]


def saiu(pid, lugar, ts):
    """Posição ainda no local de saída: a caminhada conta a partir da última delas."""
    with _lock:
        p = _de(pid)
        if p["amostras"] and (not p["saida"] or ts > p["saida"]["ts"]):
            p["saida"] = {"lugar": lugar, "ts": ts, "m": _total_em(p["amostras"], ts)}


def chegou(pid, cod, ts, reta_m, guardar=True):
    """A pessoa chegou a um ponto: guarda a caminhada até ele, uma vez por saída, se foi mesmo a pé."""
    with _lock:
        p = _de(pid)
        s, am = p["saida"], p["amostras"]
        # a saída continua valendo: a pessoa pode só estar passando por este ponto a caminho de outro
        if not s or not am or ts <= s["ts"] or str(cod) in s.get("passou", []):
            return None
        s.setdefault("passou", []).append(str(cod))
        m = _total_em(am, ts) - s["m"]
        # o fim é quando chegou, não quando o GPS contou que ela já estava lá parada
        fim = next((x[0] for x in am if x[0] > s["ts"] and x[1] >= s["m"] + m - CHEGOU_M), ts)
        seg = max(1.0, min(fim, ts) - s["ts"])
        if not guardar or not MIN_M <= m <= MAX_M or ts - s["ts"] > MAX_S \
                or not CURVAS[0] * reta_m <= m <= CURVAS[1] * reta_m:
            return None
        v = m / seg
        c = {"ts": round(ts), "de": s["lugar"], "cod": str(cod), "m": round(m), "s": round(seg),
             "v": round(v, 2) if VEL[0] <= v <= VEL[1] else None}
        iguais = [x for x in p["feitas"] if (x["de"], x["cod"]) == (c["de"], c["cod"])]
        if len(iguais) >= MAX_CAMINHADAS:
            p["feitas"].remove(iguais[0])
        p["feitas"].append(c)
    salvar(force=True)
    return c


def habitual(pid, padrao):
    """Ritmo de costume, em m/s: a mediana das caminhadas, ou o dos ajustes até haver 3."""
    with _lock:
        vs = [c["v"] for c in _de(pid)["feitas"] if c["v"]][-MAX_CAMINHADAS:]
    return statistics.median(vs) if len(vs) >= MIN_CAMINHADAS else padrao


def ritmo(pid, agora, v0):
    """(m/s, está andando?) pelos últimos minutos, puxado para o ritmo de costume."""
    with _lock:
        am = list(_de(pid)["amostras"])
    if not am:
        return v0, False
    ini = agora - JANELA_S
    m0 = _total_em(am, ini)
    andou = am[-1][1] - m0
    if andou < ANDANDO_M:
        return v0, False
    # o tempo parado antes de começar a andar não é ritmo
    for t, m in am:
        if t > ini and m - m0 < 5:
            ini = t
    ini = max(ini, am[0][0])
    # só até a última leitura: o que falta depois dela é demora do celular, não parada
    return (andou + v0 * PESO_S) / (max(1.0, am[-1][0] - ini) + PESO_S), True


def faltam(pid, cod, dist_m, gps_ts, agora, v0):
    """(menos, mais, fonte): metros que faltam até o ponto."""
    with _lock:
        p = _de(pid)
        am, s = p["amostras"], p["saida"]
        novo = agora - gps_ts <= GPS_NOVO_S
        # ainda na saída, os metros aprendidos valem mais que o mapa: foram medidos dali
        if am and s and agora - s["ts"] <= MAX_S and (not novo or gps_ts <= s["ts"]):
            ls = [c["m"] for c in p["feitas"] if (c["de"], c["cod"]) == (s["lugar"], str(cod))]
            m = am[-1][1] - s["m"]
            if len(ls) >= MIN_CAMINHADAS and m <= statistics.median(ls) * FOLGA_L:
                r = max(0.0, statistics.median(ls) - m)
                return r, r, "passos"
        if novo:
            return dist_m, dist_m, "gps"
        if not am:            # sem contador: pode ter andado desde a última posição, ou não
            return max(0.0, dist_m - v0 * (agora - gps_ts)), dist_m, "sem contador"
        return max(0.0, dist_m - (am[-1][1] - _total_em(am, gps_ts))), dist_m, "faixa"


def _minutos(m, v, v0):
    """O ritmo de agora vale para os próximos `JANELA_S`; o resto do caminho, o de costume."""
    perto = min(m, v * JANELA_S)
    return (perto / v + (m - perto) / v0) / 60


def a_pe(pid, ponto, gps_ts, agora, vel_padrao):
    """A caminhada até o ponto: metros e minutos, no melhor e no pior caso."""
    v0 = habitual(pid, vel_padrao)
    v, andando = ritmo(pid, agora, v0)
    menos, mais, fonte = faltam(pid, ponto.get("cod"), float(ponto.get("dist_m") or 0), gps_ts, agora, v0)
    if andando and fonte != "gps":
        with _lock:           # pode já ter andado isto desde a última leitura do contador
            atraso = min(ATRASO_S, max(0.0, agora - _de(pid)["amostras"][-1][0]))
        menos = max(0.0, menos - v * atraso)
    # subida, escada ou travessia que o mapa conhece; nos metros aprendidos isso já está no ritmo
    extra = 0.0 if fonte == "passos" else max(
        0.0, (ponto.get("tempo_min") or 0) - (ponto.get("dist_m") or 0) / vel_padrao / 60)
    return {"m": (menos, mais), "min": (_minutos(menos, v, v0) + extra, _minutos(mais, v, v0) + extra), "vel": v,
            "andando": andando, "fonte": fonte}


def da_tempo(falta_min, pe, margem):
    """"dá tempo", "apertado" ou "não dá tempo", e os minutos que sobram (pior, melhor)."""
    pior, melhor = falta_min - pe["min"][1], falta_min - pe["min"][0]
    if pior >= margem:
        return "dá tempo", (pior, melhor)
    return ("não dá tempo" if melhor < 0 else "apertado"), (pior, melhor)

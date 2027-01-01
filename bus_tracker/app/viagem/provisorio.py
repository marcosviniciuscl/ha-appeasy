"""Embarque provisório: o ônibus chegou ao ponto com a pessoa nele, então ela deve ter entrado.

Enquanto o GPS não confirma, o cartão é um só: nada de mandar correr, trocar de ponto ou de
ônibus. Aqui ficam as contas, sem rede e sem estado; quem começa, confirma e desfaz é `motor/a_bordo.py`.
"""

import math

from app.base import geo
from app.viagem import viagem

NO_PONTO_M = 100          # mais a imprecisão do GPS
SAIU_M = 150              # longe assim do ponto, em ritmo de veículo, já saiu nele
SAIU_MIN_ONIBUS = 2       # ... se o ônibus estava a menos disto do ponto
VEICULO_KMH = 15          # velocidade do celular que ninguém faz a pé
RITMO_KMH = 9             # média entre duas posições: conta as paradas
UMA_POSICAO_M = 50        # confirma com uma posição só a partir daqui, mais a imprecisão
RUMO_MAX = 60             # graus entre o rumo da pessoa e o do ônibus, vistos do ponto
FOI_EMBORA_M = 300        # ônibus que já não está no ponto, ou pessoa que não está no ônibus
VELHA_S = 300


def _acc(f, teto=50):
    return min(f.acc or 0, teto)


def _dist(f, pos):
    return geo.haversine((f.lat, f.lon), pos)


def no_ponto(fix, pos):
    return _dist(fix, pos) <= NO_PONTO_M + _acc(fix)


def saiu_em_veiculo(fixes, pos, rota, agora, repetida=None):
    """A pessoa estava no ponto e a última posição mostra que ela seguiu pela rota em um veículo?

    `repetida`: (ts, lat, lon) da última vez que o celular mandou a mesma posição, que não vira `Fix`.
    """
    if len(fixes) < 2 or agora - fixes[-1].ts > VELHA_S or _dist(fixes[-1], pos) < SAIU_M + _acc(fixes[-1]):
        return False
    f, ant = fixes[-1], next((x for x in reversed(fixes[:-1]) if no_ponto(x, pos)), None)
    if ant is None:
        return False
    s_f, off = rota.projetar((f.lat, f.lon))
    saiu = max(ant.ts, repetida[0]) if repetida and repetida[1:] == (ant.lat, ant.lon) else ant.ts
    ritmo = geo.haversine((ant.lat, ant.lon), (f.lat, f.lon)) / max(f.ts - saiu, 1) * 3.6
    return (off <= 100 + _acc(f, 100) and s_f - rota.projetar(pos)[0] >= SAIU_M
            and ((f.vel_kmh or 0) >= VEICULO_KMH or ritmo >= RITMO_KMH))


def _rumo(a, b):
    return math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0]))


def uma_posicao(fix, trilha, pos):
    """Basta esta posição para dizer que ela está no ônibus que passou em `pos`?

    Velocidade de veículo, junto do ônibus, e os dois saindo do ponto para o mesmo lado.
    """
    if (fix.vel_kmh or 0) < VEICULO_KMH or _dist(fix, pos) < UMA_POSICAO_M + (fix.acc or 0):
        return False
    if not trilha or geo.haversine(trilha[-1][1:3], pos) < UMA_POSICAO_M or not viagem.junto(trilha, fix):
        return False          # o ônibus ainda no ponto não mostra para onde ele vai
    dif = _rumo(pos, (fix.lat, fix.lon)) - _rumo(pos, trilha[-1][1:3])
    return abs((dif + 180) % 360 - 180) <= RUMO_MAX


def nao_embarcou(fixes, trilha, p, parada_ts=None):
    """Prova de que a pessoa não está no ônibus `p` ({"ts", "lat", "lon"}): o motivo, ou None.

    `parada_ts`: quando o celular disse de novo a mesma posição (ela não vira `Fix`).
    """
    pos = (p["lat"], p["lon"])
    foi = next((q[0] for q in trilha if q[0] >= p["ts"] and geo.haversine(q[1:3], pos) >= FOI_EMBORA_M), None)
    if not fixes or foi is None:
        return None
    f = fixes[-1]
    if no_ponto(f, pos):
        return "continua no ponto" if max(f.ts, parada_ts or 0) > foi else None
    # a cidade atrasa e repete posições: só compara com o ônibus visto andando depois do celular
    if f.ts <= p["ts"] or trilha[-1][0] - f.ts < viagem.FOLGA_S or viagem.parado_desde(trilha) <= f.ts:
        return None
    d = viagem.dist_ao_rastro(trilha, f)
    return "está longe do ônibus" if d is not None and d > FOI_EMBORA_M + _acc(f, 100) else None

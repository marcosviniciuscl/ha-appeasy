"""Regras puras da viagem: horário do trajeto e detecção de embarque.

Sem rede e sem estado global, para dar para testar com viagens simuladas.

O celular não manda o GPS o tempo todo: no iPhone chega uma posição a cada
1 a 5 min em movimento. Por isso cada posição da pessoa é comparada com o lugar
onde o ônibus estava **naquele instante**, e não com onde ele está agora.
"""

import math
from collections import namedtuple
from datetime import datetime, timedelta

import geo

HISTORICO_S = 1800
PRECISAO_MAX_M = 150      # leitura pior que isso não serve para nada aqui
JUNTO_M = 150             # pessoa e ônibus no mesmo lugar (mais a imprecisão)
FOLGA_S = 60              # atraso tolerado entre o GPS do ônibus e o do celular
CHEGAR_ANTES_MIN = 180    # "chegar às X": até quanto antes procura ônibus
NO_PONTO_MAX_MIN = 300    # com a pessoa esperando no ponto, até quando depois do horário
LIVRE_DEPOIS_MIN = 60     # "fico livre às X": por quanto tempo procura ônibus
ZONA_ANTES_MIN = 90       # com local de saída: sair até isso antes já vale
ZONA_DEPOIS_MIN = 180     # com local de saída: até quanto depois ainda espera sair
SAIU_FOLGA_M = 100        # fora da zona só com esta folga (GPS dentro de prédio oscila)

Fix = namedtuple("Fix", "ts lat lon acc vel_kmh")


# ------------------------------------------------------------------ horário
def _hhmm(valor):
    try:
        h, m = str(valor).strip().split(":")
        h, m = int(h), int(m)
    except (TypeError, ValueError):
        return None
    return h * 60 + m if 0 <= h < 24 and 0 <= m < 60 else None


def janela(tipo, dt, margem_min, com_zona=False):
    """(início, fim) em que um horário do trajeto pode gerar aviso."""
    if tipo == "liberado" and com_zona:
        return dt - timedelta(minutes=ZONA_ANTES_MIN), dt + timedelta(minutes=ZONA_DEPOIS_MIN)
    if tipo == "chegar":
        return dt - timedelta(minutes=CHEGAR_ANTES_MIN), dt
    depois = max(margem_min, LIVRE_DEPOIS_MIN) if tipo == "liberado" else margem_min
    return dt - timedelta(minutes=margem_min), dt + timedelta(minutes=depois)


def ocorrencias(t, agora, margem_min, depois_min=0):
    """[(horário, início, fim)] de ontem a amanhã, nos dias do trajeto.

    Olhar ontem e amanhã faz a janela funcionar na virada da meia-noite. O dia
    da semana é sempre o do horário, não o do início da janela. `depois_min` estica o
    fim, sem passar do limite que a pessoa pôs no trajeto.
    """
    try:
        dias = {int(d) for d in (t.get("dias") or range(7))}
    except (TypeError, ValueError):
        dias = set(range(7))
    minutos = sorted({m for m in map(_hhmm, t.get("horarios") or []) if m is not None})
    limite = _hhmm(t.get("limite"))
    tipo = t.get("tipo_horario") or "ponto"
    saida = []
    for desloc in (-1, 0, 1):
        dia = (agora + timedelta(days=desloc)).date()
        if dia.weekday() not in dias:
            continue
        meia_noite = datetime(dia.year, dia.month, dia.day, tzinfo=agora.tzinfo)
        for m in minutos:
            dt = meia_noite + timedelta(minutes=m)
            ini, fim = janela(tipo, dt, margem_min, bool(t.get("zona_saida")))
            fim = max(fim, dt + timedelta(minutes=depois_min))
            if limite is not None:
                # limite menor que todos os horários = madrugada do dia seguinte
                extra = 1440 if limite < minutos[0] else 0
                fim = min(fim, meia_noite + timedelta(minutes=limite + extra))
            if ini <= fim:
                saida.append((dt, ini, fim))
    return saida


def ocorrencia_atual(t, agora, margem_min, encerradas=()):
    """(horário, minutos até ele, ativa) — a janela aberta mais próxima ou,
    se nenhuma estiver aberta, o próximo horário de hoje. None se não houver.
    """
    todas = [o for o in ocorrencias(t, agora, margem_min) if o[0] not in encerradas]
    abertas = [o for o in todas if o[1] <= agora <= o[2]]
    if abertas:
        dt = min(abertas, key=lambda o: abs((o[0] - agora).total_seconds()))[0]
        return dt, (dt - agora).total_seconds() / 60, True
    hoje = [o[0] for o in todas if o[0] >= agora and o[0].date() == agora.date()]
    if hoje:
        return min(hoje), (min(hoje) - agora).total_seconds() / 60, False
    return None


def na_zona(fix, zona):
    """True dentro, False fora, None na dúvida. `zona` = (lat, lon, raio)."""
    d = geo.haversine((fix.lat, fix.lon), zona[:2])
    if d <= zona[2] + min(fix.acc or 0, 100):
        return True
    return False if d > zona[2] + SAIU_FOLGA_M + min(fix.acc or 0, 100) else None


# ------------------------------------------------------------ GPS da pessoa
def guardar_fix(fixes, fix):
    """Guarda a posição se for nova e utilizável. Devolve True se guardou."""
    if fix.acc is not None and fix.acc > PRECISAO_MAX_M:
        return False
    if fixes:
        ult = fixes[-1]
        if fix.ts <= ult.ts or (fix.lat, fix.lon) == (ult.lat, ult.lon):
            return False
        # rajada: várias leituras no mesmo instante, fica a mais precisa
        if fix.ts - ult.ts < 3:
            if (fix.acc or 0) <= (ult.acc or 0):
                fixes[-1] = fix
                return True
            return False
    fixes.append(fix)
    # a anterior fica, por velha que seja: parado no ponto, o iPhone passa meia hora sem mandar outra
    while len(fixes) > 2 and (fix.ts - fixes[0].ts > HISTORICO_S or len(fixes) > 60):
        fixes.pop(0)
    return True


def dist_ao_rastro(trilha, fix, folga_s=FOLGA_S):
    """Distância (m) entre a pessoa e o ônibus no instante do fix.

    `trilha` é [(ts, lat, lon)]. None se não se sabe onde o ônibus estava.
    """
    perto = [p for p in trilha if abs(p[0] - fix.ts) <= folga_s]
    if not perto:
        return None
    pos = (fix.lat, fix.lon)
    melhor = min(geo.haversine(pos, (p[1], p[2])) for p in perto)
    for a, b in zip(perto, perto[1:]):
        melhor = min(melhor, geo._proj_seg(pos, (a[1], a[2]), (b[1], b[2]))[1])
    return melhor


def junto(trilha, fix):
    """True/False se a pessoa estava no ônibus; None se não dá para saber."""
    d = dist_ao_rastro(trilha, fix)
    return None if d is None else d <= JUNTO_M + min(fix.acc or 0, 50)


def _dist(a, b):
    return geo.haversine((a.lat, a.lon), (b.lat, b.lon))


def parado_desde(trilha):
    """Instante em que a posição do ônibus parou de mudar (None sem trilha)."""
    if not trilha:
        return None
    ini = trilha[-1]
    for q in reversed(trilha):
        if geo.haversine(q[1:3], trilha[-1][1:3]) > 20:
            break
        ini = q
    return ini[0]


def onibus_sem_sinal(trilha, fix, rota):
    """A cidade repete a última posição do ônibus e a pessoa seguiu nele?

    Só vale se ela avançou pelo traçado em ritmo de veículo desde que a posição
    parou de mudar: quem desce e sai andando não passa nesse teste.
    """
    desde = parado_desde(trilha)
    if desde is None or rota is None or trilha[-1][0] - desde < 90 or fix.ts <= desde:
        return False
    if geo.haversine((fix.lat, fix.lon), trilha[-1][1:3]) < 300:
        return False      # ida e volta na mesma rua confundem o traçado
    s_f, off = rota.projetar((fix.lat, fix.lon))
    andou = s_f - rota.projetar(trilha[-1][1:3])[0]
    return (off <= 100 + min(fix.acc or 0, 100) and andou >= 300
            and andou / (fix.ts - desde) * 3.6 >= 9)


def posicao_mais_nova(s_bus, pos_ts, pos_bus, fix, rota):
    """Metros já percorridos pelo celular, se ele está à frente da última posição do ônibus.

    None quando não ajuda: fora do traçado, mais velho, ou um salto que só pode ser a
    volta da mesma rua confundindo o traçado.
    """
    if fix.ts <= pos_ts:
        return None
    s_f, off = rota.projetar((fix.lat, fix.lon))
    andou = s_f - s_bus
    if off > 60 + min(fix.acc or 0, 60) or not 50 < andou <= 20 * (fix.ts - pos_ts + 30):
        return None
    if geo.haversine((fix.lat, fix.lon), pos_bus) < 0.4 * andou:
        return None
    return s_f


def fator_ritmo(real_s, esperado_s):
    """Quanto esta viagem está mais lenta (>1) ou rápida (<1) que o esperado.

    Conta o tempo parado. Os 5 min somados aos dois lados evitam que o começo da viagem,
    com um semáforo só, distorça a previsão.
    """
    return min(2.0, max(0.7, (max(real_s, 0) + 300) / (max(esperado_s, 0) + 300)))


def trecho_junto(fixes, trilha):
    """Metros que a pessoa percorreu junto do ônibus até o último fix (0 = não)."""
    if len(fixes) < 2 or not junto(trilha, fixes[-1]):
        return 0.0
    ini = fixes[-1]
    for f in reversed(fixes[:-1]):
        if not junto(trilha, f):
            break
        ini = f
    d, dt = _dist(ini, fixes[-1]), fixes[-1].ts - ini.ts
    if dt >= 30 and d >= 300 and d / dt * 3.6 >= 7:
        return d
    return 0.0


def mesmo_rumo(fixes, trilha, em_veiculo):
    """Embarque com um único fix junto do ônibus: exige velocidade de veículo,
    sensor de atividade confirmando e os dois indo para o mesmo lado."""
    if not em_veiculo or len(fixes) < 2 or not junto(trilha, fixes[-1]):
        return False
    ant, ult = fixes[-2], fixes[-1]
    d, dt = _dist(ant, ult), ult.ts - ant.ts
    if d < 150 or max(ult.vel_kmh or 0, d / max(dt, 1) * 3.6) < 15:
        return False
    perto = [p for p in trilha if abs(p[0] - ult.ts) <= 2 * FOLGA_S]
    if len(perto) < 2:
        return False
    a, b = perto[0][1:3], perto[-1][1:3]
    if geo.haversine(a, b) < 150:
        return False
    return geo.diferenca_rumo(geo.bearing(a, b),
                              geo.bearing((ant.lat, ant.lon), (ult.lat, ult.lon))) <= 60


def segue_rota(fixes, rota, s_dest=None):
    """A pessoa anda pelo traçado da linha, no sentido certo, como veículo?

    Reserva para quando o ônibus não aparece na API. É exigente de propósito:
    três posições seguidas em cima do traçado, sempre avançando.
    """
    ult = fixes[-3:]
    if len(ult) < 3:
        return False
    s = []
    for f in ult:
        s_f, off = rota.projetar((f.lat, f.lon))
        if off > 60 + min(f.acc or 0, 40):
            return False
        s.append(s_f)
    andou, dt = s[-1] - s[0], ult[-1].ts - ult[0].ts
    if not s[0] < s[1] < s[2] or andou < 800 or andou / max(dt, 1) * 3.6 < 10:
        return False
    return s_dest is None or s[-1] < s_dest


def passou_perto(fixes, destino, raio_m):
    """A última posição (ou o caminho desde a anterior) passou pelo destino?"""
    if not fixes:
        return False
    ult = fixes[-1]
    if geo.haversine((ult.lat, ult.lon), destino) <= raio_m + min(ult.acc or 0, 100):
        return True
    if len(fixes) < 2:
        return False
    ant = fixes[-2]
    return geo._proj_seg(destino, (ant.lat, ant.lon), (ult.lat, ult.lon))[1] <= raio_m


def numero(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None

"""Os limites do Motor (distâncias, tempos) e as contas pequenas que todas as partes usam."""

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.base import geo
from app.memoria import percurso

log = logging.getLogger("bus_tracker.motor")

DIAS = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]
RASTREIO_MAX_MIN = 90       # esperando o mesmo ônibus
VOLTAR_S = 600             # tempo para voltar à viagem depois do "Já desci"
BORDO_MAX_MIN = 150         # dentro do ônibus
SUMIDO_S = 180              # ônibus fora da API por menos que isso continua valendo
CARTOES_POR_HORARIO = 4     # vezes que o cartão pode recomeçar no mesmo horário
PERGUNTAS_COM_SOM = 4       # "você pegou?" que toca, na mesma viagem; depois a pergunta só fica no cartão
ALERTAS_POR_HORARIO = 4     # "saia agora" no mesmo horário
ESPERA_EMBARQUE_S = 360     # ônibus passou com a pessoa no ponto: espera confirmar
JA_PASSOU_S = 1800          # por este tempo, o ônibus que já chegou ao ponto não é "o próximo"
PERGUNTAR_S = 120           # sem confirmação depois disso, a pergunta toca
SAIR_JA_MIN = 0.5          # "saia agora" só quando faltar isso; a tela segue r["sair"]
SAIR_VOLTA_MIN = 6         # depois do "agora", só volta a contar se a saída adiar isso
SAIR_ANTES_MIN = 10         # começa a acompanhar quando faltar isso para sair
NO_PONTO_M = 100
SAIU_PONTO_M = 200          # mais longe que isso saiu do ponto; entre os dois, fica como estava
SAIU_PONTO_S = 600          # saiu do ponto: ainda espera isto pelo GPS que confirma o embarque
OUTRO_PONTO_S = 120         # parado noutro ponto por isto, a espera passa a ser nele
CADENCIA_PONTO_S = 300      # horas de espera não podem gastar a cota de notificações
MUDOU_S = 90                # previsão mudou menos que isso: não reenvia o cartão
VEL_MEDIA_KMH = 18.0        # sem ônibus na rua nem tempos aprendidos
RETOMAR_MAX_S = 3 * 3600    # viagem guardada há mais tempo que isso já acabou
TENTAR_ENVIO_S = 600        # HA fora do ar: insiste no mesmo aviso por este tempo
DESTINO_TOL_M = 500         # a linha atende o destino se passar a menos que isso
CHEGADA_M = 200
PASSOU_M = 60
FOLGA_BOA_MIN = 5           # chegar ao ponto com mais folga que isso não vale andar mais
TROCAR_PONTO_MIN = 1.5      # ganho para trocar o ponto de um ônibus já acompanhado
SEM_SINAL_S = 180           # fora do terminal, posição repetida por isso não é parada
SEM_SINAL_FOLGA_MIN = 5     # sem sinal: até quanto depois da hora prevista ainda espera
ITINERARIO_S = 3600         # sentido da linha que não apareceu na última consulta
DESCOBRIR_S = 300           # procura itinerários novos de uma linha
DESCOBRIR_PERTO_S = 60      # linha sem ônibus, perto de uma saída conhecida ou do trajeto
SEM_ONIBUS_S = 60           # posição num itinerário sem ônibus; com ônibus, todo ciclo
PREVISAO_TELA_S = 30        # previsão da cidade com um ônibus aberto no mapa
SAIDA_ANTES_MIN, SAIDA_DEPOIS_MIN = 10, 15     # "perto" de uma saída conhecida


def _tz(nome):
    try:
        return ZoneInfo(nome)
    except Exception:
        return ZoneInfo("UTC")


def _fmt_dist(m):
    if m is None:
        return "?"
    return f"{m/1000:.1f} km" if m >= 1000 else f"{int(round(m))} m"


def _idade_estado(st):
    """Segundos desde a última atualização do estado no HA (None se não der)."""
    ts = (st or {}).get("last_updated") or (st or {}).get("last_changed")
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
    except Exception:
        return None


def _fmt_idade(s):
    if s is None:
        return "?"
    if s < 90:
        return f"{int(s)} s"
    if s < 5400:
        return f"{int(round(s / 60))} min"
    return f"{s / 3600:.1f} h"


_COR_RISCO = {"ok": "#22c55e", "correr": "#f5a524", "perdeu": "#e5484d",
              "sem-previsao": "#FFB300"}


def _cor_risco(risco):
    return _COR_RISCO.get(risco or "", "#FFB300")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _rumo_mapa(b, rota):
    """Para onde o ônibus vai, em graus (0 = norte), ou None.

    Vem do traçado da linha, que vale mesmo com o ônibus parado ou sem sinal. A
    `direcao` da cidade é um índice de 8 direções (0 norte, 2 leste, 4 sul, 6 oeste) e
    só desempata quando a linha vai e volta pela mesma rua, ou fora do traçado.

    Fora do traçado, vale o desvio conhecido ou o movimento do ônibus: no retorno feito
    mais adiante que o oficial, o traçado aponta para o lado contrário."""
    if (b.get("desvio") or {}).get("rumo") is not None:
        return b["desvio"]["rumo"]
    if b.get("offset") is not None and b["offset"] > percurso.NA_ROTA_M and b.get("rumo") is not None:
        return round(b["rumo"]) % 360
    d = b.get("direcao")
    if d is not None:
        d = d * 45 if 0 <= d <= 7 else d % 360
    else:
        d = b.get("rumo")
    if not rota or b.get("s") is None or b["offset"] > percurso.DESVIO_MAX_M:
        return None if d is None else round(d)
    rumo = rota.rumo_em(b["s"])
    if d is not None and rumo is not None and geo.diferenca_rumo(rumo, d) > 90:
        outros = [rota.rumo_em(s) for s, _ in rota.projecoes((b["lat"], b["lon"]), 40)]
        rumo = min([rumo] + [r for r in outros if r is not None],
                   key=lambda r: geo.diferenca_rumo(r, d))
    return None if rumo is None else round(rumo) % 360

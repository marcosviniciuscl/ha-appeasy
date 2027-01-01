"""Chance e hora provável de um ônibus passar num ponto, só pelo que o app já viu.

Junta as viagens gravadas (`voltas`) e as saídas do terminal (`saidas`) de todos os
itinerários da linha com o mesmo destino. Conta em quantos dias parecidos houve ônibus
perto daquela hora, entre os dias em que o app estava olhando. Só lê.
"""

import math
import statistics
from datetime import date, datetime, timedelta

from app.memoria import saidas, semgps, voltas

FOLGA_MIN = 10          # passagens a até isso uma da outra são o mesmo horário
DIAS_MIN = 3
ALTA = 0.8              # a chance é, com 95% de confiança, pelo menos isso
BOA = 0.5
Z = 1.96
RARA = 0.2
PONTINHOS = (0.15, 0.3, BOA, ALTA)     # limite de Wilson para o 2º, 3º, 4º e 5º pontinho
TERMINAL_M = 300        # daqui para trás vale a saída do terminal, não a passagem
BURACO = 15             # trechos sem leitura entre dois vistos: passou por eles


def wilson(vezes, dias, z=Z):
    """Limite inferior do intervalo de Wilson: 3 de 3 dias dá 0,44; 16 de 16 dá 0,81."""
    if not dias:
        return 0.0
    p, z2 = vezes / dias, z * z
    return max(0.0, (p + z2 / (2 * dias) - z * math.sqrt((p * (1 - p) + z2 / (4 * dias)) / dias))
               / (1 + z2 / dias))


def situacao(vezes, dias):
    """'alta', 'boa', 'as_vezes', 'rara' ou 'aprendendo' (faltam dias para afirmar)."""
    if dias < DIAS_MIN:
        return "aprendendo"
    if vezes <= RARA * dias:
        return "rara"
    minimo = wilson(vezes, dias)
    if minimo >= BOA:
        return "alta" if minimo >= ALTA else "boa"
    # veio quase sempre, mas em poucos dias: ainda não dá para dizer que falha
    return "aprendendo" if vezes >= ALTA * dias else "as_vezes"


def _na_viagem(t, i):
    """(minuto da viagem, certo?) em que ela passou no trecho i; None se não passou ali.

    Sem leitura no trecho: entre dois trechos vistos, passou. Se o sinal acabou antes
    dele, a passagem é incerta e o dia não prova nem que veio nem que não veio.
    """
    if i >= len(t):
        return None
    if t[i] is not None:
        return (t[i], True) if t[i] >= 0 else None
    antes = next((j for j in range(i - 1, -1, -1) if t[j] is not None), None)
    depois = next((j for j in range(i + 1, len(t)) if t[j] is not None), None)
    if antes is None or t[antes] < 0:
        return None                 # começou depois do ponto, ou já vinha pulando
    if depois is None:
        return t[antes] + (i - antes) * 0.35, False       # uns 17 km/h
    if t[depois] < 0:
        return None
    return t[antes] + (t[depois] - t[antes]) * (i - antes) / (depois - antes), \
        depois - antes <= BURACO


def passagens(sigla, itinerarios, tz, minhas=False):
    """{"AAAA-MM-DD": ([minutos certos], [minutos incertos])}; itinerarios = [(cod_it, s)]."""
    dias = {}
    for cod_it, s in itinerarios:
        # ônibus sem GPS que alguém pegou: não prova que ele sempre vem, mas também não é falta
        for d, m in semgps.minutos(sigla, cod_it, s, tz):
            dias.setdefault(d, ([], []))[1].append(m)
        if s <= TERMINAL_M:
            for d, minutos in saidas.do_itinerario(sigla, cod_it, minhas).items():
                dias.setdefault(d, ([], []))[0].extend(minutos)
            continue
        for v in voltas.listar(voltas.chave(sigla, cod_it), voltas.GUARDAR_S, minhas):
            r = _na_viagem(v["t"], int(s // voltas.PASSO_M))
            if r:
                dt = datetime.fromtimestamp(v["i"] + 60 * r[0], tz)
                dias.setdefault(dt.date().isoformat(), ([], []))[0 if r[1] else 1].append(
                    dt.hour * 60 + dt.minute)
    return dias


def _olhadas(sigla, no_caminho, tz, minhas):
    """{dia: {horas}} em que algum app olhava a linha: este ou um dos importados.

    Antes da primeira viagem gravada por ele, não ver ônibus no caminho não prova nada.
    """
    juntas = {}
    fontes = [(voltas.desde(), saidas.horas_olhadas(sigla))]
    if not minhas:
        fontes += saidas.olhadas_de_fora(sigla)
    for desde, dias in fontes:
        if no_caminho and not desde and len(fontes) > 1:
            continue
        ini = None
        if no_caminho and desde:
            t = datetime.fromtimestamp(desde, tz)
            ini = (t.date().isoformat(), t.hour)
        for d, horas in dias.items():
            juntas.setdefault(d, set()).update(h for h in horas if not ini or (d, h) >= ini)
    return juntas


def _parecidos(sigla, itinerarios, dia, tz, minhas):
    """(tipo do dia, [(minutos certos, incertos, {horas olhadas})]) dos dias como `dia`."""
    tipo, hoje = saidas.tipo_do_dia(dia), dia.isoformat()
    limite = (dia - timedelta(days=saidas.JANELA_DIAS if tipo == 0 else saidas.GUARDAR_DIAS)).isoformat()
    vistas = passagens(sigla, itinerarios, tz, minhas)
    olhadas = _olhadas(sigla, any(s > TERMINAL_M for _, s in itinerarios), tz, minhas)
    return tipo, [(*vistas.get(d, ([], [])), horas) for d, horas in olhadas.items()
                  if limite <= d < hoje and saidas.tipo_do_dia(date.fromisoformat(d)) == tipo]


def _contar(dias, m):
    """([a passagem mais perto do minuto `m` em cada dia que teve], dias que contam)."""
    perto, olhados = [], 0
    for certas, incertas, horas in dias:
        p = min(certas, key=lambda x: abs(x - m), default=None)
        if p is not None and abs(p - m) <= FOLGA_MIN:
            perto.append(p)
            olhados += 1
        elif m // 60 in horas and not any(abs(x - m) <= 2 * FOLGA_MIN for x in incertas):
            olhados += 1
    return perto, olhados


def pontinhos(vezes, dias):
    """Confiança de 1 a 5, pelo limite inferior de Wilson; 0 se não há dia para contar.

    Poucos dias já valem menos: 1 de 1 dá 2 pontos, 4 de 4 dá 4 e 16 de 16 dá 5.
    """
    return 1 + sum(wilson(vezes, dias) >= x for x in PONTINHOS) if dias else 0


def no_horario(sigla, itinerarios, dia, tz, minuto):
    """{vezes, dias, tipo, pontinhos}: em quantos dias como `dia` passou perto de `minuto`."""
    tipo, dias = _parecidos(sigla, itinerarios, dia, tz, False)
    perto, olhados = _contar(dias, minuto)
    return {"vezes": len(perto), "dias": olhados, "tipo": tipo, "pontinhos": pontinhos(len(perto), olhados)}


def horarios(sigla, itinerarios, dia, tz, minhas=False):
    """[{min, de, ate, vezes, dias, situacao}] de um dia como `dia`, em ordem de hora.

    `minhas` deixa de fora o que foi importado de outra pessoa.
    """
    tipo, dias = _parecidos(sigla, itinerarios, dia, tz, minhas)
    grupos = []
    for m in {x for certas, _, _ in dias for x in certas}:
        perto, olhados = _contar(dias, m)
        grupos.append((-len(perto), sum(abs(x - m) for x in perto), m, perto, olhados))
    saida, usados = [], []
    for _, _, m, perto, olhados in sorted(grupos):
        if all(abs(m - u) > FOLGA_MIN for u in usados):
            usados.append(m)
            saida.append({"min": round(statistics.median(perto)), "de": min(perto),
                          "ate": max(perto), "vezes": len(perto), "dias": olhados, "tipo": tipo,
                          "minimo": round(wilson(len(perto), olhados), 2),
                          "situacao": situacao(len(perto), olhados),
                          "pontinhos": pontinhos(len(perto), olhados)})
    return sorted(saida, key=lambda x: x["min"])

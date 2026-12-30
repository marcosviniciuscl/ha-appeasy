"""Junta o que o app aprendeu de cada itinerário, para a tela Aprendizado.

Só lê: `voltas` (viagem por viagem), `saidas`, `tempos` e `percurso`. Nada daqui
muda aviso ou previsão.
"""

import logging
from datetime import datetime

import calcadas
import desvios
import percurso
import saidas
import siumobile as api
import tempos
import variacoes
import voltas

log = logging.getLogger("bus_tracker.aprendizado")

FAIXA_H = tempos.FAIXA_H
DIAS_MIN = 3            # dias observados para tirar conclusão
VAI = 0.8               # passou em pelo menos isso das viagens: vai sempre
NAO_VAI = 0.2
MAX_VIAGENS = 40        # listadas na tela


def situacao(foi, pulou, dias):
    """'vai', 'as_vezes', 'nao_vai', 'aprendendo' (poucos dias) ou '' (nada visto)."""
    total = foi + pulou
    if not total:
        return ""
    if dias < DIAS_MIN:
        return "aprendendo"
    return "vai" if foi >= VAI * total else "nao_vai" if foi <= NAO_VAI * total else "as_vezes"


def _paradas(sigla, cod_it, rota):
    try:
        calcadas.anotar(sigla, cod_it, rota, api.paradas_do_itinerario(cod_it))
        lista = calcadas.lista(sigla, cod_it) or []
    except Exception as e:
        log.debug(f"paradas {cod_it}: {e}")
        return []
    com_s = [{"nome": p["nome"], "lat": p["lat"], "lon": p["lon"],
              "s": p["s"]} for p in lista]
    return sorted(com_s, key=lambda p: p["s"])


def _rota(cod_it):
    try:
        return api.rota_do_itinerario(cod_it)
    except Exception as e:
        log.debug(f"rota {cod_it}: {e}")
        return None


def _diferenciar(lista):
    """Dá um `por` aos itinerários da mesma linha com o mesmo destino: uma rua que só aquele tem.

    Sem rua só dele, a que menos dos outros têm não serve (enganaria): vira "caminho 1, 2..."."""
    grupos = {}
    for x in lista:
        grupos.setdefault((x["linha"], x["para"]), []).append(x)
    for xs in grupos.values():
        for n, x in enumerate(xs, 1):
            outras = {r for y in xs if y is not x for r in y["_ruas"]}
            minhas = [r for r in x["_ruas"] if r and r not in outras]
            x["por"] = "" if len(xs) < 2 else f"por {minhas[len(minhas) // 2]}" if minhas else f"caminho {n}"
    for x in lista:
        del x["_ruas"]
    return lista


def itinerarios(siglas, nome_sigla):
    """Itinerários com algo aprendido, das linhas monitoradas agora."""
    siglas = {(s or "").upper().lstrip("0") or "0" for s in siglas}
    chaves = voltas.chaves() | saidas.chaves() | tempos.chaves() | set(percurso.resumo())
    lista, chaves = [], [k for k in sorted(chaves) if k.split("|")[0] in siglas]
    for k in chaves:            # todos antes da conta: uma variação corrige a outra
        sigla, cod = k.split("|")
        calcadas.conhecer(sigla, [int(cod)])
    for k in chaves:
        sigla, cod = k.split("|")
        rota = _rota(int(cod))
        paradas = _paradas(sigla, int(cod), rota) if rota else []
        lista.append({"id": k, "linha": nome_sigla(sigla),
                      "de": paradas[0]["nome"] if paradas else "",
                      "para": paradas[-1]["nome"] if paradas else f"itinerário {cod}",
                      "viagens": len(voltas.listar(k)), "_ruas": [p["nome"].split(",")[0].strip() for p in paradas]})
    # o mesmo sentido pode ter um código antigo: o mais usado vem primeiro
    return _diferenciar(sorted(lista, key=lambda x: (x["linha"], -x["viagens"])))


def _conta(observacoes):
    foi = [ts for ts, passou, _ in observacoes if passou]
    dias = len({d for _, _, d in observacoes})
    return {"foi": len(foi), "pulou": len(observacoes) - len(foi), "dias": dias,
            "ultima": max(foi) if foi else None,
            "situacao": situacao(len(foi), len(observacoes) - len(foi), dias)}


def _por_faixa(viagens, i, tz):
    """{faixa ou '': contagem} do trecho `i` em todas as viagens."""
    faixas = {"": []}
    for v in viagens:
        m = v["t"][i]
        if m is None:
            continue
        ts = v["i"] + 60 * (m if m >= 0 else -1 - m)
        dt = datetime.fromtimestamp(ts, tz)
        obs = (ts, m >= 0, dt.date())
        faixas[""].append(obs)
        faixas.setdefault(str(dt.hour // FAIXA_H), []).append(obs)
    conta = {f: _conta(o) for f, o in faixas.items() if o}
    # a média do dia não pode esconder um horário em que ele não vai
    if any(c["situacao"] in ("nao_vai", "as_vezes") for f, c in conta.items() if f) \
            and conta[""]["situacao"] == "vai":
        conta[""]["situacao"] = "as_vezes"
    return conta


def _viagem(v, paradas, tz):
    """Resumo de uma viagem: de onde a onde foi vista e quais paradas pulou."""
    indice = [min(int(p["s"] // voltas.PASSO_M), len(v["t"]) - 1) for p in paradas]
    vistas = [n for n, i in enumerate(indice) if v["t"][i] is not None and v["t"][i] >= 0]
    puladas = [n for n, i in enumerate(indice) if v["t"][i] is not None and v["t"][i] < 0]
    return {"veiculo": v["v"], "ini": v["i"], "fim": v["f"],
            "faixa": datetime.fromtimestamp(v["i"], tz).hour // FAIXA_H,
            "de": vistas[0] if vistas else None, "ate": vistas[-1] if vistas else None,
            "pulou": puladas, "sem_leitura": len(paradas) - len(vistas) - len(puladas),
            "desvio": v.get("d", [])}


def detalhe(k, tipo, tz):
    """Tudo o que se sabe de um itinerário num tipo de dia (0 útil, 1 sábado, 2 domingo)."""
    sigla, cod = k.split("|")
    cod = int(cod)
    rota = _rota(cod)
    if not rota:
        return {"ok": False, "erro": "a cidade não respondeu com o traçado desta linha agora"}
    paradas = _paradas(sigla, cod, rota)
    n = int(rota.comprimento // voltas.PASSO_M) + 1
    variacoes.anotar(k, rota)
    iguais = [c for c in variacoes.iguais(k) if c == k or voltas.listar(c)]
    todas = [v for c in iguais for v in voltas.listar(c) if len(v["t"]) == n]
    viagens = [v for v in todas
               if saidas.tipo_do_dia(datetime.fromtimestamp(v["i"], tz)) == tipo]
    real = percurso.percurso_real(rota, sigla, cod)

    trechos = [_por_faixa(viagens, i, tz) for i in range(n)]
    faixas_h = range(24 // FAIXA_H)
    for j, p in enumerate(paradas):
        p["faixas"] = trechos[min(int(p["s"] // voltas.PASSO_M), n - 1)]
        p["tempo"] = {}
        if j:
            for f in (None, *faixas_h):
                m = tempos.medido(sigla, cod, paradas[j - 1]["s"], p["s"], f)
                if m:
                    p["tempo"]["" if f is None else str(f)] = [round(m[0]), m[1]]
    total = {}
    for f in (None, *faixas_h):
        m = tempos.medido(sigla, cod, tempos.TERMINAL_M, rota.comprimento, f)
        if m:
            total["" if f is None else str(f)] = [round(m[0]), m[1]]

    passo = voltas.PASSO_M
    return {
        "ok": True, "id": k, "tipo": tipo, "faixa_h": FAIXA_H, "dias_min": DIAS_MIN,
        "comprimento": round(rota.comprimento),
        "desde": min((v["i"] for v in todas), default=None),
        "viagens_total": len(todas),
        "iguais": len(iguais) - 1,          # outras variações com o mesmo traçado, somadas aqui
        "dias": len({datetime.fromtimestamp(v["i"], tz).date() for v in viagens}),
        "viagens_tipo": len(viagens),
        "paradas": [{**p, "s": round(p["s"])} for p in paradas],
        # a rota em pedaços de 100 m, cada um com a situação por faixa de horário
        "trechos": [{"pts": percurso.trecho(real, rota, i * passo, (i + 1) * passo),
                     "faixas": {f: c["situacao"] for f, c in t.items()}}
                    for i, t in enumerate(trechos)],
        "desvios": len(real["desvios"]) if real else 0,
        "caminhos": [{**x, "perto": next((p["nome"] for p in reversed(paradas) if p["s"] <= x["a"] + 100),
                                         paradas[0]["nome"] if paradas else "")}
                     for x in desvios.da_memoria(k, tipo, tz, FAIXA_H, rota)],
        "alem_do_fim": desvios.depois_do_fim(viagens, rota),
        "posicoes": percurso.resumo().get(k, {}).get("amostras", 0),
        "tempo_total": total,
        "saidas": saidas.vistas(sigla, cod, tipo),
        "viagens": [_viagem(v, paradas, tz) for v in
                    sorted(viagens, key=lambda v: -v["i"])[:MAX_VIAGENS]],
    }

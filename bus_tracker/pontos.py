"""Pontos perto da pessoa e o que vem em cada um: ao vivo, pela cidade e pela chance.

Não avisa nem muda viagem. Previsão ao vivo sai de `Motor._eta`; a chance, de `chance`.
"""

import logging
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import calcadas
import chance
import cidade
import geo
import rotas as rotas_ruas
import semgps
import siumobile as api
import tempos
import voltas
from siumobile import norm_sigla

log = logging.getLogger("bus_tracker.pontos")

NA_LISTA = 5            # pontos mais perto detalhados
POR_SENTIDO = 1         # e os mais perto de cada sentido das linhas marcadas
MAX_LISTA = 10
RAIO_M = 3000
FIM_M = 150             # a menos que isso do fim, a linha termina ali
MESMO_LUGAR_M = 60      # chegada e saída do mesmo terminal
NO_PONTO_M = 60
LONGE_M = 5000          # acima disso ninguém vai a pé
DEPOIS_MIN = 240        # até quando olhar para "costuma passar"
MAX_DEPOIS = 6
POSICAO_S = 60          # ônibus não acompanhado aberto na tela: uma consulta por minuto
PAR_M = 150             # o outro lado da rua, com o mesmo nome
RUA_M = 40              # o outro lado quando o nome é só o endereço
PERTO_PAR_M = 250       # a busca da cidade arredonda o lugar em ~100 m
LADOS_MAX = 3           # num cruzamento, até três sentidos
LADOS_S = 24 * 3600     # o par achado vale um dia
DE_NOVO_S = 3600        # sem par, olha de novo depois de 1 h (o app pode ter aprendido a linha)
A_FRENTE_M = 1000       # dois lados com o mesmo destino: o nome de uma parada mais à frente
ABREV = {"COND": "CONDOMINIO", "AV": "AVENIDA", "R": "RUA", "ESTR": "ESTRADA", "TERM": "TERMINAL",
         "TV": "TRAVESSA", "PCA": "PRACA", "PC": "PRACA", "JD": "JARDIM", "CJ": "CONJUNTO", "CONJ": "CONJUNTO"}
# ícone do botão de cada sentido: vale o primeiro grupo cujas palavras estão no destino
ICONES = (("aviao", ("AEROPORTO",)),
          ("terminal", ("TERMINAL", "ESTACAO", "RODOVIARIA", "INTEGRACAO")),
          ("saude", ("HOSPITAL", "UPA", "POLICLINICA")),
          ("estudo", ("UEFS", "UNIVERSIDADE", "FACULDADE", "CAMPUS", "IFBA")),
          ("compras", ("SHOPPING", "MERCADO", "CENTRO DE ABASTECIMENTO")),
          ("centro", ("CENTRO",)))
_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="pontos")


def _nome(nome):
    """Nome sem o "(SAIDA)" / "(CHEGADA)" do cadastro."""
    return re.sub(r"\s*\((SA[IÍ]DA|CHEGADA)\)\s*$", "", str(nome or "").strip(), flags=re.I)


def _destino(motor, sigla, paradas):
    """Para onde vai, pelo nome da última parada ou, se a rua não tem nome, pelo da linha."""
    fim, ini = _nome(paradas[-1]["nome"]), _nome(paradas[0]["nome"]).upper()
    if fim and not fim.lower().startswith("unnamed"):
        return fim
    partes = [x.strip() for x in motor.nome_linha(sigla).split("/")]
    return " / ".join(x for x in partes if x and x.upper() not in ini) or "Fim da linha"


def _seguro(f, *a, padrao=None):
    try:
        return f(*a)
    except Exception as e:
        log.debug(f"{getattr(f, '__name__', f)}{a}: {e}")
        return padrao


def _itinerarios(motor):
    """[(sigla, cod_it)] das linhas acompanhadas: os de agora e os que já rodaram."""
    observadas = motor.linhas_observadas()
    pares = {(s, int(c)) for s in observadas
             for c, _ in list(motor.itinerarios.get(s, {}).get("its", []))}
    for k in voltas.chaves():
        s, c = k.split("|")
        if s in observadas:
            pares.add((s, int(c)))
    return sorted(pares)


def _linhas(motor, extras=()):
    """[{sigla, cod_it, rota, paradas:[{cod,nome,lat,lon,s}], destino, minha}]

    `extras` são itinerários de linhas não acompanhadas: [(sigla, cod_it)].
    """
    pares = _itinerarios(motor)
    minhas = {c for _, c in pares}
    pares += sorted({(s, c) for s, c in extras if c not in minhas})
    rotas = list(_pool.map(lambda p: _seguro(api.rota_do_itinerario, p[1]), pares))
    listas = list(_pool.map(lambda p: _seguro(api.paradas_do_itinerario, p[1], padrao=[]), pares))
    lidos = [(par, rota, lista) for par, rota, lista in zip(pares, rotas, listas) if rota and lista]
    for (sigla, cod_it), rota, lista in lidos:
        calcadas.anotar(sigla, cod_it, rota, lista)         # todos antes da conta: um corrige o outro
    saida = []
    for (sigla, cod_it), rota, _ in lidos:
        paradas = calcadas.lista(sigla, cod_it)
        if not paradas:
            continue
        saida.append({"sigla": sigla, "cod_it": cod_it, "rota": rota, "paradas": paradas,
                      "destino": _destino(motor, sigla, paradas), "minha": cod_it in minhas})
    return saida


def _juntar(paradas):
    """Um lugar por ponto: a chegada e a saída do mesmo terminal viram um só."""
    lugares = {}
    for p in paradas:
        if p.get("cod") is None or p.get("lat") is None:
            continue
        cod, nome = str(p["cod"]), _nome(p["nome"])
        igual = next((x for x in lugares.values() if cod in x["cods"] or (
            x["nome"] == nome and nome != str(p["nome"]).strip()
            and geo.haversine((x["lat"], x["lon"]), (p["lat"], p["lon"])) <= MESMO_LUGAR_M)), None)
        if igual:
            if cod not in igual["cods"]:
                igual["cods"].append(cod)
        else:
            lugares[cod] = {"cods": [cod], "nome": f"Ponto {cod}" if not nome or nome.lower().startswith("unnamed")
                            else nome,
                            "lat": p["lat"], "lon": p["lon"]}
    return list(lugares.values())


def _a_pe(motor, pessoa, ponto):
    """{dist_m, min, no_ponto, caminho} da pessoa ao ponto, ou None se for longe demais."""
    if not pessoa:
        return None
    reta = geo.haversine(pessoa, (ponto["lat"], ponto["lon"]))
    if reta > LONGE_M:
        return None
    if reta <= NO_PONTO_M:
        return {"dist_m": round(reta), "min": 0, "no_ponto": True, "caminho": []}
    c = rotas_ruas.caminhada(pessoa, (ponto["lat"], ponto["lon"]))
    return {"dist_m": round(c["dist_m"]), "min": round(motor._tempo_pe_min(c["dist_m"]), 1),
            "no_ponto": False, "caminho": c["pontos"]}


def _passam(linhas, cods):
    """[(linha, s, cod, termina ali)] dos itinerários que atendem o ponto."""
    saida = []
    for li in linhas:
        for p in li["paradas"]:
            if str(p["cod"]) in cods:
                saida.append((li, p["s"], p["cod"], p["s"] > li["rota"].comprimento - FIM_M))
    return saida


def _ao_vivo(motor, passam):
    """Ônibus acompanhados que ainda vão chegar no ponto."""
    with motor.lock:
        frota = [dict(b) for b in motor.onibus.values()]
    saida = {}
    for li, s, cod, termina in passam:
        for b in frota:
            if b.get("cod_it") != li["cod_it"] or b.get("s") is None or s < b["s"] - 60:
                continue
            eta, fonte = motor._eta(b, s, cod)
            if eta < -5:
                continue            # sem sinal e já devia ter passado
            parado = b["s"] < tempos.TERMINAL_M and not b.get("em_movimento") and fonte != "saida"
            desde = motor._sem_sinal(b)
            item = {"id": str(b["id"]), "cod_it": li["cod_it"], "linha": motor.sigla_exib(li["sigla"]),
                    "destino": li["destino"], "dist_m": round(max(0, motor._falta_m(b, s))),
                    "eta_min": round(max(0.0, eta), 1), "fonte": fonte, "termina": termina,
                    # no terminal sem hora de sair, o tempo só conta depois que ele andar
                    "no_terminal": parado, "saida": fonte == "saida",
                    "sem_sinal_s": round(time.time() - desde) if desde else None,
                    "ao_vivo": True}
            ant = saida.get(item["id"])
            # terminal com saída e chegada: interessa o ônibus em que dá para subir
            if not ant or (ant["termina"], ant["eta_min"]) > (termina, item["eta_min"]):
                saida[item["id"]] = item
    return list(saida.values())


def _da_cidade(motor, cods, passam, ja, outra=(None, {})):
    """O que a cidade prevê no ponto e o app não acompanha. (lista, falhou?)

    `outra` é a parada em que a cidade cadastrou variações que param aqui (`calcadas.pelo_cadastro`).
    """
    cods = _numeros(cods)
    listas = [[pv for pv in lista if not calcadas.fora_daqui(pv.get("sgLin"), _seguro(int, pv.get("codItinerario")), c)]
              for c, lista in zip(cods, _pool.map(api.previsoes_recentes, cods))]
    if outra[0] is not None:
        listas.append([pv for pv in api.previsoes_recentes(outra[0]) if _seguro(int, pv.get("codItinerario")) in outra[1]])
    with motor.lock:
        frota = {str(v) for v in motor.onibus}
    por_it = {li["cod_it"]: (li, s) for li, s, _, _ in passam}
    saida, vistos = [], set(ja)
    for lista in listas:
        for pv in lista:
            lido = api.ler_previsao(pv.get("prev"))
            vid = str(pv.get("numVeicGestor") or "")
            chave = vid or (norm_sigla(pv.get("sgLin")), str(pv.get("prev")))
            # acompanhado e fora da lista ao vivo: já passou daqui
            if not lido or chave in vistos or (vid in frota and lido[0] == "min"):
                continue
            vistos.add(chave)
            cod_it = _seguro(int, pv.get("codItinerario"))
            cidade.ver(pv.get("sgLin"), cod_it)
            li, s = por_it.get(cod_it, (None, None))
            eta, hora = None, None
            if lido[0] == "min":
                eta = max(0.0, float(lido[1]) + outra[1].get(cod_it, 0) / 1000 / 18 * 60)
            else:
                hora = "%02d:%02d" % lido[1]
                if li:
                    eta = max(0.0, (motor._proximo_hhmm(*lido[1]) - time.time()) / 60
                              + motor._minutos({"linha": li["sigla"], "cod_it": cod_it}, 0, s, 18.0))
            saida.append({"id": vid, "cod_it": cod_it, "linha": motor.sigla_exib(norm_sigla(pv.get("sgLin"))),
                          "destino": li["destino"] if li else cidade.destino(cod_it, lambda s, ps: _destino(motor, s, ps))
                          or str(pv.get("apelidoLinha") or "").strip(),
                          "eta_min": None if eta is None else round(eta, 1), "fonte": "cidade",
                          "termina": bool(li and s > li["rota"].comprimento - FIM_M),
                          "no_terminal": False, "saida": hora is not None, "hora_saida": hora,
                          "sem_sinal_s": None, "ao_vivo": False})
    return saida, bool(cods) and all(c in api.previsoes_falhas for c in cods)


_lidos = {}            # cod_it -> (ts da tentativa, ts da leitura, veículos), só das linhas não acompanhadas
_lidos_trava = threading.Lock()


def _veiculo(cod_it, vid):
    """(leitura da cidade, ts) de um ônibus não acompanhado. No máximo uma consulta por minuto."""
    with _lidos_trava:
        tentou, ts, lista = _lidos.get(cod_it, (0, 0, []))
        if not 0 <= time.time() - tentou < POSICAO_S:       # a falha também espera a vez
            novos = _seguro(api.veiculos_do_itinerario, cod_it)
            if novos is not None:
                ts, lista = time.time(), novos
            if len(_lidos) > 50:
                _lidos.clear()
            _lidos[cod_it] = (time.time(), ts, lista)
    return next((v for v in lista if str(v.get("numVeicGestor")) == vid), None), ts


def previsto(motor, linha, cod_it, vid="", hora="", cod="", eta=None):
    """Um ônibus da lista do ponto que o app não acompanha, no formato de `detalhes_onibus`.

    Com `vid`, onde a cidade o vê. Sem ele, a saída das `hora` ainda não tem ônibus: vão a rota e as
    paradas, com o tempo contado da saída. `eta` são os minutos que a cidade deu para o ponto `cod`.
    """
    b = {"id": vid, "linha": norm_sigla(linha), "cod_it": cod_it, "vel_kmh": None}
    extra, espera = {}, 0.0
    if vid:
        v, ts = _veiculo(cod_it, vid)
        rota = _seguro(api.rota_do_itinerario, cod_it)
        pos = _seguro(lambda: (float(v["lat"]), float(v["long"]))) if v else None
        if pos:
            b.update(lat=pos[0], lon=pos[1], direcao=_seguro(int, v.get("direcao")),
                     em_movimento=str(v.get("flagAnimacao", "")).lower() == "true")
            if rota:
                b["s"], b["offset"] = rota.projetar(pos)
            extra["lido_s"] = round(time.time() - ts)
    else:
        h = re.fullmatch(r"(\d{1,2}):(\d{2})", hora)
        if h:
            b.update(s=0.0, offset=0.0)
            espera = max(0.0, (motor._proximo_hhmm(int(h[1]), int(h[2])) - time.time()) / 60)
    d = motor.detalhes(b, perguntar=False)
    ps = d["paradas"]
    # o tempo da cidade para este ponto acerta o ritmo das outras paradas
    aqui = next((p["eta_min"] for p in ps if str(p["cod"]) == str(cod) and not p["passou"]), None)
    ritmo = eta / aqui if vid and eta and eta >= 1 and aqui and aqui >= 1 else 1.0
    for p in ps:
        if p["eta_min"] is not None:
            p["eta_min"] = round(espera + p["eta_min"] * min(2.0, max(.5, ritmo)), 1)
    d["onibus"].update(extra, linha=motor.sigla_exib(b["linha"]))
    return d


def _ordem(o):
    return (o["eta_min"] is None or o["no_terminal"], o["eta_min"] or 0)


def _numeros(cods):
    return [int(c) if str(c).isdigit() else c for c in cods]     # mesma chave de cache do motor


def _acessiveis(cods):
    """Ônibus acessíveis, nas previsões que `_da_cidade` acabou de ler (vêm do cache)."""
    return {str(pv.get("numVeicGestor")) for c in _numeros(cods) for pv in api.previsoes_recentes(c)
            if pv.get("numVeicGestor") and api.acessivel(pv)}


def _atendem(motor, cods, passam):
    """Todas as linhas do ponto, pelo cadastro da cidade e pelas acompanhadas."""
    siglas = {li["sigla"] for li, _, _, _ in passam}
    for lista in _pool.map(api.linhas_da_parada, _numeros(cods)):
        siglas.update(lista)
    return sorted(map(motor.sigla_exib, siglas))


def _sem_repetir(lista):
    """Tira a saída do quadro que já é um ônibus da lista, para não contar o mesmo duas vezes."""
    fora = []
    for o in lista:
        if not o["id"] or o["eta_min"] is None or o["no_terminal"]:
            continue
        iguais = [x for x in lista if not x["id"] and x["eta_min"] is not None and all(x is not f for f in fora)
                  and (x["linha"], x["destino"], x["termina"]) == (o["linha"], o["destino"], o["termina"])
                  and abs(x["eta_min"] - o["eta_min"]) <= chance.FOLGA_MIN]
        if iguais:
            fora.append(min(iguais, key=lambda x: abs(x["eta_min"] - o["eta_min"])))
    return [x for x in lista if all(x is not f for f in fora)]


def _confianca(motor, passam, lista):
    """Em quantos dias a saída sem veículo passou mesmo aqui; None em linha não acompanhada."""
    agora = _agora(motor)
    for o in lista:
        if o["id"] or o["eta_min"] is None:
            continue
        its = [(li["cod_it"], s, li["sigla"]) for li, s, _, termina in passam if li["minha"] and not termina
               and (motor.sigla_exib(li["sigla"]), li["destino"]) == (o["linha"], o["destino"])]
        if its:
            em = agora + timedelta(minutes=o["eta_min"])
            c = chance.no_horario(its[0][2], [i[:2] for i in its], em.date(), agora.tzinfo, em.hour * 60 + em.minute)
            o["chance"] = c if c["dias"] else None


def _vindo(motor, cods, passam, outra=(None, {})):
    vivos = _ao_vivo(motor, passam)
    cidade, falhou = _da_cidade(motor, cods, passam, {o["id"] for o in vivos}, outra)
    acessiveis = _acessiveis([*cods, *([outra[0]] if outra[0] is not None else [])])
    for o in vivos + cidade:
        o["acessivel"] = o["id"] in acessiveis
    lista = _sem_repetir(vivos + cidade)
    _confianca(motor, passam, lista)
    return sorted(lista, key=_ordem), falhou


def _dar_tempo(motor, o, pe):
    """'no_ponto', 'da' (com minutos de folga), 'saia' ou 'nao_da'; None se não há como saber."""
    if o["eta_min"] is None or o["no_terminal"] or o["termina"] or not pe:
        return None
    if pe["no_ponto"]:
        return {"como": "no_ponto"}
    sobra = o["eta_min"] - pe["min"]
    folga = sobra - float(motor.cfg["ajustes"].get("margem_embarque_min", 2))
    if sobra < 0:
        return {"como": "nao_da"}
    return {"como": "da", "sair_min": int(folga)} if folga >= 1 else {"como": "saia"}


def _depois(motor, passam, vindo, agora):
    """Horários em que a linha costuma passar, sem repetir o que já está vindo."""
    grupos = {}
    for li, s, _, termina in passam:
        if not termina:             # quem espera no ponto quer subir, não descer
            grupos.setdefault((li["sigla"], li["destino"]), []).append((li["cod_it"], s))
    base = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    saida = []
    for (sigla, destino), its in grupos.items():
        linha = motor.sigla_exib(sigla)
        ja = [o["eta_min"] for o in vindo if o["linha"] == linha and o["destino"] == destino
              and o["eta_min"] is not None and not o["no_terminal"]]
        for dia in (base, base + timedelta(days=1)):       # perto da meia-noite, o dia seguinte
            for h in chance.horarios(sigla, its, dia.date(), agora.tzinfo):
                em = (dia + timedelta(minutes=h["min"]) - agora).total_seconds() / 60
                if not 2 < em <= DEPOIS_MIN or h["situacao"] == "rara" \
                        or any(abs(em - e) <= chance.FOLGA_MIN for e in ja):
                    continue
                saida.append({**h, "linha": linha, "destino": destino, "em_min": round(em)})
    saida.sort(key=lambda x: x["em_min"])
    return saida[:MAX_DEPOIS]


def _talvez(motor, lat, lon, vindo, depois):
    """Ônibus sem GPS que alguém já pegou aqui, fora dos horários que já se sabe."""
    ja = {}
    for o in vindo:
        if o["eta_min"] is not None and not o["no_terminal"]:
            ja.setdefault(norm_sigla(o["linha"]), []).append(o["eta_min"])
    for h in depois:
        ja.setdefault(norm_sigla(h["linha"]), []).append(h["em_min"])
    return semgps.na_tela(motor, lat, lon, ja=ja, ate_min=DEPOIS_MIN)


def _agora(motor):
    return datetime.fromtimestamp(time.time(), motor.fuso())


def _pessoa(motor, pid):
    """(posição, idade_s, nome) da pessoa pedida ou da primeira com GPS."""
    ativas = [p for p in motor.cfg.get("pessoas", []) if p.get("ativo", True)]
    for p in sorted(ativas, key=lambda p: str(p["id"]) != str(pid)):
        pos, idade = motor.posicao_com_idade(p.get("entidade"))
        if pos:
            return pos, idade, p["nome"]
    return None, None, None


def _situacao_leitura(motor, falhou):
    """Texto se o que está na tela pode estar incompleto."""
    velho = motor.linhas_observadas() and time.time() - (motor.ultimo_ciclo or 0) > 180
    if motor.erro_ciclo or velho or falhou:
        return "A cidade não respondeu agora. Pode faltar ônibus nesta lista."
    return ""


def _por_linha(lugares):
    """O que dá para pegar, uma vez por linha e destino, no ponto mais perto a pé.

    [{linha, destino, ponto: índice em `lugares`, vindo: [até 3], depois}]; quem lê quer o
    ônibus, e o mesmo ônibus passa em vários dos pontos perto.
    """
    grupos = {}
    for i, x in enumerate(lugares):
        pe = (x["pe"] or {}).get("min", 0)
        for o in x["vindo"]:
            if o["eta_min"] < pe - 1:
                continue                    # não dá tempo de chegar a pé
            g = grupos.setdefault((o["linha"], o["destino"]), {
                "linha": o["linha"], "destino": o["destino"], "ponto": i, "vindo": [], "depois": None})
            if g["ponto"] == i and len(g["vindo"]) < 3:
                g["vindo"].append(o)
    for i, x in enumerate(lugares):
        for h in x["depois"]:
            if h["em_min"] >= (x["pe"] or {}).get("min", 0):
                grupos.setdefault((h["linha"], h["destino"]), {
                    "linha": h["linha"], "destino": h["destino"], "ponto": i, "vindo": [], "depois": h})
    return sorted(grupos.values(), key=lambda g: g["vindo"][0]["eta_min"] if g["vindo"]
                  else g["depois"]["em_min"])


def proximos(motor, pid=None, centro=None):
    """Pontos mais perto da pessoa ou, com `centro`, de um lugar do mapa."""
    pos, idade, nome = _pessoa(motor, pid)
    alvo = centro or pos
    if not alvo:
        return {"ok": False, "sem_posicao": True}
    linhas = _linhas(motor)
    paradas = [p for li in linhas for p in li["paradas"]]
    # a busca da cidade traz pontos de outras linhas, mas falha em alguns lugares
    paradas += _seguro(cidade.perto, alvo[0], alvo[1], RAIO_M, padrao=[])
    perto = [p for p in paradas if geo.haversine(alvo, (p["lat"], p["lon"])) <= RAIO_M]
    lugares = _juntar(perto)
    for x in lugares:
        x["alvo_m"] = round(geo.haversine(alvo, (x["lat"], x["lon"])))
    lugares.sort(key=lambda x: x["alvo_m"])
    agora, falhas = _agora(motor), []

    lista = lugares[:NA_LISTA]
    for li in linhas:           # o ponto mais perto de cada sentido pode não estar entre eles
        cods = {str(p["cod"]) for p in li["paradas"] if p["s"] <= li["rota"].comprimento - FIM_M}
        serve = [x for x in lugares if cods & set(x["cods"])][:POR_SENTIDO]
        lista += [x for x in serve if x not in lista and len(lista) < MAX_LISTA]
    andando = list(_pool.map(lambda x: _a_pe(motor, pos, x), lista))
    for x, pe in zip(lista, andando):
        passam = _passam(linhas, x["cods"])
        vindo, falhou = _vindo(motor, x["cods"], passam)
        falhas.append(falhou)
        x["pe"] = {k: v for k, v in pe.items() if k != "caminho"} if pe else None
        x["vindo"] = [o for o in vindo if not o["termina"] and not o["no_terminal"]
                      and o["eta_min"] is not None][:6]
        x["depois"] = _depois(motor, passam, vindo, agora)
    if not centro:
        lista.sort(key=lambda x: x["pe"]["dist_m"] if x["pe"] else x["alvo_m"] * 2)
    return {"ok": True, "pessoa": nome, "idade_s": None if idade is None else round(idade),
            "pos": pos, "centro": centro, "pontos": lista,
            "por_linha": _por_linha(lista),
            "aviso": _situacao_leitura(motor, any(falhas))}


def na_area(motor, lat, lon, raio):
    """Pontos de uma área do mapa, sem previsão. `minha`: atendido por linha acompanhada."""
    centro = (lat, lon)
    minhas = _juntar(p for li in _linhas(motor) for p in li["paradas"]
                     if geo.haversine(centro, (p["lat"], p["lon"])) <= raio)
    cods = {c for x in minhas for c in x["cods"]}
    outras = [] if raio > RAIO_M else _juntar(
        p for p in _seguro(cidade.perto, lat, lon, 1000, padrao=[])
        if str(p.get("cod")) not in cods)
    saida = [{**x, "minha": True} for x in minhas] + [{**x, "minha": False} for x in outras]
    saida.sort(key=lambda x: geo.haversine(centro, (x["lat"], x["lon"])))
    return {"ok": True, "pontos": saida[:200]}


# ---------------------------------------------------------------- os dois lados do ponto
_lados = {}            # códigos do ponto tocado -> (ts, [paradas do outro lado], [partes do ponto])
_lados_trava = threading.Lock()


def _base(nome):
    """Nome para comparar: sem "(SAIDA)"/"(CHEGADA)", acento e pontuação, abreviações por extenso."""
    n = unicodedata.normalize("NFKD", _nome(nome)).encode("ascii", "ignore").decode().upper()
    return " ".join(ABREV.get(x, x) for x in re.sub(r"[^A-Z0-9]+", " ", n).split())


def _sufixo(nome):
    m = re.search(r"\((SA[IÍ]DA|CHEGADA)\)\s*$", str(nome or ""), re.I)
    return "" if not m else "CHEGADA" if m[1].upper() == "CHEGADA" else "SAIDA"


def _endereco(nome):
    """"Estr. do Jaíba, 6883-6919" ou sem nome: cada calçada tem outro número."""
    n = _nome(nome)
    return "," in n or not n or n.lower().startswith("unnamed")


def icone(destino):
    """aviao, terminal, saude, estudo, compras, centro ou bairro."""
    texto = f" {_base(destino)} "
    return next((k for k, palavras in ICONES if any(f" {w} " in texto for w in palavras)), "bairro")


def _rumos(linhas, cod):
    """Rumo do traçado em cada itinerário que para em `cod` e não termina ali."""
    return [calcadas.rumo_curto(li["rota"], s) for li, s, _, fim in _passam(linhas, {str(cod)}) if not fim]


def outros_lados(alvo, candidatos, rumos):
    """As paradas do outro lado da rua de `alvo`, a mais perto de cada sentido. Não consulta nada.

    `alvo` e cada candidato: {cod, nome, lat, lon}. `rumos`: cod -> [graus] dos itinerários dali.
    1. Mesmo nome (`_base`) a até `PAR_M`; nome de endereço, mesma rua a até `RUA_M`.
    2. Com rumo dos dois lados, algum par de itinerários anda em sentidos opostos (`RUMO_OPOSTO`).
       Sem rumo de um dos lados, só vale "(SAIDA)" de um e "(CHEGADA)" do outro.
    3. Duas paradas no mesmo sentido: fica a mais perto.
    """
    base, end = _base(alvo["nome"]), _endereco(alvo["nome"])
    rua = _base(str(alvo["nome"]).split(",")[0])
    meus = rumos.get(str(alvo["cod"])) or []
    achados, vistos = [], {str(alvo["cod"])}
    for q in candidatos:
        if str(q.get("cod")) in vistos or q.get("lat") is None or end != _endereco(q.get("nome")):
            continue
        vistos.add(str(q["cod"]))
        d = geo.haversine((alvo["lat"], alvo["lon"]), (q["lat"], q["lon"]))
        if (d > RUA_M or _base(str(q["nome"]).split(",")[0]) != rua) if end else (d > PAR_M or _base(q["nome"]) != base):
            continue
        deles = rumos.get(str(q["cod"])) or []
        if meus and deles:
            opostos = [b for b in deles if any(geo.diferenca_rumo(a, b) >= calcadas.RUMO_OPOSTO for a in meus)]
            if not opostos:
                continue
            sentido = opostos[0]
        elif {_sufixo(alvo["nome"]), _sufixo(q["nome"])} == {"SAIDA", "CHEGADA"}:
            sentido = None
        else:
            continue
        achados.append((d, sentido, q))
    escolhidos = []
    for d, sentido, q in sorted(achados, key=lambda x: x[0]):
        if any((s is None) == (sentido is None) and (s is None or geo.diferenca_rumo(s, sentido) < calcadas.MESMO_RUMO)
               for _, s, _ in escolhidos):
            continue
        escolhidos.append((d, sentido, q))
    return [q for _, _, q in escolhidos][:LADOS_MAX - 1]


def _todas_as_linhas(motor, linhas, lat, lon):
    """As linhas acompanhadas e os itinerários que `cidade` já guardou perto dali. Não consulta."""
    minhas = {li["cod_it"] for li in linhas}
    guardadas = _seguro(cidade.linhas, lambda s, ps: _destino(motor, s, ps), None, [(lat, lon)], PAR_M + 50,
                        padrao=[])
    return linhas + [li for li in guardadas if li["cod_it"] not in minhas]


def _partes(cods, perto):
    """Chegada e saída que `_juntar` fez virar um ponto só (fim de linha, terminal): uma parte por
    sufixo, a saída primeiro. [] se algum código não tem "(SAIDA)" ou "(CHEGADA)" ou só há um lado."""
    if len(cods) < 2:
        return []
    por_cod = {}
    for p in perto:             # o nome com "(SAIDA)" ou "(CHEGADA)" vale mais que um sem
        if str(p.get("cod")) not in por_cod or _sufixo(p.get("nome")):
            por_cod[str(p.get("cod"))] = p
    grupos = {}
    for c in cods:
        q = por_cod.get(str(c))
        suf = _sufixo(q["nome"]) if q else ""
        if not suf:
            return []
        grupos.setdefault(suf, []).append(q)
    if len(grupos) < 2:
        return []
    return [{"cods": [str(q["cod"]) for q in grupos[k]], "nome": _nome(grupos[k][0]["nome"]),
             "lat": grupos[k][0]["lat"], "lon": grupos[k][0]["lon"], "sufixo": k} for k in ("SAIDA", "CHEGADA")]


def _do_outro_lado(cods, lat, lon, nome, linhas):
    """(paradas do outro lado, partes do ponto), guardadas por um dia. A busca da cidade em volta do
    ponto é a única consulta, e `api.paradas_proximas` a guarda por 7 dias."""
    chave = ",".join(sorted(cods))
    with _lados_trava:
        ts, outros, partes = _lados.get(chave, (0, None, []))
    if outros is not None and time.time() - ts < (LADOS_S if outros or partes else DE_NOVO_S):
        return outros, partes
    try:
        perto = cidade.perto(lat, lon, PERTO_PAR_M)
    except Exception as e:
        log.debug(f"outro lado de {chave}: {e}")
        return outros or [], partes     # a cidade falhou: não guarda a falta de par
    perto += [p for li in linhas for p in li["paradas"]]
    perto = [p for p in perto if p.get("lat") is not None
             and geo.haversine((lat, lon), (p["lat"], p["lon"])) <= PAR_M]
    eu = next((p for p in perto if str(p.get("cod")) in cods), None)
    alvo = {"cod": cods[0], "nome": nome if _sufixo(nome) or not eu else eu["nome"], "lat": lat, "lon": lon}
    fora = [p for p in perto if str(p.get("cod")) not in cods]
    rumos = {str(c): _rumos(linhas, c) for c in {*cods, *(p["cod"] for p in fora)}}
    rumos[str(alvo["cod"])] = [r for c in cods for r in rumos.get(str(c), [])]
    outros = [{"cod": str(q["cod"]), "nome": q["nome"], "lat": q["lat"], "lon": q["lon"]}
              for q in outros_lados(alvo, fora, rumos)]
    partes = _partes(cods, perto)
    with _lados_trava:
        if len(_lados) > 300:
            _lados.clear()
        _lados[chave] = (time.time(), outros, partes)
    return outros, partes


def _rotulo(passam):
    """O destino do letreiro que mais se repete no lado; dois, se as linhas vão a lugares diferentes."""
    conta = {}
    for li, _, _, fim in passam:
        if not fim:
            conta[li["destino"]] = conta.get(li["destino"], 0) + 1
    return " / ".join(sorted(conta, key=lambda x: -conta[x])[:2])


def _a_frente(passam):
    """Nome da primeira parada com nome a `A_FRENTE_M` ou mais à frente, no primeiro itinerário."""
    for li, s, _, fim in passam:
        if fim:
            continue
        p = next((p for p in li["paradas"] if p["s"] >= s + A_FRENTE_M and not _endereco(p["nome"])), None)
        if p:
            return _nome(p["nome"])
    return ""


def _proximo(lista):
    o = min((o for o in lista if o["eta_min"] is not None and not o["termina"] and not o["no_terminal"]),
            key=lambda o: o["eta_min"], default=None)
    return {"linha": o["linha"], "eta_min": o["eta_min"]} if o else None


def _sugerido(motor, pid, lados):
    """O lado em que um trajeto da pessoa embarca, ou o contrário daquele em que ele desce."""
    for t in motor.cfg.get("trajetos", []):
        if not t.get("ativo", True) or (pid and t.get("pessoa") and str(t["pessoa"]) != str(pid)):
            continue
        sobe, desce = str((t.get("ponto") or {}).get("cod") or ""), str((t.get("destino") or {}).get("cod") or "")
        for i, lado in enumerate(lados):
            if sobe and sobe in lado["cods"]:
                return i
        for i, lado in enumerate(lados):
            if desce and desce in lado["cods"] and len(lados) == 2:
                return 1 - i
    return None


def lados(motor, abertos, partes, outros, lat, lon, nome, todas, vindo, pid=None):
    """Os sentidos do ponto: o aberto primeiro, depois as outras partes e o outro lado da rua. [] se não tem par.

    `partes`: chegada e saída juntadas num ponto só (`_partes`). Cada sentido: {cods, nome, lat, lon,
    destino, icone, proximo, aberto, sugerido}. O próximo ônibus do lado fechado vem só do que o app
    acompanha ao vivo: abrir o card não pergunta nada à cidade.
    """
    if partes:
        lista = sorted(({**x, "aberto": x["cods"] == abertos, "parte": True} for x in partes),
                       key=lambda x: not x["aberto"])
    else:
        lista = [{"cods": abertos, "nome": _nome(nome) or nome, "lat": lat, "lon": lon,
                  "sufixo": _sufixo(nome), "aberto": True}]
    if not outros and len(lista) < 2:
        return []
    lista += [{"cods": [q["cod"]], "nome": _nome(q["nome"]), "lat": q["lat"], "lon": q["lon"],
               "sufixo": _sufixo(q["nome"]), "aberto": False} for q in outros]
    for x in lista:
        passam = _passam(todas, set(x["cods"]))
        x["_passam"] = passam
        x["destino"] = _rotulo(passam)
        x["proximo"] = _proximo(vindo if x["aberto"] else _ao_vivo(motor, passam))
    if len({x["destino"] for x in lista}) < len(lista):        # linha circular: mesmo letreiro dos dois lados
        for x in lista:
            x["destino"] = _a_frente(x["_passam"]) or x["destino"]
    for x in lista:
        x["destino"] = x["destino"] or {"SAIDA": "Saída", "CHEGADA": "Chegada"}.get(x["sufixo"]) or x["nome"]
        x["icone"] = icone(x["destino"])
        del x["_passam"], x["sufixo"]
    i = _sugerido(motor, pid, lista)
    for j, x in enumerate(lista):
        x["sugerido"] = j == i
    return lista


def ponto(motor, cods, lat, lon, nome, pid=None, abrir=()):
    """Tudo o que se sabe de um ponto: quem vem, se dá tempo e o que costuma passar.

    `abrir`: com chegada e saída juntadas em `cods`, os códigos da parte que a pessoa escolheu.
    """
    pos, idade, _ = _pessoa(motor, pid)
    minhas = _linhas(motor)
    todas = _seguro(_todas_as_linhas, motor, minhas, lat, lon, padrao=minhas)
    outros, partes = _seguro(_do_outro_lado, [str(c) for c in cods], lat, lon, nome, todas, padrao=([], []))
    grupo = cods = [str(c) for c in cods]
    if partes:
        # chegada e saída do mesmo lugar: abre uma só, a escolhida, a que o trajeto pede ou a saída
        i = next((j for j, x in enumerate(partes) if set(x["cods"]) == {str(c) for c in abrir or ()}), None)
        i = _sugerido(motor, pid, partes) if i is None else i
        cods = partes[i or 0]["cods"]
    passam = _passam(minhas, cods)
    linhas = _atendem(motor, cods, passam)
    vindo, falhou = _vindo(motor, cods, passam, calcadas.pelo_cadastro(linhas, cods))
    pe = _a_pe(motor, pos, {"lat": lat, "lon": lon})
    for o in vindo:
        o["tempo"] = _dar_tempo(motor, o, pe)
    # em destaque, o primeiro que dá para pegar
    pegaveis = [o for o in vindo if o["eta_min"] is not None and not o["no_terminal"]
                and not o["termina"]]
    destaque = next((o for o in pegaveis if (o["tempo"] or {}).get("como") != "nao_da"), None)
    if destaque:
        vindo.remove(destaque)
    trecho = []
    if destaque and destaque["ao_vivo"]:
        with motor.lock:
            b = dict(motor.onibus.get(destaque["id"]) or {})
        alvo = next(((li, s) for li, s, _, fim in passam if li["cod_it"] == b.get("cod_it")
                     and not fim and s >= (b.get("s") or 0) - 60), None)
        if alvo:
            trecho = motor._ate_o_ponto(b, alvo[0]["rota"], alvo[1])
    todos = vindo + ([destaque] if destaque else [])
    depois = _depois(motor, passam, todos, _agora(motor))
    # o tocado já tem o nome sem "(SAIDA)" e "(CHEGADA)" quando vem da lista; os outros lados, não
    sentidos = _seguro(lados, motor, cods, partes, outros, lat, lon, nome, todas, todos, pid, padrao=[])
    return {"ok": True, "cods": cods, "nome": nome, "lat": lat, "lon": lon, "pe": pe,
            "lados": sentidos, "grupo": grupo if partes else None,
            "idade_s": None if idade is None else round(idade), "pos": pos,
            "destaque": destaque, "vindo": vindo, "trecho": trecho,
            "depois": depois, "talvez": _talvez(motor, lat, lon, todos, depois),
            "linhas": linhas,
            "acompanhadas": sorted({motor.sigla_exib(li["sigla"]) for li, _, _, _ in passam}),
            "aviso": _situacao_leitura(motor, falhou)}

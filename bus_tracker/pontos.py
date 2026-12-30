"""Pontos perto da pessoa e o que vem em cada um: ao vivo, pela cidade e pela chance.

Não avisa nem muda viagem. Previsão ao vivo sai de `Motor._eta`; a chance, de `chance`.
"""

import logging
import re
import threading
import time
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


def ponto(motor, cods, lat, lon, nome, pid=None):
    """Tudo o que se sabe de um ponto: quem vem, se dá tempo e o que costuma passar."""
    pos, idade, _ = _pessoa(motor, pid)
    passam = _passam(_linhas(motor), cods)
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
    return {"ok": True, "cods": cods, "nome": nome, "lat": lat, "lon": lon, "pe": pe,
            "idade_s": None if idade is None else round(idade), "pos": pos,
            "destaque": destaque, "vindo": vindo, "trecho": trecho,
            "depois": depois, "talvez": _talvez(motor, lat, lon, todos, depois),
            "linhas": linhas,
            "acompanhadas": sorted({motor.sigla_exib(li["sigla"]) for li, _, _, _ in passam}),
            "aviso": _situacao_leitura(motor, falhou)}

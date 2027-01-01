"""O que está acontecendo, em quatro sensores por pessoa no Home Assistant.

Servem para quem lê o HA de fora, como um assistente de voz: `sensor.bus_tracker_<nome>` tem a
resposta pronta em `resumo`, e `_proximo_onibus`, `_caminhada` e `_viagem` têm os números. Usa só
o que `Motor._avaliar` acabou de calcular (`Motor.infos`): não consulta a cidade nem notifica.
Nenhum deles leva posição.
"""

import logging
import re
import time
import unicodedata

from app.base import geo, ha
from app.motor.comum import NO_PONTO_M, _idade_estado
from app.viagem import avisos, caminhada, diario, viagem

log = logging.getLogger("bus_tracker.entidades")

SAIDA_FOLGA_M = 150       # o iPhone só avisa que saiu uns 100 m depois da borda da zona
INFO_S = 120              # conta mais velha que isso não é a de agora
REPETIR_S = 600           # o HA esquece estes sensores quando reinicia
CIDADE_MUDA_S = 180
ANOTAR_S = 60
UNIDADE = {"m": 1.0, "km": 1000.0, "mi": 1609.344, "ft": 0.3048, "yd": 0.9144}
SUFIXOS = ("", "_proximo_onibus", "_caminhada", "_viagem")

_publicados = {}          # entidade -> (ts, estado, atributos)


def limpar():
    _publicados.clear()


def _slug(nome):
    txt = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", txt).strip("_")


def nomes(pessoas):
    """pessoa_id -> nome no HA; nomes iguais ganham o id."""
    slugs = {p["id"]: _slug(p.get("nome")) or _slug(p["id"]) for p in pessoas}
    todos = list(slugs.values())
    return {i: s if todos.count(s) == 1 else f"{s}_{_slug(i)}" for i, s in slugs.items()}


def _n(v, um, varios):
    return f"{v} {um if v == 1 else varios}"


def _min(v):
    return _n(max(0, round(v)), "minuto", "minutos")


def _metros(v):
    return int(round(v, -1))


# ------------------------------------------------------------------ caminhada
def acompanhar(motor, pessoa, t):
    """Lê o contador de passos e percebe a saída do local e a chegada ao ponto."""
    pid, fixes = pessoa["id"], motor.fixes.get(pessoa["id"]) or []
    st = ha.estado(motor.sensor_do_celular(pessoa, "distance")) or {}
    un = UNIDADE.get((st.get("attributes") or {}).get("unit_of_measurement") or "m")
    valor, idade = viagem.numero(st.get("state")), _idade_estado(st)
    if valor is not None and valor >= 0 and un and idade is not None:
        caminhada.contar(pid, time.time() - idade, valor * un)
    if not fixes:
        return
    f = fixes[-1]
    pontos = _pontos(motor, t)
    perto = min(pontos, key=lambda p: geo.haversine((f.lat, f.lon), (p["lat"], p["lon"])), default=None)
    desde = perto and avisos.chegou_ao_ponto(fixes, perto, NO_PONTO_M)
    if desde:
        ini = motor._saidas_pe.get(pid)
        reta = geo.haversine(ini, (perto["lat"], perto["lon"])) if ini else 0
        c = ini and caminhada.chegou(pid, perto.get("cod"), desde, reta, pessoa.get("aprender") is not False)
        if c:
            motor.registrar(f"Caminhada de {pessoa['nome']} até {perto['nome']}: {c['m']} m em "
                            f"{_min(c['s'] / 60)}")
        return
    casa = motor.posicao_casa()
    lugares = [(t.get("zona_saida"), motor._zona(t)),
               ("casa", casa and (*casa, (motor.cfg.get("casa") or {}).get("raio") or 150))]
    for nome, z in lugares:
        if z and (f.acc or 0) <= 100 and geo.haversine((f.lat, f.lon), z[:2]) <= z[2] + SAIDA_FOLGA_M:
            caminhada.saiu(pid, nome, f.ts)
            motor._saidas_pe[pid] = (f.lat, f.lon)
            return


def _pontos(motor, t):
    x = motor.infos.get(str(t.get("id")))
    if not x:
        return []
    return [p for p in [x["info"].get("ponto")] + [b.get("ponto") for b in x["info"]["onibus"]] if p]


# ------------------------------------------------------------------ montagem
def _onibus(motor, pid, info, gps_ts, agora, ts):
    """Os ônibus que vêm, na ordem em que passam, cada um com a conta de dar tempo."""
    aj = motor.cfg["ajustes"]
    margem = float(aj.get("margem_embarque_min", 2))
    v = float(aj.get("velocidade_caminhada_kmh", 4.5)) / 3.6
    saida = []
    for b in info["onibus"]:
        if b.get("eta_min") is None or not b.get("ponto"):
            continue
        atraso = (b.get("atraso_min") or 0) if b.get("sem_sinal") else 0
        passa = ts + (b["eta_min"] - atraso) * 60
        pe = caminhada.a_pe(pid, b["ponto"], gps_ts, agora, v)
        res, folga = caminhada.da_tempo((passa - agora) / 60, pe, margem)
        if atraso >= 1:
            res = "apertado"          # já devia ter passado: pode ter ido ou estar chegando
        saida.append({"linha": b["linha"], "passa": passa, "pe": pe, "res": res, "folga": folga,
                      "ponto": b["ponto"], "sem_sinal": b.get("sem_sinal"), "atraso": atraso})
    return sorted(saida, key=lambda x: x["passa"])


def _no_ponto(f, ponto):
    return bool(ponto) and geo.haversine((f.lat, f.lon), (ponto["lat"], ponto["lon"])) \
        <= NO_PONTO_M + min(f.acc or 0, 50)


def _alcancavel(lista, f):
    """(perdidos, o que dá para pegar e os que vêm depois dele).

    Vale o primeiro que não é "não dá tempo", ou que passa no ponto onde a pessoa já está. Se
    nenhum der, vale o primeiro que passa, e não há perdidos a citar.
    """
    i = next((i for i, b in enumerate(lista)
              if b["res"] != "não dá tempo" or _no_ponto(f, b["ponto"])), 0)
    return lista[:i], lista[i:]


def _frase_perdidos(motor, perdidos):
    txt = " nem ".join(f"a {b['linha']} das {motor._hhmm(b['passa'])}" for b in perdidos[-2:])
    return f"Você não alcança {txt}." if txt else ""


def _frase_onibus(motor, b, agora):
    if b["atraso"] >= 1:
        return (f"A {b['linha']} está sem sinal desde {motor._hhmm(b['sem_sinal'])} e devia ter "
                f"passado às {motor._hhmm(b['passa'])}.")
    falta = (b["passa"] - agora) / 60
    txt = f"A {b['linha']} passa às {motor._hhmm(b['passa'])}, " + \
        ("agora" if falta < .5 else f"em {_min(falta)}")
    return txt + (f", mas está sem sinal desde {motor._hhmm(b['sem_sinal'])}." if b["sem_sinal"] else ".")


def _frase_pe(pe):
    (a, b), (x, y) = pe["m"], pe["min"]
    if y - x < 1:
        return f"Faltam {_metros(b)} metros, uns {_min(max(1, y))} no seu ritmo."
    return (f"Faltam entre {_metros(a)} e {_metros(b)} metros, até {_min(max(1, y))} no seu ritmo, "
            "porque o celular está mandando os dados com atraso.")


def _frase_folga(b):
    pior, melhor = b["folga"]
    if b["res"] == "dá tempo":
        return f"Sobram pelo menos {_min(int(pior))}." if melhor - pior >= 1 else f"Sobram {_min(int(pior))}."
    if b["res"] == "não dá tempo":
        return f"Você chegaria uns {_min(max(1, -melhor))} depois."
    return ""


def montar(motor, pessoa, t, agora):
    """[(estado, atributos)] na ordem de `SUFIXOS`."""
    pid = pessoa["id"]
    fixes = motor.fixes.get(pid) or []
    r = _rastreio(motor, pid)
    vazio = [("unknown", {}), ("unknown", {}), ("sem viagem", {})]
    if r and r.get("a_bordo"):
        return _a_bordo(motor, r, agora)
    if r and r.get("outro"):
        destino, chega = r.get("destino_nome") or "seu destino", r["outro"].get("chega_ts")
        attrs = {"descer_em": destino, **({"descer_as": motor._hhmm(chega)} if chega else {})}
        txt = "Você está em outro transporte, não num ônibus." + (
            f" Deve chegar em {destino} perto das {motor._hhmm(chega)}." if chega else "")
        return [("em outro transporte", {"resumo": txt, "destino": destino})] + vazio[:2] + [("em outro transporte", attrs)]
    if not t:
        return [("fora do horário", {"resumo": "Nenhum trajeto seu está no horário agora."})] + vazio
    x = motor.infos.get(str(t["id"]))
    destino = (t.get("destino") or {}).get("nome") or ""
    esperando = ("esperando", {"destino": destino, "linhas": list(t.get("linhas") or [])})
    if r and r.get("espera_ate", 0) > agora:
        linha = (r.get("passou") or {}).get("linha") or r["linha"]
        return [("no ponto", {"destino": destino, "resumo": f"Você deve estar na {linha}. Estou "
                              "confirmando pelo GPS."})] + vazio[:2] + [esperando]
    if not x or agora - x["ts"] > INFO_S:
        return [("sem ônibus", {"resumo": "Nenhum ônibus vindo agora."})] + vazio[:2] + [esperando]
    info = x["info"]
    if not fixes:
        return [("sem GPS", {"resumo": "Não sei onde você está: o celular não mandou a posição."})] \
            + vazio[:2] + [esperando]
    f = fixes[-1]
    perdidos, lista = _alcancavel(_onibus(motor, pid, info, f.ts, agora, x["ts"]), f)
    ponto = lista[0]["ponto"] if lista else info.get("ponto")
    no_ponto = _no_ponto(f, ponto)
    v = float(motor.cfg["ajustes"].get("velocidade_caminhada_kmh", 4.5)) / 3.6
    pe = lista[0]["pe"] if lista else ponto and caminhada.a_pe(pid, ponto, f.ts, agora, v)
    frases, attrs = [], {"destino": destino}
    if not lista:
        estado = "no ponto" if no_ponto else "sem ônibus"
        frases.append("Nenhum ônibus vindo agora.")
        onibus = ("unknown", {})
    else:
        b = lista[0]
        estado = "no ponto" if no_ponto else b["res"]
        frases.append(_frase_onibus(motor, b, agora))
        if not no_ponto:
            if b["atraso"] < 1:
                frases.insert(0, {"dá tempo": "Dá tempo.", "não dá tempo": "Não dá tempo.",
                                  "apertado": "Está apertado."}[b["res"]])
                attrs["folga_min"] = int(b["folga"][0] // 1)
            frases += [_frase_pe(pe), _frase_folga(b) if b["atraso"] < 1 else ""]
        onibus = (max(0, round((b["passa"] - agora) / 60)), {
            "linha": b["linha"], "passa_as": motor._hhmm(b["passa"]), "ponto": b["ponto"]["nome"],
            "sem_sinal_desde": motor._hhmm(b["sem_sinal"]) if b["sem_sinal"] else None,
            "perdidos": [{"linha": o["linha"], "passa_as": motor._hhmm(o["passa"])} for o in perdidos],
            "depois": [{"linha": o["linha"], "passa_as": motor._hhmm(o["passa"]),
                        "ponto": o["ponto"]["nome"], "resultado": o["res"]} for o in lista[1:4]]})
        if (no_ponto or b["res"] != "dá tempo") and len(lista) > 1:
            o = next((o for o in lista[1:] if no_ponto or o["res"] == "dá tempo"), lista[1])
            frases.append(f"Depois vem a {o['linha']}, às {motor._hhmm(o['passa'])}"
                          + ("." if no_ponto else f": {o['res']}."))
    if no_ponto:
        frases.insert(0, "Você está no ponto.")
        pe = {**pe, "m": (0, 0), "min": (0, 0)}
    elif perdidos:
        frases.insert(0, _frase_perdidos(motor, perdidos))
    if motor.ultimo_ok and agora - motor.ultimo_ok > CIDADE_MUDA_S:
        frases.append(f"A cidade não manda posições desde {motor._hhmm(motor.ultimo_ok)}.")
    attrs["resumo"] = " ".join(x for x in frases if x)
    a_pe = ("unknown", {}) if not pe else (max(0, round(pe["min"][1])), {
        "ponto": ponto["nome"], "faltam_m": _metros(pe["m"][1]), "faltam_m_minimo": _metros(pe["m"][0]),
        "minutos_minimo": max(0, round(pe["min"][0])), "ritmo_kmh": round(pe["vel"] * 3.6, 1),
        "andando": pe["andando"], "gps_ha_min": int((agora - f.ts) // 60),
        "calculo": "no ponto" if no_ponto else pe["fonte"]})
    if lista and not no_ponto and r and info.get("ponto"):
        _anotar(motor, r, lista[0], agora)
    return [(estado, attrs), onibus, a_pe, esperando]


def _anotar(motor, r, b, agora):
    """No diário: a caminhada pela conta antiga e pela nova, para comparar com a chegada real."""
    with motor.lock:
        a = motor._diario(r).setdefault("a_pe", [])
        if not a or agora - a[-1][0] >= ANOTAR_S:
            a.append([round(agora), b["ponto"]["nome"], b["ponto"]["tempo_min"],
                      round(b["pe"]["min"][0], 1), round(b["pe"]["min"][1], 1), b["pe"]["fonte"]])
            diario._limitar(a)


def _a_bordo(motor, r, agora):
    destino, chega = r.get("destino_nome") or "seu destino", r.get("chega_ts")
    txt = f"Você está na {r['linha']}."
    attrs = {"linha": r["linha"], "descer_em": destino}
    if chega:
        falta = (chega - agora) / 60
        txt += f" Desça em {destino} às {motor._hhmm(chega)}, " + ("agora." if falta < .5 else f"em {_min(falta)}.")
        attrs.update(descer_as=motor._hhmm(chega), falta_min=max(0, round(falta)))
    return [("no ônibus", {"resumo": txt, "destino": destino}), ("unknown", {}), ("unknown", {}),
            ("a bordo", attrs)]


def _rastreio(motor, pid):
    rs = [r for r in list(motor.rastreios.values()) if r.get("pessoa_id") == pid]
    return next((r for r in rs if r.get("a_bordo")), rs[0] if rs else None)


def _trajeto(motor, pessoa):
    """O trajeto que vale agora para a pessoa; com mais de um, o de horário mais próximo."""
    vale = []
    for t in motor.cfg.get("trajetos", []):
        if t.get("pessoa") == pessoa["id"] and t.get("ativo", True):
            sit = motor.situacao(t, pessoa)
            if sit["ativa"] or str(t.get("id")) in motor.rastreios:
                vale.append((abs(sit["alvo_min"] or 0), str(t.get("id")), t))
    return min(vale, key=lambda x: x[:2])[2] if vale else None


# ------------------------------------------------------------------ publicação
ROTULOS = (("Ônibus", "mdi:bus-clock", None), ("Próximo ônibus", "mdi:bus", "min"),
           ("Caminhada até o ponto", "mdi:walk", "min"), ("Viagem", "mdi:map-marker-path", None))


def publicar(motor):
    agora = time.time()
    pessoas = [p for p in motor.cfg.get("pessoas", []) if p.get("ativo", True)]
    slugs, atuais = nomes(pessoas), set()
    caminhada.esquecer_fora({p["id"] for p in motor.cfg.get("pessoas", [])})
    for p in pessoas:
        base = f"sensor.bus_tracker_{slugs[p['id']]}"
        atuais.update(base + s for s in SUFIXOS)
        try:
            t = _trajeto(motor, p)
            if t:
                acompanhar(motor, p, t)
            partes = montar(motor, p, t, agora)
        except Exception as e:
            log.exception("entidades de %s", p.get("id"))
            motor.registrar(f"entidades de {p.get('nome')}: {e}", "error")
            continue
        for suf, (estado, attrs), (rotulo, icone, un) in zip(SUFIXOS, partes, ROTULOS):
            _enviar(motor, base + suf, estado, {
                **attrs, "friendly_name": f"{rotulo} de {p['nome']}", "icon": icone,
                **({"unit_of_measurement": un} if un else {})}, agora, bool(t))
    for ent in [e for e in _publicados if e not in atuais]:
        ha.remover_estado(ent)
        _publicados.pop(ent)
    caminhada.salvar()


def _enviar(motor, ent, estado, attrs, agora, no_horario):
    ult = _publicados.get(ent)
    if ult and ult[1:] == (estado, attrs) and agora - ult[0] < (0 if no_horario else REPETIR_S):
        return
    try:
        if ha.definir_estado(ent, str(estado), {**attrs, "calculado_as": motor._hhmm(agora)}) < 300:
            _publicados[ent] = (agora, estado, attrs)
    except Exception as e:
        log.debug("não publiquei %s: %s", ent, e)

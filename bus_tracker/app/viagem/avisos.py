"""Avisos além da viagem: último ônibus, linha parada, contato e resumo da semana.

O `Motor` conduz a viagem; aqui fica o que olha para o histórico (`chance`, `voltas`,
`saidas`, `diario`) e decide se vale um aviso. Cada um sai no máximo uma vez, e o que já
saiu fica em `motor.feitos`, que sobrevive a reinícios. Sem dias suficientes, cala.
"""

import logging
import statistics
import time
from datetime import date, datetime, timedelta

from app.base import geo, siumobile as api
from app.base.siumobile import norm_sigla
from app.memoria import chance, saidas, voltas
from app.painel import pontos
from app.viagem import diario, viagem

log = logging.getLogger("bus_tracker.avisos")

DESTINO_TOL_M = 500
GANHO_MIN = 3             # só troca o primeiro ônibus por outro que chegue isso antes
ULTIMO_ATE_MIN = 120      # avisa do último ônibus quando faltar no máximo isso
ULTIMO_DEPOIS_H = 10      # até quanto depois do horário do trajeto ele ainda interessa
NOITE_ACABA_H = 3         # passagem até esta hora ainda é "hoje à noite"
SILENCIO_H = range(1, 5)  # madrugada: nenhum aviso daqui
CONFERIR_S = 300
VAZIA_MIN = 20            # linha sem ônibus por isso, com a cidade respondendo
RESUMO_DIA, RESUMO_H = 5, range(9, 20)      # sábado, de manhã em diante
SEMANA_S = 7 * 24 * 3600
TIPO_TXT = ("dias úteis", "sábados", "domingos e feriados")


# ------------------------------------------------------------- 059 ou 085?
def melhor_chegada(opcoes, eta, chega):
    """A opção que chega antes ao destino, mesmo que passe depois.

    Na dúvida fica a primeira a passar: o ganho previsto precisa compensar o risco de
    deixar um ônibus ir embora.
    """
    primeiro = min(opcoes, key=eta)
    melhor = min(opcoes, key=chega)
    return melhor if chega(primeiro) - chega(melhor) >= GANHO_MIN else primeiro


def comparar(info, bus, hhmm):
    """Frase que compara o ônibus escolhido com a melhor opção de outra linha, ou ""."""
    if not (info.get("destino") or {}).get("nome") or bus.get("chega_min") is None:
        return ""
    livre = max(info.get("alvo_min") or 0, 0) if info["tipo_horario"] == "liberado" else 0
    outros = [b for b in info["onibus"] if b["linha"] != bus["linha"]
              and b.get("chega_min") is not None and b["risco"] in ("ok", "correr")
              and b["eta_min"] >= livre + b["ponto"]["tempo_min"]]
    agora = time.time()
    chega = f"Chega ~{hhmm(agora + bus['chega_min'] * 60)}"
    if not outros:
        return chega + "."
    o = min(outros, key=lambda b: b["chega_min"])
    dif = o["chega_min"] - bus["chega_min"]
    dela = f"~{hhmm(agora + o['chega_min'] * 60)}"
    if dif < 1:
        return f"{chega}, quase junto com a {o['linha']}."
    if o["eta_min"] < bus["eta_min"]:
        return f"{chega}. A {o['linha']} passa antes, mas chega depois ({dela})."
    return f"{chega}, antes da {o['linha']} ({dela})."


# ------------------------------------------------------------------ comum
def avaliar(motor):
    """Chamado a cada leitura da cidade, depois dos trajetos."""
    agora = datetime.fromtimestamp(time.time(), motor.fuso())
    for k in [k for k, ts in list(motor.feitos.items()) if time.time() - ts > 10 * 86400]:
        motor.feitos.pop(k, None)
    if agora.hour in SILENCIO_H:
        return
    for t in motor.cfg.get("trajetos", []):
        pessoa = motor._pessoa(t.get("pessoa"))
        if not t.get("ativo", True) or not pessoa or not pessoa.get("ativo", True) \
                or any((motor.rastreios.get(str(t.get("id"))) or {}).get(k) for k in ("a_bordo", "outro")):
            continue
        for f in (linha_parada, ultimo_onibus):
            try:
                f(motor, t, pessoa, agora)
            except Exception as e:
                log.exception("aviso %s", f.__name__)
                motor.registrar(f"aviso {f.__name__} do trajeto {t.get('id')}: {e}", "error")
    resumo_semana(motor, agora)


def _enviar(motor, pessoa, chave, tag, titulo, msg, icone, som=True):
    """Manda uma vez só. Com o HA fora do ar, tenta de novo na próxima volta."""
    ok = motor._notificar(pessoa, titulo, msg, {
        "tag": tag, "channel": "Bus Tracker", "notification_icon": icone, "color": "#FFB300",
        "alert_once": not som,
        "push": {"interruption-level": "time-sensitive"} if som else
                {"interruption-level": "passive", "sound": "none"},
    })
    if ok is not None:
        motor.feitos[chave] = time.time()
    if ok:
        motor.registrar(f"{pessoa['nome']} ← {titulo}: {msg}")
    return ok


def _atendem(motor, t):
    """Itinerários (também os que só rodam em outra hora) que vão ao destino do trajeto."""
    escolhidas = {norm_sigla(s) for s in motor._siglas_trajeto(t)}
    d = motor._destino_trajeto(t.get("destino") or {}, motor.linhas_do_trajeto(t)) or {}
    if d.get("lat") is None or d.get("lon") is None:
        return [], None
    destino, saida = (float(d["lat"]), float(d["lon"])), []
    for li in pontos._linhas(motor):
        if escolhidas and li["sigla"] not in escolhidas:
            continue
        s, off = li["rota"].projetar(destino)
        if off <= DESTINO_TOL_M:
            saida.append({**li, "s_dest": s})
    return saida, destino


def _em_casa_ou_no_destino(motor, pos, destino):
    casa = motor.posicao_casa()
    return geo.haversine(pos, destino) <= DESTINO_TOL_M or \
        bool(casa and geo.haversine(pos, casa) <= 250)


def _dias_olhados(sigla, dia, horas, tz):
    """Dias parecidos com `dia` em que o app gravava viagens em alguma dessas horas."""
    ini = voltas.desde()
    if not ini:
        return []
    ini = datetime.fromtimestamp(ini, tz)
    ini = (ini.date().isoformat(), ini.hour)
    limite = (dia - timedelta(days=saidas.JANELA_DIAS)).isoformat()
    return [d for d, vistas in saidas.horas_olhadas(sigla).items()
            if limite <= d < dia.isoformat()
            and saidas.tipo_do_dia(date.fromisoformat(d)) == saidas.tipo_do_dia(dia)
            and any(h in vistas and (d, h) >= ini for h in horas)]


# ---------------------------------------------------------- último ônibus
def _noite(t, agora, motor):
    """Horário de hoje deste trajeto que já passou, ou None."""
    margem = float(motor.cfg["ajustes"].get("janela_saida_min", 30))
    feitas = [dt for dt, _, _ in viagem.ocorrencias(t, agora, margem)
              if timedelta(0) <= agora - dt <= timedelta(hours=ULTIMO_DEPOIS_H)]
    return max(feitas, default=None)


def restantes(motor, t, pos, dia, agora):
    """Ônibus prováveis que ainda dá para pegar até o fim da noite de `dia`.

    [{linha, em_min, pe_min, ponto, vezes, dias, ao_vivo}] ou None se faltam dias para
    saber. `vezes` é None quando o ônibus está na rua, mas não costuma passar nessa hora.
    """
    itinerarios, _ = _atendem(motor, t)
    limite_m = float(motor.cfg["ajustes"].get("dist_max_embarque_m", 2000) or 0)
    fator = float(motor.cfg["ajustes"].get("fator_rota", 1.3))
    linhas = {}
    for li in itinerarios:
        antes = [p for p in li["paradas"] if p["s"] < li["s_dest"] - 200]
        if not antes:
            continue
        p = min(antes, key=lambda p: geo.haversine(pos, (p["lat"], p["lon"])))
        m = geo.haversine(pos, (p["lat"], p["lon"])) * fator
        if not limite_m or m <= limite_m:
            linhas.setdefault(li["sigla"], []).append((li, p, motor._tempo_pe_min(m)))
    if not linhas:
        return None
    meia_noite = datetime(dia.year, dia.month, dia.day, tzinfo=agora.tzinfo)
    # as horas sem nenhum ônibus não ficam gravadas como olhadas; vale a de agora
    horas = {agora.hour, agora.hour - 1} if agora.date() == dia else {23}
    saida = []
    for sigla, its in linhas.items():
        olhados = len(_dias_olhados(sigla, dia, horas, agora.tzinfo))
        if olhados < chance.DIAS_MIN:
            return None
        _, perto, pe = min(its, key=lambda x: x[2])
        base = {"linha": motor.sigla_exib(sigla), "pe_min": pe, "ponto": pontos._nome(perto["nome"])}
        previstos = []
        for d in (0, 1):
            for h in chance.horarios(sigla, [(li["cod_it"], p["s"]) for li, p, _ in its],
                                     dia + timedelta(days=d), agora.tzinfo, minhas=True):
                if d and h["min"] >= NOITE_ACABA_H * 60:
                    continue
                em = (meia_noite + timedelta(days=d, minutes=h["min"]) - agora).total_seconds() / 60
                dias = max(h["dias"], olhados)
                if em < pe or h["vezes"] <= chance.RARA * dias:
                    continue
                previstos.append({**base, "em_min": em, "vezes": h["vezes"], "dias": dias,
                                  "ao_vivo": False})
        for o in pontos._ao_vivo(motor, [(li, p["s"], p["cod"], False) for li, p, _ in its]):
            if o["no_terminal"] or o["eta_min"] < pe:
                continue
            igual = min((x for x in previstos if not x["ao_vivo"]),
                        key=lambda x: abs(x["em_min"] - o["eta_min"]), default=None)
            if igual and abs(igual["em_min"] - o["eta_min"]) <= 2 * chance.FOLGA_MIN:
                igual.update(em_min=o["eta_min"], ao_vivo=True)
            else:
                previstos.append({**base, "em_min": o["eta_min"], "vezes": None, "dias": None,
                                  "ao_vivo": True})
        saida += previstos
    return sorted(saida, key=lambda x: x["em_min"])


def ultimo_onibus(motor, t, pessoa, agora):
    """Só mais um ônibus provável esta noite, e a pessoa ainda não foi.

    Pode sair depois da janela do trajeto, porque o último ônibus passa tarde. Por isso
    exige que ela tenha estado hoje no local de saída e que não tenha chegado.
    """
    if not motor.cfg["ajustes"].get("aviso_ultimo_onibus", True) or not motor._zona(t):
        return
    tid, dt = str(t.get("id")), _noite(t, agora, motor)
    if not dt or dt in motor.encerradas.get(tid, {}):
        return
    chave = f"ultimo|{tid}|{dt.date()}"
    foi = motor.feitos.get(f"foi|{tid}", 0)
    if chave in motor.feitos or foi < dt.timestamp() - 3 * 3600 \
            or time.time() - motor.conferido.get(tid, 0) < CONFERIR_S:
        return
    motor.conferido[tid] = time.time()
    pos = motor.posicao(pessoa.get("entidade"))
    d = t.get("destino") or {}
    if not pos or d.get("lat") is None or \
            _em_casa_ou_no_destino(motor, pos, (float(d["lat"]), float(d["lon"]))):
        return
    faltam = restantes(motor, t, pos, dt.date(), agora)
    if not faltam or len(faltam) != 1 or faltam[0]["em_min"] > ULTIMO_ATE_MIN:
        return
    u = faltam[0]
    passa = time.time() + u["em_min"] * 60
    margem = float(motor.cfg["ajustes"].get("margem_embarque_min", 2))
    sair = max(time.time(), passa - 60 * (u["pe_min"] + margem))
    vezes = f" ({u['vezes']} de {u['dias']} {TIPO_TXT[saidas.tipo_do_dia(dt.date())]})" \
        if u["vezes"] else ""
    _enviar(motor, pessoa, chave, f"onibus_ultimo_{tid}", "🌙 Último ônibus provável",
            f"A {u['linha']} {'está vindo e' if u['ao_vivo'] else 'costuma passar e'} deve chegar "
            f"~{motor._hhmm(passa)} em {u['ponto']}{vezes}. Saia até {motor._hhmm(sair)}. "
            "Depois dela, não costuma passar outro hoje.", "mdi:weather-night")


# ----------------------------------------------------------- linha parada
def na_rua(sigla, agora, tz):
    """(dias em que havia ônibus da linha na rua a esta hora, dias olhados)."""
    ini = agora - timedelta(minutes=VAZIA_MIN)
    dias = _dias_olhados(sigla, agora.date(), {ini.hour, agora.hour}, tz)
    if ini.date() != agora.date():
        return 0, 0
    viagens = [(v["i"], v["f"]) for k in voltas.chaves() if k.split("|")[0] == norm_sigla(sigla)
               for v in voltas.listar(k, minhas=True)]
    com = 0
    for d in dias:
        fim = datetime.combine(date.fromisoformat(d), agora.time(), tzinfo=tz).timestamp()
        com += any(i <= fim and f >= fim - VAZIA_MIN * 60 for i, f in viagens)
    return com, len(dias)


def _cidade_responde(motor, sigla, cod_parada):
    """A cidade está respondendo e não prevê ônibus desta linha?"""
    prev = api.previsoes_recentes(cod_parada) if cod_parada is not None else []
    if any(norm_sigla(p.get("sgLin")) == sigla and (api.ler_previsao(p.get("prev")) or ("",))[0] == "min"
           for p in prev):
        return False
    with motor.lock:
        outras = any(norm_sigla(b["linha"]) != sigla and time.time() - b["ts"] < 90
                     for b in motor.onibus.values())
    return bool(prev) or outras


def linha_parada(motor, t, pessoa, agora):
    """Linha do trajeto sem nenhum ônibus na rua numa hora em que costuma ter."""
    if not motor.cfg["ajustes"].get("aviso_linha_parada", True) or not motor.vazias \
            or motor.erro_ciclo:
        return
    sit = motor.situacao(t, pessoa)
    if not sit["ativa"]:
        return
    chave = f"parada|{t.get('id')}|{sit['dt'].isoformat()}"
    if chave in motor.feitos:
        return
    vazias = {s for s, ts in motor.vazias.items() if time.time() - ts >= VAZIA_MIN * 60}
    pos = motor.posicao(pessoa.get("entidade"))
    if not vazias or not pos:
        return
    itinerarios, destino = _atendem(motor, t)
    if not destino or geo.haversine(pos, destino) <= DESTINO_TOL_M:
        return
    paradas = []
    for sigla in sorted(vazias & {li["sigla"] for li in itinerarios}):
        vezes, dias = na_rua(sigla, agora, agora.tzinfo)
        if dias < chance.DIAS_MIN or vezes < chance.ALTA * dias:
            continue
        perto = min((p for li in itinerarios if li["sigla"] == sigla for p in li["paradas"]),
                    key=lambda p: geo.haversine(pos, (p["lat"], p["lon"])))
        if _cidade_responde(motor, sigla, perto.get("cod")):
            paradas.append((motor.sigla_exib(sigla), vezes, dias))
    if not paradas:
        return
    with motor.lock:
        rodando = {norm_sigla(b["linha"]) for b in motor.onibus.values()}
    outras = [motor.sigla_exib(s) for s in sorted({li["sigla"] for li in itinerarios} & rodando)]
    nomes = " e a ".join(p[0] for p in paradas)
    _, vezes, dias = paradas[0]
    _enviar(motor, pessoa, chave, f"onibus_parada_{t.get('id')}", "⚠️ Linha sem ônibus na rua",
            f"A {nomes} {'estão' if len(paradas) > 1 else 'está'} sem ônibus há mais de "
            f"{VAZIA_MIN} min. Nesta hora costuma ter ({vezes} de {dias} "
            f"{TIPO_TXT[saidas.tipo_do_dia(agora.date())]}). "
            + (f"A {' e a '.join(outras)} {'estão' if len(outras) > 1 else 'está'} rodando."
               if outras else "Vale pensar em outro jeito de ir."), "mdi:bus-alert")


# ---------------------------------------------------------------- contato
def contato(motor, t, r):
    """Avisa a pessoa escolhida no trajeto que a viagem começou, com a hora de chegada.

    `modo` "perguntar" espera o botão a cada viagem; "sempre" manda sozinho. Devolve o
    nome enquanto falta a resposta, para o cartão oferecer o botão.
    """
    c = (t or {}).get("avisar") or {}
    if not c.get("notify"):
        r.pop("contato_nome", None)
        return None
    r["contato_nome"] = c["nome"]
    if r.get("contato") in ("enviado", "falhou"):
        return None
    if c.get("modo") != "sempre" and r.get("contato") != "pedido":
        return c["nome"]
    if not r.get("chega_ts"):
        return None                 # ainda sem previsão: vai na próxima volta
    pessoa = motor._pessoa(r["pessoa_id"])
    ok = motor._notificar(
        {"id": f"contato:{c['notify']}", "nome": c["nome"], "notify": c["notify"]},
        f"{pessoa['nome']} embarcou",
        f"Está na {r['linha']} e chega por volta das {motor._hhmm(r['chega_ts'])} em "
        f"{motor._curto(r.get('destino_nome'), 40)}.",
        {"tag": f"onibus_contato_{r['chave']}", "channel": "Bus Tracker",
         "notification_icon": "mdi:bus", "clickAction": "noAction"})
    if ok is not None:
        r["contato"] = "enviado" if ok else "falhou"
        motor.registrar(f"{c['nome']} {'recebeu' if ok else 'não recebeu'} o aviso: "
                        f"{pessoa['nome']} na {r['linha']}", "info" if ok else "warning")
    return None


# ------------------------------------------------------- resumo da semana
def chegou_ao_ponto(fixes, ponto, raio_m, desde=0):
    """ts em que a pessoa chegou ao ponto, se ela está nele agora; senão None."""
    ini = None
    for f in reversed(fixes):
        if f.ts < desde or geo.haversine((f.lat, f.lon), (ponto["lat"], ponto["lon"])) \
                > raio_m + min(f.acc or 0, 50):
            break
        ini = f.ts
    return ini


def _medidas(v):
    """(espera, duração, erro no ponto, erro na chegada) da viagem, em min; None sem dado."""
    emb = v.get("embarque")
    if not emb:
        return None, None, None, None
    b = next((x for x in v.get("onibus") or [] if x["id"] == emb[1]), None) or {}
    passou = b.get("passou")
    passou = passou[1] if passou and passou[1] - passou[0] <= 180 else None
    subiu = passou or emb[0]
    np = v.get("no_ponto")
    espera = max(0, subiu - np[0]) / 60 if np else None
    fim = v.get("desceu") or (v.get("fim") if v.get("resultado") == "chegou ao destino" else None)
    duracao = (fim - subiu) / 60 if fim and fim > subiu else None
    erro = chegada = None
    prev = b.get("previsoes") or []
    if passou and prev:
        # a mesma do diário: a última de quando ainda dava para sair
        ref = ([p for p in prev if p[0] <= passou - 300] or prev[:1])[-1]
        erro = (passou - ref[1]) / 60
    if fim and v.get("chegada_prevista"):
        chegada = (fim - v["chegada_prevista"]) / 60
    return espera, duracao, erro, chegada


def resumir(viagens, agora):
    """[{pessoa, viagens, espera, rapida, erro, erro_chegada}] dos últimos 7 dias."""
    nomes = {}
    for v in viagens:
        if v.get("embarque") and 0 <= agora - v["inicio"] <= SEMANA_S:
            nomes.setdefault(v["pessoa"], []).append(v)

    def media(xs):
        xs = [x for x in xs if x is not None]
        return {"min": round(statistics.mean(xs)), "n": len(xs)} if xs else None

    saida = []
    for nome, vs in sorted(nomes.items()):
        m = [(_medidas(v), v) for v in vs]
        rapidas = [(x[1], v) for x, v in m if x[1] is not None]
        rapida = min(rapidas, key=lambda x: x[0], default=None)
        saida.append({
            "pessoa": nome, "viagens": len(vs), "espera": media(x[0] for x, _ in m),
            "rapida": {"min": round(rapida[0]), "linha": rapida[1]["embarque"][2],
                       "ts": rapida[1]["embarque"][0]} if rapida else None,
            "erro": media(None if x[2] is None else abs(x[2]) for x, _ in m),
            "erro_chegada": media(None if x[3] is None else abs(x[3]) for x, _ in m)})
    return saida


DIAS_TXT = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")


def texto_resumo(s, tz):
    partes = [f"{s['viagens']} {'viagem' if s['viagens'] == 1 else 'viagens'}."]
    if s["espera"]:
        partes.append(f"Espera média de {s['espera']['min']} min no ponto.")
    if s["rapida"]:
        dia = DIAS_TXT[datetime.fromtimestamp(s["rapida"]["ts"], tz).weekday()]
        partes.append(f"A mais rápida levou {s['rapida']['min']} min, na {s['rapida']['linha']}, "
                      f"{dia}.")
    if s["erro"]:
        partes.append(f"A previsão no ponto errou {s['erro']['min']} min em média.")
    if s["erro_chegada"]:
        partes.append(f"A da chegada, {s['erro_chegada']['min']} min.")
    return " ".join(partes)


def resumo_semana(motor, agora):
    """Sábado de manhã, sem som. Semana sem viagem não gera nada."""
    if agora.weekday() != RESUMO_DIA or agora.hour not in RESUMO_H \
            or not motor.cfg["ajustes"].get("resumo_semana", True):
        return
    resumos = {s["pessoa"]: s for s in resumir(diario.listar(), time.time())}
    for p in motor.cfg.get("pessoas", []):
        chave = f"resumo|{p['id']}|{agora.date()}"
        if p.get("ativo", True) and p["nome"] in resumos and chave not in motor.feitos:
            _enviar(motor, p, chave, "onibus_resumo", "🚌 Sua semana de ônibus",
                    texto_resumo(resumos[p["nome"]], agora.tzinfo), "mdi:chart-line", som=False)

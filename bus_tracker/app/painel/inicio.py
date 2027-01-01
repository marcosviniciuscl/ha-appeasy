"""Primeiro uso: o que a tela de começo mostra já preenchido e o trajeto que ela cria.

A pessoa confirma a casa, a cidade e o celular e diz para onde vai; as linhas quem acha é o
App (`diretas`). `cfg["inicio"]` guarda onde ela parou. Quem já tinha pessoa cadastrada nasce
com `feito` (ver `store.carregar`) e não vê nada disso.
"""

import logging
import re
import time
import uuid

from app.base import geo, ha, siumobile as api
from app.memoria import calcadas, cidade
from app.motor.comum import _idade_estado
from app.painel import planejador, pontos

log = logging.getLogger("bus_tracker.inicio")

CIDADE_KM = 50              # mais longe que isso, a casa não é da cidade
PASSOS = 5                  # abertura, casa, pessoas, trajeto e ajustes
MARCAR = 2                  # linhas que já vêm marcadas
MAX_LINHAS = 6
DESISTIR_S = 7 * 24 * 3600  # trajeto que ficou sem linha
COMPLETAR_S = 600
PREVISAO_HORARIA = 2        # bit de supported_features das entidades weather
_completou = [0.0]


def falta_cidade(cfg, opcoes=None):
    """A cidade ainda não foi confirmada? Até lá, nada é consultado nela."""
    return not (cfg["inicio"]["feito"] or (cfg.get("cidade") or {}).get("chave") or (opcoes or {}).get("cidade")
                or (opcoes or {}).get("api_base"))


def sugerir_cidade(casa):
    """A cidade conhecida mais perto da casa, em linha reta, se estiver a até `CIDADE_KM`."""
    if not casa:
        return None
    km, chave = min((geo.haversine(casa, tuple(c["centro"])) / 1000, k) for k, c in api.CIDADES.items())
    return {"chave": chave, "nome": api.CIDADES[chave]["nome"], "km": round(km)} if km <= CIDADE_KM else None


# ------------------------------------------------------------ pessoas e celulares
def _aparelhos(estados, servicos):
    """Celulares que recebem aviso, com o rastreador de mesmo nome e a idade da posição."""
    rastreadores = {}
    for s in estados:
        eid = s.get("entity_id", "")
        if eid.startswith("device_tracker.") and not eid.startswith("device_tracker.bustracker_"):
            nome = eid.split(".", 1)[1]
            for x in (nome, re.sub(r"_\d+$", "", nome)):       # o HA às vezes põe "_2"
                rastreadores.setdefault(x, s)
    saida = []
    for srv in sorted(x for x in servicos if x.startswith("mobile_app_")):
        s = rastreadores.get(srv[len("mobile_app_"):])
        a = (s or {}).get("attributes") or {}
        com_gps = a.get("latitude") is not None
        idade = _idade_estado(s) if com_gps else None
        saida.append({"notify": srv, "nome": a.get("friendly_name") or srv[len("mobile_app_"):].replace("_", " ").title(),
                      "entidade": (s or {}).get("entity_id") or "", "gps_s": None if idade is None else round(idade)})
    return saida


def _gente(motor, estados, aparelhos):
    """Pessoas do HA com os celulares delas, o de posição mais nova primeiro."""
    saida = []
    for s in estados:
        if not s.get("entity_id", "").startswith("person."):
            continue
        a = s.get("attributes") or {}
        ents = {s["entity_id"], *(a.get("device_trackers") or [])}
        meus = sorted((x for x in aparelhos if x["entidade"] in ents),
                      key=lambda x: 1e12 if x["gps_s"] is None else x["gps_s"])
        avisos = {x["notify"] for x in meus}
        ja = next((p for p in motor.cfg.get("pessoas", []) if p.get("entidade") in ents
                   or str(p.get("notify") or "").replace("notify.", "") in avisos), None)
        saida.append({"entidade": s["entity_id"], "nome": a.get("friendly_name") or s["entity_id"][7:],
                      "usuario": a.get("user_id") or "", "celulares": meus, "id": ja["id"] if ja else "",
                      "notify": str(ja.get("notify") or "").replace("notify.", "") if ja else ""})
    return saida


def _climas(estados):
    """Entidades de previsão do tempo; a que tem previsão por hora vem primeiro."""
    lista = [{"entidade": s["entity_id"], "nome": (s.get("attributes") or {}).get("friendly_name") or s["entity_id"],
              "horaria": bool(int((s.get("attributes") or {}).get("supported_features") or 0) & PREVISAO_HORARIA)}
             for s in estados if s.get("entity_id", "").startswith("weather.")]
    return sorted(lista, key=lambda x: not x["horaria"])


def estado(motor, usuario):
    """Tudo o que a tela de começo precisa. Só lê o Home Assistant, nunca a cidade."""
    cfg, ini = motor.cfg, motor.cfg["inicio"]
    try:
        estados = ha.estados()
        motor.pessoas_ha()
        ok = True
    except Exception as e:
        log.warning(f"primeiro uso: {e}")
        estados, ok = [], False
    aparelhos = _aparelhos(estados, motor._servicos_notify or ())
    gente = _gente(motor, estados, aparelhos)
    eu = next((g for g in gente if usuario and g["usuario"] == usuario), None)
    casa = motor.posicao_casa()
    # outra pessoa da casa, com celular, que abre o App já pronto: só os passos dela
    nova = bool(ini["feito"] and cfg.get("pessoas") and eu and eu["celulares"] and not eu["id"]
                and usuario not in ini["dispensados"])
    climas = _climas(estados)
    escolhido = cfg["ajustes"].get("clima") or ""
    return {"ok": ok, "feito": ini["feito"], "passo": ini["passo"], "nova": nova,
            "confirmada": api.liberada(), "cidade": api.cidade_atual(), "cidades": api.cidades(),
            "sugerida": sugerir_cidade(casa), "casa": casa and {"lat": casa[0], "lon": casa[1]},
            "eu": eu and eu["entidade"], "gente": [{k: v for k, v in g.items() if k != "usuario"} for g in gente],
            "aparelhos": aparelhos, "climas": climas,
            "clima": escolhido if any(c["entidade"] == escolhido for c in climas) else
            climas[0]["entidade"] if climas else ""}


def mudar(motor, corpo, usuario):
    """Guarda o que a pessoa confirmou num passo. Devolve um erro em texto, ou ""."""
    cfg, ini = motor.cfg, motor.cfg["inicio"]
    if isinstance(corpo.get("casa"), dict):
        lugar = _lugar(corpo["casa"])
        if not lugar:
            return "informe onde fica a casa"
        # vale só no App: a casa do Home Assistant não muda
        cfg["casa"] = {**(cfg.get("casa") or {}), "entidade": "", "lat": lugar[0], "lon": lugar[1]}
    if isinstance(corpo.get("passo"), int) and not isinstance(corpo["passo"], bool):
        ini["passo"] = max(0, min(corpo["passo"], PASSOS - 1))
    if corpo.get("feito"):
        if not api.liberada() or not cfg.get("pessoas"):
            return "falta confirmar a cidade e quem recebe os avisos"
        ini["feito"] = True
    if corpo.get("dispensar") and usuario and usuario not in ini["dispensados"]:
        ini["dispensados"].append(usuario)
    motor.salvar(cfg)
    return ""


# ------------------------------------------------------------------ linhas que servem
def _lugar(d):
    try:
        lat, lon = float(d.get("lat")), float(d.get("lon"))
    except (TypeError, ValueError, AttributeError):
        return None
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None


def diretas(motor, linhas, origem, destino):
    """Linhas que levam de `origem` a `destino` sem troca, da melhor para a pior.

    Em cada itinerário, escolhe o ponto de subir `a` e o de descer `b`, a até 1,5 km de cada lado, com
    `b` mais de 300 m depois de `a` no caminho dele (é isso que garante o sentido). A nota, em minutos,
    é a da rota sem a hora, que o App novo não tem: a pé + no ônibus a 18 km/h + 0,3 x a pé.
    """
    fator = float(motor.cfg["ajustes"].get("fator_rota", 1.3))
    pe = lambda lugar, x: motor._tempo_pe_min(geo.haversine(lugar, (x["lat"], x["lon"])) * fator)   # noqa: E731
    perto = lambda lugar, x: geo.haversine(lugar, (x["lat"], x["lon"])) <= planejador.A_PE_M         # noqa: E731
    melhores = {}
    for li in linhas:
        fim = li["rota"].comprimento - pontos.FIM_M
        sobe = [(pe(origem, x), x) for x in calcadas.para_embarcar(li["paradas"]) if x["s"] <= fim and perto(origem, x)]
        desce = [(pe(destino, x), x) for x in li["paradas"] if perto(destino, x)]
        for pa, a in sobe:
            for pb, b in desce:
                m = b["s"] - a["s"]
                if m <= 300:
                    continue
                onibus = m / 1000 / planejador.VEL_KMH * 60
                nota = onibus + 1.3 * (pa + pb)
                if li["sigla"] not in melhores or nota < melhores[li["sigla"]]["nota"]:
                    melhores[li["sigla"]] = {
                        "linha": li["sigla"], "nota": round(nota, 1), "min": round(pa + onibus + pb), "pe_min": round(pa),
                        "desce_m": round(geo.haversine(destino, (b["lat"], b["lon"]))), "sobe": pontos._nome(a["nome"]),
                        "ponto": {"lat": a["lat"], "lon": a["lon"]},
                        "desce": {"cod": str(b["cod"]), "nome": b["nome"], "lat": b["lat"], "lon": b["lon"]}}
    saida = sorted(melhores.values(), key=lambda x: x["nota"])[:MAX_LINHAS]
    return [{**x, "linha": motor.sigla_exib(x["linha"]), "marcada": i < MARCAR} for i, x in enumerate(saida)]


def _guardadas(motor, origem, destino):
    """O mesmo, só com os itinerários que `cidade` já guardou: nenhuma consulta."""
    return diretas(motor, cidade.linhas(lambda s, ps: "", perto=(origem, destino), raio=planejador.A_PE_M),
                   origem, destino)


def linhas(motor, destino, pedido="", de_novo=False):
    """Linhas da casa até o destino. Só a primeira vez pergunta à cidade; depois lê o que a fila trouxe."""
    casa = motor.posicao_casa()
    if not casa:
        return {"ok": False, "erro": "Falta dizer onde fica a sua casa."}
    if de_novo:
        achadas = _guardadas(motor, casa, destino)
        falhou = False
    else:
        plano = planejador._Plano(motor, casa, destino, time.time(), planejador._Passos(pedido))
        achadas, falhou = diretas(motor, plano.linhas, casa, destino), plano.sem_cidade
    n = cidade.andamento()
    return {"ok": True, "linhas": achadas, "vistas": n["vistas"], "total": n["total"], "falhou": falhou,
            "pendente": falhou or not n["total"] or n["vistas"] < n["total"],
            "madrugada": motor._hora(time.time()) in cidade.MADRUGADA}


def _trajeto(motor, limpa, base, origem, lugar, nome, siglas):
    """Trajeto pronto para guardar. Sem nenhuma linha conhecida, fica para `completar`."""
    achadas = _guardadas(motor, origem, lugar)
    if siglas is None:
        siglas = [x["linha"] for x in achadas[:MARCAR]]
    certa = next((x for x in achadas if x["linha"] in siglas), None)
    t = limpa({**base, "linhas": siglas, "destino": certa["desce"] if certa else
               {"cod": "", "nome": nome, "lat": lugar[0], "lon": lugar[1]}})
    t["completar"] = {} if siglas else {"de": list(origem), "ate": list(lugar), "desde": round(time.time())}
    return t


def salvar_trajetos(motor, corpo, limpa):
    """Cria (ou troca, se a pessoa voltou um passo) a ida e a volta. Devolve ({ida, volta}, erro)."""
    cfg, casa, lugar = motor.cfg, motor.posicao_casa(), _lugar(corpo.get("lugar") or {})
    pessoa = str(corpo.get("pessoa") or "")
    hora = r"([01]\d|2[0-3]):[0-5]\d"
    if not casa or not lugar:
        return None, "Escolha para onde você vai."
    if not any(p["id"] == pessoa for p in cfg.get("pessoas", [])):
        return None, "Falta dizer quem recebe os avisos."
    if not re.fullmatch(hora, str(corpo.get("hora") or "")):
        return None, "Escolha a hora."
    if not corpo.get("dias"):
        return None, "Escolha pelo menos um dia."
    volta = str(corpo.get("volta") or "")
    if volta and not re.fullmatch(hora, volta):
        return None, "Escolha a hora da volta."
    ids = corpo.get("ids") if isinstance(corpo.get("ids"), dict) else {}
    siglas = [str(s) for s in corpo.get("linhas") or []][:MAX_LINHAS]
    comum = {"pessoa": pessoa, "dias": corpo["dias"], "ativo": True}
    nome = str((corpo.get("lugar") or {}).get("nome") or "Destino")[:80]
    novos = {"ida": _trajeto(motor, limpa, {**comum, "id": ids.get("ida") or uuid.uuid4().hex[:8], "horarios": [corpo["hora"]],
                                            "tipo_horario": "chegar" if corpo.get("tipo") == "chegar" else "liberado"},
                             casa, lugar, nome, siglas)}
    if volta:
        novos["volta"] = _trajeto(motor, limpa, {**comum, "id": ids.get("volta") or uuid.uuid4().hex[:8],
                                                 "horarios": [volta], "tipo_horario": "liberado"},
                                  lugar, casa, "Casa", None)
    fora = {ids.get("ida"), ids.get("volta")} | {t["id"] for t in novos.values()}
    cfg["trajetos"] = [t for t in cfg.get("trajetos", []) if t.get("id") not in fora] + list(novos.values())
    motor.salvar(cfg)
    motor.registrar("Trajeto do primeiro uso salvo: " + (", ".join(siglas) or "o App ainda procura as linhas"))
    return {k: t["id"] for k, t in novos.items()}, ""


def completar(motor):
    """Põe as linhas nos trajetos salvos antes de o App conhecê-las. Só lê o que `cidade` guardou."""
    agora = time.time()
    faltam = [t for t in motor.cfg.get("trajetos", []) if t.get("completar")]
    if not faltam or 0 <= agora - _completou[0] < COMPLETAR_S:
        return
    _completou[0] = agora
    mudou = False
    for t in faltam:
        c = t["completar"]
        achadas = [] if t.get("linhas") else _guardadas(motor, tuple(c["de"]), tuple(c["ate"]))
        if achadas:
            t["linhas"], t["destino"] = [x["linha"] for x in achadas[:MARCAR]], achadas[0]["desce"]
            motor.registrar(f"Linhas achadas para um trajeto novo: {', '.join(t['linhas'])}")
        elif not t.get("linhas") and agora - c["desde"] < DESISTIR_S:
            continue
        elif not t.get("linhas"):
            motor.registrar("Nenhuma linha direta para um trajeto novo; escolha as linhas em Trajetos", "warning")
        t["completar"], mudou = {}, True
    if mudou:
        motor.salvar(motor.cfg)

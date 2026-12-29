"""Rota até um lugar: a pé, de ônibus e com uma troca, com a confiança de cada parte.

Usa as linhas acompanhadas (posição ao vivo e aprendizado) e as que a cidade prevê agora nos
pontos perto da saída e do destino. Só lê: não avisa nem cria viagem.
"""

import time
from datetime import datetime, timedelta

import chance
import geo
import pontos
import rotas as rotas_ruas
import saidas
import siumobile as api
import tempos
from siumobile import norm_sigla

A_PE_M = 1500           # do lugar até um ponto, em linha reta
PONTOS_LADO = 8         # pontos de cada lado consultados na cidade
MAX_ITS = 30            # itinerários de outras linhas
TROCA_M = 250
TROCA_CUSTO_MIN = 8     # quanto a troca precisa ganhar de um ônibus direto
TROCA_FOLGA_MIN = 2     # chegar no segundo ponto com isso de sobra
MAX_PARES = 6           # diretos e com troca, cada
OPCOES = 5
SO_A_PE_MIN = 40        # até quanto sugerir ir a pé
ESPERA_MAX_MIN = 150
VEL_KMH = 18.0
CELULA = 0.0025         # ~275 m
NIVEIS = {"baixa": 1, "media": 2, "alta": 3}


def _pior(*niveis):
    return min(niveis, key=NIVEIS.get)


class _Plano:
    def __init__(self, motor, origem, destino, ini):
        self.m, self.origem, self.destino, self.ini = motor, origem, destino, ini
        aj = motor.cfg["ajustes"]
        self.margem = float(aj.get("margem_embarque_min", 2))
        self.fator = float(aj.get("fator_rota", 1.3))
        self.tz = motor.fuso()
        self._passam = {}
        self.falhas = set()
        self.linhas = self._descobrir()

    # ------------------------------------------------------------- linhas
    def _perto(self, lugar, linhas):
        paradas = [p for li in linhas for p in li["paradas"]]
        paradas += pontos._seguro(api.paradas_proximas, *lugar, 1000, padrao=[])
        lugares = pontos._juntar(p for p in paradas
                                 if geo.haversine(lugar, (p["lat"], p["lon"])) <= A_PE_M)
        return sorted(lugares, key=lambda x: geo.haversine(lugar, (x["lat"], x["lon"])))[:PONTOS_LADO]

    def _descobrir(self):
        linhas = pontos._linhas(self.m)
        cods = [int(c) for lugar in (self.origem, self.destino) for x in self._perto(lugar, linhas)
                for c in x["cods"] if c.isdigit()]
        extras = []
        for lista in pontos._pool.map(api.previsoes_recentes, cods):
            for pv in lista:
                cod = pontos._seguro(int, pv.get("codItinerario"))
                par = (norm_sigla(pv.get("sgLin")), cod)
                if cod and par not in extras:
                    extras.append(par)
        self.sem_cidade = bool(cods) and all(c in api.previsoes_falhas for c in cods)
        return pontos._linhas(self.m, extras[:MAX_ITS]) if extras else linhas

    # ------------------------------------------------------- pares de pontos
    def _pe_min(self, a, b):
        return self.m._tempo_pe_min(geo.haversine(a, b) * self.fator)

    def _seg(self, m):
        return m / 1000 / VEL_KMH * 60

    def _lados(self):
        """Por itinerário: pontos onde dá para subir e pontos onde vale descer."""
        sobe, desce = {}, {}
        for li in self.linhas:
            fim = li["rota"].comprimento - pontos.FIM_M
            k = li["cod_it"]
            for lugar, onde in ((self.origem, sobe), (self.destino, desce)):
                onde[k] = [(p, self._pe_min(lugar, (p["lat"], p["lon"]))) for p in li["paradas"]
                           if geo.haversine(lugar, (p["lat"], p["lon"])) <= A_PE_M
                           and (onde is desce or p["s"] <= fim)]
        return sobe, desce

    def pares(self):
        """[(custo estimado, [(linha, parada de subir, parada de descer), ...])]"""
        sobe, desce = self._lados()
        diretos, trocas = [], []
        for li in self.linhas:
            melhor = min(((pa + pb + self._seg(b["s"] - a["s"]), a, b)
                          for a, pa in sobe[li["cod_it"]] for b, pb in desce[li["cod_it"]]
                          if b["s"] - a["s"] > 300), key=lambda x: x[0], default=None)
            if melhor:
                diretos.append((melhor[0], [(li, melhor[1], melhor[2])]))
        # um direto que pede andar muito não impede a troca, mas ela tem de compensar a espera a mais
        direto = {p[1][0][0]["cod_it"]: p[0] - TROCA_CUSTO_MIN for p in diretos}

        # pontos das linhas que chegam ao destino, por célula, para achar as trocas
        grade = {}
        for li in self.linhas:
            fins = desce[li["cod_it"]]
            if not fins:
                continue
            for y in li["paradas"]:
                resto = min(((pb + self._seg(b["s"] - y["s"]), b) for b, pb in fins
                             if b["s"] - y["s"] > 300), key=lambda x: x[0], default=None)
                if resto:
                    grade.setdefault((int(y["lat"] // CELULA), int(y["lon"] // CELULA)), []).append(
                        (li, y, *resto))
        for li in self.linhas:
            if not sobe[li["cod_it"]]:
                continue
            melhores = {}
            for x in li["paradas"]:
                ida = min(((pa + self._seg(x["s"] - a["s"]), a) for a, pa in sobe[li["cod_it"]]
                           if x["s"] - a["s"] > 300), key=lambda v: v[0], default=None)
                if not ida:
                    continue
                i, j = int(x["lat"] // CELULA), int(x["lon"] // CELULA)
                for di in (-1, 0, 1):
                    for dj in (-1, 0, 1):
                        for l2, y, resto, b in grade.get((i + di, j + dj), ()):
                            d = geo.haversine((x["lat"], x["lon"]), (y["lat"], y["lon"]))
                            if d > TROCA_M or l2["sigla"] == li["sigla"]:
                                continue
                            custo = ida[0] + resto + self._pe_min((x["lat"], x["lon"]),
                                                                  (y["lat"], y["lon"]))
                            if custo >= min(direto.get(k, 1e9) for k in (li["cod_it"], l2["cod_it"])):
                                continue
                            if l2["cod_it"] not in melhores or custo < melhores[l2["cod_it"]][0]:
                                melhores[l2["cod_it"]] = (custo, [(li, ida[1], x), (l2, y, b)])
            trocas += melhores.values()
        return (sorted(diretos, key=lambda x: x[0])[:MAX_PARES]
                + sorted(trocas, key=lambda x: x[0])[:MAX_PARES])

    # -------------------------------------------------------------- horários
    def passagens(self, li, parada):
        """Quando a linha passa na parada, em ordem: ao vivo, pela cidade e pelo aprendizado.

        [{ts, de, ate, conf, porque, fonte, id}]; de/ate são a faixa do que já foi visto.
        """
        chave = (li["cod_it"], parada["cod"])
        if chave in self._passam:
            return self._passam[chave]
        agora, cods = time.time(), [str(parada["cod"])]
        passam = [(li, parada["s"], parada["cod"], False)]
        vivos = pontos._ao_vivo(self.m, passam) if li["minha"] else []
        cidade, falhou = pontos._da_cidade(self.m, cods, passam, {o["id"] for o in vivos})
        if falhou:
            self.falhas.add(parada["cod"])
        saida = []
        for o in vivos + [o for o in cidade if o["cod_it"] == li["cod_it"]]:
            if o["eta_min"] is None or o["no_terminal"]:
                continue
            if o["saida"]:
                conf, porque = "baixa", "Hora de saída anunciada pela cidade, que nem sempre acontece"
            elif o["sem_sinal_s"]:
                conf, porque = "media", f"Ônibus sem sinal há {round(o['sem_sinal_s'] / 60)} min"
            elif o["ao_vivo"]:
                conf, porque = "alta", "Ônibus já na rua, visto ao vivo"
            else:
                conf, porque = "media", "Previsão da cidade"
            ts = agora + 60 * o["eta_min"]
            saida.append({"ts": ts, "de": ts, "ate": ts, "conf": conf, "porque": porque,
                          "fonte": "vivo" if o["ao_vivo"] else "cidade",
                          "id": o["id"] if o["ao_vivo"] else None})
        ja = [x["ts"] for x in saida]
        if li["minha"]:
            its = [(x["cod_it"], s) for x, s, _, fim in pontos._passam(self.linhas, cods)
                   if not fim and x["sigla"] == li["sigla"] and x["destino"] == li["destino"]]
            hoje = datetime.fromtimestamp(self.ini, self.tz).replace(hour=0, minute=0, second=0,
                                                                     microsecond=0)
            for dia in (hoje, hoje + timedelta(days=1)):
                for h in chance.horarios(li["sigla"], its, dia.date(), self.tz):
                    ts, de, ate = ((dia + timedelta(minutes=h[k])).timestamp()
                                   for k in ("min", "de", "ate"))
                    if h["situacao"] == "rara" or ts < agora \
                            or any(abs(ts - x) <= 60 * chance.FOLGA_MIN for x in ja):
                        continue
                    tipo = ("dia útil", "sábado", "domingo ou feriado") if h["dias"] == 1 else \
                        ("dias úteis", "sábados", "domingos e feriados")
                    saida.append({"ts": ts, "de": de, "ate": ate, "fonte": "aprendido", "id": None,
                                  "conf": {"alta": "alta", "as_vezes": "media"}.get(h["situacao"], "baixa"),
                                  "porque": f"Passou em {h['vezes']} de {h['dias']} {tipo[h['tipo']]}"
                                            + (", ainda aprendendo" if h["situacao"] == "aprendendo" else "")})
        saida.sort(key=lambda x: x["ts"])
        self._passam[chave] = saida
        return saida

    def percurso(self, li, a, b, ts):
        """(minutos, confiança, por quê) a bordo, no horário em que ele passa."""
        hora = datetime.fromtimestamp(ts, self.tz).hour
        seg = tempos.segundos(li["sigla"], li["cod_it"], a["s"], b["s"], hora)
        if seg is None:
            return self._seg(b["s"] - a["s"]), "baixa", "Tempo estimado pela distância"
        m = tempos.medido(li["sigla"], li["cod_it"], a["s"], b["s"], hora // tempos.FAIXA_H)
        if m and m[1] >= 3:
            return seg / 60, "alta", f"Tempo medido em {m[1]} viagens neste horário"
        return seg / 60, "media", "Tempo medido em poucas viagens ou em outro horário"

    # --------------------------------------------------------------- opções
    def _caminhada(self, a, b):
        reta = geo.haversine(a, b)
        if reta <= 40:
            return {"dist_m": round(reta), "min": self.m._tempo_pe_min(reta), "caminho": []}
        c = rotas_ruas.caminhada(a, b)
        return {"dist_m": round(c["dist_m"]), "min": self.m._tempo_pe_min(c["dist_m"]),
                "caminho": c["pontos"]}

    def montar(self, trechos, primeiro=0):
        """Opção pronta com o `primeiro`-ésimo ônibus que dá para pegar, ou None."""
        coord = lambda p: (p["lat"], p["lon"])          # noqa: E731
        li, a, _ = trechos[0]
        ida = self._caminhada(self.origem, coord(a))
        chega = self.ini + 60 * ida["min"]
        # no aprendizado vale a hora do meio, mas é preciso estar lá na mais cedo
        servem = [x for x in self.passagens(li, a) if x["ts"] >= chega
                  and x["ts"] - chega <= 60 * ESPERA_MAX_MIN]
        if len(servem) <= primeiro:
            return None
        bus = servem[primeiro]
        sair = max(self.ini, bus["de"] - 60 * (ida["min"] + self.margem))
        etapas = [{"tipo": "pe", "ini": sair, "fim": sair + 60 * ida["min"], **ida,
                   "ate": pontos._nome(a["nome"])}]
        no_ponto, conf, motivos = etapas[0]["fim"], "alta", []
        for n, (li, a, b) in enumerate(trechos):
            if n:
                antes = trechos[n - 1][2]
                m = self._pe_min(coord(antes), coord(a))
                etapas.append({"tipo": "pe", "ini": no_ponto, "fim": no_ponto + 60 * m, "min": m,
                               "dist_m": round(geo.haversine(coord(antes), coord(a))),
                               "caminho": [list(coord(antes)), list(coord(a))], "troca": True,
                               "ate": pontos._nome(a["nome"])})
                no_ponto += 60 * m
                servem = [x for x in self.passagens(li, a)
                          if x["ts"] >= no_ponto + 60 * TROCA_FOLGA_MIN
                          and x["ts"] - no_ponto <= 60 * ESPERA_MAX_MIN]
                if not servem:
                    return None
                bus = servem[0]
                if bus["de"] < no_ponto + 60 * TROCA_FOLGA_MIN * 2:
                    bus = {**bus, "conf": "baixa", "porque": bus["porque"] + ". Troca apertada"}
            seguinte = next((x["ts"] for x in servem if x["ts"] > bus["ts"] + 60), None)
            etapas.append({"tipo": "espera", "ini": no_ponto, "fim": bus["ts"],
                           "min": max(0, bus["de"] - no_ponto) / 60, "max": max(0, bus["ate"] - no_ponto) / 60,
                           "conf": bus["conf"], "porque": bus["porque"], "proximo": seguinte,
                           "ponto": pontos._nome(a["nome"])})
            dura, conf_v, porque_v = self.percurso(li, a, b, bus["ts"])
            etapas.append({"tipo": "onibus", "linha": self.m.sigla_exib(li["sigla"]),
                           "destino": li["destino"], "ini": bus["ts"], "fim": bus["ts"] + 60 * dura,
                           "min": dura, "de": pontos._nome(a["nome"]), "ate": pontos._nome(b["nome"]),
                           "pos_de": coord(a), "pos_ate": coord(b), "fonte": bus["fonte"], "id": bus["id"],
                           "faixa": [bus["de"], bus["ate"]], "conf": conf_v, "porque": porque_v,
                           "paradas": sum(1 for p in li["paradas"] if a["s"] < p["s"] <= b["s"]),
                           "caminho": self.m._trecho(li["sigla"], li["cod_it"], li["rota"], a["s"], b["s"])})
            conf = _pior(conf, bus["conf"], conf_v)
            motivos += [(bus["conf"], bus["porque"]), (conf_v, porque_v)]
            no_ponto = etapas[-1]["fim"]
        volta = self._caminhada(coord(trechos[-1][2]), self.destino)
        etapas.append({"tipo": "pe", "ini": no_ponto, "fim": no_ponto + 60 * volta["min"], **volta,
                       "final": True})
        return _opcao(etapas, conf, next(p for c, p in motivos if c == conf))

    def so_a_pe(self):
        if self._pe_min(self.origem, self.destino) > SO_A_PE_MIN:
            return None
        c = self._caminhada(self.origem, self.destino)
        return _opcao([{"tipo": "pe", "ini": self.ini, "fim": self.ini + 60 * c["min"], **c,
                        "final": True}], "alta", "Não depende de ônibus")


def _opcao(etapas, conf, porque):
    bus = [e for e in etapas if e["tipo"] == "onibus"]
    return {"sair": etapas[0]["ini"], "chegar": etapas[-1]["fim"], "etapas": etapas, "conf": conf,
            "porque": porque, "min": (etapas[-1]["fim"] - etapas[0]["ini"]) / 60,
            "a_pe_min": sum(e["min"] for e in etapas if e["tipo"] == "pe"),
            "espera_min": sum((e["fim"] - e["ini"]) / 60 for e in etapas if e["tipo"] == "espera"),
            "linhas": [e["linha"] for e in bus],
            # a mesma opção entre uma atualização e outra
            "chave": "|".join(f"{e['linha']}>{e['ate']}@" + (e["id"] or str(round(e["ini"] / 1200)))
                              for e in bus) or "a_pe"}


def _nota(o):
    """Ordem das opções: chegar cedo, com desconto para incerteza, troca e caminhada longa."""
    return (o["chegar"] / 60 + {"alta": 0, "media": 4, "baixa": 12}[o["conf"]]
            + 5 * max(0, len(o["linhas"]) - 1) + 0.3 * o["a_pe_min"])


def planejar(motor, destino, origem=None, pid=None, sair=None):
    """Opções de rota até `destino` (lat, lon), da melhor para a pior.

    `sair` é um ts futuro; sem ele, agora. Devolve {ok, opcoes: [...], aviso, ...}.
    """
    pos, idade, _ = pontos._pessoa(motor, pid)
    origem = origem or pos
    if not origem:
        return {"ok": False, "erro": "Sem a sua posição no Home Assistant."}
    agora = time.time()
    plano = _Plano(motor, tuple(origem), tuple(destino), max(agora, sair or agora))
    opcoes, vistas = [], set()
    for _, trechos in plano.pares():
        for n in (0, 1):
            o = plano.montar(trechos, n)
            if o and o["chave"] not in vistas:
                vistas.add(o["chave"])
                opcoes.append(o)
    # sair antes, chegar depois, andar mais e com menos confiança não serve para nada
    opcoes = [o for o in opcoes if not any(
        x is not o and x["sair"] >= o["sair"] and x["chegar"] <= o["chegar"]
        and NIVEIS[x["conf"]] >= NIVEIS[o["conf"]] and x["a_pe_min"] <= o["a_pe_min"] + 1
        and (x["sair"], -x["chegar"], NIVEIS[x["conf"]]) != (o["sair"], -o["chegar"], NIVEIS[o["conf"]])
        for x in opcoes)]
    pe = plano.so_a_pe()
    opcoes = sorted(opcoes + ([pe] if pe else []), key=_nota)[:OPCOES]
    return {"ok": True, "origem": origem, "destino": destino, "agora": agora, "opcoes": opcoes,
            "idade_s": None if idade is None else round(idade), "sair": sair,
            "tipo_dia": saidas.tipo_do_dia(datetime.fromtimestamp(plano.ini, plano.tz)),
            "aviso": pontos._situacao_leitura(motor, plano.sem_cidade)}

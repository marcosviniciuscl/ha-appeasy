"""Com o app aberto, pergunta se a pessoa está dentro de um ônibus.

Só pergunta: nenhuma viagem começa sem o toque. A posição vem da tela (GPS do próprio celular)
e do Home Assistant, e é comparada só com os ônibus que o app já acompanha. As posições da
tela ficam na memória, à parte das que as regras de embarque usam, e nunca vão para o disco.
"""

import time

import embarque
import geo
import siumobile as api
import viagem

JUNTOS_M = 300            # andaram isto juntos, em linha reta
PERTO_M = 80              # mais a imprecisão do GPS
VEL_MIN_KMH = 7
JANELA_S = 600
VELHA_S = 180             # posição mais velha que isto não diz onde a pessoa está
ACC_MAX_M = 100
ATRASO_S = 40             # a posição da cidade chega atrasada: só compara quando ela já alcançou o celular
NAO_REPETE_S = 1800
OPCOES = 2
GPS_CALA_S = 1800         # o mesmo estado do GPS da tela só volta ao registro depois disto
GPS_TELA = {"ok": "chegou ao app", "negado": "o celular não deu permissão",
            "falhou": "o celular não conseguiu ler a posição",
            "calado": "o celular não respondeu ao pedido",
            "sem": "este aparelho não deixa a tela ler"}
CHANCE_MIN = 0.05         # com o filtro certo do embarque, os ônibus que ainda podem ser o dela


def juntos(fixes, trilha):
    """(metros andados juntos até a última posição, distância média); metros 0 = não."""
    ds, ini, fim = [], None, None
    for f in reversed([f for f in fixes if trilha and f.ts <= trilha[-1][0] - ATRASO_S]):
        d = viagem.dist_ao_rastro(trilha, f)
        if d is None or d > PERTO_M + min(f.acc or 0, 50):
            break
        ds.append(d)
        fim, ini = fim or f, f
    if len(ds) < 2:
        return 0.0, None
    melhor = 0.0
    for f in fixes:
        if ini.ts <= f.ts < fim.ts:
            d, dt = geo.haversine((f.lat, f.lon), (fim.lat, fim.lon)), fim.ts - f.ts
            if d >= JUNTOS_M and dt >= 20 and d / dt * 3.6 >= VEL_MIN_KMH:
                melhor = max(melhor, d)
    return melhor, sum(ds) / len(ds)


def provaveis(fixes, trilhas, livres):
    """[(ônibus, chance)] quando o filtro de `embarque` tem certeza de que a pessoa embarcou.

    Precisa de menos GPS que `juntos`: basta o ônibus passar por ela e a posição seguinte bater.
    Os recusados entram na conta, senão a chance deles iria para o ônibus ao lado.
    """
    est = embarque.estimar(fixes, trilhas)
    p = {v: c for v, c in est["p"].items() if v in livres} if est else {}
    if sum(p.values()) < embarque.CONFIRMA:
        return []
    return sorted(((v, c) for v, c in p.items() if c >= CHANCE_MIN), key=lambda x: -x[1])[:OPCOES]


class NoOnibus:
    def __init__(self, motor):
        self.motor = motor
        self.tela = {}        # pessoa_id -> [Fix] lidos pela tela
        self.recusas = {}     # (pessoa_id, veículo) -> até quando não perguntar
        self.gps_visto = {}   # (pessoa_id, estado do GPS da tela) -> última vez
        self.fins = {}        # pessoa_id -> quando terminou a última viagem a bordo

    # ------------------------------------------------------------- entradas
    def posicao(self, pessoa_id, d):
        """Guarda a posição que a tela leu: {lat, lon, acc, idade_s}."""
        lat, lon, acc, idade = (viagem.numero(d.get(k)) for k in ("lat", "lon", "acc", "idade_s"))
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return
        if (acc is not None and acc > ACC_MAX_M) or not 0 <= (idade or 0) <= VELHA_S:
            return
        with self.motor.lock:
            viagem.guardar_fix(self.tela.setdefault(pessoa_id, []),
                               viagem.Fix(time.time() - (idade or 0), lat, lon, acc, None))

    def anotar_gps(self, pessoa, estado):
        """Conta em Atividade se o GPS da tela chegou, uma vez a cada uso do app."""
        if estado not in GPS_TELA:
            return
        k, agora = (pessoa["id"], estado), time.time()
        if agora - self.gps_visto.get(k, 0) > GPS_CALA_S:
            self.motor.registrar(f"GPS da tela de {pessoa['nome']}: {GPS_TELA[estado]}")
        self.gps_visto[k] = agora

    def terminou(self, r):
        """A viagem acabou: só o que andarem juntos depois disso vale para perguntar."""
        if r.get("a_bordo"):
            self.fins[r.get("pessoa_id")] = time.time()

    def ler_gps(self, pessoa):
        """A tela deve ler o GPS? Em casa não: o celular nem pede a permissão, e poupa bateria."""
        pos, casa = self.motor.posicao(pessoa.get("entidade")), self.motor.posicao_casa()
        raio = (self.motor.cfg.get("casa") or {}).get("raio") or 150
        return not (pos and casa and geo.haversine(pos, casa) <= raio)

    def recusar(self, pessoa_id, bus_id):
        agora = time.time()
        self.recusas = {k: ate for k, ate in self.recusas.items() if ate > agora}
        self.recusas[(pessoa_id, str(bus_id))] = agora + NAO_REPETE_S

    # ------------------------------------------------------------- pergunta
    def _candidatos(self, pessoa):
        m, pid, agora = self.motor, pessoa["id"], time.time()
        todos = sorted({f.ts: f for f in m.atualizar_gps(pessoa) + list(self.tela.get(pid) or [])
                        if f.ts >= self.fins.get(pid, 0) and (f.acc or 0) <= ACC_MAX_M}.values(), key=lambda f: f.ts)
        fixes = [f for f in todos if f.ts >= agora - JANELA_S]
        if len(todos) < 2 or agora - todos[-1].ts > VELHA_S:
            return []
        with m.lock:
            buses = {v: dict(b) for v, b in m.onibus.items()}
            trilhas = {v: list(m.trilhas.get(v) or []) for v in buses}
        livres = {v: b for v, b in buses.items() if self.recusas.get((pid, v), 0) <= agora}
        achados = []
        for v, b in livres.items():
            metros, media = juntos(fixes, trilhas[v])
            if metros:
                achados.append((media, metros, b, None))
        if achados:
            return sorted(achados, key=lambda x: x[0])[:OPCOES]
        # a espera no ponto pode ter uma posição só, mais velha que a janela
        chances = provaveis(todos[-len(fixes) - 1:], {v: tr for v, tr in trilhas.items() if tr}, livres)
        return [(1 - c, 0, livres[v], c) for v, c in chances]

    def destinos(self, pessoa, bus):
        """Trajetos da pessoa que este ônibus serve: [(trajeto, destino)]. O do horário vem só."""
        m, achados = self.motor, []
        for t in m.cfg.get("trajetos", []):
            if t.get("pessoa") != pessoa["id"] or not t.get("ativo", True):
                continue
            its, destino = m._itinerarios_destino(t)
            x = its.get(bus["cod_it"])
            if not x or x[1] is None or (bus.get("s") is not None and bus["s"] >= x[1]):
                continue
            sit = m.situacao(t, pessoa)
            vale = str(t["id"]) in m.rastreios or (sit["ativa"] and sit["livre"])
            achados.append((not vale, t, destino))
        agora = [x for x in achados if not x[0]]
        saida, vistos = [], []
        for _, t, d in agora or achados:
            pos = (d["lat"], d["lon"])
            if all(geo.haversine(pos, v) > 100 for v in vistos):
                vistos.append(pos)
                saida.append((t, d))
        return saida

    def pergunta(self, pessoa):
        """O que mostrar na tela da pessoa, ou None."""
        m, pid = self.motor, pessoa["id"]
        if not m.cfg["ajustes"].get("perguntar_onibus"):
            return None
        rs = [r for r in list(m.rastreios.values()) if r.get("pessoa_id") == pid]
        if any(r.get("a_bordo") for r in rs):
            return None
        achados = self._candidatos(pessoa)
        # "Você pegou?" já está na tela e pergunta a mesma coisa
        if any((r.get("passou") or {}).get("bus_id") in [x[2]["id"] for x in achados]
               and not r.get("bus_id") for r in rs):
            return None
        if not achados:
            return None
        guardada = next(((k, v) for k, v in list(m.desfazer.items())
                         if v["r"].get("pessoa_id") == pid and v["ate"] > time.time()
                         and k not in m.rastreios
                         and v["r"].get("bus_id") == achados[0][2]["id"]), None)
        if guardada and len(achados) == 1:
            k, v = guardada
            return {"voltar": k, "linha": v["r"]["linha"], "ts": v["ts"], "onibus": []}
        repete = len({x[2]["linha"] for x in achados}) < len(achados)
        onibus = []
        for _, metros, b, chance in achados:
            ds = self.destinos(pessoa, b)
            onibus.append({"id": b["id"], "linha": b["linha"], "metros": round(metros / 50) * 50,
                           "chance": chance and min(99, int(chance * 100)),
                           "rotulo": f"{b['linha']} ({b['id']})" if repete else b["linha"],
                           "desce": ds[0][1].get("nome") if len(ds) == 1 else None})
        return {"voltar": None, "onibus": onibus}

    # ------------------------------------------------------------- resposta
    def paradas(self, bus):
        """Paradas que o ônibus ainda vai fazer, na ordem."""
        rota, s = api.rota_do_itinerario(bus["cod_it"]), bus.get("s")
        if not rota or s is None:
            return []
        falta = [(rota.projetar((p["lat"], p["lon"]))[0], p)
                 for p in api.paradas_do_itinerario(bus["cod_it"])
                 if p.get("lat") is not None and p.get("lon") is not None]
        return [p for s_p, p in sorted(falta, key=lambda x: x[0]) if s_p > s + JUNTOS_M]

    def nao(self, pessoa, ids):
        for bus_id in ids:
            self.recusar(pessoa["id"], bus_id)
        self.motor.registrar(f"{pessoa['nome']} não está em " + ", ".join(ids))

    def sim(self, pessoa, bus_id, trajeto_id=None, cod=None):
        """Começa a viagem a bordo. Sem saber onde a pessoa desce, devolve as opções."""
        m = self.motor
        with m.lock:
            bus = dict(m.onibus.get(str(bus_id)) or {})
        if not bus:
            return {"ok": False, "erro": "Esse ônibus saiu do mapa."}
        if any(r.get("a_bordo") and r.get("pessoa_id") == pessoa["id"]
               for r in list(m.rastreios.values())):
            return {"ok": True}
        ds = self.destinos(pessoa, bus)
        if cod is not None:
            p = next((p for p in self.paradas(bus) if str(p.get("cod")) == str(cod)), None)
            if not p:
                return {"ok": False, "erro": "O ônibus já passou dessa parada."}
            destino = {k: p.get(k) for k in ("cod", "nome", "lat", "lon")}
            t = {"id": f"avulsa{pessoa['id']}", "avulsa": True, "ativo": True, "pessoa": pessoa["id"],
                 "linhas": [bus["linha"]], "tipo_horario": "liberado", "dias": [], "horarios": [],
                 "limite": "", "ponto": {}, "zona_saida": "", "destino": destino}
        else:
            if trajeto_id is not None:
                ds = [x for x in ds if str(x[0]["id"]) == str(trajeto_id)]
            if len(ds) != 1:
                return {"ok": True, "escolher": {
                    "id": bus["id"], "linha": bus["linha"],
                    "trajetos": [{"id": t["id"], "nome": d.get("nome")} for t, d in ds],
                    "paradas": [{"cod": p["cod"], "nome": p["nome"]} for p in self.paradas(bus)]}}
            t, destino = ds[0]
        m.registrar(f"{pessoa['nome']} disse que está na {bus['linha']}")
        with m.lock:              # a volta do rastreio não pode ver a viagem sem o trajeto dela
            m.marcar_embarque(t, pessoa, {"linha": bus["linha"], "bus_id": bus["id"],
                                          "cod_it": bus["cod_it"], "destino": destino})
            r = m.rastreios.get(str(t["id"]))
            if r:
                if t.get("avulsa"):
                    r["avulsa"] = t
                r.setdefault("filtro", embarque.novo())["respostas"].append(
                    [round(time.time()), True, bus["id"]])
        return {"ok": True, "trajeto": t["id"]}

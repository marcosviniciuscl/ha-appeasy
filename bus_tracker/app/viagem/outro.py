"""Pessoa em outro transporte (van, carona, carro) durante uma viagem que esperava o ônibus.

Entra pela chance de "outro veículo" do filtro de `embarque`; sai quando um ônibus confere pelas
regras de sempre, quando a pessoa diz que está num ônibus, quando para no caminho ou quando chega.
Não consulta a cidade.
"""

import time

from app.base import geo
from app.memoria import calcadas, semgps
from app.viagem import embarque, rotina, viagem

ATRASO_S = 40             # a posição da cidade chega atrasada: só julga o GPS que ela já alcançou
ANDOU_M = 150             # as duas últimas leituras andaram isto cada uma
LONGE_M = 150             # mais a imprecisão do GPS: mais perto que isto de um ônibus, pode ser ele
CIDADE_S = 120            # sem resposta da cidade há mais tempo, um ônibus também pareceria outro veículo
VELHA_S = 300             # posição mais velha que isto não prova que ainda está andando
PARADO_S, PARADO_M = 300, 100
PEDIR_S = 270             # sem posição nova por isto, pede uma ao celular
SEM_GPS_S = 900           # sem posição nova não se sabe mais se ainda está no veículo
MAX_S = 3 * 3600
RITMO_S = 900             # trecho usado para medir o ritmo
MS_MIN, MS_MAX = 2.0, 17.0
SEGUIU_M = 800            # para perguntar se era ônibus: andou isto pelo caminho da linha
NA_LINHA_M = 150          # "Estou num ônibus": linhas que passam a até isto da pessoa


def _dist(a, b):
    return geo.haversine((a.lat, a.lon), (b.lat, b.lon))


def entrou(fixes, da_viagem, todas, atividades, agora):
    """Chance de estar em outro veículo, ou None se ainda não dá para afirmar.

    `da_viagem` são os rastros dos ônibus do trajeto (os estados do filtro) e `todas`, os de
    qualquer ônibus acompanhado: perto de um deles, mesmo de outra linha, não é outro veículo.
    """
    fixes = [f for f in fixes if f.ts <= agora - ATRASO_S]
    if len(fixes) < 3 or agora - fixes[-1].ts > VELHA_S:
        return None
    if any(_dist(a, b) < ANDOU_M for a, b in zip(fixes[-3:], fixes[-2:])):
        return None
    p = embarque.estimar(fixes, da_viagem, atividades)["p"]["outro"]
    if p < embarque.CONFIRMA:
        return None
    ult = fixes[-1]
    for trilha in todas.values():
        d = viagem.dist_ao_rastro(trilha, ult)
        if d is not None and d <= LONGE_M + min(ult.acc or 0, 50):
            return None
    return p


def parou(fixes, desde, agora):
    """Está no mesmo lugar há 5 min, ou o celular se calou por tempo demais?"""
    if not fixes:
        return True
    ult = fixes[-1]
    if agora - max(ult.ts, desde) >= SEM_GPS_S:
        return True
    ini = ult.ts
    for f in reversed(fixes):
        if f.ts < desde or _dist(f, ult) > PARADO_M + min(max(f.acc or 0, ult.acc or 0), 50):
            break
        ini = f.ts
    return ult.ts - ini >= PARADO_S


def chegada(fixes, destino, desde, agora):
    """Hora aproximada de chegar, pelo ritmo do GPS; None se não está se aproximando.

    Ritmo e distância são em linha reta entre as leituras, então as curvas se compensam.
    """
    fs = [f for f in fixes if f.ts >= max(desde, agora - RITMO_S)]
    if len(fs) < 2:
        return None
    andou, dt = sum(_dist(a, b) for a, b in zip(fs, fs[1:])), fs[-1].ts - fs[0].ts
    antes, falta = (geo.haversine((f.lat, f.lon), destino) for f in (fs[0], fs[-1]))
    if dt < 30 or falta >= antes:
        return None
    return max(agora, fs[-1].ts + falta / min(MS_MAX, max(MS_MIN, andou / dt)))


def segue(fixes, rota, s_dest=None):
    """Fez o caminho da linha, no sentido certo? Só serve para perguntar: a van também faz."""
    ps = [rota.projetar((f.lat, f.lon)) + (f,) for f in fixes]
    ps = [x for x in ps if s_dest is None or x[0] < s_dest]       # a caminhada depois de descer fica de fora
    if len(ps) < 3 or any(off > 60 + min(f.acc or 0, 40) for _, off, f in ps):
        return False
    ss = [s for s, _, _ in ps]
    return all(b > a - 60 for a, b in zip(ss, ss[1:])) and ss[-1] - ss[0] >= SEGUIU_M


class OutroTransporte:
    def __init__(self, motor):
        self.motor = motor

    def conferir(self, pessoa, r, fixes, da_viagem, atividades):
        """Chamado a cada volta, antes do embarque: a pessoa entrou em outro veículo?"""
        m, agora = self.motor, time.time()
        if r.get("outro") or m.erro_ciclo or agora - m.ultimo_ok > CIDADE_S:
            return
        p = r.get("passou")
        with m.lock:
            bus = dict(m.onibus.get(p["bus_id"]) or {}) if p else None
            todas = {v: list(tr) for v, tr in m.trilhas.items() if tr}
        if p and r.get("espera_ate", 0) > agora and (not bus or m._sem_sinal(bus) is not None):
            return        # o ônibus sumiu ao passar por ela: o "Você pegou?" ainda está na tela
        fixes = [f for f in fixes if f.ts >= r.get("outro_fim", 0)]
        chance = entrou(fixes, da_viagem, todas, atividades, agora)
        if chance is None:
            return
        linhas = self._subidas(r, fixes)
        m._limpar_alerta(pessoa, r)
        m._largar_onibus(r)
        with m.lock:
            r.update(passou=None, espera_ate=0, outro={
                "ts": agora, "desde": fixes[-3].ts, "chega_ts": None,
                "linhas": linhas})
            if r.get("no_ponto"):
                r["no_ponto"]["saiu"] = r["no_ponto"]["saiu"] or agora
        m.registrar(f"{pessoa['nome']} está em outro transporte, chance de {chance:.0%}; "
                    "avisos de ônibus em pausa")

    def tick(self, pessoa, t, r):
        m, agora, o = self.motor, time.time(), r["outro"]
        fixes = [f for f in m.atualizar_gps(pessoa) if f.ts >= o["desde"]]
        d = m._itinerarios_destino(t)[1]
        dest = (d["lat"], d["lon"]) if d.get("lat") is not None and d.get("lon") is not None else None
        raio = float(m.cfg["ajustes"].get("raio_chegada_destino_m", 200) or 200)
        fim = "chegou em outro transporte" if dest and viagem.passou_perto(fixes, dest, raio) else \
            "viagem longa demais" if agora - o["ts"] > MAX_S else None
        if fim:
            if fim.startswith("chegou"):
                self._perguntar(pessoa, t, r, fixes)
            m.encerrar_viagem(r["trajeto_id"], fim)
            m.parar_rastreio(r["chave"], fim)
            return
        # a mesma posição lida de novo não entra no histórico, mas prova que está parada
        _, idade = m.posicao_com_idade(pessoa.get("entidade"))
        if fixes and idade is not None and agora - idade > fixes[-1].ts:
            fixes.append(fixes[-1]._replace(ts=agora - idade))
        self._pedir(pessoa, r, fixes, agora)
        if parou(fixes, o["desde"], agora):
            self.terminou(pessoa, r)
            m.registrar(f"{pessoa['nome']} parou longe do destino; procurando ônibus de novo")
            return
        o["chega_ts"] = chegada(fixes, dest, o["desde"], agora) if dest else None
        if r.get("fase"):         # só troca o cartão que já existe, sem som
            m._cartao(pessoa, r, "outro", "Você está em outro transporte. Os avisos de ônibus estão em pausa.",
                      som=False, cor="#6b7280")

    def _subidas(self, r, fixes):
        """{linha: onde e quando teria subido}, guardado já: na chegada o GPS da espera pode não existir mais."""
        saida = {}
        for cod_it, (rota, _, sigla) in self.motor._itinerarios_destino(self.motor._trajeto(r["trajeto_id"]))[0].items():
            try:
                x = semgps.subida(fixes, fixes[-3].ts, r.get("no_ponto"), sigla, cod_it, rota,
                                  calcadas.paradas(self.motor, sigla, cod_it, rota))
            except Exception:
                continue
            if x:
                saida.setdefault(sigla, []).append(x)
        return saida

    def _perguntar(self, pessoa, t, r, fixes):
        """Chegou pelo caminho de uma linha: a tela pergunta depois se era ônibus."""
        if not pessoa.get("aprender", True):
            return
        its, o = self.motor._itinerarios_destino(t)[0], r["outro"]
        linhas = {}
        for sigla, xs in (o.get("linhas") or {}).items():
            x = next((x for x in xs if x["it"] in its and
                      segue([f for f in fixes if f.ts >= x["ate"]], *its[x["it"]][:2])), None)
            if x:
                linhas[sigla] = x
        if linhas:
            semgps.perguntar(pessoa["id"], linhas, o["desde"], time.time())

    def foi_onibus(self, pergunta, linha):
        """Resposta à pergunta da chegada; `linha` None é outro transporte."""
        x = semgps.responder(pergunta, linha)
        if not x:
            return False
        nome = (self.motor._pessoa(x["quem"]) or {}).get("nome", "")
        if linha is not None:
            rotina.era_onibus(x["quem"], x["de"], x["ts"])
        self.motor.registrar(f"{nome} foi " + (f"na {linha}, sem GPS no mapa" if linha is not None else "em outro transporte"))
        return True

    def _pedir(self, pessoa, r, fixes, agora):
        """Parado, o iPhone se cala: uma posição pedida em silêncio diz se a pessoa parou."""
        m, o = self.motor, r["outro"]
        feitos = [x for x in m._pedidos_gps.get(pessoa["id"]) or [] if agora - x < 3600]
        ult = max([o["ts"], *feitos] + [f.ts for f in fixes[-1:]])
        if agora - ult >= PEDIR_S and len(feitos) < embarque.PEDIDOS_HORA:
            m._pedir_gps(pessoa, r.setdefault("filtro", embarque.novo()))

    def terminou(self, pessoa, r):
        """Fim do trecho em outro veículo: ele não conta como uso de linha nenhuma."""
        o = r.pop("outro", None)
        if o:
            r["outro_fim"] = time.time()
            if pessoa and pessoa.get("aprender", True):
                rotina.fora_do_onibus(pessoa["id"], o["desde"], time.time())

    def era_onibus(self, chave, linha=None):
        """Botão "Estou num ônibus": segue pelo traçado da linha, com ou sem ônibus no mapa."""
        m = self.motor
        r = m.rastreios.get(str(chave)) or {}
        pessoa, t = m._pessoa(r.get("pessoa_id")), m._trajeto(r.get("trajeto_id"))
        if not r.get("outro") or not pessoa or not t:
            return {"ok": False, "erro": "Esta viagem mudou. Confira a tela."}
        fixes = [f for f in m.atualizar_gps(pessoa) if f.ts >= r["outro"]["desde"]]
        its, destino = m._itinerarios_destino(t)
        achadas = {}
        for cod_it, (rota, s_dest, sigla) in its.items():
            ps = [rota.projetar((f.lat, f.lon)) for f in fixes[-3:]]
            if not ps or ps[-1][1] > NA_LINHA_M or ps[-1][0] < ps[0][0] or \
                    (s_dest is not None and ps[-1][0] >= s_dest):
                continue
            nota = sum(off for _, off in ps) / len(ps)
            if sigla not in achadas or nota < achadas[sigla][0]:
                achadas[sigla] = (nota, cod_it)
        if linha is None and len(achadas) > 1:
            return {"ok": True, "escolher": sorted(achadas, key=lambda s: achadas[s][0])}
        sigla = linha if linha is not None else next(iter(achadas), None)
        if sigla not in achadas:
            return {"ok": False, "erro": "Nenhuma linha deste trajeto passa onde o seu GPS está."}
        m.registrar(f"{pessoa['nome']} disse que está na {sigla}")
        xs = (r["outro"].get("linhas") or {}).get(sigla) or []
        x = next((x for x in xs if x["it"] == achadas[sigla][1]), xs[0] if xs else None)
        if x and pessoa.get("aprender", True):
            semgps.guardar(pessoa["id"], x)
        m.marcar_embarque(t, pessoa, {"linha": sigla, "bus_id": None, "cod_it": achadas[sigla][1],
                                      "destino": destino})
        return {"ok": True}


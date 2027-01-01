"""Da hora do trajeto até o embarque: quando sair, a espera no ponto e o "você pegou?".

Uma parte de `Motor` (ver `engine.py`): `self` é o motor inteiro.
"""

import time
from datetime import datetime, timedelta

from app.base import geo, ha, siumobile as api
from app.base.siumobile import norm_sigla
from app.motor.comum import (
    ALERTAS_POR_HORARIO, CARTOES_POR_HORARIO, DESTINO_TOL_M, JA_PASSOU_S, NO_PONTO_M, OUTRO_PONTO_S, SAIR_ANTES_MIN,
    SAIR_JA_MIN, SAIR_VOLTA_MIN, SAIU_PONTO_M, SAIU_PONTO_S, _cor_risco, _fmt_dist, _idade_estado, _tz, log)
from app.viagem import avisos, diario, embarque, provisorio, viagem


class Espera:
    # ------------------------------------------------- horário do trajeto
    def ocorrencia(self, t):
        """Horário do trajeto que vale agora: (datetime, minutos, ativa) ou None.

        Horários já resolvidos (chegou, parou, recusou) não contam mais.
        """
        aj = self.cfg["ajustes"]
        agora, margem = datetime.now(_tz(aj["fuso"])), float(aj.get("janela_saida_min", 30))
        oc = viagem.ocorrencia_atual(t, agora, margem, self.encerradas.get(str(t.get("id")), {}))
        if oc and oc[2]:
            return oc
        dt = self._segura_no_ponto(t, agora, margem)
        return (dt, (dt - agora).total_seconds() / 60, True) if dt else oc

    def _segura_no_ponto(self, t, agora, margem):
        """Horário que já acabou, mas segue valendo porque a pessoa espera no ponto; ou None."""
        r = self.rastreios.get(str(t.get("id"))) or {}
        np = r.get("no_ponto")
        if not np or r.get("a_bordo") or not r.get("horario") \
                or (np["saiu"] and time.time() - np["saiu"] >= SAIU_PONTO_S):
            return None
        return next((dt for dt, ini, fim in
                     viagem.ocorrencias(t, agora, margem, viagem.NO_PONTO_MAX_MIN)
                     if dt.timestamp() == r["horario"] and ini <= agora <= fim), None)

    def _anotar_no_ponto(self, pessoa, r, ponto, sit):
        """Atualiza `r["no_ponto"]`: onde a pessoa espera e quando se soube que ela saiu dali.

        Sem posição nova nada muda: parado, o iPhone fica muitos minutos sem mandar.
        """
        fixes = self.fixes.get(pessoa["id"]) or []
        if sit["ativa"] and sit["dt"]:
            r["horario"] = sit["dt"].timestamp()
        if not fixes or not ponto:
            return
        f, np, folga = fixes[-1], r.get("no_ponto"), min(fixes[-1].acc or 0, 50)
        # quem mora ou trabalha ao lado do ponto não está esperando
        fora = sit["local"] == "dentro" or not self.no_onibus.ler_gps(pessoa)
        d = geo.haversine((f.lat, f.lon), (np["lat"], np["lon"])) if np else None
        if np and not fora and d <= NO_PONTO_M + folga:
            np["saiu"] = None
            return
        desde = None if fora else avisos.chegou_ao_ponto(fixes, ponto, NO_PONTO_M)
        if desde and (not np or time.time() - desde >= OUTRO_PONTO_S):
            r["no_ponto"] = {"lat": ponto["lat"], "lon": ponto["lon"], "saiu": None}
        elif np and not np["saiu"] and (fora or d > SAIU_PONTO_M + folga):
            np["saiu"] = time.time()

    def _zona(self, t):
        """(lat, lon, raio, nome) do local de saída do trajeto, ou None."""
        ent = t.get("zona_saida")
        if not ent or t.get("tipo_horario") != "liberado":
            return None
        a = (ha.estado(ent) or {}).get("attributes") or {}
        lat, lon = viagem.numero(a.get("latitude")), viagem.numero(a.get("longitude"))
        if lat is None or lon is None:
            return None
        return lat, lon, viagem.numero(a.get("radius")) or 100.0, a.get("friendly_name") or ent

    def atualizar_presenca(self, t, pessoa):
        """Anota se a pessoa está no local de saída e quando saiu dele."""
        chave = str(t.get("id"))
        oc = self.ocorrencia(t)
        if not oc or not oc[2] or not t.get("zona_saida"):
            self._presenca.pop(chave, None)
            return
        zona = self._zona(t)
        if not zona:
            return            # HA reiniciando: vale o que já se sabia
        fixes = self.atualizar_gps(pessoa)
        p = self._presenca.get(chave)
        if not p or p["dt"] != oc[0]:
            p = self._presenca[chave] = {"dt": oc[0], "dentro": None, "saiu_ts": None}
        if not fixes:
            return
        dentro = viagem.na_zona(fixes[-1], zona)
        if dentro:
            p.update(dentro=True, saiu_ts=None)
            foi = f"foi|{chave}"           # o aviso do último ônibus olha isto mais tarde
            if fixes[-1].ts - self.feitos.get(foi, 0) > 600:
                self.feitos[foi] = fixes[-1].ts
        elif dentro is False:
            if p["dentro"]:
                p["saiu_ts"] = fixes[-1].ts
                self.registrar(f"{pessoa['nome']} saiu de {zona[3]}")
            p["dentro"] = False

    def situacao(self, t, pessoa):
        """O que vale agora para o trajeto.

        `ativa`: pode avisar. `livre`: a pessoa já pode ir para o ponto.
        `local`: "dentro"/"saiu"/"fora" do local de saída, ou None se não usa.
        """
        try:
            oc = self.ocorrencia(t)
        except Exception:
            oc = None
        sit = {"dt": None, "alvo_min": None, "ativa": False, "livre": False, "local": None}
        if not oc:
            return sit
        dt, alvo, ativa = oc
        margem = float(self.cfg["ajustes"].get("janela_saida_min", 30))
        sit.update(dt=dt, alvo_min=alvo, ativa=ativa, livre=alvo <= 0)
        if not t.get("zona_saida") or t.get("tipo_horario") != "liberado":
            return sit
        p = self._presenca.get(str(t.get("id")))
        if p and p["dt"] == dt and p["dentro"] is not None:
            if p["saiu_ts"]:
                sit.update(local="saiu", livre=True, alvo_min=min(alvo, 0))
            elif p["dentro"]:
                sit.update(local="dentro", ativa=ativa and alvo <= margem)
            else:
                sit.update(local="fora", ativa=False)    # hoje não foi para lá
        else:
            # sem GPS ou zona: vale só o relógio, com a janela normal
            sit["ativa"] = ativa and alvo <= margem and (alvo >= -viagem.LIVRE_DEPOIS_MIN
                                                         or self._esperando(t))
        return sit

    def _esperando(self, t):
        aj = self.cfg["ajustes"]
        return bool(self._segura_no_ponto(t, datetime.now(_tz(aj["fuso"])),
                                          float(aj.get("janela_saida_min", 30))))

    def encerrar_viagem(self, trajeto_id, motivo):
        """Não avisa mais sobre os horários deste trajeto que estão valendo agora."""
        t = self._trajeto(trajeto_id)
        if not t:
            return
        aj = self.cfg["ajustes"]
        agora = datetime.now(_tz(aj["fuso"]))
        feitas = self.encerradas.setdefault(str(trajeto_id), {})
        for dt in [d for d in feitas if agora - d > timedelta(days=2)]:
            del feitas[dt]
        novas = [dt for dt, ini, fim in
                 viagem.ocorrencias(t, agora, float(aj.get("janela_saida_min", 30)))
                 if ini <= agora <= fim and dt not in feitas]
        for dt in novas:
            feitas[dt] = time.time()
        if novas:
            self.registrar(f"Trajeto {trajeto_id}: {motivo}; sem novos avisos para "
                           + ", ".join(f"{dt:%H:%M}" for dt in novas))

    def _viagem_encerrada(self, t):
        """A viagem do horário que está valendo já foi resolvida?"""
        feitas = self.encerradas.get(str(t.get("id")))
        if not feitas:
            return False
        aj = self.cfg["ajustes"]
        agora = datetime.now(_tz(aj["fuso"]))
        abertas = [dt for dt, ini, fim in
                   viagem.ocorrencias(t, agora, float(aj.get("janela_saida_min", 30)))
                   if ini <= agora <= fim]
        return bool(abertas) and all(dt in feitas for dt in abertas)

    def _trajeto(self, trajeto_id):
        return next((t for t in self.cfg.get("trajetos", []) + self._avulsas()
                     if str(t.get("id")) == str(trajeto_id)), None)

    def _avulsas(self):
        """Trajetos que só existem durante a viagem, de quem disse na tela onde desce."""
        with self.lock:
            rs = list(self.rastreios.values()) + [v["r"] for v in self.desfazer.values()]
        return [r["avulsa"] for r in rs if r.get("avulsa")]

    # ------------------------------------------------------------ embarque
    def atualizar_gps(self, pessoa):
        """Lê a posição da pessoa no HA e devolve o histórico de posições."""
        st = ha.estado(pessoa.get("entidade")) or {}
        a = st.get("attributes") or {}
        lat, lon = viagem.numero(a.get("latitude")), viagem.numero(a.get("longitude"))
        idade = _idade_estado(st)
        with self.lock:
            fixes = self.fixes.setdefault(pessoa["id"], [])
            if lat is not None and lon is not None and idade is not None:
                vel = viagem.numero(a.get("speed"))      # m/s, só no device_tracker
                if fixes and (lat, lon) == (fixes[-1].lat, fixes[-1].lon):
                    self._repetida[pessoa["id"]] = (time.time() - idade, lat, lon)
                viagem.guardar_fix(fixes, viagem.Fix(
                    round(time.time() - idade, 1), lat, lon,
                    viagem.numero(a.get("gps_accuracy")),
                    vel * 3.6 if vel is not None and vel >= 0 else None))
            return list(fixes)

    def _itinerarios_destino(self, t):
        """{cod_it: (rota, s_destino)} das linhas do trajeto que vão ao destino."""
        linhas = self.linhas_do_trajeto(t)
        d = self._destino_trajeto(t.get("destino") or {}, linhas) or {}
        tem_destino = d.get("lat") is not None and d.get("lon") is not None
        saida = {}
        for sigla in linhas:
            for cod_it, _ in self.itinerarios.get(norm_sigla(sigla), {}).get("its", []):
                try:
                    rota = api.rota_do_itinerario(cod_it)
                except Exception:
                    rota = None
                if not rota:
                    continue
                s_dest = None
                if tem_destino:
                    s_dest, off = rota.projetar((d["lat"], d["lon"]))
                    if off > DESTINO_TOL_M:
                        continue
                saida[cod_it] = (rota, s_dest, self.sigla_exib(sigla))
        return saida, d

    def detectar_embarque(self, t, pessoa):
        """Descobre se a pessoa está num ônibus do trajeto.

        Vale qualquer ônibus que vá ao destino, não só o que era acompanhado.
        Devolve {'linha','bus_id','cod_it','destino'} ou None.
        """
        fixes = self.atualizar_gps(pessoa)
        if len(fixes) < 2 or time.time() - fixes[-1].ts > 600:
            return None
        fixes = [f for f in fixes if fixes[-1].ts - f.ts <= 900]
        its, destino = self._itinerarios_destino(t)
        em_veiculo = self.atividade_pessoa(pessoa)[0] in self._ATIVIDADE_VEICULO
        with self.lock:
            buses = [dict(b) for b in self.onibus.values() if b.get("cod_it") in its]
            trilhas = {b["id"]: list(self.trilhas.get(b["id"], [])) for b in buses}
        melhor = None
        for b in buses:
            _, s_dest, _ = its[b["cod_it"]]
            if s_dest is not None and b.get("s") is not None and b["s"] > s_dest:
                continue
            trilha = trilhas[b["id"]]
            m = viagem.trecho_junto(fixes, trilha)
            if not m and (viagem.mesmo_rumo(fixes, trilha, em_veiculo)
                          or self._seguiu_do_ponto(t, b["id"], fixes[-1], trilha, its[b["cod_it"]][0])):
                m = 1.0
            if m and (melhor is None or m > melhor[0]):
                melhor = (m, b)
        if melhor:
            b = melhor[1]
            return {"linha": b["linha"], "bus_id": b["id"], "cod_it": b["cod_it"],
                    "destino": destino}
        # seguir o traçado sem ônibus junto não basta: van e carona fazem o mesmo caminho
        return None

    def _seguiu_do_ponto(self, t, bus_id, fix, trilha, rota):
        """A pessoa estava no ponto quando este ônibus passou e agora está longe
        dali, junto dele. Basta uma posição: no iPhone a segunda pode demorar 5 min.

        Se a cidade parou de atualizar o ônibus, vale ela ter seguido pela rota dele."""
        r = self.rastreios.get(str(t.get("id"))) or {}
        p = r.get("passou")
        if not p or p["bus_id"] != bus_id or not 0 < fix.ts - p["ts"] < 900:
            return False
        if provisorio.uma_posicao(fix, trilha, (p["lat"], p["lon"])):
            return True
        return bool(geo.haversine((fix.lat, fix.lon), (p["lat"], p["lon"])) >= 300
                    and (viagem.junto(trilha, fix) or viagem.onibus_sem_sinal(trilha, fix, rota)))

    def _filtro_em_paralelo(self, t, pessoa, r):
        """Roda o filtro de `embarque` ao lado das regras. Só grava e pede GPS: não decide nada."""
        fixes = self.atualizar_gps(pessoa)
        if not fixes:
            return
        agora = time.time()
        f = r.setdefault("filtro", embarque.novo())
        its = self._itinerarios_destino(t)[0]
        ativ = self.atividade_pessoa(pessoa)[0]
        with self.lock:
            f["ids"] = sorted(set(f["ids"]) | {b["id"] for b in self.onibus.values()
                                                if b.get("cod_it") in its})
            trilhas = {b: list(self.trilhas[b]) for b in f["ids"] if self.trilhas.get(b)}
            hist = self._atividades.setdefault(pessoa["id"], [])
            if not hist or hist[-1][1] != ativ:
                hist.append((agora, ativ))
                del hist[:-60]
            hist = list(hist)
        est = embarque.estimar(fixes, trilhas, hist)
        if embarque.anotar(f, fixes, trilhas, est, agora):
            self.registrar(f"Filtro (em teste): {pessoa['nome']} teria embarcado no veículo "
                           f"{est['bus']}, chance de {est['embarcou']:.0%}")
        if not r.get("a_bordo"):
            self.outro.conferir(pessoa, r, fixes, trilhas, hist)
        if not r.get("a_bordo") and not r.get("outro"):      # mesmo com o filtro certo: quem começa a viagem são as regras
            feitos = self._pedidos_gps.get(pessoa["id"]) or []
            duvida = r.get("espera_ate", 0) > agora and r.get("passou")
            if embarque.hora_de_conferir(duvida["desde"], feitos, agora) if duvida and "desde" in duvida \
                    else embarque.hora_de_pedir(fixes[-1], trilhas, feitos, agora):
                self._pedir_gps(pessoa, f)

    def _pedir_gps(self, pessoa, f):
        """Pede uma posição nova ao celular, sem nada aparecer nele.

        Não passa por `_notificar`: o servidor do HA não conta esse pedido na cota do dia. Só
        o app do HA entende; em outro serviço de notificação o texto apareceria.
        """
        servico = (pessoa.get("notify") or "").replace("notify.", "")
        if not servico.startswith("mobile_app_") or self.cfg["ajustes"].get("simulacao"):
            return
        agora = time.time()
        with self.lock:
            feitos = self._pedidos_gps.get(pessoa["id"]) or []
            self._pedidos_gps[pessoa["id"]] = [x for x in feitos if agora - x < 3600] + [agora]
        f["pedidos"].append([round(agora, 1), None])
        try:
            codigo = ha.chamar_servico("notify", servico, {"message": "request_location_update"})
            erro = f"HTTP {codigo}" if codigo and codigo >= 400 else ""
        except Exception as e:
            erro = str(e)
        self.registrar(f"Pedi a posição ao celular de {pessoa['nome']}"
                       + (f", mas falhou: {erro}" if erro else ""))

    def marcar_embarque(self, t, pessoa, emb):
        """Passa o trajeto para o modo "a bordo"."""
        chave = str(t.get("id"))
        d = emb["destino"]
        pos = (d["lat"], d["lon"]) if d.get("lat") is not None and d.get("lon") is not None else None
        self.iniciar_rastreio(pessoa["id"], emb["linha"], emb["bus_id"], trajeto_id=t.get("id"),
                              destino=pos, destino_nome=d.get("nome") or "", a_bordo=True)
        with self.lock:
            r = self.rastreios.get(chave)
            if not r or r.get("bordo_ts"):
                return
            fixes = self.fixes.get(pessoa["id"]) or []
            r.pop("outro", None)
            r.update(a_bordo=True, bordo_ts=time.time(), linha=emb["linha"],
                     bus_id=emb["bus_id"], cod_it=emb["cod_it"], destino=pos,
                     destino_nome=d.get("nome") or "",
                     fix_visto=fixes[-1].ts if fixes else 0)
            d = self._diario(r)
            d["embarque"] = [r["bordo_ts"], emb["bus_id"], emb["linha"]]
            if emb["bus_id"] and r.get("ponto"):
                self._anotar_passagem(r, emb["bus_id"], emb["cod_it"], emb["linha"])
        self.registrar(f"{pessoa['nome']} embarcou na linha {emb['linha']} "
                       + (f"(veículo {emb['bus_id']})" if emb["bus_id"]
                          else "(pelo traçado, veículo não identificado)"))
        self._limpar_alerta(pessoa, r)

    def avaliar_trajetos(self):
        """Avisa e acompanha o ônibus de cada trajeto, só no horário dele."""
        ativos = {str(t.get("id")) for t in self.cfg.get("trajetos", []) + self._avulsas() if t.get("ativo", True)}
        for chave in [c for c in list(self.rastreios) if c not in ativos]:
            self.parar_rastreio(chave, "trajeto apagado ou desligado")
        for k in [k for k, ts in list(self.avisos.items()) if time.time() - ts > 6 * 3600]:
            self.avisos.pop(k, None)
        for t in self.cfg.get("trajetos", []):
            chave = str(t.get("id"))
            r = self.rastreios.get(chave)
            if chave not in ativos or (r and (r.get("a_bordo") or r.get("outro"))):
                continue   # a bordo ou em outro transporte: quem cuida é o tick do rastreio
            pessoa = self._pessoa(t.get("pessoa"))
            if not pessoa or not pessoa.get("ativo", True):
                self.parar_rastreio(chave, "pessoa desligada")
                continue
            try:
                self._avaliar(t, pessoa, chave, r)
            except Exception as e:
                log.exception("trajeto %s", chave)
                self.registrar(f"trajeto {chave}: {e}", "error")
        avisos.avaliar(self)

    def _avaliar(self, t, pessoa, chave, r):
        self.atualizar_presenca(t, pessoa)
        sit = self.situacao(t, pessoa)
        if not sit["ativa"] and (not r or not r["bus_id"]):
            # fora do horário não começa nada; o ônibus que já era acompanhado
            # segue até passar, e o embarque ainda pode ser confirmado
            if r and r.get("espera_ate", 0) <= time.time():
                self.parar_rastreio(chave, "saiu do ponto sem embarque confirmado"
                                    if (r.get("no_ponto") or {}).get("saiu")
                                    else "acabou o horário sem embarque confirmado")
            return
        if not r:
            emb = self.detectar_embarque(t, pessoa)
            if emb:
                self.marcar_embarque(t, pessoa, emb)
                return
        elif r.get("espera_ate", 0) > time.time() or self._saiu_no_onibus(pessoa, r):
            return
        info = self.calcular_trajeto(t)
        if not info:
            self.infos.pop(chave, None)
            return
        self.infos[chave] = {"ts": time.time(), "info": info}
        if info.get("chegou"):
            self.parar_rastreio(chave, "já estava no destino")
            self.encerrar_viagem(chave, f"{pessoa['nome']} já está no destino")
            return
        if info["perto_destino"] and not r:
            return            # sem encerrar: a pessoa ainda pode sair e precisar do ônibus
        if info.get("longe"):
            self.parar_rastreio(chave, "longe do ponto")
            return
        novo = self._onibus_novo(t, info, sit, r)
        if not r:
            r = self._comecar_cartao(pessoa, t, info, sit, novo)
            if not r:
                return
        self._anotar_no_ponto(pessoa, r, info.get("ponto"), sit)
        self._escolher_onibus(r, info, novo)
        self._mostrar_espera(pessoa, t, r, info, sit)

    def _onibus_novo(self, t, info, sit, r):
        """Ônibus que vale a pena começar a acompanhar agora, ou None."""
        bus = next((b for b in info["onibus"] if b["id"] == info.get("avisar_id")), None)
        if not bus or not sit["ativa"] or bus["id"] in (r or {}).get("pulados", []):
            return None
        p = (r or {}).get("passou")
        if p and p["bus_id"] == bus["id"] and time.time() - p["ts"] < JA_PASSOU_S:
            return None       # já esteve no ponto; a cidade pode estar repetindo a posição dele
        if info["tipo_horario"] == "chegar" and info["alvo_min"] - bus["chega_min"] > \
                float(self.cfg["ajustes"].get("janela_saida_min", 30)):
            return None       # chegaria cedo demais; um próximo deve servir melhor
        if r and r["alertas"] and sit["local"] == "dentro":
            return None       # já avisou e a pessoa não saiu: espera ela sair
        return bus

    def _avisar_saida(self):
        return float(self.cfg["ajustes"].get("avisar_saida_min", 5) or 0)

    @staticmethod
    def _sair_min(info, bus):
        """Minutos até sair para este ônibus, nunca antes de a pessoa ficar livre."""
        livre = max(info["alvo_min"] or 0, 0) if info["tipo_horario"] == "liberado" else 0
        return max(bus["sair_min"], livre)

    def _comecar_cartao(self, pessoa, t, info, sit, bus):
        """Abre o cartão da viagem se for a hora. Devolve o rastreio ou None."""
        if info["tipo_horario"] == "liberado":
            # antes da hora de ficar livre, só abre para dizer "saia em X min"
            if not sit["livre"] and (not bus or self._sair_min(info, bus) > self._avisar_saida()):
                return None
        elif not bus or (bus["sair_min"] > SAIR_ANTES_MIN and bus["dist_m"] >
                         float(self.cfg["ajustes"].get("limiar_aviso_m", 2500))):
            return None       # ainda está longe: não precisa acompanhar
        n = (str(t["id"]), sit["dt"].isoformat())
        if self._inicios.get(n, 0) >= CARTOES_POR_HORARIO:
            return None
        self._inicios[n] = self._inicios.get(n, 0) + 1
        while len(self._inicios) > 200:
            self._inicios.pop(next(iter(self._inicios)))
        d = info.get("destino") or {}
        pos = (d["lat"], d["lon"]) if d.get("lat") is not None and d.get("lon") is not None \
            else None
        self.iniciar_rastreio(pessoa["id"], info["linha"], None, trajeto_id=t["id"],
                              destino=pos, destino_nome=d.get("nome") or "")
        return self.rastreios.get(str(t["id"]))

    def _escolher_onibus(self, r, info, novo):
        """Mantém o ônibus acompanhado ou troca, se ele não serve mais."""
        atual = next((b for b in info["onibus"] if b["id"] == r["bus_id"]), None)
        if r["bus_id"] and not atual:
            return            # sumiu ou acabou de passar: o tick resolve
        if atual:
            self._acompanhar_ponto(r, atual["ponto"])
            # a posição da pessoa pode estar atrasada: só desiste com folga e
            # em duas leituras seguidas
            if novo and novo["id"] != atual["id"] and info.get("destino") \
                    and r.get("fase") in (None, "esperando") \
                    and atual["chega_min"] - novo["chega_min"] >= 5:
                self.registrar(f"A {novo['linha']} (veículo {novo['id']}) deve chegar antes; "
                               f"troquei a {atual['linha']}")
                self._usar_onibus(r, novo)
                return
            falta = r["ponto"]["tempo_min"] - atual["eta_min"]
            perdeu = falta > 3 and r["ponto"]["dist_m"] > NO_PONTO_M
            r["perdeu_n"] = r.get("perdeu_n", 0) + 1 if perdeu else 0
            if r["perdeu_n"] < 2:
                return
            self.registrar(f"Não dá mais tempo para o veículo {atual['id']} "
                           f"(linha {atual['linha']})")
            self._largar_onibus(r, pular=True)
            if novo and novo["id"] == atual["id"]:
                return
        if novo:
            self._usar_onibus(r, novo)

    def _usar_onibus(self, r, novo):
        with self.lock:
            r.update(bus_id=novo["id"], linha=novo["linha"], ponto=novo["ponto"],
                     bus_ts=time.time(), d0=novo["dist_m"], perdeu_n=0, sair=False,
                     avisou_chegou=False)
            r.pop("perdido", None)
        self.registrar(f"Acompanhando linha {novo['linha']} (veículo {novo['id']}): "
                       f"~{novo['eta_min']:.0f} min até {novo['ponto']['nome']}, "
                       f"previsão por {novo.get('fonte') or '?'}")

    def _acompanhar_ponto(self, r, novo):
        """O ponto do cartão é sempre o do mapa: quem decide trocar é `calcular_trajeto`."""
        velho = r["ponto"]
        if (velho["lat"], velho["lon"]) != (novo["lat"], novo["lon"]):
            self.registrar(f"Ponto mudou para {novo['nome']} ({_fmt_dist(novo['dist_m'])})")
            r.update(avisou_chegou=False, perdeu_n=0)
        r["ponto"] = novo

    def _largar_onibus(self, r, pular=False):
        with self.lock:
            if pular and r["bus_id"]:
                r["pulados"].append(r["bus_id"])
            r.update(bus_id=None, perdeu_n=0, sair=False)

    def _mostrar_espera(self, pessoa, t, r, info, sit):
        """Atualiza o cartão antes do embarque e manda o "saia agora"."""
        agora = time.time()
        bus = next((b for b in info["onibus"] if b["id"] == r["bus_id"]), None)
        if not bus:
            if r["bus_id"]:
                return
            if r["alertas"] and sit["local"] == "dentro":
                self._cartao(pessoa, r, "aguardando",
                             "Quando você sair, mostro o próximo ônibus.")
                return
            livre = agora + 60 * max(sit["alvo_min"] or 0, 0)
            prox = self.proxima_saida(t, info["ponto"], livre) if info.get("destino") else None
            perdido = r.get("perdido")
            if prox:
                txt = (f"Nenhum ônibus vindo agora. A {prox['linha']} costuma sair do terminal "
                       f"~{self._hhmm(prox['saida_ts'])} e passa ~{self._hhmm(prox['passa_ts'])}. "
                       f"Saia às {self._hhmm(max(prox['sair_ts'], agora))}.")
                self._cartao(pessoa, r, "procurando", txt, ref=prox["passa_ts"])
            elif perdido:
                self._cartao(pessoa, r, "procurando",
                             f"A {perdido['linha']} está sem sinal desde "
                             f"{self._hhmm(perdido['desde'])} e já pode ter passado. "
                             "Aviso quando aparecer outro.")
            else:
                self._cartao(pessoa, r, "procurando",
                             "Nenhum ônibus vindo agora. Aviso quando aparecer.")
            return

        ponto, eta = r["ponto"], bus["eta_min"]
        margem = float(self.cfg["ajustes"].get("margem_embarque_min", 2))
        pe, risco = ponto["tempo_min"], self._risco(ponto["tempo_min"], eta, margem)
        sair_min = eta - pe - margem
        desde = bus.get("sem_sinal")
        atraso = bus["atraso_min"] if desde else 0
        passa_ts = agora + (eta - atraso) * 60
        passa = f"{bus['linha']} passa ~{self._hhmm(passa_ts)}{{em}}" if not desde else \
            (f"{bus['linha']} sem sinal novo desde {self._hhmm(desde)}, "
             f"{'devia ter passado' if atraso >= 1 else 'deve passar'} "
             f"~{self._hhmm(passa_ts)}{{em}}")
        with self.lock:
            d = self._diario(r)
            diario.previsao(diario.onibus(d, bus["id"], bus["linha"], ponto["nome"]),
                            passa_ts, bus.get("fonte"))
            diario.sinal(d, desde)
        livre = max(info["alvo_min"] or 0, 0) if info["tipo_horario"] == "liberado" else 0
        sair_min = max(sair_min, livre)
        r["sair"] = sair_min <= (SAIR_VOLTA_MIN if r.get("sair") else SAIR_JA_MIN) and not livre
        ref, compara = passa_ts, avisos.comparar(info, bus, self._hhmm)
        som = r.get("fase") in (None, "procurando", "aguardando")
        k, alertar = (r["chave"], bus["id"], "saida"), False
        k_antes = (r["chave"], bus["id"], "preparar")
        if r.get("fase") == "chegando" and ponto["dist_m"] <= NO_PONTO_M:
            return                # já tocou; o próximo passo é passar no ponto
        if ponto["dist_m"] <= NO_PONTO_M:
            fase, txt = "ponto", f"Você está no ponto. {passa}."
        elif risco == "perdeu":
            fase, txt = "correr", f"{passa} e o ponto está a {pe:.0f} min a pé. Corra!"
        elif sit["local"] == "saiu":
            fase = "indo"
            txt = f"{passa}, {ponto['nome']} a {pe:.0f} min a pé. " + \
                  ("Dá tempo." if risco == "ok" else "Corra!")
        elif r["sair"]:
            fase, txt = "sair", f"Saia agora. {passa}, {pe:.0f} min a pé até {ponto['nome']}."
            espera = float(self.cfg["ajustes"].get("cooldown_min", 45)) * 60
            alertar = (sair_min <= SAIR_JA_MIN and r["alertas"] < ALERTAS_POR_HORARIO
                       and agora - self.avisos.get(k, 0) >= espera)
            # o "saia em X min" acabou de tocar: este só troca o texto
            som = alertar and agora - self.avisos.get(k_antes, 0) > 60
        elif sair_min <= self._avisar_saida():
            fase, ref = "preparar", agora + sair_min * 60
            sai = f"Saia às {self._hhmm(ref)}{{em}} para pegar a {bus['linha']}"
            txt = (f"{sai}. {passa.replace('{em}', '')}" if desde else
                   f"{sai}, que passa ~{self._hhmm(passa_ts)}") + \
                f". São {pe:.0f} min a pé até {ponto['nome']}."
            som = k_antes not in self.avisos and k not in self.avisos
        else:
            fase = "esperando"
            txt = (f"{passa}. Saia às {self._hhmm(agora + sair_min * 60)}, "
                   f"{pe:.0f} min a pé até {ponto['nome']}.")
        if compara and fase in ("esperando", "preparar", "sair"):
            txt += f" {compara}"
        ok = self._cartao(pessoa, r, fase, txt, ref=ref, som=som, cor=_cor_risco(risco),
                          sinal=(2 if atraso >= 1 else 1) if desde else 0)
        if fase == "preparar" and ok:
            self.avisos.setdefault(k_antes, agora)
        if alertar and ok is not None:
            self.avisos[k] = agora
            r["alertas"] += 1
            self.registrar(f"Saída sugerida a {pessoa['nome']}: {r.get('texto')}")

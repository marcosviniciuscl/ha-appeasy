"""O acompanhamento da viagem: segue o ônibus escolhido, a pessoa a bordo e a descida.

Uma parte de `Motor` (ver `engine.py`): `self` é o motor inteiro.
"""

import copy
import time
from datetime import datetime

from app.base import geo, siumobile as api
from app.memoria import calcadas, desvios, tempos, voltas
from app.motor.comum import (
    BORDO_MAX_MIN, CHEGADA_M, ESPERA_EMBARQUE_S, NO_PONTO_M, PASSOU_M, PERGUNTAR_S, PERGUNTAS_COM_SOM,
    RASTREIO_MAX_MIN, SEM_SINAL_FOLGA_MIN, SUMIDO_S, VEL_MEDIA_KMH, VOLTAR_S, _fmt_dist, log)
from app.viagem import avisos, diario, embarque, provisorio, viagem


class ABordo:
    # -------------------------------------------------------------- rastreio
    def iniciar_rastreio(self, pessoa_id, sigla, bus_id, trajeto_id, destino=None,
                         destino_nome="", a_bordo=False):
        """Começa a viagem de um trajeto. Sem `bus_id`, ainda procura o ônibus."""
        pessoa = self._pessoa(pessoa_id)
        chave = str(trajeto_id)
        with self.lock:
            if not pessoa or chave in self.rastreios:
                return
            self.rastreios[chave] = {
                "chave": chave,
                "pessoa_id": pessoa_id,
                "trajeto_id": trajeto_id,
                "linha": sigla,
                "bus_id": str(bus_id) if bus_id else None,
                "inicio": time.time(),
                "bus_ts": time.time(),
                "ultimo_push": 0.0,
                "d0": 0,
                "ponto": None,
                "destino": destino,
                "destino_nome": destino_nome,
                "a_bordo": bool(a_bordo),
                "alertas": 0,        # "saia agora" já enviados
                "pulados": [],       # ônibus que não serviram neste horário
                "diario": diario.nova(pessoa["nome"], trajeto_id, destino_nome),
            }
        self.registrar(f"Viagem iniciada: {pessoa['nome']} → {destino_nome or 'sem destino'}")

    def _diario(self, r):
        """Diário da viagem (as iniciadas numa versão antiga não tinham)."""
        if "diario" not in r:
            nome = (self._pessoa(r.get("pessoa_id")) or {}).get("nome", "")
            r["diario"] = diario.nova(nome, r.get("trajeto_id"), r.get("destino_nome"))
        return r["diario"]

    def _anotar_passagem(self, r, bus_id, cod_it, linha):
        """Guarda no diário a hora em que o ônibus passou de verdade no ponto."""
        try:
            rota = api.rota_do_itinerario(cod_it)
        except Exception:
            rota = None
        with self.lock:
            trilha = list(self.trilhas.get(bus_id) or [])
            b = diario.onibus(self._diario(r), bus_id, linha, r["ponto"]["nome"])
        if rota and trilha and not b["passou"]:
            s_p = rota.projetar((r["ponto"]["lat"], r["ponto"]["lon"]))[0]
            b["passou"] = diario.passagem(trilha, rota, s_p)

    def parar_rastreio(self, chave, motivo="encerrada", manter_cartao=False):
        """Encerra o rastreio e tira o cartão e o alerta do celular, sem avisar.

        O aviso para descer fica na tela. A viagem vai para o diário com o `motivo`.
        """
        with self.lock:
            r = self.rastreios.pop(str(chave), None)
        if not r:
            return False
        self.no_onibus.terminou(r)
        pessoa = self._pessoa(r.get("pessoa_id"))
        self.outro.terminou(pessoa, r)
        if pessoa:
            self._limpar_alerta(pessoa, r)
            if r.get("fase") and not manter_cartao:
                self.limpar(pessoa, f"onibus_viagem_{r['chave']}")
        diario.fechar(self._diario(r), motivo)
        if r.get("filtro"):
            embarque.fechar(r["filtro"], r, motivo)
        self.registrar(f"Rastreio encerrado: {chave} (linha {r['linha']}), {motivo}")
        return True

    def parar_pelo_usuario(self, chave):
        """Botão "Parar": encerra e não recomeça neste horário."""
        r = self.rastreios.get(str(chave))
        ok = self.parar_rastreio(chave, "parada por você")
        self.encerrar_viagem((r or {}).get("trajeto_id") or chave, "parado por você")
        return ok

    def tick_rastreios(self):
        """Atualiza os rastreios: espera, a bordo e destino."""
        if self._limpezas:
            self._refazer_limpezas()
        for chave, v in list(self.desfazer.items()):
            if time.time() > v["ate"]:
                self.confirmar_descida(chave)
        with self.lock:
            ativos = list(self.rastreios.values())
        for r in ativos:
            try:
                self._tick(r)
            except Exception as e:
                log.exception("rastreio %s", r.get("chave"))
                self.registrar(f"rastreio {r.get('chave')}: {e}", "error")

    def _tick(self, r):
        chave = r["chave"]
        pessoa = self._pessoa(r["pessoa_id"])
        t = self._trajeto(r.get("trajeto_id"))
        if not pessoa or not t:
            self.parar_rastreio(chave, "trajeto ou pessoa apagados")
            return
        try:
            self._filtro_em_paralelo(t, pessoa, r)
        except Exception as e:        # em teste: não pode atrapalhar a viagem
            if not r.get("filtro_erro"):
                r["filtro_erro"] = True
                log.exception("filtro de embarque")
                self.registrar(f"filtro de embarque: {e}", "error")
        if r.get("a_bordo"):
            self._tick_a_bordo(pessoa, r)
            return
        emb = self.detectar_embarque(t, pessoa)
        if emb:
            self.marcar_embarque(t, pessoa, emb)
            self._tick_a_bordo(pessoa, r)
            return
        if r.get("outro"):
            self.outro.tick(pessoa, t, r)
            return
        if r.get("ponto") and not r.get("passou"):
            with self.lock:
                saiu = (self._presenca.get(chave) or {}).get("saiu_ts") or 0
                diario.no_ponto(self._diario(r), r["ponto"]["nome"], avisos.chegou_ao_ponto(
                    self.fixes.get(pessoa["id"]) or [], r["ponto"], NO_PONTO_M, saiu))
        if not r["bus_id"]:
            p = r.get("passou")
            if p and r.get("espera_ate", 0) > time.time() and self._nao_embarcou(pessoa, r):
                return
            if p and r.get("espera_ate", 0) > time.time() and \
                    time.time() - p.get("desde", p["ts"] + 60) >= PERGUNTAR_S and \
                    (r.get("fase") == "pergunta" or r.get("perguntas", 0) < PERGUNTAS_COM_SOM):
                if r.get("fase") != "pergunta":
                    r["perguntas"] = r.get("perguntas", 0) + 1
                self._perguntar_embarque(pessoa, r, som=True)
            return            # procurando: quem escolhe o ônibus é avaliar_trajetos
        if time.time() - r["bus_ts"] > RASTREIO_MAX_MIN * 60:
            self.registrar(f"Veículo {r['bus_id']} demorou demais ({RASTREIO_MAX_MIN} min)")
            self._largar_onibus(r, pular=True)
            return
        with self.lock:
            bus = dict(self.onibus.get(r["bus_id"]) or {}) or None
        if not bus:
            if time.time() - self._retomado_ts < SUMIDO_S:
                return        # acabou de reiniciar: espera o ônibus voltar ao mapa
            self.registrar(f"Veículo {r['bus_id']} saiu do mapa")
            self._largar_onibus(r)
            return
        try:
            rota = api.rota_do_itinerario(bus["cod_it"])
        except Exception:
            rota = None
        if not rota or bus.get("s") is None:
            return
        ponto = r["ponto"]
        s_p = desvios.onde_para(voltas.chave(bus["linha"], bus["cod_it"]), rota, (ponto["lat"], ponto["lon"]))
        if bus.get("acesso") and bus["s"] > s_p + PASSOU_M:
            self.registrar(f"Veículo {bus['id']} entra na rota depois do ponto")
            self._largar_onibus(r)
            return
        if self._saiu_no_onibus(pessoa, r):
            return
        falta = self._falta_m(bus, s_p)
        pos = self.posicao(pessoa.get("entidade"))
        perto = not pos or geo.haversine(pos, (ponto["lat"], ponto["lon"])) <= 300
        fixes = self.fixes.get(pessoa["id"]) or []
        if falta <= -PASSOU_M:
            # passou do ponto. Se a pessoa estava lá, deve ter embarcado: segura
            # o próximo aviso até o GPS do celular confirmar
            if perto:
                self._embarque_provisorio(pessoa, r, bus, time.time() - 60)
            else:
                self._anotar_passagem(r, bus["id"], bus["cod_it"], bus["linha"])
                self._largar_onibus(r)
        elif abs(falta) <= PASSOU_M and bus["s"] >= tempos.TERMINAL_M and fixes \
                and provisorio.no_ponto(fixes[-1], (ponto["lat"], ponto["lon"])):
            # chegou ao ponto com a pessoa lá: não espera a cidade mostrar que ele já saiu
            self._embarque_provisorio(pessoa, r, bus, time.time())
        elif falta <= CHEGADA_M and perto and not r.get("avisou_chegou"):
            ok = self._cartao(pessoa, r, "chegando", f"A {bus['linha']} está chegando ao "
                              f"ponto, a {_fmt_dist(max(falta, 0))}.", som=True)
            r["avisou_chegou"] = ok is not None
        elif self._sem_sinal(bus) and \
                self._eta(bus, s_p, ponto.get("cod"))[0] < -SEM_SINAL_FOLGA_MIN:
            self.registrar(f"Veículo {bus['id']} sem sinal desde "
                           f"{self._hhmm(bus['pos_ts'])} e já devia ter passado")
            r["perdido"] = {"linha": bus["linha"], "desde": bus["pos_ts"]}
            self._largar_onibus(r)

    def _embarque_provisorio(self, pessoa, r, bus, ts):
        """O ônibus chegou ao ponto com a pessoa nele: assume que ela subiu, até confirmar ou desfazer.

        `ts`: desde quando uma posição do celular já pode ser de dentro do ônibus.
        """
        ponto, agora = r["ponto"], time.time()
        som = not r.get("avisou_chegou") and agora - ts < 5       # o "está chegando" não chegou a tocar
        self._anotar_passagem(r, bus["id"], bus["cod_it"], bus["linha"])
        self._largar_onibus(r)
        with self.lock:
            r["espera_ate"] = agora + ESPERA_EMBARQUE_S
            r["passou"] = {"bus_id": bus["id"], "ts": ts, "desde": agora,
                           "lat": ponto["lat"], "lon": ponto["lon"],
                           "linha": bus["linha"], "cod_it": bus["cod_it"]}
        self.registrar(f"A {bus['linha']} (veículo {bus['id']}) chegou ao ponto de {pessoa['nome']}: "
                       "embarque provisório")
        self._perguntar_embarque(pessoa, r, som=som, assumido=True)

    def _saiu_no_onibus(self, pessoa, r):
        """A pessoa deixou o ponto em ritmo de veículo com o ônibus quase nele? Começa o provisório.

        A posição da cidade atrasa: o celular pode mostrar a saída antes do ônibus.
        """
        ponto = r.get("ponto")
        if not r.get("bus_id") or not ponto or r.get("a_bordo") or r.get("outro"):
            return False
        fixes, pos = self.atualizar_gps(pessoa), (ponto["lat"], ponto["lon"])
        with self.lock:
            bus = dict(self.onibus.get(r["bus_id"]) or {})
        if not fixes or provisorio.no_ponto(fixes[-1], pos) or bus.get("s") is None:
            return False
        try:
            rota = api.rota_do_itinerario(bus["cod_it"])
        except Exception:
            rota = None
        if not rota or not provisorio.saiu_em_veiculo(
                fixes, pos, rota, time.time(), self._repetida.get(pessoa["id"])):
            return False
        s_p = desvios.onde_para(voltas.chave(bus["linha"], bus["cod_it"]), rota, pos)
        if self._falta_m(bus, s_p) > PASSOU_M and \
                self._eta(bus, s_p, ponto.get("cod"))[0] > provisorio.SAIU_MIN_ONIBUS:
            return False
        # a posição que mostrou a saída já é de dentro do ônibus
        self._embarque_provisorio(pessoa, r, bus, fixes[-1].ts - 1)
        return True

    def _nao_embarcou(self, pessoa, r):
        """Desfaz o provisório se o GPS provar que ela não está no ônibus."""
        p, f = r["passou"], r.get("filtro") or {}
        with self.lock:
            trilha = list(self.trilhas.get(p["bus_id"]) or [])
        # a mesma posição só vale como nova se for a resposta a um pedido
        _, idade = self.posicao_com_idade(pessoa.get("entidade"))
        lida = None if idade is None else time.time() - idade
        pedido = (f.get("pedidos") or [[None]])[-1][0]
        motivo = provisorio.nao_embarcou(self.fixes.get(pessoa["id"]) or [], trilha, p,
                                         lida if lida and pedido and lida >= pedido - 2 else None)
        if not motivo:
            return False
        self.registrar(f"{pessoa['nome']} {motivo}: não pegou a {p['linha']}; procurando o próximo")
        with self.lock:
            r["pulados"].append(p["bus_id"])
            r.update(espera_ate=0, passou=None)
        return True

    def _perguntar_embarque(self, pessoa, r, som=False, assumido=False):
        """"Você pegou?" no cartão. Responder é opcional: o GPS continua valendo."""
        k, linha = r["chave"], r["passou"]["linha"]
        self._cartao(pessoa, r, "passou" if assumido else "pergunta",
                     f"A {linha} chegou ao ponto. Você deve estar nela, confirmando pelo GPS." if assumido else
                     f"A {linha} passou no ponto. Você pegou? Toque para responder.", som=som,
                     acoes=[(f"PEGUEI|{k}", "Peguei"), (f"NAOPEGUEI|{k}", "Não peguei")])

    def responder_embarque(self, chave, pegou):
        """Resposta da pessoa à pergunta do cartão."""
        r = self.rastreios.get(str(chave))
        p = (r or {}).get("passou")
        if not p or r.get("a_bordo") or r["bus_id"]:
            return            # resposta atrasada: a viagem já seguiu
        r.setdefault("filtro", embarque.novo())["respostas"].append(
            [round(time.time()), bool(pegou), p["bus_id"]])
        pessoa, t = self._pessoa(r["pessoa_id"]), self._trajeto(r["trajeto_id"])
        if not pessoa or not t:
            return
        if pegou:
            self.registrar(f"{pessoa['nome']} confirmou que pegou a {p['linha']}")
            self.marcar_embarque(t, pessoa, {
                "linha": p["linha"], "bus_id": p["bus_id"], "cod_it": p["cod_it"],
                "destino": self._itinerarios_destino(t)[1]})
        else:
            self.registrar(f"{pessoa['nome']} não pegou a {p['linha']}; procurando o próximo")
            with self.lock:
                r["pulados"].append(p["bus_id"])
                r.update(espera_ate=0, passou=None)

    def responder_desceu(self, chave, no_celular=False):
        """Botão "Já desci": encerra a viagem ou, se ela já acabou, anota a hora real.

        A viagem fica guardada por `VOLTAR_S`, para quem tocou sem querer. A notificação
        não tem como perguntar antes: com `no_celular`, o cartão dela vira o de voltar.
        """
        r = self.rastreios.get(str(chave))
        if not r:
            diario.desceu(chave)
            return
        chave, tid, agora = str(chave), str(r["trajeto_id"]), time.time()
        self._diario(r)
        copia, antes = copy.deepcopy(r), set(self.encerradas.get(tid, {}))
        r["diario"]["desceu"] = agora
        ate = agora + VOLTAR_S
        pessoa = self._pessoa(r.get("pessoa_id"))
        no_celular = bool(no_celular and pessoa and r.get("a_bordo") and self._notificar(
            pessoa, f"Viagem da {r['linha']} encerrada",
            f"Tocou sem querer? Dá para voltar até {self._hhmm(ate)}.",
            {"tag": f"onibus_viagem_{chave}", "group": f"onibus_{chave}", "channel": "Bus Tracker",
             "alert_once": True, "timeout": VOLTAR_S, "notification_icon": "mdi:bus",
             "push": {"interruption-level": "passive", "sound": "none"},
             "actions": [{"action": f"VOLTAR|{chave}", "title": "Voltar à viagem"}]},
            essencial=True))
        self.parar_rastreio(chave, "você avisou que desceu", manter_cartao=no_celular)
        self.encerrar_viagem(tid, "você avisou que desceu")
        if copia.get("a_bordo"):
            novas = [dt.isoformat() for dt in self.encerradas.get(tid, {}) if dt not in antes]
            with self.lock:
                self.desfazer[chave] = {"r": copia, "ts": agora, "ate": ate, "horarios": novas,
                                        "no_celular": no_celular}

    def confirmar_descida(self, chave):
        """Desceu mesmo, ou passou o tempo de voltar: esquece a viagem guardada."""
        with self.lock:
            v = self.desfazer.pop(str(chave), None)
        pessoa = v and self._pessoa(v["r"].get("pessoa_id"))
        if pessoa and v["no_celular"] and str(chave) not in self.rastreios:
            self.limpar(pessoa, f"onibus_viagem_{chave}")

    def voltar_viagem(self, chave):
        """Botão "Voltar à viagem": continua a bordo, como se o "Já desci" não existisse."""
        chave = str(chave)
        v = self.desfazer.get(chave)
        if not v or time.time() > v["ate"] or chave in self.rastreios \
                or not self._trajeto(v["r"]["trajeto_id"]):
            self.registrar(f"Não dá mais para voltar à viagem {chave}")
            return False
        r = v["r"]
        r.pop("alerta", None)                   # já saiu do celular
        r.update(fase="voltou", fora=0)         # refaz o cartão na próxima volta, sem som
        diario.reabrir(r["diario"])
        embarque.reabrir(r)
        feitas = self.encerradas.get(str(r["trajeto_id"]), {})
        for h in v["horarios"]:
            feitas.pop(datetime.fromisoformat(h), None)
        with self.lock:
            self.desfazer.pop(chave, None)
            self.rastreios[chave] = r
        self.registrar(f"Viagem retomada por você: linha {r['linha']}, a bordo")
        return True

    def _tick_a_bordo(self, pessoa, r):
        """Dentro do ônibus: mostra quanto falta e avisa a hora de descer.

        A chegada vale pela posição da pessoa ou pela do ônibus em que ela está,
        o que vier primeiro: o GPS do celular pode levar minutos para atualizar.
        """
        chave = r["chave"]
        agora = time.time()
        aj = self.cfg["ajustes"]
        if agora - r["bordo_ts"] > BORDO_MAX_MIN * 60:
            self.encerrar_viagem(r["trajeto_id"], "viagem longa demais")
            self.parar_rastreio(chave, "viagem longa demais")
            return
        fixes = self.atualizar_gps(pessoa)
        with self.lock:
            bus = dict(self.onibus.get(r["bus_id"]) or {}) or None
            trilha = list(self.trilhas.get(r["bus_id"]) or [])
        try:
            rota = api.rota_do_itinerario(r["cod_it"])
        except Exception:
            rota = None
        if bus and bus.get("cod_it") != r["cod_it"]:
            bus = None      # já virou outra viagem; segue pela posição da pessoa
        dest = r.get("destino")
        s_dest = rota.projetar(dest)[0] if rota and dest else None
        raio = float(aj.get("raio_chegada_destino_m", 200) or 0)
        vel_min = float(aj.get("velocidade_min_kmh", 12))

        # a cidade às vezes repete a mesma posição por muitos minutos: aí quem
        # vale é o celular, até o ônibus voltar a se mexer no mapa
        desde = viagem.parado_desde(trilha)
        if r.get("sem_sinal") is not None and r["sem_sinal"] != desde:
            r["sem_sinal"] = None
        if fixes and r.get("sem_sinal") is None and viagem.onibus_sem_sinal(trilha, fixes[-1], rota):
            r["sem_sinal"] = desde
            r["fora"] = 0
            self.registrar(f"Ônibus {r['bus_id']} sem sinal novo; seguindo pelo celular de "
                           f"{pessoa['nome']}")
        sem_sinal = r.get("sem_sinal") is not None
        diario.sinal(self._diario(r), r.get("sem_sinal"))
        if sem_sinal:
            bus = None

        s = bus.get("s") if bus else None
        vel = max((bus or {}).get("vel_kmh") or 0.0, vel_min)
        off, idade_min = None, 0.0
        if s is None and rota and fixes:
            s, off = rota.projetar((fixes[-1].lat, fixes[-1].lon))
            idade_min = max(0.0, agora - fixes[-1].ts) / 60
            if off > 500:
                s = None
        s_ts = agora
        if bus and s is not None and rota and fixes:
            # o ônibus chega a cada 30 s, mas repete posição: vale quem está mais à frente
            s_cel = viagem.posicao_mais_nova(s, bus.get("pos_ts") or agora,
                                             (bus["lat"], bus["lon"]), fixes[-1], rota)
            if s_cel is not None:
                s, s_ts = s_cel, fixes[-1].ts
                idade_min = max(0.0, agora - s_ts) / 60
        elif idade_min:
            s_ts = fixes[-1].ts
        restante = max(0.0, s_dest - s) if s is not None and s_dest is not None else None
        if s is not None:
            r["s_bordo"] = s      # onde a pessoa está na rota, para a tela
            if r.get("bordo_s") is None:
                r["bordo_s"], r["bordo_s_ts"] = s, s_ts
        r["bordo_pos"] = self._pos_a_bordo(bus, rota, s, fixes) or r.get("bordo_pos")

        if dest and raio > 0:
            if "dest_0" not in r:
                r["dest_0"] = geo.haversine((fixes[-1].lat, fixes[-1].lon), dest) if fixes else 1e9
            na_viagem = [f for f in fixes if f.ts >= r["fix_visto"]]
            chegou = r["dest_0"] > raio * 1.5 and viagem.passou_perto(na_viagem, dest, raio)
            # pelo ônibus: conta o que ele anda até a próxima leitura da API
            folga = raio + vel / 3.6 * float(aj.get("intervalo_segundos", 30))
            if not chegou and bus and restante is not None and restante <= folga:
                chegou = True
            # sem ônibus no mapa e com o GPS espaçado: já apareceu depois do ponto
            if (not chegou and r.get("avisou_preparar") and not bus and restante == 0
                    and geo.haversine((fixes[-1].lat, fixes[-1].lon), dest) <= 1000):
                chegou = True
            if chegou or r.get("chegou"):
                r["chegou"] = True
                if self.push_destino(pessoa, r) is None:
                    return        # HA fora do ar: insiste, este aviso não pode se perder
                self.registrar(f"{pessoa['nome']} chegou a {r.get('destino_nome') or 'seu destino'}")
                self.encerrar_viagem(r["trajeto_id"], "viagem concluída")
                self.parar_rastreio(chave, "chegou ao destino")
                return

        # desceu antes? precisa de duas posições novas seguidas longe do ônibus
        if trilha and fixes and fixes[-1].ts > r.get("fix_conferido", r["fix_visto"]):
            r["fix_conferido"] = fixes[-1].ts
            d = off if sem_sinal else viagem.dist_ao_rastro(trilha, fixes[-1])
            if d is not None:
                r["fora"] = r.get("fora", 0) + 1 if d > 500 else 0
        if r.get("fora", 0) >= 2:
            self.registrar(f"{pessoa['nome']} saiu do ônibus antes do destino")
            self.encerrar_viagem(r["trajeto_id"], "viagem interrompida")
            self.parar_rastreio(chave, "desceu antes do destino")
            return

        desci = [(f"DESCI|{chave}", "Já desci")]
        if restante is None:
            self._cartao(pessoa, r, "bordo", f"A bordo da {r['linha']}. Aviso quando for descer.",
                         cor="#22c55e", acoes=desci)
            return
        # tempo aprendido (ou média de ônibus urbano) corrigido pelo ritmo real desta
        # viagem, que conta as paradas; a velocidade do momento enganava
        base = {"linha": r["linha"], "cod_it": r["cod_it"]}
        # num desvio confirmado: o que já andou dele não é atraso, e o que falta entra na conta
        d = (bus or {}).get("desvio")
        d = d if d and d["resto"] is not None and s <= d["b"] <= s_dest else None
        feito = d["a"] if d else s
        no_desvio = d["seg"] - d["resto"] if d else 0
        ritmo = viagem.fator_ritmo(s_ts - r["bordo_s_ts"] - no_desvio, 60 * self._minutos(
            base, r["bordo_s"], max(min(s, feito), r["bordo_s"]), VEL_MEDIA_KMH))
        base["desvio"] = d
        # pelo celular: desconta o tempo desde a última posição dele
        eta = max(0.0, self._minutos_do_onibus(base, s, s + restante, VEL_MEDIA_KMH) * ritmo - idade_min)
        r["chega_ts"] = agora + eta * 60
        self._diario(r).setdefault("chegada_prevista", r["chega_ts"])
        falta_avisar = avisos.contato(self, self._trajeto(r["trajeto_id"]), r)
        if falta_avisar:
            desci.append((f"AVISAR|{chave}", f"Avisar {falta_avisar}"))
        antes = float(aj.get("aviso_descer_min", 3) or 0)
        if not bus:
            antes = max(antes, 2)     # o próximo GPS do celular pode chegar só depois do ponto
        if antes and eta <= antes and not r.get("avisou_preparar"):
            nome = r.get("destino_nome") or "seu destino"
            msg = (f"Falta ~{max(1, round(eta))} min para {nome}." if bus else
                   f"{nome[:1].upper() + nome[1:]} deve estar perto. "
                   "O ônibus está sem sinal, então confira pela janela.")
            if self._alerta(pessoa, chave, "🔔 Prepare-se para descer", msg,
                            "mdi:bell-ring", "#f59e0b",
                            {"action": f"DESCI|{chave}", "title": "Já desci"}, r=r,
                            essencial=True):
                r["avisou_preparar"] = True
        self._cartao(pessoa, r, "bordo",
                     f"A bordo da {r['linha']}. Desça ~{self._hhmm(agora + eta * 60)}{{em}} em "
                     f"{self._curto(r.get('destino_nome'))}."
                     + (f" Quer avisar {falta_avisar}? Toque aqui." if falta_avisar else ""),
                     ref=agora + eta * 60, cor="#22c55e", acoes=desci)

    def _pos_a_bordo(self, bus, rota, s, fixes):
        """Onde desenhar o ônibus com a pessoa dentro: a posição mais avançada dos dois.

        `s` já é a escolhida em `_tick_a_bordo`; `bus` é None quando ele está sem sinal ou
        fora do mapa, e aí só o celular diz onde a pessoa está."""
        if bus and (s is None or s == bus.get("s")):
            return {"lat": bus["lat"], "lon": bus["lon"], "rumo": bus.get("rumo_mapa"),
                    "fonte": "onibus", "ts": bus.get("pos_ts"), "so_celular": False}
        if not fixes:
            return None
        f = fixes[-1]
        lat, lon = f.lat, f.lon
        # o GPS erra alguns metros para o lado; no traçado, o ônibus fica na rua
        if rota and s is not None and rota.projetar((lat, lon))[1] <= 120:
            lat, lon = rota.ponto_em(s)
        return {"lat": lat, "lon": lon, "rumo": rota.rumo_em(s) if rota and s is not None else None,
                "fonte": "celular", "ts": f.ts, "so_celular": not bus or self._sem_sinal(bus) is not None}

    def _paradas_a_bordo(self, r):
        """Paradas que faltam até descer: {"faltam": n, "proximas": [{nome, eta_min}]}."""
        if not r.get("a_bordo") or r.get("s_bordo") is None or not r.get("destino") or not r.get("chega_ts"):
            return {}
        try:
            rota = api.rota_do_itinerario(r["cod_it"])
            paradas = calcadas.paradas(self, r["linha"], r["cod_it"], rota)
        except Exception:
            return {}
        if not rota:
            return {}
        s, fim = r["s_bordo"], rota.projetar(r["destino"])[0]
        faltam = sorted((p["s"], p["nome"]) for p in paradas if "s" in p and s + 40 < p["s"] <= fim + 60)
        # as horas seguem a de chegada, que já tem o ritmo desta viagem
        base = {"linha": r["linha"], "cod_it": r["cod_it"]}
        total = self._minutos(base, s, fim, VEL_MEDIA_KMH) if fim > s else 0
        ritmo = max(0.0, r["chega_ts"] - time.time()) / 60 / total if total else 0
        return {"faltam": len(faltam), "proximas": [
            {"nome": nome, "eta_min": round(self._minutos(base, s, min(x, fim), VEL_MEDIA_KMH) * ritmo, 1)}
            for x, nome in faltam[:4]]}

    def _rota_da_viagem(self, info):
        """Só o caminho que interessa: (o que falta até o destino, o que já andou a bordo)."""
        r = self.rastreios.get(str(info.get("id"))) or {}
        bus_id = r.get("bus_id") or info.get("bus_id")
        with self.lock:
            b = dict(self.onibus.get(str(bus_id)) or {})
        d = info.get("destino") or {}
        linha, cod_it, s, subiu = b.get("linha"), b.get("cod_it"), b.get("s"), None
        if r.get("a_bordo") and r.get("s_bordo") is not None:
            # a bordo vale onde a pessoa está, mesmo com o ônibus sem sinal
            linha, cod_it, s, subiu = r["linha"], r["cod_it"], r["s_bordo"], r.get("bordo_s")
        if s is None or info.get("chegou"):
            return [], []
        try:
            rota = api.rota_do_itinerario(cod_it)
        except Exception:
            return [], []
        if not rota:
            return [], []
        fim = rota.comprimento
        if d.get("lat") is not None and d.get("lon") is not None:
            fim = rota.projetar((d["lat"], d["lon"]))[0]
        return (self._trecho(linha, cod_it, rota, s, fim),
                self._trecho(linha, cod_it, rota, subiu, s) if subiu is not None else [])

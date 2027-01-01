"""O que chega ao celular: a cota de notificações, os alertas e o cartão da viagem.

Uma parte de `Motor` (ver `engine.py`): `self` é o motor inteiro.
"""

import time
from datetime import datetime, timezone

from app.base import ha
from app.motor.comum import CADENCIA_PONTO_S, MUDOU_S, RETOMAR_MAX_S, TENTAR_ENVIO_S, _cor_risco
from app.viagem import diario, viagem


class Cartao:
    # ------------------------------------------------------------ notificações
    def _dentro_da_cota(self, pessoa, essencial):
        """Conta os envios do dia e corta os automáticos ao passar do limite.

        O app do HA aceita 500 por dia por celular, somando tudo que o HA manda;
        o dia vira à meia-noite UTC.
        """
        maximo = int(self.cfg["ajustes"].get("max_notificacoes_dia", 100) or 0)
        dia = datetime.now(timezone.utc).date().isoformat()
        with self.lock:
            c = self._envios.setdefault(pessoa["id"], [dia, 0])
            if c[0] != dia:
                c[:] = [dia, 0]
            c[1] += 1
            n = c[1]
        if essencial or maximo <= 0 or n <= maximo:
            return True
        if n == maximo + 1:
            self.registrar(f"Limite de {maximo} notificações por dia atingido para "
                           f"{pessoa['nome']}; as próximas ficam só no painel", "warning")
        return False

    def _notificar(self, pessoa, titulo, mensagem, extra=None, essencial=False):
        """True se enviou, False se não é para enviar, None se vale tentar de novo.

        Depois de `TENTAR_ENVIO_S` só com falhas devolve False, para um celular mal
        configurado não ser tentado para sempre.
        """
        servico = (pessoa.get("notify") or "").replace("notify.", "")
        if not servico:
            self.registrar(f"{pessoa['nome']} sem serviço de notificação configurado", "warning")
            return False
        dados = {"title": titulo, "message": mensagem}
        dados_extra = dict(extra or {})
        # tocar na notificação abre o painel do App (já na aba do mapa)
        ing = ha.painel_url()
        if ing:
            dados_extra.setdefault("clickAction", ing)     # Android
            dados_extra.setdefault("url", ing)             # iOS
        if dados_extra:
            dados["data"] = dados_extra
        if self.cfg["ajustes"].get("simulacao"):
            self.registrar(f"Aviso não enviado a {pessoa['nome']} ← {titulo} · {mensagem}")
            return True
        if not self._dentro_da_cota(pessoa, essencial):
            return False
        try:
            codigo = ha.chamar_servico("notify", servico, dados)
            erro = f"HTTP {codigo}" if codigo and codigo >= 400 else ""
        except Exception as e:
            erro = str(e)
        if not erro:
            self._falha_ts.pop(pessoa["id"], None)
            return True
        with self.lock:
            self._envios[pessoa["id"]][1] -= 1
        if pessoa["id"] not in self._falha_ts:
            self._falha_ts[pessoa["id"]] = time.time()
            self.registrar(f"falha ao notificar {pessoa['nome']}: {erro}. Vou tentar de novo",
                           "warning")
        return None if time.time() - self._falha_ts[pessoa["id"]] < TENTAR_ENVIO_S else False

    def _pessoa(self, pessoa_id):
        return next((p for p in self.cfg.get("pessoas", []) if p["id"] == pessoa_id), None)

    def enviar_saida(self, info, bus):
        """Aviso de teste do trajeto (botão "Testar aviso")."""
        pessoa = self._pessoa(info["pessoa_id"])
        if not pessoa:
            return
        eta = bus.get("eta_min")
        eta_txt = f"~{eta:.0f} min" if eta is not None else "horário incerto"
        caminhada = info["ponto"]["tempo_min"]
        if bus.get("risco") == "perdeu":
            titulo = f"Pode perder a linha {info['linha']}"
            msg = (f"Ônibus em {eta_txt} e você a ~{caminhada:.0f} min a pé. "
                   "Corra ou pegue o próximo.")
        else:
            titulo = f"Sai agora para pegar a linha {info['linha']}"
            msg = f"Ônibus em {eta_txt} · ~{caminhada:.0f} min a pé até {info['ponto']['nome']}."
        ok = self._alerta(pessoa, info["id"], titulo, msg, "mdi:walk",
                          _cor_risco(bus.get("risco")),
                          {"action": f"RECUSAR|{info['pessoa_id']}|{info['linha']}|{bus['id']}|"
                                     f"{info['id']}", "title": "Agora não"})
        if ok:
            self.registrar(f"Saída sugerida a {info['pessoa']}: linha {info['linha']} · {msg}")
        return ok

    def _alerta(self, pessoa, chave, titulo, msg, icone, cor, acao, r=None, essencial=False):
        """Notificação que toca. Uma por trajeto: a nova substitui a anterior.

        Separada do cartão porque o aviso de descer continua na tela depois da viagem.
        """
        ok = self._notificar(pessoa, titulo, msg, {
            "tag": f"onibus_alerta_{chave}",
            "group": f"onibus_{chave}",
            "channel": "Bus Tracker",
            "color": cor,
            "notification_icon": icone,
            "push": {"interruption-level": "time-sensitive"},
            "actions": [acao],
        }, essencial=essencial)
        if r is not None and ok:
            r["alerta"] = True
            diario.aviso(self._diario(r), f"{titulo}: {msg}", True)
        return ok

    def _limpar_alerta(self, pessoa, r):
        if r.pop("alerta", None):
            self.limpar(pessoa, f"onibus_alerta_{r['chave']}")

    def _cartao(self, pessoa, r, fase, texto, ref=None, som=None, cor="#FFB300", sinal=0,
                acoes=None):
        """Cartão único da viagem, da espera até descer.

        É uma notificação comum, trocada pela tag. Live Activity não serve: no iPhone
        ela pode não aparecer ou congelar, sem erro nenhum aqui (home-assistant/iOS
        #6332 e #6455).

        Só reenvia quando a fase ou o ônibus mudam, ou quando a previsão (`ref`,
        ts) ou o sinal do ônibus mudaram e já passou a cadência. `{em}` no texto vira
        " (em X min)" e faz a contagem andar. Devolve o mesmo que `_notificar`.
        """
        agora = time.time()
        falta = max(0, round((ref - agora) / 60)) if ref and "{em}" in texto else None
        texto = texto.replace("{em}", f" (em {falta} min)" if falta else "")
        onde = (r.get("ponto") or {}).get("nome")
        # esperando no ponto há muito tempo: só toca quando o ônibus chega
        longa = not r.get("a_bordo") and agora - r.get("horario", agora) > viagem.LIVRE_DEPOIS_MIN * 60
        igual = (r.get("fase"), r.get("cartao_bus"), r.get("cartao_ponto")) == \
            (fase, r["bus_id"], onde)
        if igual:
            if ref is None or r.get("ref") is None:
                mudou = ref != r.get("ref")
            else:
                mudou = abs(ref - r["ref"]) >= MUDOU_S
            mudou = mudou or sinal != r.get("cartao_sinal", 0)
            if falta is not None and r.get("falta") is not None:
                mudou = mudou or r["falta"] - falta >= (2 if falta <= 10 else 5)
            cadencia = float(self.cfg["ajustes"].get("atualizacao_rastreio_s", 90))
            if longa:
                cadencia = max(cadencia, CADENCIA_PONTO_S)
            if not mudou or agora - r["ultimo_push"] < cadencia:
                return False
        if som is None:
            som = not r.get("fase")
        if longa and fase not in ("chegando", "pergunta", "passou"):
            som = False
        antes = {k: r.get(k) for k in ("fase", "cartao_bus", "cartao_ponto", "ref",
                                          "ultimo_push", "cartao_sinal", "falta")}
        r.update(fase=fase, cartao_bus=r["bus_id"], cartao_ponto=onde, ref=ref,
                 ultimo_push=agora, texto=texto, cartao_sinal=sinal, falta=falta)
        dados = {
            "tag": f"onibus_viagem_{r['chave']}",
            "group": f"onibus_{r['chave']}",
            "channel": "Bus Tracker",
            "alert_once": not som,             # Android
            "sticky": True,                    # Android: mantém ao tocar
            "notification_icon": "mdi:walk" if fase in ("preparar", "sair", "indo", "correr") else
                                 "mdi:car" if fase == "outro" else "mdi:bus",
            "notification_icon_color": cor,    # iOS
            "color": cor,                      # Android
            "actions": [{"action": a, "title": n} for a, n in
                        acoes or [(f"PARAR|{r['chave']}", "Parar")]],
        }
        dados["push"] = {"interruption-level": "time-sensitive"} if som else \
            {"interruption-level": "passive", "sound": "none"}
        ok = self._notificar(pessoa, f"Ônibus para {self._curto(r.get('destino_nome'))}",
                             texto, dados)
        if ok is None:
            r.update(antes)       # não chegou: tenta de novo na próxima volta
        elif ok:
            diario.aviso(self._diario(r), texto, som)
        return ok

    @staticmethod
    def _curto(nome, n=28):
        nome = str(nome or "o destino").split(" (")[0].strip().title()
        return nome if len(nome) <= n else nome[:n - 1].rstrip() + "…"

    def push_destino(self, pessoa, r):
        """Aviso para descer. Continua na tela depois que a viagem termina."""
        ok = self._alerta(pessoa, r["chave"], "🏁 Chegando ao destino",
                          f"Desça em {r.get('destino_nome') or 'seu destino'}.",
                          "mdi:flag-checkered", "#22c55e",
                          {"action": f"DESCI|{r['chave']}", "title": "Já desci"}, r=r, essencial=True)
        if ok is not None:
            r.pop("alerta", None)       # não limpar: este aviso fica na tela
        return ok

    _ATIVIDADE_VEICULO = ("automotive", "in_vehicle", "driving")

    def sensor_do_celular(self, pessoa, qual):
        """`sensor.<celular>_<qual>` do celular da pessoa, ou "" se não dá para saber."""
        base = (pessoa.get("entidade") or "").strip()
        if base.startswith("person."):
            # a pessoa do HA aponta para o celular que está valendo
            base = str(((ha.estado(base) or {}).get("attributes") or {}).get("source") or "")
        return f"sensor.{base.split('.', 1)[1]}_{qual}" if base.startswith("device_tracker.") else ""

    def atividade_pessoa(self, pessoa):
        """Estado do sensor de atividade do HA (derivado do acelerômetro).

        Usa `atividade` da pessoa se informado; senão tenta `sensor.<base>_activity`
        a partir do device_tracker. Devolve (estado, entidade) — estado "" se não
        houver sensor.
        """
        ent = (pessoa.get("atividade") or "").strip() or self.sensor_do_celular(pessoa, "activity")
        if not ent:
            return "", ""
        st = ha.estado(ent) or {}
        estado = str(st.get("state") or "").lower().replace(" ", "_")
        return ("" if estado in ("unknown", "unavailable", "none") else estado), ent

    def limpar(self, pessoa, *tags):
        for tag in tags:
            if self._notificar(pessoa, "", "clear_notification", {"tag": tag},
                               essencial=True) is None:
                self._limpezas.append([pessoa["id"], tag, time.time()])

    def _refazer_limpezas(self):
        """Tira do celular os cartões que não deu para tirar com o HA fora do ar."""
        pendentes, self._limpezas = self._limpezas, []
        for pessoa_id, tag, ts in pendentes:
            pessoa = self._pessoa(pessoa_id)
            chave = tag.rsplit("_", 1)[-1]
            em_uso = chave in self.rastreios or chave in self.desfazer
            if pessoa and not em_uso and time.time() - ts < RETOMAR_MAX_S:
                self.limpar(pessoa, tag)

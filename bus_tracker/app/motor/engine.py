"""Motor: observa os ônibus, decide os avisos e conduz a viagem até descer.

O código está dividido por assunto, mas é um objeto só, com o estado criado aqui em `__init__`:
`leitura` (a cidade), `previsao` (em quantos minutos), `escolha` (ponto e ônibus), `espera` (até o
embarque), `cartao` (notificações) e `a_bordo` (até descer). Aqui ficam o registro, as pessoas, o
que sobrevive a um reinício, os eventos do HA e o que a tela recebe.
"""

import hashlib
import json
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone

from app.base import ha, siumobile as api, store
from app.base.siumobile import norm_sigla
from app.memoria import semgps
from app.motor.a_bordo import ABordo
from app.motor.cartao import Cartao
from app.motor.comum import RETOMAR_MAX_S, _idade_estado, _tz, log
from app.motor.escolha import Escolha
from app.motor.espera import Espera
from app.motor.leitura import Leitura
from app.motor.previsao import Previsao
from app.viagem import avisos, no_onibus, viagem
from app.viagem.outro import OutroTransporte


class Motor(Leitura, Previsao, Escolha, Espera, Cartao, ABordo):
    def __init__(self, cfg, salvar_cb, linhas_extras=None):
        self.cfg = cfg
        self.salvar = salvar_cb
        self.linhas_extras = linhas_extras or []
        self.lock = threading.RLock()
        self._lendo = threading.Lock()
        self.onibus = {}          # id -> dados do veículo
        self.rastreios = {}       # pessoa_id -> estado do rastreio
        self.avisos = {}          # (regra_id, pessoa_id, bus_id) -> ts
        self.log = deque(maxlen=300)
        self.log_diag = deque(maxlen=400)   # separado para não empurrar o resto para fora
        self.itinerarios = {}     # sigla -> {'its': [(cod_it, ts)], 'ts': quando procurou}
        self._lidos = {}          # cod_it -> ts da última consulta de posição
        self._leitura_ts = 0.0    # hora da última leitura das posições
        self.ultimo_ciclo = 0.0
        self.erro_ciclo = ""
        self.ultimo_ok = 0.0     # última vez que a cidade respondeu
        self.pausado = False
        self._trajeto_log = {}    # trajeto_id -> assinatura do último log (evita repetir)
        self._aviso_gps = {}      # pessoa_id -> ts do último aviso de GPS parado
        self._cand_cache = {}     # (sigla, lat4, lon4) -> paradas/itinerários do destino
        self.infos = {}           # trajeto_id -> {"ts", "info"} a última conta, para `entidades`
        self._saidas_pe = {}      # pessoa_id -> posição de onde a caminhada começou
        self.fixes = {}           # pessoa_id -> [viagem.Fix] posições recebidas
        self._repetida = {}       # pessoa -> (ts, lat, lon) da última vez que o celular repetiu a posição
        self.trilhas = {}         # veículo -> [(ts, lat, lon)] últimos 30 min
        self.encerradas = {}      # trajeto_id -> {horário: ts} viagens já resolvidas
        self._inicios = {}        # (trajeto_id, horário) -> cartões iniciados
        self._presenca = {}       # trajeto_id -> {dt, dentro, saiu_ts} do local de saída
        self._envios = {}         # pessoa_id -> [dia UTC, notificações enviadas]
        self._retomado_ts = 0.0   # quando as viagens foram retomadas do disco
        self._falha_ts = {}       # pessoa_id -> ts da primeira falha de envio seguida
        self._atividades = {}     # pessoa_id -> [(ts, estado)] do sensor de atividade
        self._pedidos_gps = {}    # pessoa_id -> [ts] pedidos de posição da última hora
        self.desfazer = {}        # chave -> viagem que o "Já desci" encerrou, por VOLTAR_S
        self.no_onibus = no_onibus.NoOnibus(self)     # a pergunta da tela
        self.outro = OutroTransporte(self)      # van, carona ou carro
        self._fotos = {}          # entidade de localização -> endereço da foto no HA
        self._usuarios = {}       # usuário do HA -> entidades de localização dele
        self._limpezas = []       # [pessoa_id, tag, ts] que falharam e serão refeitas
        self._viagens_txt = ""    # última gravação, para não escrever à toa
        self._zonas = []          # zonas do HA, para o formulário de trajeto
        self._servicos_notify = set()       # serviços notify.* que existem no HA
        self.feitos = {}          # aviso único (`avisos`) -> ts em que saiu
        self.conferido = {}       # trajeto_id -> ts da última conta do último ônibus
        self.vazias = {}          # sigla -> desde quando não há ônibus dela na cidade
        self._perc_ult = {}       # veículo -> (ts, lat, lon) do último ponto gravado

    # ------------------------------------------------------------------ log
    def registrar(self, msg, nivel="info", diag=False):
        with self.lock:
            (self.log_diag if diag else self.log).appendleft({
                "ts": time.time(),
                "hora": datetime.now(_tz(self.cfg["ajustes"]["fuso"])).strftime("%H:%M:%S"),
                "nivel": nivel,
                "msg": msg,
            })
        getattr(log, nivel if nivel in ("info", "warning", "error") else "info")(msg)

    def _diag(self, t, msg):
        """Log detalhado de um trajeto (só quando o modo diagnóstico está ligado)."""
        if self.cfg["ajustes"].get("diagnostico"):
            self.registrar(f"[diag trajeto {t.get('id')}] {msg}", diag=True)

    def _log_trajeto(self, t, info):
        """Registra no atividade o que o trajeto escolheu (só quando muda)."""
        tid = str(t.get("id"))
        if not info:
            sig = "sem-candidatos"
            if self._trajeto_log.get(tid) != sig:
                self._trajeto_log[tid] = sig
                self.registrar(f"Trajeto {tid}: nenhum ônibus indo ao destino foi encontrado",
                               "warning")
            return
        b = (info.get("onibus") or [None])
        b = b[0] if b else None
        tipo = info.get("tipo_horario") or "ponto"
        sig = (f"{info['ponto']['nome']}|{b.get('id') if b else '-'}|"
               f"{b.get('eta_min') if b else '-'}|{info['agora']}|{info.get('longe')}|{tipo}")
        if self._trajeto_log.get(tid) == sig:
            return
        self._trajeto_log[tid] = sig
        dest = (info.get("destino") or {}).get("nome") or "—"
        janela = "" if info.get("agora") else " (fora do horário)"
        longe = (" · LONGE: ponto a %d m (limite %d m)" %
                 (info["ponto"]["dist_m"], info.get("dist_max_m") or 0)) if info.get("longe") else ""
        if b:
            bus_txt = (f"ônibus {b.get('id')} (linha {b.get('linha')}, "
                       f"ETA {b.get('eta_min')} min, {b.get('risco')})")
        else:
            bus_txt = "nenhum ônibus que atenda agora"
        self.registrar(
            f"Trajeto {tid} · {info['pessoa']} [{tipo}]: destino {dest} → ponto "
            f"{info['ponto']['nome']} ({info['ponto']['dist_m']} m a pé) · {bus_txt}"
            f"{janela}{longe}",
            "warning" if info.get("longe") else "info")

    # ------------------------------------------------------------ publicar HA
    def publicar_ha(self):
        """Espelha cada ônibus como device_tracker (compatível com o que já existia)."""
        with self.lock:
            lista = list(self.onibus.values())
        for b in lista:
            nome = self.nome_linha(b["linha"]) or b["linha"]
            payload = {
                "state": "Em movimento" if b["em_movimento"] else "Parado",
                "attributes": {
                    "latitude": b["lat"],
                    "longitude": b["lon"],
                    "friendly_name": f"{b['linha']} · {nome.title()}",
                    "linha": b["linha"],
                    "veiculo": b["id"],
                    "em_movimento": b["em_movimento"],
                    "velocidade_kmh": b.get("vel_kmh"),
                    "posicao_desde": datetime.fromtimestamp(b["pos_ts"], timezone.utc).isoformat(),
                    "gps_accuracy": 15,
                    "source_type": "gps",
                    "icon": "mdi:bus",
                },
            }
            try:
                ha.definir_estado(f"device_tracker.bustracker_{b['id']}", payload["state"], payload["attributes"])
            except Exception as e:
                log.debug(f"não publiquei {b['id']}: {e}")

    def nome_linha(self, sigla):
        try:
            l = api.linha_por_sigla(sigla)
            return (l or {}).get("nom", "")
        except Exception:
            return ""

    def sigla_exib(self, sigla):
        """Sigla como o usuário conhece (085 em vez de 85)."""
        try:
            l = api.linha_por_sigla(sigla)
            return str((l or {}).get("sgl") or sigla)
        except Exception:
            return sigla

    # --------------------------------------------------------------- pessoas
    def pessoas_ha(self, ttl=60):
        """Pessoas e rastreadores disponíveis no HA + serviços de notificação."""
        agora = time.time()
        cache = getattr(self, "_cache_pessoas", None)
        if cache and (agora - cache[0]) < ttl:
            return cache[1]
        pessoas, rastreadores, notificacoes, zonas = [], [], [], []
        servicos, donos, usuarios, fotos = set(), {}, {}, {}
        try:
            for s in ha.estados():
                eid = s.get("entity_id", "")
                if eid.startswith("person."):
                    a = s.get("attributes", {})
                    if a.get("user_id"):
                        usuarios[a["user_id"]] = {eid, *(a.get("device_trackers") or [])}
                    if a.get("entity_picture"):
                        fotos.update(dict.fromkeys([eid, *(a.get("device_trackers") or [])],
                                                   a["entity_picture"]))
                    for d in a.get("device_trackers") or []:
                        # o rastreador costuma ter o nome do celular, às vezes com "_2"
                        nome = d.replace("device_tracker.", "")
                        for x in (nome, re.sub(r"_\d+$", "", nome)):
                            donos.setdefault(x, a.get("friendly_name") or "")
                    pessoas.append({
                        "entity_id": eid,
                        "nome": s.get("attributes", {}).get("friendly_name") or eid,
                        "tem_gps": s.get("attributes", {}).get("latitude") is not None,
                    })
                elif eid.startswith("zone."):
                    zonas.append({"entity_id": eid, "nome":
                                  s.get("attributes", {}).get("friendly_name") or eid})
                elif eid.startswith("device_tracker.") and not eid.startswith("device_tracker.bustracker_"):
                    eid_txt = eid.replace("device_tracker.", "")
                    if "bustracker" in eid_txt or "bus_tracker" in eid_txt:
                        continue
                    rastreadores.append({
                        "entity_id": eid,
                        "nome": s.get("attributes", {}).get("friendly_name") or eid_txt,
                        "tem_gps": s.get("attributes", {}).get("latitude") is not None,
                    })
            self._usuarios, self._fotos = usuarios, fotos
        except Exception as e:
            self.registrar(f"não consegui listar pessoas no HA: {e}", "warning")
        try:
            for dom in ha.servicos():
                if dom.get("domain") != "notify":
                    continue
                for srv in dom.get("services", {}):
                    servicos.add(srv)
                    if srv.startswith("mobile_app_"):
                        apelido = srv.replace("mobile_app_", "").replace("_", " ").title()
                        notificacoes.append({"servico": srv, "nome": apelido, "dono":
                                             donos.get(srv.replace("mobile_app_", ""), "")})
        except Exception as e:
            log.debug(f"serviços: {e}")
        self._zonas, self._servicos_notify = zonas, servicos
        self._cache_pessoas = (agora, (pessoas, rastreadores, notificacoes))
        return pessoas, rastreadores, notificacoes

    def foto_da_pessoa(self, pessoa):
        """Endereço, no HA, da foto de quem usa esta entidade de localização; "" se não há."""
        self.pessoas_ha(ttl=600)
        foto = self._fotos.get(pessoa.get("entidade")) or ""
        return foto if foto.startswith("/api/image/serve/") else ""

    def pessoa_do_usuario(self, usuario_id):
        """A pessoa do app que é este usuário do HA, pela entidade de localização; ou None."""
        self.pessoas_ha()
        ents = self._usuarios.get(usuario_id or "") or ()
        return next((p for p in self.cfg.get("pessoas", [])
                     if p.get("ativo", True) and p.get("entidade") in ents), None)

    def quem_abriu(self, usuario_id):
        """De quem é a tela: a pessoa deste usuário ou, se o app só tem uma pessoa, ela; ou None."""
        todas = self.cfg.get("pessoas", [])
        return self.pessoa_do_usuario(usuario_id) or (todas[0] if len(todas) == 1 else None)

    def dono_da_viagem(self, chave):
        """Id de quem faz (ou acabou de fazer) a viagem; None se não há viagem nem trajeto."""
        chave = str(chave)
        r = self.rastreios.get(chave) or (self.desfazer.get(chave) or {}).get("r")
        return r.get("pessoa_id") if r else (self._trajeto(chave) or {}).get("pessoa")

    def celular_existe(self, notify):
        """O serviço de notificação existe no HA? None se não deu para saber."""
        self.pessoas_ha()
        if not self._servicos_notify:
            return None
        return str(notify or "").replace("notify.", "") in self._servicos_notify

    def posicao_com_idade(self, entidade):
        """Posição (lat, lon) e há quantos segundos o HA atualizou o estado.

        Devolve (pos, idade_s). `pos` é None se não houver GPS; a idade ajuda a
        ver se o Home Assistant está realmente atualizando a localização.
        """
        st = ha.estado(entidade)
        if not st:
            return None, None
        a = st.get("attributes", {}) or {}
        lat, lon = a.get("latitude"), a.get("longitude")
        try:
            if lat is None or lon is None:
                return None, _idade_estado(st)
            return (float(lat), float(lon)), _idade_estado(st)
        except (TypeError, ValueError):
            return None, _idade_estado(st)

    def posicao(self, entidade):
        return self.posicao_com_idade(entidade)[0]

    # ---------------------------------------------- viagens entre reinícios
    def guardar_viagens(self):
        """Grava as viagens em andamento e o que já foi avisado hoje."""
        with self.lock:
            d = {
                "rastreios": self.rastreios,
                "presenca": {k: {**p, "dt": p["dt"].isoformat()}
                             for k, p in self._presenca.items()},
                "encerradas": {k: {dt.isoformat(): ts for dt, ts in v.items()}
                               for k, v in self.encerradas.items()},
                "inicios": [[list(k), n] for k, n in self._inicios.items()],
                "avisos": [[list(k), ts] for k, ts in self.avisos.items()],
                "envios": self._envios,
                "pedidos_gps": self._pedidos_gps,
                "saidas_pe": self._saidas_pe,
                "limpezas": self._limpezas,
                "desfazer": self.desfazer,
                "feitos": self.feitos,
                # posições recentes: sem elas o embarque só seria percebido depois
                "fixes": self.fixes if self.rastreios or self._presenca or self.desfazer else {},
                "trilhas": self.trilhas if self.rastreios or self.desfazer else {},
            }
            txt = json.dumps(d, separators=(",", ":"))
            if txt == self._viagens_txt:
                return
        if store.salvar_viagens(f'{{"ts":{time.time()},"dados":{txt}}}'):
            self._viagens_txt = txt

    def retomar_viagens(self):
        """Volta ao ponto em que estava antes de um reinício ou atualização."""
        bruto = store.carregar_viagens()
        if not bruto:
            return
        try:
            d, idade = bruto["dados"], time.time() - bruto["ts"]
            quando = datetime.fromisoformat
            novo = {
                "rastreios": dict(d["rastreios"]),
                "_presenca": {k: {**p, "dt": quando(p["dt"])} for k, p in d["presenca"].items()},
                "encerradas": {k: {quando(dt): ts for dt, ts in v.items()}
                               for k, v in d["encerradas"].items()},
                "_inicios": {tuple(k): n for k, n in d["inicios"]},
                "avisos": {tuple(k): ts for k, ts in d["avisos"]},
                "_envios": dict(d["envios"]),
                "_limpezas": list(d["limpezas"]),
                "desfazer": dict(d.get("desfazer") or {}),
                "_pedidos_gps": dict(d.get("pedidos_gps") or {}),
                "feitos": dict(d.get("feitos") or {}),
                "_saidas_pe": {k: tuple(p) for k, p in (d.get("saidas_pe") or {}).items()},
                "fixes": {k: [viagem.Fix(*f) for f in v] for k, v in d["fixes"].items()},
                "trilhas": {k: [tuple(p) for p in v] for k, v in d["trilhas"].items()},
            }
        except Exception as e:
            self.registrar(f"viagens guardadas inválidas ({e}); começando do zero", "warning")
            return
        with self.lock:
            for campo, valor in novo.items():
                setattr(self, campo, valor)
            self._retomado_ts = time.time()
        for chave, r in list(self.rastreios.items()):
            if idade > RETOMAR_MAX_S:
                self.parar_rastreio(chave, "o app ficou desligado")   # só para tirar o cartão do celular
            else:
                self.registrar(f"Viagem retomada: linha {r['linha']}, "
                               + ("a bordo" if r.get("a_bordo") else
                                  "em outro transporte" if r.get("outro") else
                                  f"veículo {r['bus_id']}" if r["bus_id"] else "procurando ônibus"))

    # --------------------------------------------------------------- eventos
    def tratar_evento(self, evento):
        if evento.get("event_type") != "mobile_app_notification_action":
            return
        self.tratar_acao((evento.get("data") or {}).get("action") or "", no_celular=True)

    def tratar_acao(self, acao, no_celular=False):
        """Botão da notificação ou do mapa. No iPhone, o da notificação só aparece
        com o dedo pressionado nela, por isso o mapa tem os mesmos botões."""
        partes = acao.split("|")
        if partes[0] == "PARAR" and len(partes) >= 2:
            self.parar_pelo_usuario(partes[1])
        elif partes[0] in ("PEGUEI", "NAOPEGUEI") and len(partes) >= 2:
            self.responder_embarque(partes[1], partes[0] == "PEGUEI")
        elif partes[0] == "DESCI" and len(partes) >= 2:
            self.responder_desceu(partes[1], no_celular)
        elif partes[0] == "VOLTAR" and len(partes) >= 2:
            self.voltar_viagem(partes[1])
        elif partes[0] == "DESCIMESMO" and len(partes) >= 2:
            r = (self.desfazer.get(partes[1]) or {}).get("r")
            if r and r.get("bus_id"):
                self.no_onibus.recusar(r.get("pessoa_id"), r["bus_id"])
            self.confirmar_descida(partes[1])
        elif partes[0] == "AVISAR" and len(partes) >= 2:
            r = self.rastreios.get(partes[1])
            if r and r.get("a_bordo") and not r.get("contato"):
                r["contato"] = "pedido"
                avisos.contato(self, self._trajeto(r["trajeto_id"]), r)
        elif partes[0] == "RECUSAR" and len(partes) >= 5:
            self.parar_pelo_usuario(partes[4])

    # ------------------------------------------------------------------ tela

    def estado_publico(self):
        agora = time.time()
        pessoas_cfg = {p["id"]: p for p in self.cfg.get("pessoas", [])}
        with self.lock:
            onibus = []
            for b in self.onibus.values():
                idade = agora - b.get("ts", agora)
                onibus.append({
                    "id": b["id"], "linha": b["linha"], "lat": b["lat"], "lon": b["lon"],
                    "em_movimento": b["em_movimento"], "vel_kmh": b.get("vel_kmh"),
                    "cod_it": b.get("cod_it"),
                    "rumo": b.get("rumo_mapa"),
                    "cor": b.get("cor"),
                    "visto_ha_s": round(idade),
                    "parado_s": round(agora - b["pos_ts"]),
                    "sem_sinal": self._sem_sinal(b) is not None,
                })
            rastreios = [{k: v for k, v in r.items() if k != "diario"}
                         for r in self.rastreios.values()]
            for r in rastreios:
                if r.get("outro"):
                    r["outro"] = {k: r["outro"][k] for k in ("ts", "chega_ts")}
            registros = list(self.log)[:60]
            if self.cfg["ajustes"].get("diagnostico"):
                registros = sorted(registros + list(self.log_diag)[:60], key=lambda x: -x["ts"])
        for r in rastreios:
            r.update(self._paradas_a_bordo(r))
        lugares = {}
        # todas as pessoas cadastradas (e ativas) que tenham GPS no HA
        for pid, pessoa in pessoas_cfg.items():
            if not pessoa.get("ativo", True):
                continue
            pos, idade_gps = self.posicao_com_idade(pessoa.get("entidade"))
            if pos:
                foto = self.foto_da_pessoa(pessoa)
                lugares[pid] = {"id": pid, "nome": pessoa["nome"],
                                "lat": pos[0], "lon": pos[1],
                                # muda com a foto: é a versão no endereço dela, para o cache
                                "foto": hashlib.md5(foto.encode()).hexdigest()[:8] if foto else "",
                                "idade_s": None if idade_gps is None else round(idade_gps),
                                "outro": any(r.get("outro") and r.get("pessoa_id") == pid for r in rastreios)}
        trajetos = []
        for t in self.cfg.get("trajetos", []) + [r["avulsa"] for r in rastreios if r.get("avulsa")]:
            if not t.get("ativo", True):
                continue
            try:
                info = self.calcular_trajeto(t)
            except Exception:
                info = None
            if info:
                # com horário cadastrado, o mapa só mostra a viagem no horário dela
                info["fora_do_horario"] = bool(t.get("horarios")) and not info["agora"] \
                    and str(t.get("id")) not in self.rastreios
                if info["fora_do_horario"]:
                    info["bus_id"], info["bus_ids"] = None, []
                info["rota"], info["feito"] = self._rota_da_viagem(info)
                info["a_bordo"] = bool((self.rastreios.get(str(t.get("id"))) or {}).get("a_bordo"))
                info["encerrada"] = self._viagem_encerrada(t)
                p = info.get("ponto")
                if p and info.get("agora"):
                    ja = {}
                    for b in (b for b in info["onibus"] if b.get("eta_min") is not None):
                        ja.setdefault(norm_sigla(b["linha"]), []).append(b["eta_min"])
                    info["talvez"] = semgps.na_tela(self, p["lat"], p["lon"], ja=ja,
                                                    siglas={norm_sigla(s) for s in self.linhas_do_trajeto(t)})
                em_outro = bool((self.rastreios.get(str(t.get("id"))) or {}).get("outro"))
                if info["a_bordo"] or info["encerrada"] or em_outro:
                    # já embarcou ou já terminou: não há ponto de embarque a mostrar
                    info["bus_id"], info["bus_ids"] = None, []
                    if not info["a_bordo"]:
                        info["rota"], info["feito"] = [], []
                trajetos.append(info)
        return {
            "agora": agora,
            "ultimo_ciclo": self.ultimo_ciclo,
            "erro": self.erro_ciclo,
            "ultimo_ok": self.ultimo_ok,
            "onibus": sorted(onibus, key=lambda x: (x["linha"], x["id"])),
            "lugares": list(lugares.values()),
            "trajetos": trajetos,
            "casa": (lambda p, c: {"lat": p[0], "lon": p[1], "raio": c.get("raio", 150)}
                     if p else None)(self.posicao_casa(), self.cfg.get("casa") or {}),
            "rastreios": rastreios,
            "encerrou": [{"chave": k, "linha": v["r"]["linha"], "ts": v["ts"], "ate": v["ate"],
                          "pessoa_id": v["r"].get("pessoa_id"),
                          "pessoa": (self._pessoa(v["r"].get("pessoa_id")) or {}).get("nome", "")}
                         for k, v in list(self.desfazer.items())
                         if v["ate"] > agora and k not in self.rastreios],
            "foi_onibus": [{"id": x["id"], "ts": x["ts"], "linhas": sorted(x["linhas"]), "pessoa_id": x["quem"],
                            "pessoa": (self._pessoa(x["quem"]) or {}).get("nome", "")} for x in semgps.perguntas()],
            "log": registros,
        }

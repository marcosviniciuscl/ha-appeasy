"""Persistência em /data (sobrevive a reinícios e atualizações do App)."""

import json
import logging
import os
import tempfile

log = logging.getLogger("bus_tracker.store")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ_CONFIG = os.path.join(DIR_DADOS, "bus_tracker.json")
ARQ_VIAGENS = os.path.join(DIR_DADOS, "viagens.json")


def _padroes():
    return {
        "ajustes": {
            "limiar_aviso_m": 2500,       # avisa quando faltar menos que isso até o ponto
            "cooldown_min": 45,           # tempo mínimo entre avisos do mesmo ônibus
            "velocidade_min_kmh": 12,     # usada para o ETA quando o ônibus está parado
            "fuso": "",                   # vazio = usa o fuso da cidade escolhida
            "intervalo_segundos": 30,
            "atualizacao_rastreio_s": 90, # intervalo mínimo entre trocas do cartão
            "max_notificacoes_dia": 100,  # por pessoa; 0 = sem limite (o app do HA aceita 500)
            "simulacao": False,           # true = não envia nada, só registra no log
            "modo_dev": False,            # mostra as ferramentas de teste (`simulacao`)
            "diagnostico": False,         # true = loga detalhes dos trajetos (debug)
            "velocidade_caminhada_kmh": 4.5,  # velocidade média a pé
            "fator_rota": 1.3,                # ruas ≈ 30% mais que a linha reta
            "margem_embarque_min": 2,         # chegar com essa folga no ponto
            "janela_saida_min": 30,           # avalia trajetos nessa janela antes do horário
            "osrm_base": "https://routing.openstreetmap.de/routed-foot",  # roteamento a pé
            "raio_destino_m": 3000,       # raio p/ achar pontos ao marcar o destino no mapa
            "dist_max_embarque_m": 2000,  # limite de caminhada até o ponto de embarque
            "avisar_saida_min": 5,          # "saia em X min"; 0 = só o "saia agora"
            "aviso_ultimo_onibus": True,    # só mais um ônibus provável hoje à noite
            "aviso_linha_parada": True,     # linha sem ônibus numa hora em que costuma ter
            "resumo_semana": True,          # sábado de manhã, sem som
            "aviso_descer_min": 3,          # "prepare-se" quando faltar isso; 0 = não avisa
            "perguntar_onibus": True,       # com o app aberto, pergunta se está num ônibus
            "raio_chegada_destino_m": 200,  # finaliza a viagem ao chegar perto do destino
            "marcador_onibus": "seta",      # desenho do ônibus no mapa: um de MARCADORES
            "marcador_pontos": "placa",     # desenho do ponto de ônibus no mapa: um de MARCADORES_PONTOS
            "marcador_pessoas": "foto",     # desenho das pessoas no mapa: um de MARCADORES_PESSOAS
            "aprender_percurso": True,      # aprende o percurso real dos ônibus
            "clima": "",                    # entidade weather.*; vazio = a primeira do HA
        },
        "cidade": {},
        # primeiro uso: onde a pessoa parou e quem disse "agora não" (ver inicio.py)
        "inicio": {"feito": False, "passo": 0, "dispensados": []},
        "casa": {"entidade": "zone.home", "lat": None, "lon": None, "raio": 150},
        "pessoas": [],
        "trajetos": [],
        "mapa": {"onibus": [], "pessoas": []},
    }


MARCADORES = ("seta", "disco", "placa", "onibus")
MARCADORES_PESSOAS = ("foto", "cartao", "inicial")
MARCADORES_PONTOS = ("placa", "gota", "abrigo", "etiqueta")


def carregar():
    cfg = _padroes()
    salvo = {}
    if os.path.exists(ARQ_CONFIG):
        try:
            with open(ARQ_CONFIG, encoding="utf-8") as f:
                salvo = json.load(f)
            for chave, valor in salvo.items():
                if isinstance(valor, dict) and isinstance(cfg.get(chave), dict):
                    cfg[chave].update(valor)
                else:
                    cfg[chave] = valor
        except Exception as e:
            log.error(f"config corrompida, usando padrões: {e}")
    if "inicio" not in salvo:            # quem já usava o App não vê o primeiro uso
        cfg["inicio"]["feito"] = bool(cfg["pessoas"] or cfg["trajetos"])
    # sobras de versões antigas
    for chave in ("regras", "historico"):
        cfg.pop(chave, None)
    for chave in ("trajetos_sem_linha", "cartao_ao_vivo"):
        cfg["ajustes"].pop(chave, None)
    for chave in ("rotas", "pontos"):
        cfg["mapa"].pop(chave, None)
    # migra o roteador antigo (linha reta por ruas "driving") para o a pé
    if cfg["ajustes"].get("osrm_base") == "https://router.project-osrm.org":
        cfg["ajustes"]["osrm_base"] = "https://routing.openstreetmap.de/routed-foot"
    # a 0.548.0 gravava esta opção desligada em todo arquivo: liga uma vez, e depois vale a escolha
    if "pergunta_ligada" not in cfg:
        cfg["pergunta_ligada"] = cfg["ajustes"]["perguntar_onibus"] = True
    return cfg


def salvar(cfg):
    return _gravar(ARQ_CONFIG, json.dumps(cfg, ensure_ascii=False, indent=2))


def salvar_viagens(texto):
    return _gravar(ARQ_VIAGENS, texto)


def carregar_viagens():
    try:
        with open(ARQ_VIAGENS, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except Exception as e:
        log.warning(f"viagens guardadas ilegíveis: {e}")
        return None


def _gravar(arquivo, texto):
    """Troca o arquivo de uma vez: uma queda no meio não o corrompe."""
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=DIR_DADOS, prefix=".bustracker-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(tmp, arquivo)
        return True
    except Exception as e:
        log.error(f"falha ao salvar {os.path.basename(arquivo)}: {e}")
        return False

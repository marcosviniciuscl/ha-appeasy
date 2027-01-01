"""Exporta o que o app viu dos ônibus e aproveita o arquivo de outra pessoa da mesma cidade.

Só sai o que `_limpo` conhece, campo a campo: viagens, saídas, tempos, caminho e previsto x
real, sempre de ônibus. Nada de pessoa, trajeto, zona, diário ou endereço. O que entra passa
pela mesma peneira.

O que veio de fora nunca se mistura ao que é daqui: fica num arquivo por origem e é entregue
aos módulos numa camada à parte (`por_de_fora`), que some ao remover. Também não é
exportado de novo, para um dado não voltar ao dono contado em dobro.

Persistência: `<DIR_DADOS>/importados/<origem>.json.gz` e `<DIR_DADOS>/origem`.
"""

import bisect
import gzip
import hashlib
import json
import logging
import os
import re
import threading
import time
import unicodedata
import uuid
import zlib
from datetime import date, datetime, timedelta, timezone

from app import RAIZ
from app.base import siumobile as api
from app.memoria import percurso, saidas, tempos, voltas
from app.rede import previsoes

log = logging.getLogger("bus_tracker.compartilhar")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
FORMATO, VERSAO = "bus_tracker.aprendizado", 1
MAX_ENVIO = 15 * 1024 * 1024        # o Ingress do HA recusa a partir de 16 MB
MAX_ABERTO = 100 * 1024 * 1024
MAX_ORIGENS = 20
MAX_VIAGENS = 60000
MAX_ITINERARIOS = 1500
MUDOU_M = 100                       # traçado com outro tamanho: os metros não batem mais
MESMA_S = 600                       # o mesmo ônibus anotado pelos dois apps
MANTER_S = 6 * 3600

_CHAVE = re.compile(r"[0-9A-Z][0-9A-Z .\-]{0,11}\|\d{1,12}")
_VEICULO = re.compile(r"[\w.\-]{1,20}")
_CELULA = re.compile(r"-?\d{1,7},-?\d{1,7}")
_ORIGEM = re.compile(r"[0-9a-f]{12}")

_lock = threading.RLock()
_aplicado = {"ts": 0.0, "resumos": []}


class Recusado(ValueError):
    """O arquivo não serve; o texto é para a pessoa."""


# --------------------------------------------------------------- quem é quem
def origem():
    """Código sorteado desta instalação, sem ligação com nome ou conta."""
    arq = os.path.join(DIR_DADOS, "origem")
    with _lock:
        try:
            with open(arq, encoding="utf-8") as f:
                x = f.read().strip()
            if _ORIGEM.fullmatch(x):
                return x
        except OSError:
            pass
        x = uuid.uuid4().hex[:12]
        os.makedirs(DIR_DADOS, exist_ok=True)
        with open(arq, "w", encoding="utf-8") as f:
            f.write(x)
        return x


def _cidade():
    """Identifica a cidade sem mostrar o endereço do servidor, que pode ser o de casa."""
    c = api.cidade_atual()
    return hashlib.sha256(f"{c['base'].rstrip('/')}|{c['praca']}".encode()).hexdigest()[:16]


def _versao_app():
    try:
        with open(os.path.join(RAIZ, "config.yaml"), encoding="utf-8") as f:
            return re.search(r'^version: "([\d.]+)"', f.read(), re.M).group(1)
    except (OSError, AttributeError):
        return ""


def linha(k):
    return k.split("|")[0]


# ------------------------------------------------------------------ peneira
def _n(x, a, b):
    """Número entre a e b; o resto (texto, NaN, infinito, True) é recusado."""
    if type(x) not in (int, float) or not a <= x <= b:
        raise ValueError("número fora do esperado")
    return x


def _texto(x, padrao):
    if not isinstance(x, str) or not padrao.fullmatch(x):
        raise ValueError("texto fora do esperado")
    return x


def _dia(x, agora):
    d = date.fromisoformat(x)
    hoje = datetime.fromtimestamp(agora, timezone.utc).date()
    if not hoje - timedelta(days=saidas.GUARDAR_DIAS + 1) <= d <= hoje + timedelta(days=1):
        raise ValueError("dia fora do esperado")
    return d.isoformat()


def _viagem(v, agora):
    i, f = _n(v["i"], agora - voltas.GUARDAR_S, agora + 3600), _n(v["f"], 0, agora + 3600)
    c, t = _n(v["c"], voltas.PASSO_M, 300000), v["t"]
    if not 0 <= f - i <= 12 * 3600 or not isinstance(t, list) or abs(len(t) - c // voltas.PASSO_M - 1) > 1:
        raise ValueError("viagem estranha")
    feita = {"k": _texto(v["k"], _CHAVE), "v": _texto(v["v"], _VEICULO), "i": round(i), "f": round(f),
             "c": round(c), "t": [None if m is None else int(_n(m, -1500, 1500)) for m in t]}
    if isinstance(v.get("x"), list) and isinstance(v.get("g"), list):       # saídas da rota (`desvios`)
        nada = lambda x, *lim: None if x is None else round(_n(x, *lim))    # noqa: E731
        feita["x"] = [[round(_n(s0, 0, c + 1)), nada(s1, 0, c + 1), round(_n(t0, -43200, 43200)),
                       nada(t1, -43200, 43200),
                       [[round(_n(a, -90, 90), 5), round(_n(b, -180, 180), 5), round(_n(s, -43200, 43200))]
                        for a, b, s in pts[:voltas.MAX_DESVIO]]]
                      for s0, s1, t0, t1, pts in v["x"][:voltas.MAX_SAIDAS]]
        feita["g"] = [[round(_n(a, 0, c + 1)), round(_n(b, 0, c + 1))] for a, b in v["g"][:200]]
    return feita


def _previsao(a, agora):
    x = a["x"]
    if not isinstance(x, list) or len(x) > 40:
        raise ValueError("entradas estranhas")
    vid, ini = _texto(a["v"], re.compile(r"[\w.\-]{1,20}\|\d{9,11}")).split("|")
    return {"ts": round(_n(a["ts"], agora - previsoes.GUARDAR_S, agora + 3600)), "v": f"{vid}|{ini}",
            "k": _texto(a["k"], _CHAVE), "m": _n(a["m"], 100, 50000), "d": _dia(a["d"], agora),
            "b": _n(a["b"], 1, 6 * 3600), "r": _n(a["r"], 1, 6 * 3600), "x": [_n(y, -50, 50) for y in x]}


def _saida(d, agora):
    return {"s": [int(_n(m, 0, 1439)) for m in d["s"][:300]], "h": sorted({int(_n(h, 0, 23)) for h in d["h"]})}


def _tempo(d, agora):
    t = {}
    for c, (m, s) in d["t"].items():
        t[_texto(c, re.compile(r"\d{1,4}\|(\d|1[01])"))] = [
            _n(m, 0, 2 * tempos.MEMORIA_M), _n(s, m / tempos.VEL_MAX_MS * .99, 1e6)]
    return {"ts": round(_n(d["ts"], agora - tempos.TTL_S, agora + 3600)), "t": t}


def _celulas(d, agora):
    feitas = {_texto(c, _CELULA): [int(_n(n, 1, 1e7)), round(_n(ts, 0, agora + 3600))]
              for c, (n, ts) in d.items() if ts > agora - percurso.TTL_AMOSTRA}
    if len(feitas) > 2 * percurso.MAX_CELULAS:
        raise ValueError("células demais")
    return feitas


def _lista(itens, f, agora, maximo):
    feitos = []
    for x in itens if isinstance(itens, list) else []:
        try:
            feitos.append(f(x, agora))
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
    return sorted(feitos, key=lambda x: x.get("ts") or x["i"])[-maximo:]


def _mapa(d, f, agora, chave=lambda k, agora: _texto(k, _CHAVE), maximo=MAX_ITINERARIOS):
    feitos = {}
    for k, v in d.items() if isinstance(d, dict) else ():
        try:
            valor = f(v, agora)
            if valor and len(feitos) < maximo:
                feitos[chave(k, agora)] = valor
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            continue
    return feitos


def _limpo(p, agora):
    """Só os campos conhecidos, com valores possíveis. Vale para o que sai e para o que entra."""
    return {
        "formato": FORMATO, "v": VERSAO,
        "origem": _texto(p["origem"], _ORIGEM), "cidade": _texto(p["cidade"], re.compile(r"[0-9a-f]{16}")),
        "app": _texto(p.get("app") or "0", re.compile(r"[\d.]{1,12}")),
        "criado": round(_n(p["criado"], 1.7e9, agora + 86400)),
        "metros": _mapa(p.get("metros"), lambda m, _: round(_n(m, 100, 300000)), agora),
        "viagens": _lista(p.get("viagens"), _viagem, agora, MAX_VIAGENS),
        "previsoes": _lista(p.get("previsoes"), _previsao, agora, previsoes.MAX_ARQ),
        "saidas": _mapa(p.get("saidas"), lambda d, a: _mapa(d, _saida, a, _dia), agora),
        "olhadas": _mapa(p.get("olhadas"), lambda h, _: sorted({int(_n(x, 0, 23)) for x in h}), agora, _dia),
        "tempos": _mapa(p.get("tempos"), _tempo, agora),
        "caminho": _mapa(p.get("caminho"), _celulas, agora),
    }


def _resumo(p):
    ks = {v["k"] for v in p["viagens"]} | {a["k"] for a in p["previsoes"]} | set(p["saidas"]) \
        | set(p["tempos"]) | set(p["caminho"])
    n = {}
    for v in p["viagens"]:
        n[linha(v["k"])] = n.get(linha(v["k"]), 0) + 1
    dias = {d for x in p["saidas"].values() for d in x} | {a["d"] for a in p["previsoes"]}
    return {"origem": p["origem"], "criado": p["criado"], "app": p["app"],
            "linhas": [{"linha": s, "viagens": n.get(s, 0)} for s in sorted({linha(k) for k in ks})],
            "viagens": len(p["viagens"]), "comparacoes": len(p["previsoes"]), "dias": len(dias),
            "de": min(dias, default=None), "ate": max(dias, default=None)}


# ----------------------------------------------------------------- exportar
def _meu(linhas, agora):
    """O pacote com o que este app viu; `linhas` None leva todas."""
    serve = lambda k: linhas is None or linha(k) in linhas          # noqa: E731
    viagens = [v for v in voltas.minhas() if serve(v["k"])]
    dias = saidas.minhas()
    olhadas = {}                    # sem isto, uma hora sem ônibus pareceria hora sem olhar
    for d in dias.values():
        for dia, x in d.items():
            olhadas.setdefault(dia, set()).update(x["h"])
    metros = {v["k"]: v["c"] for v in viagens}
    p = {"origem": origem(), "cidade": _cidade(), "app": _versao_app(), "criado": agora, "viagens": viagens,
         "previsoes": [a for a in previsoes.do_disco() if serve(a["k"])],
         "saidas": {k: d for k, d in dias.items() if serve(k)},
         "olhadas": {d: list(h) for d, h in olhadas.items()},
         "tempos": {k: d for k, d in tempos.minhas().items() if serve(k)},
         "caminho": {k: d for k, d in percurso.minhas().items() if serve(k)}}
    for k in {*p["saidas"], *p["tempos"], *p["caminho"]}:
        m = api.metros_guardados(k.split("|")[1])
        if m:
            metros[k] = m
    return _limpo({**p, "metros": metros}, agora)


def exportar(linhas=None):
    """(nome do arquivo, bytes)"""
    agora = time.time()
    p = _meu(linhas, agora)
    if not _resumo(p)["linhas"]:
        raise Recusado("Ainda não há nada para exportar nessas linhas.")
    nome = unicodedata.normalize("NFD", api.cidade_atual()["nome"]).encode("ascii", "ignore").decode().lower()
    nome = re.sub(r"[^a-z0-9]+", "-", nome).strip("-") or "cidade"
    dados = gzip.compress(json.dumps(p, separators=(",", ":")).encode(), 6)
    return f"bus-tracker-{nome}-{date.fromtimestamp(agora).isoformat()}.json.gz", dados


# ----------------------------------------------------------------- importar
def _abrir(dados):
    if len(dados) > MAX_ENVIO:
        raise Recusado("O arquivo é grande demais.")
    if dados[:2] == b"\x1f\x8b":
        d = zlib.decompressobj(31)
        try:
            dados = d.decompress(dados, MAX_ABERTO)
        except zlib.error:
            raise Recusado("O arquivo está estragado.")
        if d.unconsumed_tail:
            raise Recusado("O arquivo é grande demais.")
        if not d.eof:
            raise Recusado("O arquivo está incompleto.")
    try:                            # o Safari às vezes descompacta sozinho: aceita o JSON puro
        p = json.loads(dados)
    except (ValueError, RecursionError):
        raise Recusado("Esse arquivo não é do Bus Tracker, ou está estragado.")
    if not isinstance(p, dict) or p.get("formato") != FORMATO:
        raise Recusado("Esse arquivo não é do Bus Tracker.")
    return p


def conferir(dados):
    """(pacote limpo, resumo para a tela), ou levanta `Recusado`. Não guarda nada."""
    p = _abrir(dados)
    if p.get("v") != VERSAO:
        raise Recusado("O arquivo veio de outra versão do Bus Tracker. Atualize o app e tente de novo.")
    if p.get("cidade") != _cidade():
        raise Recusado("O arquivo é de outra cidade.")
    try:
        p = _limpo(p, time.time())
    except (ValueError, KeyError, TypeError, OverflowError):
        raise Recusado("O arquivo está estragado.")
    if p["origem"] == origem():
        raise Recusado("Esse arquivo saiu deste mesmo app.")
    r = _resumo(p)
    if not r["linhas"]:
        raise Recusado("O arquivo não tem nada que ainda sirva.")
    r["troca"] = next((x["criado"] for x in _aplicado["resumos"] if x["origem"] == p["origem"]), None)
    return p, r


def _dir():
    return os.path.join(DIR_DADOS, "importados")


def _arq(quem):
    return os.path.join(_dir(), _texto(quem, _ORIGEM) + ".json.gz")


def importar(dados):
    """Guarda o arquivo, no lugar do anterior da mesma origem, e já passa a usar."""
    with _lock:
        p, r = conferir(dados)
        if not r["troca"] and len(_aplicado["resumos"]) >= MAX_ORIGENS:
            raise Recusado(f"Já há {MAX_ORIGENS} arquivos importados. Remova um antes.")
        os.makedirs(_dir(), exist_ok=True)
        arq = _arq(p["origem"])
        with open(arq + ".novo", "wb") as f:
            f.write(gzip.compress(json.dumps(p, separators=(",", ":")).encode(), 6))
        os.replace(arq + ".novo", arq)
        aplicar()
        return r


def remover(quem):
    with _lock:
        try:
            os.remove(_arq(quem))
        except (OSError, ValueError):
            return False
        aplicar()
        return True


def _importados():
    """Os pacotes desta cidade, do mais novo para o mais velho."""
    feitos, cidade = [], _cidade()
    try:
        nomes = [n for n in os.listdir(_dir()) if n.endswith(".json.gz")]
    except OSError:
        return []
    for n in nomes:
        try:
            with gzip.open(os.path.join(_dir(), n), "rb") as f:
                p = _limpo(json.load(f), time.time())       # de novo: o que venceu sai
            if p["cidade"] == cidade:
                feitos.append(p)
        except Exception as e:
            log.warning("importado %s não abriu: %s", n, e)
    return sorted(feitos, key=lambda p: -p["criado"])


# -------------------------------------------------------------------- usar
def _mudou(p):
    """Itinerários cujo traçado aqui tem outro tamanho: a cidade mudou a rota."""
    fora = set()
    ks = {v["k"] for v in p["viagens"]} | {a["k"] for a in p["previsoes"]} \
        | set(p["saidas"]) | set(p["tempos"]) | set(p["caminho"])
    for k in ks:
        aqui, la = api.metros_guardados(k.split("|")[1]), p["metros"].get(k)
        if aqui and la and abs(aqui - la) > MUDOU_M:
            fora.add(k)
    return fora


class _Vistas:
    """Intervalos em que cada ônibus já foi visto num itinerário."""

    def __init__(self):
        self.d = {}

    def nova(self, k, v, a, b):
        """True, e anota, se o ônibus ainda não aparece aí entre a e b."""
        xs = self.d.setdefault((k, v), [])
        i = bisect.bisect_left(xs, (a, b))
        # a viagem de um ônibus não cruza outra dele mesmo: basta olhar as vizinhas
        if (i and xs[i - 1][1] >= a) or (i < len(xs) and xs[i][0] <= b):
            return False
        xs.insert(i, (a, b))
        return True


def aplicar():
    """Relê os importados e entrega a cada módulo a parte de fora, sem o que já é daqui."""
    with _lock:
        pacotes = _importados()
        viagens, amostras, fontes, tempo, caminho, resumos = [], [], [], {}, {}, []
        vistas, anotadas = _Vistas(), {}
        if pacotes:
            for v in sorted(voltas.minhas(), key=lambda v: v["i"]):
                vistas.nova(v["k"], v["v"], v["i"], v["f"])
            for a in previsoes.do_disco():
                anotadas.setdefault((a["k"], a["v"].split("|")[0]), []).append(a["ts"])
            for xs in anotadas.values():
                xs.sort()
        for p in pacotes:
            mudou = _mudou(p)
            novas = [v for v in p["viagens"] if v["k"] not in mudou and vistas.nova(v["k"], v["v"], v["i"], v["f"])]
            viagens += novas
            desta = {}
            for a in p["previsoes"]:
                quem = (a["k"], a["v"].split("|")[0])
                xs = anotadas.get(quem, ())
                i = bisect.bisect_left(xs, a["ts"] - MESMA_S)
                if a["k"] in mudou or (i < len(xs) and xs[i] <= a["ts"] + MESMA_S):
                    continue
                desta.setdefault(quem, []).append(a["ts"])
                amostras.append(a)
            for quem, ts in desta.items():      # só agora: as deste arquivo não se excluem
                anotadas[quem] = sorted([*anotadas.get(quem, ()), *ts])
            fontes.append({"linhas": {k: d for k, d in p["saidas"].items() if k not in mudou},
                           "olhadas": p["olhadas"],
                           "voltas": min((v["i"] for v in p["viagens"]), default=None)})
            for k, d in p["tempos"].items():
                if k not in mudou:
                    soma = tempo.setdefault(k, {})
                    for c, (m, s) in d["t"].items():
                        x = soma.setdefault(c, [0.0, 0.0])
                        x[0] += m
                        x[1] += s
            for k, d in p["caminho"].items():
                if k not in mudou:
                    soma = caminho.setdefault(k, {})
                    for c, (n, ts) in d.items():
                        x = soma.setdefault(c, [0, 0])
                        x[0], x[1] = x[0] + n, max(x[1], ts)
            resumos.append({**_resumo(p), "usadas": {
                "viagens": len(novas), "comparacoes": sum(map(len, desta.values())),
                "mudou": sorted({linha(k) for k in mudou})}})
        voltas.por_de_fora(viagens)
        previsoes.por_de_fora(amostras)
        saidas.por_de_fora(fontes)
        tempos.por_de_fora(tempo)
        percurso.por_de_fora(caminho)
        _aplicado.update(ts=time.time(), resumos=resumos)


def manter():
    """De tempos em tempos: tira o que venceu e o que este app acabou vendo também."""
    if not 0 <= time.time() - _aplicado["ts"] < MANTER_S:
        aplicar()


# -------------------------------------------------------------------- tela
def tela():
    n, dias = {}, {}
    for v in voltas.minhas():
        n[linha(v["k"])] = n.get(linha(v["k"]), 0) + 1
    for k, d in saidas.minhas().items():
        dias.setdefault(linha(k), set()).update(d)
    linhas = {linha(k) for k in voltas.chaves() | saidas.chaves() | tempos.chaves() | set(percurso.resumo())}
    todos = set().union(*dias.values())
    return {"ok": True, "cidade": api.cidade_atual()["nome"], "max": MAX_ENVIO,
            "linhas": [{"linha": s, "viagens": n.get(s, 0), "dias": len(dias.get(s, ()))} for s in sorted(linhas)],
            "de": min(todos, default=None), "ate": max(todos, default=None), "importados": _aplicado["resumos"]}

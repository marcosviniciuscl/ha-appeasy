"""Feriados: nesses dias o ônibus roda como num domingo, não como num dia útil."""

from datetime import date, timedelta
from functools import lru_cache

from app.base import siumobile as api

FIXOS = {(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)}
# estaduais e municipais: só das cidades conferidas
LOCAIS = {"feira_de_santana": {(6, 24), (7, 2), (7, 26)}}


@lru_cache(maxsize=16)
def _sexta_santa(ano):
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mes, dia = divmod(h + m - 7 * n + 114, 31)
    return date(ano, mes, dia + 1) - timedelta(days=2)


def eh_feriado(dia):
    md = (dia.month, dia.day)
    if md in FIXOS or md in LOCAIS.get(api.cidade_atual()["chave"], ()):
        return True
    s = _sexta_santa(dia.year)
    return md == (s.month, s.day)

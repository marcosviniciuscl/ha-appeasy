import pytest

import consultas
import guardado


@pytest.fixture(autouse=True)
def disco_limpo(monkeypatch, tmp_path):
    """O que um teste guarda em disco não chega ao outro."""
    monkeypatch.setattr(guardado, "DIR", str(tmp_path / "guardado"))
    monkeypatch.setattr(guardado, "_desde", 0.0)
    monkeypatch.setattr(consultas, "ARQ", str(tmp_path / "consultas.json"))
    monkeypatch.setattr(consultas, "_dias", {})
    guardado.limpar()
    yield
    guardado.limpar()

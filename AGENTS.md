# Instruções para agentes

Repositório de Apps do Home Assistant. Cada pasta é um App independente, com seu
`config.yaml`, `DOCS.md` e `CHANGELOG.md`.

1. Leia o `AGENTS.md` da pasta do App antes de mudar algo: `bus_tracker/AGENTS.md`
   ou `ha-concierge/AGENTS.md`. Mexa só no App pedido.
2. Textos, comentários e commits em português do Brasil.
3. A `main` é o que o Home Assistant instala. Trabalhe em branch e só publique com o
   ok do dono, com `version` e `CHANGELOG.md` atualizados.
4. Nunca coloque no Git tokens, senhas, endereços ou localização de moradores. Os
   dados de cada App ficam em `/data`.
5. Rode os testes do App e diga o que só dá para confirmar num Home Assistant real.

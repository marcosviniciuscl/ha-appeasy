# Bus Tracker: guia para agentes

App do Home Assistant (Python 3, só `requests`) que lê os ônibus do SIUMobile e
guia a pessoa até descer. O comportamento para o usuário está em `DOCS.md`.

## Onde fica cada coisa

O código fica em `app/`, numa pasta por assunto. Na raiz ficam só o que o Home Assistant lê (`config.yaml`,
`Dockerfile`, `run.sh`, `DOCS.md`, `CHANGELOG.md`, ícones) e os testes. `app/main.py` liga tudo.

Importe sempre pelo caminho inteiro (`from app.memoria import voltas`). `base` não importa nenhuma outra pasta. Arquivo
novo entra na pasta do assunto dele. Evite pasta nova: a ideia é ter poucas.

**`app/motor/`**: o coração: lê os ônibus, escolhe, avisa e conduz a viagem

| Arquivo | Papel |
| --- | --- |
| `engine.py` | `Motor`: junta as partes abaixo e guarda o estado, as pessoas, os eventos do HA e o que a tela recebe |
| `leitura.py` | Lê a cidade a cada ciclo: posições, itinerários e paradas |
| `previsao.py` | Em quantos minutos o ônibus chega (`_eta`, `_minutos`) e a próxima saída |
| `escolha.py` | O ponto e o ônibus de cada trajeto (`calcular_trajeto`, `_melhor_parada`) |
| `espera.py` | Do horário do trajeto ao embarque (`situacao`, `ocorrencia`, `detectar_embarque`) |
| `cartao.py` | Cota, alertas e o cartão da viagem (`_notificar`, `_cartao`) |
| `a_bordo.py` | A viagem até descer (`tick_rastreios`, `_tick_a_bordo`) |
| `comum.py` | Os limites do motor e as contas pequenas que as partes dividem |

As partes são classes que `Motor` herda: `self` é o motor inteiro, com um estado só, criado em `engine.py`. Limite novo
vai para `comum.py`. Parte que usa `datetime` precisa importá-lo com `from datetime import datetime`: é por esse nome que o
`Mundo` dos testes troca o relógio.

**`app/viagem/`**: as regras da viagem e o que é da pessoa

| Arquivo | Papel |
| --- | --- |
| `viagem.py` | Regras puras: janela do horário, zona de saída, embarque |
| `embarque.py` | Filtro de estados que calcula a chance de embarque; em teste, só grava (`/data/embarque.jsonl`) |
| `no_onibus.py` | Com a tela aberta, pergunta se a pessoa está num ônibus e começa a viagem pelo "Sim" |
| `outro.py` | Pessoa em outro transporte (van, carona): quando entra, quando sai e a chegada pelo ritmo do GPS |
| `provisorio.py` | Embarque provisório: quando assumir que a pessoa subiu, confirmar com uma posição e desfazer |
| `rotina.py` | Reconhece as viagens de ônibus no histórico do GPS, aprende as linhas e sugere o trajeto (`/data/rotina.json`) |
| `caminhada.py` | Metros que faltam a pé e ritmo, pelo contador de passos (`/data/caminhadas.json`) |
| `diario.py` | Previsto e real de cada viagem (`/data/diario.json`) |
| `avisos.py` | Último ônibus, linha parada, comparação de linhas, contato e resumo |
| `entidades.py` | Quatro sensores por pessoa no HA, com a resposta pronta; só lê o que `_avaliar` calculou |

**`app/memoria/`**: o que o App aprende dos ônibus

| Arquivo | Papel |
| --- | --- |
| `voltas.py` | Cada viagem dos ônibus: passou, pulou ou sem leitura (`/data/voltas.jsonl`) |
| `tempos.py` | Tempo real por trecho (`/data/tempos.json`) |
| `saidas.py` | Saídas reais do terminal (`/data/saidas.json`) |
| `percurso.py` | Caminho real aprendido (`/data/percursos.json`) |
| `desvios.py` | Caminho real fora do traçado: agrupa as saídas da rota, percentual, forma e tempo (`/data/desvios.json`) |
| `tracado.py` | A rota encaixada nas ruas, só para o desenho (`/data/guardado/ruas`) |
| `variacoes.py` | Variações da linha com o traçado idêntico, que aprendem juntas |
| `acesso.py` | Ônibus que ainda vem por fora do traçado: onde entra e em quanto tempo (`/data/acessos.json`) |
| `calcadas.py` | As paradas de cada variação na calçada certa, quando a cidade cadastra as do sentido contrário |
| `cidade.py` | Itinerários de todas as linhas da cidade, consultados aos poucos (`/data/linhas_cidade.json`) |
| `chance.py` | Chance e hora provável num ponto, de `voltas` e `saidas`; só lê |
| `semgps.py` | Ônibus sem GPS confirmado pela pessoa: o "talvez passe" e o dia que não conta como falta (`/data/semgps.json`) |
| `aprendizado.py` | Junta tudo para Linhas > Memória; só lê |
| `compartilhar.py` | Exporta e importa o que foi visto dos ônibus (`/data/importados/`) |

**`app/rede/`**: a rede neural e os outros modelos

| Arquivo | Papel |
| --- | --- |
| `previsoes.py` | Anota previsto x real por ônibus (`/data/previsoes.jsonl`) e aplica o modelo em uso |
| `modelos.py` | Usa, valida e troca os modelos (`/data/modelos.json`, `modelos_estado.json`); sem numpy |
| `treino.py` | Treina árvores e rede num processo à parte; único que usa numpy |
| `acertos.py` | O que a tela Rede neural mostra das comparações gravadas; só lê |

**`app/painel/`**: a tela e o que ela pede

| Arquivo | Papel |
| --- | --- |
| `webapp.py` | API do painel; `painel()` junta a página |
| `pontos.py` | Pontos perto da pessoa, o que vem em cada um e os dois lados da rua; não avisa nada |
| `planejador.py` | Rota até um lugar, com a confiança de cada parte; não avisa nem cria viagem |
| `lugares.py` | Destinos: zonas do HA, pontos e endereço (Nominatim, só a pedido) |
| `inicio.py` | Primeiro uso: o que já vem preenchido, as linhas da casa ao destino e o trajeto sem linha (`completar`) |
| `web/index.html` | O HTML das telas (sem build) |
| `web/estilo.css` | O estilo; as cores são variáveis no `:root` |
| `web/js/` | O código das telas: `base` (menu, abas, estado, cidade), `trajetos`, `mapa`, `viagem` (ônibus aberto e a viagem de agora), `pontos`, `rota`, `rotinas`, `mais` (linhas, pessoas, avisos, diário, modelos), `memoria`, `campos` (selects e buscas), `inicio` (primeiro uso e a partida) |
| `web/rede.js` | Tela Rede neural: a conta refeita no aparelho (`RedeConta`) e os desenhos |

O servidor troca cada `/*junta:arquivo*/` do `index.html` pelo arquivo e entrega uma página só. Os arquivos de `js/` formam um
`<script>` único, na ordem do `index.html`: uma parte enxerga o que as outras declaram, e `inicio.js` fica por último. Arquivo
novo precisa da linha dele no `index.html` (`test_painel` confere).

**`app/base/`**: o que todos usam: disco, geometria e a conversa com o HA, a cidade e os mapas

| Arquivo | Papel |
| --- | --- |
| `store.py` | Configuração e padrões (`/data/bus_tracker.json`) |
| `guardado.py` | Cache em disco do que quase não muda (`/data/guardado/`) |
| `consultas.py` | Conta as consultas por tipo e hora (`/data/consultas.json`) |
| `geo.py` | Geometria: distância, rumo e projeção no traçado |
| `siumobile.py` | Cliente da API da cidade |
| `ha.py` | REST e eventos do Home Assistant |
| `clima.py` | Chuva, nuvens, temperatura e vento por hora, da entidade de clima do HA (`/data/clima.json`) |
| `rotas.py` | Caminhada por ruas (OSRM) |
| `vias.py` | Se o ponto fica numa via expressa (Nominatim, só a posição do ponto) |
| `feriados.py` | Feriado conta como domingo em `saidas.tipo_do_dia` |

**`app/simulador/`**: o modo desenvolvedor

| Arquivo | Papel |
| --- | --- |
| `simulacao.py` | Modo desenvolvedor: lista as viagens, copia os dados e abre o simulador; repassa `/sim/...` |
| `simulador.py` | Processo à parte: o mesmo `Motor` com relógio, HA e cidade de mentira |

`main.py` roda dois laços: 30 s (`ciclo`, `avaliar_trajetos`) e 15 s
(`tick_rastreios`). O primeiro escolhe o ônibus e escreve o cartão da espera; o
segundo detecta embarque, passagem no ponto e chegada.

## Regras que custaram caro

1. O iPhone manda GPS a cada 1 a 5 min em movimento e pode ficar 15 min ou mais
   mudo parado. A atividade fica "Unknown" com frequência. Nunca exija leituras
   seguidas em poucos segundos; compare cada posição com a do ônibus **naquele
   instante**.
2. O app do HA aceita 500 notificações por dia por celular, somando tudo. Todo
   envio passa por `_notificar`. Fora da janela do trajeto, nenhum envio, com duas exceções em
   `avisos.py`: o último ônibus (uma vez por noite) e o resumo de sábado (sem som).
3. Toda decisão de horário passa por `situacao()`. Não compare horas em outro lugar.
4. Uma viagem tem um cartão (`_cartao`, tag `onibus_viagem_<id>`), que é uma
   notificação comum trocada pela tag. Live Activity foi removida: no iPhone ela pode
   não aparecer ou congelar sem erro no HA (home-assistant/iOS #6332, #6455). "Em X min" no texto só com `{em}`,
   que faz o cartão ser reenviado conforme o tempo passa.
   No iPhone, som e urgência vão em `push` (`sound`, `interruption-level`) e o toque
   em `url`; `clickAction` e `alert_once` são do Android. O toque abre `/app/<slug>`,
   nunca o endereço do ingress.
5. A API da cidade falha e devolve listas vazias. Ausência momentânea não encerra
   viagem, e resposta vazia não fica em cache longo.
   Ela também repete a mesma posição do ônibus por muitos minutos, com `em_movimento`
   ligado. Posição repetida não prova que a pessoa desceu (`viagem.onibus_sem_sinal`)
   nem que o ônibus parou: `_eta()` desconta esse tempo (`_sem_sinal`). A lista de
   itinerários também volta incompleta; `_itinerarios` junta, não substitui.
6. Previsão de chegada sai só de `_eta()` e `_minutos()`. A bordo ela é corrigida por
   `viagem.fator_ritmo`: a velocidade do momento errou 12 min numa viagem real de 24.
7. Campo novo no trajeto precisa entrar em `_limpa_trajeto` (`webapp.py`), senão é
   descartado ao salvar. Ajuste novo precisa de padrão em `store.py`.
8. A viagem sobrevive a reinícios: `guardar_viagens` grava `/data/viagens.json` a cada
   laço e `retomar_viagens` lê ao ligar. Estado novo de viagem precisa caber em JSON e
   entrar nos dois. Estado perdido vira aviso repetido ou ônibus esquecido.
9. `_notificar` devolve `None` quando o HA não respondeu. Quem avisa só marca como
   avisado se o retorno não for `None`.
10. Não confie no `no-store`: medido no HA do dono, a resposta chega de fora com
    `max-age=3600`. Leitura do painel passa por `api()`, que torna a URL única.
11. O quadro da cidade lista saídas que não existem. Só `saidas.habituais` pode ser
    mostrado.
12. O mapa mostra a rota de um ônibus por vez. Foi pedido do dono.
    Desde a 0.535.0 só a viagem aberta em Agora é desenhada. As telas são 4 abas (`LISTA_DE` em `web/js/base.js`):
    tela nova entra como detalhe de uma delas, não como aba. Cor tem significado fixo (comentário no `:root`);
    use as variáveis, nunca cor solta. O cartão a bordo lê `proximas` de `/api/mapa`: não chame `/api/onibus`
    em laço para isso, porque essa rota consulta a cidade.
    Quem está a bordo não tem marcador próprio: `onibusComGente()` junta pessoa e ônibus em `bordo_pos`, que
    `_tick_a_bordo` calcula. Não escolha a posição de novo na tela.
    Lista do que já aconteceu mostra o mais recente em cima (pedido do dono). O que ainda vai acontecer (paradas,
    próximos ônibus, passos da rota) segue a ordem natural, e gráfico vai da esquerda para a direita.
    Exceção pedida pelo dono: as paradas do ônibus aberto sobem (`renderOnibusSel`), com o fim da linha no topo.
    Número de linha em lista vai com o nome (`nomeEDestino()`, `linhaComNome()`): quem é novo na cidade procura pelo nome.
    Os três desenhos do mapa se escolhem numa tela só, `s-marcador` (`MK_QUAIS`). O ponto é `htmlMarcaPonto()` (`marcador_pontos`).
    O desenho do ônibus é um dos 4 de `MARCAS` (`marcador_onibus`, lista também em `store.MARCADORES`). Marcador
    novo sai de `htmlMarca()`. O vermelho de "não dá tempo" é a classe `perdeu` no `#mapa`, posta em `desenharMapa`. `noTraco()` só ajusta o desenho à rota visível; as contas usam a posição original.
    As pessoas saem de `htmlPessoas()` (`marcador_pessoas`, lista em `store.MARCADORES_PESSOAS`), agrupadas pela distância na tela.
    A foto vem por `/api/foto/<id>`, que só busca `/api/image/serve/` do HA.
    No cadastro, `tj` é o trajeto aberto e `mudouTrajeto()` redesenha tudo a partir dele. Em Avisos cada toque
    salva só a chave mexida (`ajMudar`). O mapa ao lado de Trajetos usa `/api/aprendizado`, que lê o que está guardado.
13. O dono prefere tirar função a acumular ajuste. Ajuste novo só vai para o painel se a
    pessoa precisar mexer nele; o resto fica como padrão em `store.py`.
14. Fato novo da viagem (aviso, passagem, embarque, sinal) vai para o diário, que é como
    se confere se uma mudança melhorou algo numa viagem real.
15. Em `voltas.py`, "pulou" exige prova. Na dúvida (posição congelada, ônibus que sumiu)
    fica sem leitura. Dos avisos, só os de
    `avisos.py` e o tempo dos desvios confirmados (`desvios`) usam `voltas`; ligar nos outros depende do dono.
16. A `direcao` da cidade é um índice de 8 direções, não graus. A seta do mapa usa `rumo` de
    `/api/mapa`, que sai do traçado (`_rumo_mapa`).
17. A busca de paradas próximas da cidade volta vazia em alguns lugares. `pontos` junta as
    paradas dos itinerários das linhas marcadas.
18. Em `chance.py`, um dia só conta se o app olhava naquela hora, e sinal perdido antes do
    ponto não prova nada. A tela mostra a contagem de dias, nunca só um rótulo.
    Na lista, a confiança são 5 pontinhos (`chance.pontinhos`), sem nome: pedido do dono. Só em previsão sem `numVeicGestor`,
    que é o quadro da cidade; com veículo o ônibus existe. `pontos.previsto` abre os não acompanhados: 1 consulta por minuto.
19. O Nominatim aceita no máximo 1 consulta por segundo e proíbe busca a cada letra. Só
    `buscar=1` em `/api/lugares` sai do App.
20. Aviso que sai uma vez só usa `motor.feitos`, gravado com as viagens. As horas em que
    nenhuma linha tinha ônibus não ficam em `saidas.horas_olhadas`.
21. O contato do trajeto (`avisar`) é outra pessoa: só recebe o que o dono ligou ou pediu.
22. O mapa não mostra todos os pontos: o dono achou poluído. Etiqueta só onde pegar o que está
    na lista (`por_linha`); o resto só aparece bem de perto.
23. Modelo só muda previsão da linha em que foi aprovado (`modelos.avaliar`, linha por linha), com previsões anotadas
    antes do resultado. O ensaio do treino não aprova nada. A conta atual (`_minutos`,
    `tempos`) continua pura: é a régua. O modelo entra só em `_eta_da_posicao`.
24. Entrada nova do modelo muda `previsoes._entrada`, `treino.ENTRADAS` e `modelos.ENTRADAS`
    (rótulos do desenho) juntas, e `previsoes.converter` traz as gravações antigas; as de outro
    tamanho são ignoradas no treino. Modelo com outro número de entradas é descartado ao iniciar.
25. O desenho da rede (`/api/rede`) nunca inventa peso: sem treino vai só o formato. O filme é da
    primeira rede no ensaio e usa a régua dele (`regua_filme`); quem prevê são as três de `redes`.
    `web/rede.js` refaz a conta de `modelos.prever`: mudou uma, muda a outra (`tests/rede_conta.js`
    confere). Entrada nova entra também em `RedeConta.GRUPOS`, `ENT`, `deX`/`paraX` e `acertos._valores`.
26. Linha não acompanhada é conferida uma vez por semana (pedido do dono); posição ao vivo, só das
    marcadas. O itinerário só aparece quando há previsão: por isso as novas tentativas em `cidade`.
27. Toda espera da tela mostra a etapa de verdade (`planejador._Passos`), nunca uma animação só.
    Linha sem hora prevista vai em `sem_hora`, sem hora inventada.
28. `treino.py` conta o andamento pela saída padrão, uma linha JSON por passo (`_avisar`), com os
    pesos da 1ª rede para o desenho ao vivo; etapa nova muda também `modelos.ETAPAS`. Não use `print` para outra coisa ali.
29. O dono quer o mínimo de consultas à cidade. O que não muda passa por `guardado.lembrar`. Posição a
    cada ciclo só de itinerário com ônibus; os outros esperam (`SEM_ONIBUS_S`, `DESCOBRIR_S`). Consulta
    nova entra em `consultas.TIPOS`. Ciclo sem consulta não prova nada: não mexe em `vazias` nem em `erro_ciclo`.
30. O repositório é público e o arquivo exportado circula: só sai o que `compartilhar._limpo` conhece. Campo
    novo nunca pode levar dado de pessoa (`test_nada_de_pessoa_sai`). O importado fica em `_fora` de cada módulo:
    não vai para o disco dele, não é reexportado, não aprova modelo (`notas`), não aumenta consultas nem
    entra em `avisos.py` (`minhas=True`). `chaves()` é só o que este app viu.

31. Um desvio não troca o `s` da rota: `voltas`, `tempos` e `chance` seguem em metros do traçado oficial.
    O tempo dele fica em `tempos` ("x") e já entra em `segundos` e `medido`: não some de novo. Ao entrar ou
    sair, os trechos vizinhos são medidos de novo, porque antes a demora caía neles.
32. No percentual de `desvios`, viagem sem leitura ali não conta para nenhum lado, e viagem importada só conta
    se trouxer `x`. A previsão usa só as deste app. `rotas.pelas_ruas` recebe só posição de ônibus.
33. `api.linhas_da_parada` diz a linha, não o itinerário nem o sentido: serve para mostrar e para ordenar a fila
    de `cidade`, nunca para montar rota. O símbolo de acessível é `api.acessivel` (tpAcess 4 ou 10; 0 é saída sem ônibus).
34. A caminhada até um ponto de embarque sai só de `rotas.ate_parada` (por `Motor._a_pe`), que desconfia de volta
    absurda: falta travessia no OpenStreetMap. Só usa a linha reta na mesma rua do ônibus e fora de via expressa
    (`vias.expressa`, em segundo plano, guardada 90 dias por ponto). Sem resposta, vale a rota do mapa. A calçada
    fica na marginal: por isso `vias` olha a rua de lado a lado, e não só o tipo da mais perto.
35. O ponto é escolhido por ônibus (`_melhor_parada`: folga, depois menos caminhada) e só em `calcular_trajeto`. O
    cartão copia o ponto do mapa, nunca escolhe outro, e o mapa destaca o ônibus do cartão. A previsão da cidade é
    perguntada em uma parada só por linha.
36. `embarque` roda ao lado das regras de `viagem.py` e não muda aviso nem viagem. Só passa a decidir com o ok do
    dono, depois de 20 embarques com gabarito em 5 dias (`/api/embarque`). Uma passagem do ônibus é uma chance só:
    várias leituras com os dois no mesmo lugar não podem virar certeza (`test_ficar_no_ponto_nunca_confirma`).
37. `request_location_update` não passa por `_notificar`: o servidor do HA não o conta na cota. Só vai para
    `mobile_app_*`; em outro serviço o texto apareceria. No máximo 3 por hora por pessoa, limite recomendado pela Apple.
    Viagem real nunca vira teste no repositório, que é público: use rota inventada.
38. `tracado.forma` é só desenho: cada ponto leva o `s` do traçado da cidade, e nenhuma conta usa a geometria dela.
    O serviço aceita 10 pontos por consulta; cada bloco começa preso à pista em que o anterior terminou, senão a linha
    pula entre a avenida e a marginal. A posição que a cidade manda vem grudada nos pontos do traçado dela: não serve
    para dizer em que pista o ônibus está.
39. Uma linha pode ter mais de 20 itinerários. Nunca corte a lista por número: um limite de 8
    escondia ônibus que passavam no destino. O traçado e as paradas ficam guardados por um dia. Alguns repetem os pontos do outro sentido: parada de
    itinerário sai sempre de `calcadas`, nunca direto de `api.paradas_do_itinerario`.
40. O caminho a pé sem ônibus (`mostraPe`) vale só no horário do trajeto, nunca o dia inteiro, e nunca perto do destino
    (pedido do dono). `perto_destino` também vale quando o ponto fica ao lado do destino.
41. `no_onibus` só pergunta, e em casa a tela não lê o GPS (`ler_gps`): senão o iPhone pediria a permissão ali. As posições da tela ficam em `NoOnibus.tela`, na memória: não entram em `Motor.fixes`, porque
    uma por segundo expulsaria as antigas que as regras de embarque usam, nem no disco. A pergunta espera `ATRASO_S`,
    pois a posição da cidade chega depois da do celular. Depois de uma viagem, só conta o que andarem juntos a partir dali.
    Sem os 300 m, vale o filtro de `embarque` (`provaveis`); ele nunca começa a viagem sozinho.
42. Viagem sem trajeto cadastrado ("onde você desce?") leva o trajeto dentro do rastreio, em `avulsa`. Quem percorre os
    trajetos de viagens em andamento precisa somar `Motor._avulsas()`, senão ela é encerrada.
43. Quem abriu a tela sai do `X-Remote-User-Id` do ingress, nunca do corpo do pedido (`Motor.pessoa_do_usuario`).
    A tela recebe `eu` em `/api/mapa` (`Motor.quem_abriu`): "você" e botões só com `ehMinha()`; a viagem de outra pessoa vai na
    terceira pessoa (`quemE`) e só abre com um toque. Rota nova que mexe numa viagem passa por `_de_outro`.
44. Com a pessoa no ponto, `ocorrencia` devolve o horário vencido como ativo (`r["no_ponto"]`, até `NO_PONTO_MAX_MIN`).
    Só posição nova longe do ponto conta como saída, e ainda há `SAIU_PONTO_S`: a primeira posição fora do ponto costuma
    ser a de quem acabou de embarcar. Casa e local de saída ao lado do ponto não contam como espera.
45. Ônibus que ainda não entrou no traçado tem `acesso`, e o `s` dele é onde vai entrar, não onde está: distância sai de
    `Motor._falta_m`, desenho de `_ate_o_ponto`, tempo de `_minutos_do_onibus`. Quem vai para o início (`TERMINAL_M`) não
    tem `acesso`: a hora é a da saída de lá.
46. Ponto que não está no cadastro da variação leva `cod_cidade`, a parada pela qual a cidade responde (ou `None`: não há
    previsão). `pontos.ponto` pergunta em mais uma dessas, no máximo; `proximos` em nenhuma. Lista trocada nunca corrige outra.
47. Até a pessoa confirmar a cidade, `api.liberada()` é falso e `_get` recusa toda consulta; os laços esperam. Quem já
    tinha pessoa ou trajeto nasce com `inicio.feito` (`store.carregar`): instalação antiga nunca vê o primeiro uso.
48. A tela de começo (`#ini`) tem um mapa só, que muda de lugar no HTML. Reler as linhas (`de_novo=1`) e `completar` usam
    só o que `cidade` guardou: quem consulta é a fila dela.
49. `rotina` nunca consulta a cidade nem grava o rastro do GPS. Linha aprendida só entra em `Motor.linhas_observadas`
    na hora da rotina; quem quer as que a pessoa marcou usa `linhas_marcadas`. O trajeto só nasce do toque da pessoa.
    `rotina.mapa` lê o rastro do HA na hora e só o devolve à tela; os sinais dele não entram em `chance`.
    Em `respostas`, a que tem `i` vale só para a viagem e ganha da do caminho.
50. `entidades` lê `Motor.infos`, nunca chama `calcular_trajeto` nem a cidade, e não leva posição. Avisos e tela seguem com
    `_a_pe`: só passam para `caminhada` com o ok do dono, depois de comparar as duas contas no diário (`a_pe`).
51. O contador de metros do iPhone volta a zero à meia-noite, às vezes cai 1 ou 2 m e pode atrasar uns 4 min andando.
52. A chuva (`modelos.CLIMA`) fica em zero, no treino e na previsão, até `treino.provar_clima` dar certo. O sorteio da
    prova é por dia, não por viagem: por viagem, atrasos do dia aprovavam a chuva à toa em 14% das simulações. Nuvens,
    temperatura e vento (`w` em `previsoes.jsonl`) são só gravados e não vão no arquivo exportado.
53. Embarque exige ônibus junto ou resposta da pessoa: seguir o traçado não prova nada, van e carona fazem o mesmo caminho.
    `r["outro"]` (`outro.py`) pausa a espera como `a_bordo`; quem pula um precisa pular o outro. Só entra com a cidade
    respondendo, senão todo ônibus pareceria outro veículo, e não sai só porque a chance caiu: no trânsito ela cai.
54. O que vem de `semgps` nunca vira aviso, `depois` nem opção do planejador: entra em `chance` só como leitura incerta. Se um
    ônibus com GPS passou na mesma hora, a passagem já está em `voltas` e o talvez some.
55. `variacoes` junta itinerários da mesma linha com o traçado igual ponto a ponto. `voltas`, `tempos` e `percurso` gravam
    por itinerário e só a leitura soma; `saidas` e `chance` nunca somam, porque a hora de cada variação é outra.
56. Dentro de um desvio confirmado (`desvios.certos`), `s` vai de `a` a `b` na proporção do que já foi feito dele. Distância
    entre dois `s` sai de `desvios.metros`, nunca da subtração, e o `s` de um ponto sai de `desvios.onde_para`.
    `prova` (outra variação confirma) vale só para o desenho e a distância; o tempo espera `USO_*`.
57. O menu do HA some pelo `kioskMode` que o painel do HA oferece ao iframe (`menuHA`), nunca mexendo no DOM de fora. O botão só
    aparece depois da resposta `home-assistant/properties`. A escolha é de cada aparelho (`localStorage`), não vai para `store`.
    O app do iPhone desliga o `kioskMode` a cada reconexão: o `resize` do iframe é o sinal para pedir de novo.
58. A simulação roda em outro processo porque troca `time.time` e `datetime` antes de importar o app. Ela só escreve na
    pasta temporária e nunca recebe o token do HA. Função nova que fala com o HA ou com a cidade precisa de resposta em
    `simulador.py`. Arquivo novo do aprendizado entra em `main.carregar_dados`. Na tela, "agora" é `agoraSrv()`, nunca
    `Date.now()`, e o roxo (`--sim`) só existe na simulação.
59. Nenhuma tela junta paradas (pedido do dono): `_por_codigo` só tira a repetida, e cada parada tem o próprio card. Os
    dois lados da rua só dividem o desenho: `pontos.marcar_pares` põe `par` nas paradas de `/api/pontos` e
    `/api/paradas_area`, sem consulta, e `porPar()` desenha um ícone com o número, que `abrirPar()` abre. O par exige
    "(SAIDA)" e "(CHEGADA)" ou rumo oposto (`calcadas.RUMO_OPOSTO`); mesmo nome no mesmo sentido não é par.
60. Onde o App manda subir sai de `calcadas.para_embarcar`: ponto de controle ("PC ...", `api.ponto_de_controle`, padrão por
    cidade em `CIDADES`) só entra sem parada comum a até `CONTROLE_M` na mesma rota. Distância ao traçado não acha esse erro:
    a do viaduto fica a 20 m dele. Não esconda a parada nem a junte com outra; a escolhida à mão vale sempre.
61. Todo `<select>` vira o select próprio (`aprimorarSelect`), também os que as telas desenham depois (um `MutationObserver`).
    O nativo fica escondido por baixo: a escolha muda o valor dele e dispara `change`, então tela nova continua usando
    `<select>` e `onchange` comuns. `data-t`/`data-sub` numa `<option>` dão as duas linhas. A folha (celular) e a lista
    (computador) são um painel só, `#csel-pn`; a busca aparece a partir de `CSEL_BUSCA` opções e usa `_semAcento`.

## Testar

```
cd bus_tracker
python3 -m pytest -q tests
python3 -m pyflakes app
```

Os testes simulam viagens inteiras com relógio, HA e API falsos (`Mundo`), no ritmo
real do GPS. Todo bug de aviso ou embarque ganha uma simulação. O `Mundo` falha se
o motor registrar algum erro. Mudou o painel: abra-o num navegador.

O que a simulação não prova: som e aparência das notificações no iPhone, qualidade das
previsões da cidade e a semântica de "SAÍDA: HH:MM" (tratada como hora de saída do
terminal). Diga isso ao entregar.

## Ver o app rodando

Pelo Ingress: `/api/log` (atividade), `/api/diario` (viagens passadas), `/api/aprendizado` (Linhas > Memória), `/api/mapa` (ônibus, trajetos, viagens) e
`/api/estado` (configuração). Mais > Avisos → *Log detalhado* mostra cada decisão.

## Publicar

O Home Assistant instala o que está na `main`. Cada versão muda `version` em
`config.yaml` e o `CHANGELOG.md`, e o `DOCS.md` se o uso mudar. Publicar na `main`
depende do ok do dono.

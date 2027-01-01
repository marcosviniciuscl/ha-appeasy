# Changelog

## 0.589.0

- **O ensaio do treino só usa dias encerrados.** O treino roda de madrugada, e o dia que mal começou, com um punhado de
  comparações, media sozinho o erro de cada modelo. Agora ele só entra na versão final. A aprovação por linha não muda.

## 0.588.0

- **A resposta por voz fala do ônibus que dá para pegar**: os sensores mostravam sempre o primeiro a passar, mesmo sem
  tempo de chegar a ele. Agora valem para o primeiro que ainda dá, mesmo apertado, e a frase começa pelos que você não
  alcança. Se nenhum der, fala do primeiro.
- Logo depois que o ônibus chega ao seu ponto, a frase é a mesma da tela: "Você deve estar na 059".

## 0.587.0

- **Caminhada que não era gravada**: passar perto de um ponto no meio do caminho encerrava a conta dos passos ali, e a
  caminhada até o seu ponto não era aprendida. Agora o App grava a distância até cada ponto por onde você passa.

## 0.586.0

- **Embarque provisório.** Quando o ônibus chega ao ponto (até 60 m) com você nele (até 100 m), o App assume na hora que
  você subiu: "Você deve estar na 059. Confirmando pelo GPS". Também vale se você sair do ponto em ritmo de veículo, na
  direção da rota, com o ônibus a até 2 min dali. Enquanto confirma, ele não manda correr nem troca de ponto ou de ônibus.
- **Confirma com uma posição só**, se ela mostrar você a 15 km/h ou mais, junto do ônibus, na mesma direção e a pelo menos
  50 m do ponto, mais o erro do GPS. As outras regras e o "Peguei" continuam valendo. O celular recebe um pedido silencioso
  de posição após 45 s e 2,5 min, no máximo 3 por hora. Sem confirmação em 2 min, a pergunta toca uma vez.
- **Desfaz** com o "Não peguei", se o ônibus já estiver a 300 m e uma posição nova mostrar você no ponto, ou se você
  estiver a mais de 300 m dele. Sem prova em 6 min, volta a procurar.
- O ônibus que acabou de chegar ao ponto não volta a ser "o próximo" por 30 min, mesmo que a cidade repita a posição.

## 0.585.0

- **Nada muda no uso.** Só a organização do código: os arquivos ficam em `app/`, numa pasta por assunto (motor, viagem,
  memória, rede neural, painel, base e simulador).
- O painel foi dividido em estilo e 11 arquivos de tela, e o motor em 8 arquivos. O servidor junta o painel ao entregar: a
  página é a mesma de antes, byte a byte.
- O que o App aprendeu continua em `/data`, nos mesmos arquivos.

## 0.584.0

- **Todas as listas de escolha com o mesmo visual e busca.** No celular, a lista sobe de baixo, com título e opções grandes;
  no computador, abre logo abaixo do campo. A escolhida fica em laranja, com um visto. Com 8 opções ou mais, aparece uma
  busca no topo, que ignora acentos ("clinica" acha "Clínica"). No celular, o teclado só abre se você tocar na busca.
- Vale nas 8 telas que tinham lista: no trajeto, "Saindo de" e "Quem avisar ao embarcar"; em Cidade; na simulação, "Quem
  viaja", "Sobe em" e "Desce em"; o sentido em Linhas > Memória; e as listas da Rede neural.
- **Duas linhas por opção** onde ajuda: na previsão da Rede neural, a linha em cima e a hora e a distância embaixo; nas
  paradas da simulação, o nome e a hora.
- No computador, setas, Enter e Esc funcionam na lista.

## 0.583.0

- **Os dois lados da rua num ícone do mapa.** Paradas como as do Cond. Verde Água, uma de cada lado da rua, aparecem num
  ícone só com um **2**. Um toque mostra as duas, cada uma no seu lugar, e o toque numa delas abre o card dela, só com as
  linhas daquela parada. As duas continuam separadas por dentro: é só o desenho.
- **Quem fica junto no ícone**: mesmo nome (sem "(SAIDA)" e "(CHEGADA)", acentos e abreviações) a até 150 m, ou a mesma
  rua a até 40 m quando o nome é só o endereço, e "(SAIDA)" de uma e "(CHEGADA)" da outra ou ônibus em sentido contrário.
  Usa só o que o App já guardou: não consulta a cidade.
- **Saem os botões de sentido do card** ("Terminal Central", "Aeroporto") e a busca na cidade que eles faziam. No lugar, o
  card diz "Lado da chegada" ou "Lado da saída" quando a cidade cadastrou a parada assim.
- A etiqueta do mapa deixou de juntar as linhas de dois pontos a menos de 60 m e abrir só um deles.

## 0.582.0

- **Nome curto nos botões dos dois sentidos.** O botão mostra só o lugar em que as linhas daquele lado terminam, como
  "Aeroporto" ou "Terminal Central". Antes ele juntava o nome inteiro da última parada com o nome da linha, como "Estr. do
  Aeroporto - Aeroporto / TAPERA II / TERMINAL CENTRAL - VIA SANTO ANTONIO". Linha que termina numa parada sem nome não
  entra no botão, porque o nome da linha não diz para que lado o ônibus vai.
- **O botão aberto mostra o mesmo ônibus que encabeça a lista.** Com dois ônibus quase na mesma hora, ele podia mostrar um
  e a lista começar pelo outro.

## 0.581.0

- **O App não manda mais ninguém subir num "PC".** O cadastro de Feira de Santana tem 59 paradas com nome começado em "PC",
  como **PC VIADUTO DA GETÚLIO** e **PC GARAGEM ROSA**. Pelos nomes e lugares, parecem ser pontos de controle da operação, não
  placas: 43 delas ficam a menos de 12 m de uma parada comum. A do viaduto fica a uns 20 m do caminho da linha 059, por isso
  nenhuma conta de distância mostrava que o ônibus passa por cima e não para ali.
- **A regra**: em cada itinerário, um "PC" sai da escolha automática se há uma parada comum a até 600 m dele, medidos pelo
  caminho do ônibus e antes do seu destino. Sem outra parada perto, ele continua valendo. Vale no trajeto sem ponto fixo, na
  busca de rota, no primeiro uso e na linha destacada em **Agora**.
- **Não muda**: o "PC" continua no mapa e nas listas, separado das outras paradas, e um ponto que você escolheu no trajeto é
  sempre respeitado. Nenhuma consulta a mais à cidade. Por enquanto só em Feira: em outra cidade, "PC" pode ser praça.

## 0.580.0

- **Nenhuma parada é juntada com outra.** Antes, a chegada e a saída com o mesmo nome a até 60 m viravam um ponto só, com os
  ônibus dos dois sentidos misturados numa lista. Era o caso do Cond. Verde Água, fim da linha 085, e por isso a 0.579.0
  não mostrava os botões ali. Agora cada parada da cidade aparece separada no mapa, na lista de pontos perto, na busca e
  no planejador de rota. A lista de pontos perto também deixou de juntar os dois lados da mesma rua.
- **Os botões dos dois sentidos** usam o par achado na hora do toque. "(SAIDA)" de um lado e "(CHEGADA)" do outro, com o
  mesmo nome a até 150 m, já bastam, mesmo num fim de linha em que o ônibus faz a volta. Sem esses nomes, continua valendo
  o rumo oposto dos ônibus.
- Trajetos salvos não mudam: o destino e o ponto de embarque sempre guardaram uma parada só.

## 0.579.0

- **Os dois lados do ponto no mesmo card.** Em pontos como o Cond. Verde Água, que têm uma parada de cada lado da rua, o
  card mostra um botão para cada sentido, com o destino do letreiro e um ícone, e um toque troca de lado. Antes só aparecia
  o lado que você tocou no mapa.
- **Como o App acha o outro lado**: mesmo nome (sem "(SAIDA)" e "(CHEGADA)", acentos e abreviações) a até 150 m, ou a mesma
  rua a até 40 m quando o nome é só o endereço, e algum ônibus de cada lado andando em sentido contrário. Sem o traçado de
  um dos lados, vale só "(SAIDA)" de um e "(CHEGADA)" do outro. No mesmo sentido, fica a parada mais perto; num cruzamento,
  até três sentidos.
- **O ícone sai do destino**: avião para aeroporto; terminal para terminal, estação, rodoviária e integração; saúde para
  hospital, UPA e policlínica; estudo para UEFS, universidade, faculdade, campus e IFBA; compras para shopping, mercado e
  Centro de Abastecimento; prédio para centro; casa para o resto. Vale o primeiro que bater, nessa ordem.
- **Que lado abre**: o último que você escolheu nas últimas 6 horas, neste aparelho. Sem isso, o lado em que um trajeto seu
  embarca, ou o contrário daquele em que ele desce. Senão, o lado que você tocou.
- **Consultas à cidade**: uma busca de paradas em volta do ponto, no primeiro toque, guardada por 7 dias. O par achado fica
  guardado por um dia. O botão do outro lado mostra só o ônibus que o App já acompanha ao vivo; a previsão da cidade daquele
  lado só é pedida quando você toca nele.

## 0.578.0

- **Simular uma viagem com um ônibus que já passou.** Ligue **Mais > Modo desenvolvedor** (vem desligado) e abra **Simular
  viagem**: escolha o ônibus, quem viaja, onde sobe e onde desce. O App refaz a viagem na hora em que ela aconteceu, com pausa
  e velocidade de 1x, 5x ou 20x. Dá para pegar o ônibus, perder o ônibus ou repetir o GPS real daquele dia.
- **A tela fica com faixa e borda roxas** enquanto é simulação, e cada aviso aparece no mapa em vez de ir para o celular.
- **A simulação é uma cópia separada do App**: não consulta a cidade, não avisa ninguém e não entra no que o App aprendeu. O
  App de verdade continua funcionando. Ela se fecha sozinha depois de 10 min sem a tela aberta.
- As posições vêm do histórico do Home Assistant, que guarda cerca de 10 dias.
- A opção "Simulação" agora se chama **Não enviar avisos**, que é o que ela faz.

## 0.577.0

- **O cadastro de pessoas pede o rastreador do celular.** A lista mostra só rastreadores com GPS, que informam também a
  velocidade, usada para perceber o embarque. Ao escolher o celular que recebe os avisos, o App já preenche o rastreador de
  mesmo nome.
- **Aviso para quem usa a pessoa do Home Assistant** (`person.`), que não informa a velocidade, com um botão para trocar. Quem
  já está cadastrado assim continua funcionando.

## 0.576.0

- **O ônibus aparece no ponto certo mesmo quando a cidade erra o cadastro.** Algumas variações de uma linha, como a 085 que
  vai ao aeroporto, vêm com as paradas do sentido contrário: o ônibus não aparecia no ponto em que ia passar e aparecia no do
  outro lado da rua. O App percebe pelo lado da rua e usa as paradas das variações certas da mesma linha.
- Vale para todas as linhas, no ponto, nos pontos próximos, na rota, no ônibus aberto, na viagem e nos trajetos.
- **Uma consulta a mais à cidade, no máximo, por minuto**, só com um desses pontos aberto: a previsão dessas variações fica na
  parada em que a cidade as cadastrou.

## 0.575.0

- **A tela certa para cada pessoa.** O App reconhece o usuário do Home Assistant que abriu a tela. Antes, "você" era sempre a
  primeira pessoa cadastrada, em qualquer celular.
- **Só quem viaja vê as perguntas e os botões** da própria viagem ("Peguei", "Já desci", "Parar de acompanhar"). O App também
  recusa a resposta vinda da tela de outra pessoa.
- **A viagem de outra pessoa vira uma linha em "Acompanhando"** e só abre com um toque, com o mapa e a hora em que ela desce.
- Os ônibus perto, a busca de rota e "Onde estou" partem de quem abriu a tela.
- Usuário que o App não reconhece vê as viagens pelo nome, sem botões, e um aviso de como ligar o usuário à pessoa.

## 0.573.0

- **Tela Rotinas nova**, com as mesmas peças de Trajetos e da lista de paradas: as viagens ficam por dia, com a hora, o destino
  e a duração. Toque em uma para ver o mapa, a subida, a descida e as velocidades. No computador, a lista e o detalhe ficam
  lado a lado.
- **"Não foi de ônibus"** também nas viagens que o App dá como certas, com **Desfazer**.
- **A resposta vale só para aquela viagem.** Antes valia para todas as do mesmo caminho, e um "não" de carro apagava as de
  ônibus. A pergunta "Você faz este caminho de ônibus?" continua valendo para o caminho.
- **Espera no ponto corrigida**: ficar 60 min ou mais perto de um ponto é um lugar, não uma espera. O App só contava até a última
  posição do GPS ali; agora conta até a saída. As viagens já guardadas são corrigidas ao iniciar.

## 0.572.0

- **Confiança em 5 pontinhos** embaixo de "previsto", no ponto aberto e na lista perto de você. Previsto é a hora do quadro da
  cidade, ainda sem ônibus; os pontinhos dizem em quantos dias parecidos ele passou mesmo. Vazios: o App não tem dias para contar.
- Ônibus de verdade que o App não acompanha agora aparece como **a caminho**, sem pontinhos.
- **Toque em qualquer ônibus do ponto** para ver a rota e as paradas. O "a caminho" mostra também onde ele está, com uma consulta
  à cidade por minuto enquanto fica aberto.
- O mesmo ônibus não aparece mais duas vezes, pelo quadro e ao vivo.

## 0.571.0

- **A barra do Home Assistant não volta mais no iPhone** quando você sai do app do Home Assistant e abre de novo. Ele desliga
  o modo que esconde a barra a cada reconexão; agora o App percebe e esconde outra vez.
- **O menu do Home Assistant já começa escondido**, no computador e no celular. O botão no canto esquerdo do topo mostra.
  Quem já tinha escolhido começa pelo padrão novo. No primeiro uso, o menu fica à mostra até o passo a passo acabar.

## 0.570.0

- **Paradas do ônibus de baixo para cima**: o fim da linha no topo, o ônibus embaixo e, depois dele, as que já passaram,
  juntas numa linha. "O ônibus está aqui" separa o que falta do que já passou.
- **Um formato só de tempo**: "em 7 min" é quanto falta para o ônibus chegar à parada.
- **Seu ponto em destaque** e sempre à vista. Sem viagem nem ponto aberto, vale o ponto perto de você onde ele passa.
- No mapa, o trecho que o ônibus aberto já fez fica com a cor mais fraca.

## 0.569.0

- **Botão para esconder o menu do Home Assistant**, no canto esquerdo do topo. No computador some o menu lateral; no celular,
  a barra "☰ Bus Tracker". O mesmo botão mostra de novo.
- No celular, com a barra escondida, o botão abre o menu do Home Assistant por cima do App. A barra volta em
  **Mais > Esconder o menu do HA**.
- A escolha vale só no aparelho em que foi feita. Ao sair do App, o menu volta sozinho.

## 0.568.0

- **A 085 para o aeroporto passa por cima do viaduto**: a cidade divide essa viagem em várias variações com o mesmo desenho
  errado, e o App aprendia cada uma em separado. Agora as de caminho idêntico somam viagens, tempos e desvios. As saídas do
  terminal e a chance de passar continuam separadas, porque dependem do horário de cada uma.
- **Desvio já conhecido vale mais cedo no desenho**: se ele segue ruas que outra variação da linha já confirmou, deixa de ser
  tracejado sem esperar 3 dias. A previsão mantém a regra de antes: 10 viagens em 3 dias.
- **O roxo começa onde as pistas se separam**, e não depois do viaduto.
- **Pontos que só o desvio atende** entram no trajeto, com a distância e a hora contadas pelo caminho real.
- O caminho até o ponto e a rota da viagem também seguem os desvios confirmados.
- Nada disso consulta mais a cidade.

## 0.567.0

- **Tela nova da rede neural**, em **Mais > Rede neural**, com quatro abas para mexer:
  - **Previsão**: quanto ela corrigiu, se as três redes concordam e o peso de cada informação. Arraste uma e veja a hora mudar.
  - **Por dentro**: o caminho do sinal em cada neurônio e todos os pesos guardados.
  - **Treino**: as etapas ao vivo e o filme do treino, época por época.
  - **Acertos**: previsto e real, de que lado erra, onde erra mais e as seis regras de cada linha.
- Funciona também antes do primeiro treino: mostra o que já foi gravado e o que falta, sem parecer que já aprendeu.
- Caminhos diferentes da mesma linha para o mesmo destino ganham o nome de uma rua por onde só aquele passa.
- **Mais > Previsão** ficou só com o resumo, as linhas, a chuva, as trocas e os dados gravados.
- A regra que escolhe o modelo não mudou, e nada disso consulta a cidade.

## 0.566.0

- **O App aprende com os ônibus que a cidade não mostra**: quando você toca em **Estou num ônibus**, ele guarda a linha, o
  ponto e a hora, sem o caminho do GPS.
- **Talvez**: nos dias parecidos, o ponto e a tela da viagem mostram "Talvez a 059 passe às 10:13", com quem já pegou e
  quantas vezes. Fica separado do que vem ao vivo e nunca gera aviso.
- Naquele horário, o dia deixa de contar como "a linha não passou" na chance.
- **Pergunta depois da chegada**: se você chegou em outro transporte pelo caminho de uma linha, a tela pergunta se era
  ônibus. Vale por 12 horas e não gera notificação.
- Desligar o aprendizado em **Mais > Rotinas** também apaga essas passagens. Nada disso consulta a cidade.

## 0.565.0

- **Ponto de ônibus com desenho próprio** no lugar do círculo, em quatro opções: placa de ponto (padrão), gota, abrigo
  e etiqueta. Laranja é o ponto da sua viagem, vermelho quando não dá mais tempo, escuro com as linhas os que estão
  perto, e cinza os demais.
- **Mais > Desenhos no mapa** junta numa tela só o que eram Ônibus no mapa e Pessoas no mapa, e agora os pontos.
- No ponto, a foto da pessoa fica embaixo dele, para um não cobrir o outro.

## 0.564.0

- **Van, carona ou carro não vira mais ônibus**: antes, bastava andar pelo caminho de uma linha para o App dizer que você
  estava nela, mesmo sem nenhum ônibus por perto. Agora o embarque só é confirmado quando o seu GPS bate com o de um
  ônibus do mapa ou quando você confirma.
- **Em outro transporte**: quando a chance de estar em outro veículo chega a 95%, longe de todos os ônibus, a tela mostra
  isso com a chegada aproximada, e o marcador da pessoa ganha um carrinho. Andar a pé não conta.
- Os avisos de ônibus ficam em pausa e voltam se a pessoa ficar 5 min parada longe do destino.
- **Estou num ônibus** corrige quando a cidade não mostrou o ônibus: o App segue pelo caminho da linha.
- O trecho em outro transporte não conta como uso da linha em **Mais > Rotinas**.

## 0.563.0

- **Previsão do tempo no aprendizado**: em vez de "chove, sim ou não", os modelos recebem quantos mm de chuva estão
  previstos até o ônibus chegar ao ponto e quanto choveu nas últimas 2 horas (pista molhada).
- **A chuva só entra depois de provar que ajuda**: com 5 dias e 40 viagens na chuva, o App treina sem um dia de chuva por
  vez, com e sem ela, e compara os erros naquele dia. Refaz a prova toda madrugada e tira a chuva se ela deixar de ajudar.
- **Mais > Previsão > Chuva** mostra a previsão lida, quanto falta para a prova e o resultado dela.
- Nuvens, temperatura e vento ficam gravados em cada comparação, sem mudar nada, para testar depois.
- O que já foi gravado continua valendo. Se já havia um modelo treinado, o App treina outro logo depois de atualizar; até
  lá, vale a conta atual.
- Tudo vem do Home Assistant, a cada 30 min: nenhuma consulta a mais à cidade.

## 0.561.0

- **Pergunte do ônibus sem tirar o celular do bolso**: o App publica quatro sensores por pessoa no Home Assistant, para um
  assistente ligado a ele responder. `sensor.bus_tracker_<nome>` diz se dá tempo e traz a resposta pronta em `resumo`. Os
  outros são o próximo ônibus, a caminhada até o ponto e a viagem. Nenhum deles leva a sua posição.
- **Ritmo pelo contador de passos**: andando, o iPhone pode ficar 15 min sem mandar GPS, mas o contador de metros continua.
  Com 3 caminhadas do mesmo lugar ao mesmo ponto, o App sabe quantos metros você anda até lá e em que ritmo. Antes disso,
  ou por outro caminho, ele responde com uma faixa.
- Os avisos e a tela continuam com a conta de antes. O diário guarda as duas, para comparar com a hora em que você chegou.
- Nenhuma consulta a mais à cidade e nenhuma notificação a mais.

## 0.559.0

- **Mais > Rotinas mostra a viagem no mapa**, para você lembrar se foi de ônibus: o caminho do GPS por cima da rota da
  linha, a velocidade média, o pico e o tempo. A pergunta "Você faz este caminho de ônibus?" já traz o mapa da última vez.
- Três sinais ajudam a responder: se houve espera no ponto, se um ônibus da linha fez o mesmo caminho junto e se o tempo
  combina com o que a linha costuma levar. Eles não mudam a chance calculada; quem decide é a sua resposta.
- O caminho é lido do Home Assistant quando você abre a viagem e não é gravado. Depois de 10 dias, fica só a rota da linha
  com as velocidades. Nenhuma consulta a mais à cidade.

## 0.557.0

- **O App aprende as linhas que você usa e sugere o trajeto**: pelo GPS que o Home Assistant já guarda, ele reconhece as
  viagens de ônibus (onde você sobe, onde desce e a que horas) e as linhas que ligam os dois pontos. Com 3 dias parecidos,
  sugere o trajeto em **Agora** e em **Trajetos**, já preenchido. Nada é criado sem o seu toque; "Não" vale 60 dias.
- Para não confundir com carro, conta como ônibus o caminho que segue uma linha depois de uma espera no ponto. Sem
  espera vista, se o caminho se repetir, o App pergunta.
- **Linhas aprendidas** são acompanhadas sozinhas, só até 1 h antes e depois da hora da rotina. Aparecem em **Linhas** com
  a marca "aprendida", saem com um toque e também depois de 30 dias sem uso.
- **Mais > Rotinas** mostra cada viagem reconhecida, o motivo e a chance, e desliga o aprendizado de cada pessoa. O App
  guarda pontos e horas, nunca o caminho do GPS, e nada disso vai no arquivo de compartilhar.
- Reconhecer as viagens não consulta a cidade. Só o acompanhamento das linhas aprendidas consulta, e só na hora delas.

## 0.556.0

- **Primeiro uso guiado**: quem abre o App pela primeira vez confirma, em 4 passos, a casa e a cidade, o celular que
  recebe os avisos (com um aviso de teste), para onde vai e os ajustes básicos. Dá para parar no meio e continuar depois.
- **Não precisa conhecer as linhas**: a pessoa diz o destino e o App mostra os ônibus que vão da casa até lá, com número
  e nome. Se ainda não conhece alguma linha, o trajeto é salvo e as linhas entram sozinhas depois.
- **Cidade**: o App sugere a mais próxima da casa, até 50 km, e só consulta depois da confirmação. Antes ele começava em
  Feira de Santana. Se a cidade não é atendida, ele avisa.
- **Previsão do tempo**: dá para escolher qual entidade do Home Assistant o App usa.
- Quem já usa o App não vê nada disso. Outra pessoa da casa, ao abrir pela primeira vez, vê só os passos dela. Para ver de
  novo: **Mais > Rever o começo**.

## 0.555.0

- **Nome da linha junto do número**, para quem procura pelo nome e não pelo número. O nome fica em destaque e o
  destino do ônibus vem embaixo, menor. Vale em Agora, ponto, viagem, Trajetos, Linhas, rota, Histórico, Previsão e
  Compartilhar.
- No ponto, "Todas as linhas deste ponto" virou uma lista com número e nome.
- No mapa e nas notificações continua só o número. No mapa, o nome aparece ao tocar no ônibus.
- O nome vem da lista de linhas que o App já guarda: nenhuma consulta a mais à cidade.

## 0.554.0

- **Ônibus que passa no seu ponto e não aparecia**: em algumas variações da linha, a cidade deixa pontos fora da lista.
  Agora o App usa o ponto que outra variação da mesma linha tem, se a rota passar a até 15 m dele, no mesmo sentido, com
  o ponto do lado direito.
- **Hora certa para quem vem por fora do desenho da rota**: o App calcula pelas ruas o tempo até o ônibus entrar na rota
  e, depois de medir 3 viagens, usa o tempo delas. Até lá, o cartão diz que a hora é aproximada.
- Nenhuma consulta a mais à cidade.

## 0.553.0

- **"Você está na 059?" aparece mais cedo**: além dos 300 m andados juntos, a pergunta vem quando a chance de você ter
  embarcado, calculada pelo seu GPS e pelo do ônibus, chega a 95%. Ajuda quando o celular manda poucas posições. O
  cartão mostra a chance, e a viagem continua só começando com o seu "Sim".
- **A viagem não fecha mais com você no ponto**: enquanto você espera, ela segue aberta até 5 h depois do horário. Se
  você sai do ponto, o app ainda espera 10 min pelo GPS que confirma o embarque, e só então fecha. Fora do ponto,
  valem os 60 min de antes. Depois deles, o cartão no celular muda no máximo a cada 5 min.
- **GPS pedido até confirmar**: o app continua pedindo a posição ao celular até a viagem começar, no máximo 3 vezes por hora.
- **Atividade** mostra se o GPS da tela chegou ao app, foi negado ou não respondeu.

## 0.550.1

- **"Saia agora" só na hora de sair**, na notificação e na tela. Antes a notificação dizia "agora" até 2 min
  adiantada, enquanto a tela ainda contava. O aviso com antecedência continua, e a folga no ponto também.
- Depois do "Saia agora", a tela não volta a contar quando a previsão do ônibus oscila poucos minutos. Só um atraso
  maior que 6 min faz as duas voltarem a contar.

## 0.550.0

- **Pessoas no mapa com foto**, no lugar das bolas azuis. A foto é a de cada um no Home Assistant, com uma cor por
  pessoa. Quem não tem foto aparece com a inicial.
- **Juntos, um marcador só**: quem está perto na tela divide o mesmo marcador, com "Em casa" quando é o caso. Ao
  aproximar o mapa, eles se separam.
- Em **Mais > Pessoas no mapa** você escolhe entre foto com ponta (padrão), cartão e inicial. Vale para todos os
  aparelhos.
- Nenhuma consulta a mais à cidade. A foto passa pelo próprio App e não vai para nenhum outro serviço.

## 0.549.0

- **"Perguntar se estou num ônibus" vem ligada**, também em quem já usava o App. Quem não quiser desliga em
  **Mais > Avisos**, e a escolha fica guardada.
- O celular pede a permissão do GPS na primeira vez que você abre o App fora de casa. Em casa a tela não lê o GPS,
  o que também poupa bateria.

## 0.548.0

- **"Você está na 059?"**: com o app aberto, ele percebe que você e um ônibus andaram 300 m juntos e pergunta. "Sim"
  começa a viagem já a bordo, com o aviso de descer. "Não" vale por 30 min para aquele ônibus. Com dois ônibus
  juntos, você escolhe em qual está. Se ele não serve a nenhum trajeto seu, o app pergunta onde você desce.
- Depois de um "Já desci" sem querer, se vocês continuam andando juntos, ele oferece voltar à viagem.
- Vem desligada: ligue em **Mais > Avisos > Perguntar se estou num ônibus**. O celular pede permissão para ler o GPS;
  sem ela, vale a posição que o Home Assistant recebe, que demora mais.
- A posição lida pela tela fica só na memória do app, no seu Home Assistant.
- Para perguntar, nenhuma consulta a mais à cidade: só vale para ônibus que o app já acompanha. A lista de paradas,
  usada para escolher onde descer, é consultada só se ainda não estiver guardada.

## 0.547.0

- **Apertar e segurar por 2 segundos** no lugar da pergunta, com o botão enchendo enquanto você segura. Soltar antes
  não faz nada. Vale para **Já desci**, **Parar de acompanhar** (viagem e linha), **Excluir** trajeto e pessoa e
  **Remover** um arquivo importado. No teclado, segure Enter ou espaço.
- O "Voltar à viagem" por 10 minutos continua igual.

## 0.546.0

- **Cartão verde quando você está no ponto**: com o ônibus vindo e dando tempo, o cartão da viagem fica verde e
  diz "Você está no ponto certo", com o endereço. No tema claro, o verde fica só no topo.
- Ele não fica verde se o ônibus está sem sinal, se não dá mais tempo ou se a cidade não responde.
- Nenhuma consulta a mais à cidade.

## 0.545.0

- **"Já desci" pede confirmação** no app, dentro do mesmo cartão. Um toque só não encerra mais a viagem.
- **Voltar à viagem**: por 10 minutos depois do "Já desci", a tela Agora mostra o botão para continuar de onde estava,
  com os avisos de descer. No Histórico fica uma viagem só.
- Na notificação não dá para perguntar antes. Ao tocar em "Já desci" por ela, o cartão troca, sem som, por um com
  "Voltar à viagem", e some depois de 10 minutos. São até duas notificações da cota nesse caso.
- Nenhuma consulta a mais à cidade.

## 0.544.0

- **Vermelho no mapa quando não dá tempo**: se você leva mais tempo a pé até o ponto do que o ônibus para passar lá, o
  ônibus, a rota dele e o ponto ficam vermelhos, junto com o "não dá tempo" do cartão. O seu caminho a pé continua
  azul. Já no ponto, ou com a cidade fora do ar, o mapa não fica vermelho.
- Nenhuma consulta a mais à cidade.

## 0.543.0

- **Busca do mapa só com a lupa**, e Casa e o outro atalho ao lado dela, na mesma linha. Ao tocar, a lupa se abre na
  barra de busca e os atalhos descem para baixo dela. Ao voltar, tudo se fecha de novo.
- No computador, a busca abre em cima do mapa, sem cobrir o painel. Tocar no mapa ou apertar Esc fecha.

## 0.542.0

- **Caminho a pé até o ponto, mesmo sem ônibus**: no horário do trajeto, a tela Agora e o mapa mostram o ponto, o
  caminho e quantos minutos a pé, sem prometer ônibus. Em "Fico livre às", vale da hora marcada, ou de quando você
  sai do local de saída, até 1 h depois (3 h com local de saída). Perto do destino nada aparece.
- Correção: ônibus de uma variação da linha além da oitava não contava para o trajeto. A 085 tem mais de 20, e os
  que seguem até o aeroporto passavam no destino sem aparecer.
- Correção: nessas variações a cidade cadastra os pontos da calçada contrária. O App indica o do lado em que o ônibus
  passa, quando outra variação no mesmo sentido tem um.
- Correção: em casa, com o ponto ao lado do destino um pouco mais perto que o próprio destino, o trajeto sugeria ônibus.
- Consultas à cidade: a lista de paradas das variações que passam no destino e antes ficavam de fora, uma vez por dia
  cada, e só se ainda não estiver guardada.

## 0.541.0

- **O mais recente em cima** também dentro de cada viagem do Histórico (o que aconteceu e os avisos enviados) e nos
  arquivos importados. As outras listas do que já aconteceu já eram assim.

## 0.540.0

- **Rota em cima da rua**: a linha era o traçado da cidade, que tem poucos pontos, corta esquinas e passa ao lado da
  via. Agora ela é encaixada nas ruas do OpenStreetMap, uma vez por itinerário, e guardada. No Viaduto Francisco
  Pinto, a ida passa por cima dele. Onde o encaixe se afasta demais ou dá uma volta, fica o traçado da cidade.
- **Trecho roxo ligado à rota**: ele começa e termina na linha laranja, sem vão. Com o desvio confirmado (3 dias e
  80% das viagens), o pedaço oficial que os ônibus não fazem fica só pontilhado.
- **Ônibus preso à linha nova**, também dentro do trecho roxo.
- Distâncias, previsão e avisos continuam no traçado da cidade: nada do que foi aprendido se perde.
- Correção: trecho fora da rota com mais de 8 posições nunca era encaixado nas ruas, porque o serviço só aceita 10.
- Nenhuma consulta a mais à cidade. O serviço de rotas do OpenStreetMap recebe só o traçado da linha, em cerca de
  15 consultas por itinerário, na primeira vez que ele é desenhado e a cada 180 dias.

## 0.539.0

- **Quatro desenhos para o ônibus no mapa**, à escolha em **Mais > Ônibus no mapa**: seta de navegação (o padrão),
  disco com seta, placa com seta e ônibus visto de cima. A escolha vale para todos os aparelhos.
- O número da linha fica sempre na horizontal. Quem está a bordo aparece com a inicial junto do número.
- **Ônibus em cima da rota**: ele era desenhado no GPS cru, alguns metros para o lado, e apontava para onde a rota ia
  300 m à frente. Agora fica preso ao traço e aponta pela rua em que está. A mais de 60 m, continua fora dele.
- Nenhuma consulta a mais à cidade.

## 0.538.0

- **Embarque por probabilidade, em teste**: um filtro novo calcula a chance de você ter pegado cada ônibus e grava o
  que decidiria. Ele ainda não decide nada: as regras de sempre continuam valendo e os avisos são os mesmos.
- **GPS na hora certa**: quando um ônibus do trajeto passa por você e o celular não manda posição, o App pede uma,
  45 s e 2 min 30 s depois. Nada aparece no celular, não conta na cota de notificações, e são no máximo 3 pedidos
  por hora. As regras de sempre já aproveitam essa posição.
- Cada viagem guarda a comparação entre as regras, o filtro e o que aconteceu, em `/api/embarque`. Ficam só
  distâncias e tempos, nunca a sua posição.
- Nenhuma consulta a mais à cidade.

## 0.537.0

- **Você dentro do ônibus**: quando o App percebe que você embarcou, a bolinha azul e o ônibus viram um marcador só,
  o da linha com a sua inicial na borda. Ele fica na posição mais avançada entre o ônibus e o celular.
- O trecho já percorrido fica apagado e o que falta até descer fica forte. Os outros ônibus ficam menores.
- Duas pessoas no mesmo ônibus aparecem no mesmo marcador, com as duas iniciais.
- Se o ônibus ficar sem sinal, o marcador segue pelo celular, com o aviso "pelo celular" no mapa e no cartão. Ao
  descer, a bolinha azul volta.
- Nenhuma consulta a mais à cidade.

## 0.536.0

- **Ponto de embarque certo**: o mapa de ruas às vezes não conhece a travessia de uma avenida, e um ponto do outro
  lado, a 40 m, virava mais de 600 m de caminhada. O App mandava andar até outro e podia desistir do ônibus. Quando
  você está na rua do ônibus e a volta é absurda, vale a linha reta com folga, mais 1,5 min para atravessar.
  Com via expressa no meio, vale a rota do mapa.
- **O ponto é escolhido para cada ônibus**, pela folga entre você chegar e ele passar. Com tempo de sobra, fica o
  que pede menos caminhada.
- **Margem do GPS**: a menos de 20 m do ponto (até 50 m com GPS ruim), o App não conclui que você está do lado
  errado, a não ser em via expressa.
- **O mapa e o aviso usam o mesmo ponto e o mesmo ônibus**, e só trocam se o outro for claramente melhor.
- Nenhuma consulta a mais à cidade. O tipo da rua vem do OpenStreetMap, até 7 consultas por ponto a cada 90 dias, só
  com a posição do ponto e só quando a caminhada até ele parece absurda.

## 0.535.0

- **Quatro abas com nome**: Agora, Trajetos, Linhas e Mais, no lugar de seis ícones. Linhas junta Ônibus e Memória.
  Mais reúne avisos, pessoas, histórico, previsão, compartilhar, cidade e atividade.
- **Agora** abre pela viagem: "Saia em X min", a hora do ônibus, uma faixa com a pé, espera e ônibus, e o próximo
  se você perder este. No ônibus vira "Desça em X min", com as paradas que faltam. As perguntas e o botão de parar
  ficam ali.
- **Cores com um significado só**: laranja é o seu ônibus, azul é você, verde dá tempo, vermelho não dá.
- **Mapa escuro** no tema escuro, com o número da linha dentro do ônibus. Os seis botões viraram dois: ver todos os
  ônibus e onde estou. Saíram atualizar, zoom, alfinete e a gaveta de trajetos.
- **Rotas** com o tempo de cada parte em barras, e o passo a passo numa linha do tempo. Atalhos para Casa e outra zona.
- **Sem dados**: quando a cidade não responde, o topo e o cartão dizem desde quando, em vez de mostrar "online".
- **Computador**: o painel fica fixo à esquerda e o mapa ao lado, com lista e detalhe juntos nas outras abas.
- **Trajetos** em cartões, com hora, dias, linhas e o que está acontecendo agora. A chave liga e desliga sem abrir. O
  cadastro virou poucas linhas, com uma frase no topo que diz o que o trajeto faz. No computador, o mapa ao lado
  mostra o caminho. Agora é preciso escolher onde desce para salvar.
- **Linhas** junta o que está na rua e o que o App aprendeu: onde a linha não costuma passar, as saídas do terminal
  num gráfico com a próxima, e quanto demora em cada horário. Dá para acompanhar uma linha nova pelo campo no topo.
- **Avisos** salvam sozinhos a cada toque. Os campos de número viraram botões de menos e mais.
- **Histórico** com uma linha por viagem e quanto a previsão errou. **Previsão**, **Cidade**, **Compartilhar** e
  **Atividade** mostram o resumo primeiro e o detalhe ao tocar. Atividade filtra avisos e erros.
- Saiu "Pessoas no mapa": a escolha não mudava nada, porque o mapa sempre mostrou todas as pessoas ativas.
- Nenhuma consulta a mais à cidade: tudo sai do que o App já tem guardado.

## 0.534.0

- **Linhas do ponto**: a tela do ponto mostra todas as linhas que passam ali, mesmo sem ônibus vindo.
- **Rota até um lugar** diz quais linhas passam perto de você e do destino mas ainda não têm caminho conhecido,
  e procura essas primeiro.
- **Ônibus acessível**: o símbolo nunca aparecia, porque o App procurava o código errado. Agora vale o mesmo do
  aplicativo da cidade, no ônibus escolhido e na lista do ponto.
- Consultas à cidade: uma por ponto, guardada por 7 dias. A rota pergunta por até 8 lugares de cada lado, e só
  enquanto faltar conhecer o caminho de alguma linha.

## 0.533.0

- **Caminho real no mapa**: quando os ônibus saem do traçado da cidade no mesmo lugar, o trecho aparece em
  roxo no ônibus escolhido, com o percentual e a contagem ("100% · 8 de 8"). Com menos de 3 dias vistos ele
  fica tracejado. Viagem sem leitura ali não entra na conta. As viagens já gravadas são aproveitadas.
- **Memória > Caminho** lista todos esses trechos, com a conta de cada horário, e em quantas viagens o ônibus
  seguiu depois do ponto final.
- **Seta certa fora do traçado**: ela segue o caminho real ou o movimento do ônibus. No retorno feito mais
  adiante que o oficial, apontava para o lado contrário.
- **Previsão no desvio**: com 10 viagens em 3 dias, e 80% delas por ali, o tempo do desvio passa a ser medido à
  parte e a previsão diminui enquanto o ônibus dá a volta, em vez de ficar parada. Isso muda a hora dos avisos.
- Nenhuma consulta a mais à cidade. O desenho pelas ruas vem do serviço de rotas do OpenStreetMap, que recebe
  só posições de ônibus: uma consulta por trecho novo, repetida a cada 12 h só se falhar.

## 0.532.0

- **Compartilhar aprendizado**, em Ajustes: exporta num arquivo o que o App viu dos ônibus (viagens,
  saídas, tempos, caminho e previsto x real), com escolha das linhas. Não leva posição de pessoa, nome,
  trajeto, zona, diário nem endereço.
- **Importar o arquivo de outra pessoa da mesma cidade**: mostra o que há nele antes de usar, conta uma
  vez só o ônibus que os dois viram e fica separado do seu, com botão para remover.
- O que é importado ajuda na chance de passar, nas saídas, no caminho, no tempo dos trechos ainda não
  medidos e no treino dos modelos. Modelo continua sendo aprovado só com o que o seu App mediu, e os avisos de
  último ônibus e de linha sem ônibus continuam só com o que ele viu.

## 0.531.0

- **Menos consultas à cidade**, sem mudar a posição a cada 30 s dos ônibus que estão no mapa. Linha sem
  ônibus é procurada a cada 5 min, ou a cada 1 min perto de uma saída conhecida e no horário do trajeto.
  Itinerário sem ônibus é consultado a cada 1 min.
- **Ônibus que some no fim da linha** é procurado na hora nos outros sentidos.
- **Linhas, rotas e pontos guardados em disco**: conferidos uma vez por dia. Reiniciar o App não baixa
  tudo de novo, e uma falha da cidade não apaga o que já se sabia.
- **Caminho a pé e endereços** ficam guardados por 30 dias. Uma falha do serviço não deixa mais a linha
  reta guardada por 6 horas.
- **Ônibus aberto no mapa**: a previsão da cidade vale por 30 s, em vez de ser pedida a cada 12 s.
- **Ajustes > Consultas à cidade** mostra quantas foram por dia e por tipo, com um botão para conferir
  linhas e pontos agora.

## 0.530.0

- **Aprovação linha por linha**: o treino continua um só, mas cada linha tem o próprio placar e só usa
  o modelo que venceu nela. Entra e sai sozinho, sem mexer nas outras linhas.
- **Treino ao vivo** em Memória > Modelos: as cinco etapas, com andamento, tempo de cada uma e a curva
  de erro da rede enquanto treina. O último treino fica guardado, mesmo se falhar.
- O log registra o começo do treino e a troca de modelo de cada linha.

## 0.529.0

- **Busca de lugar com resposta em cada etapa**: mostra o que está procurando, o que achou, quando
  demora e quando falha, com botão para tentar de novo. O botão de buscar agora é grande.
- **Rota com as etapas na tela**: pontos perto, linhas que passam neles, próximos ônibus e caminhos.
- **Todas as linhas da cidade**: o App guarda por onde cada uma passa, não só as marcadas. A busca
  acha os pontos delas e mostra as linhas com aquele nome.
- **Linha que vai até lá sem hora prevista** aparece à parte, com onde pegar e onde descer.
- As linhas não marcadas são conferidas uma vez por semana. A posição ao vivo continua só nas marcadas.

## 0.528.0

- **A rede neural desenhada** em Memória > Modelos: entradas, neurônios e o peso de cada ligação.
  Toque num neurônio para ver o que ele ouve mais, e veja a última previsão passando por ela.
- **Filme do treino**: do sorteio inicial até a versão final, época por época, com o erro.
- **Erro a cada treino**: um gráfico mostra se os modelos melhoram de uma madrugada para outra.
- Antes do primeiro treino aparece só o formato da rede, com o aviso de que ela não aprendeu nada.
- **numpy no log**: ao iniciar, o App registra a versão instalada ou o erro. O resultado de cada
  treino também vai para o log.

## 0.527.1

- **Botão "Modelos" legível**: em tela larga, o botão selecionado ficava transparente sobre o
  mapa. Os botões de escolha agora têm fundo sólido, nos temas claro e escuro.

## 0.527.0

- **Chance com margem de segurança**: usa o limite inferior de Wilson (95%). "Chance alta"
  exige 16 de 16 dias, por exemplo; de 4 dias em diante pode aparecer "Chance boa". 3 de 3
  dias volta a ser "ainda aprendendo". Sábados e domingos passam a somar até 120 dias.
- **Previsto e real**: o App anota a previsão de cada ônibus e a hora em que ele passou.
- **Dois modelos aprendendo**: árvores de decisão (gradient boosting) e uma rede neural, que
  corrigem a conta atual. Treinam no próprio Home Assistant, de madrugada.
- **Só entram em uso se forem melhores**: por 5 dias e 100 viagens, erro pelo menos 5% menor,
  sem ser sorte e sem piorar os erros grandes. Se piorarem, o App volta à conta atual.
- **Memória, aba Modelos**: erro de cada um, o que falta para aprovar, erro por dia e por
  distância, o que mais pesa e a curva de treino da rede.
- **Mapa mais limpo**: só os pontos onde dá para pegar um ônibus que está na lista têm
  etiqueta, com o número das linhas. Os demais são pontinhos discretos, só bem de perto.
- **Lista por ônibus**: cada linha e destino aparece uma vez, no ponto mais perto a pé, com
  o próximo horário e o seguinte. Os pontos ficam em "Ver os pontos perto".
- A lista procura também o ponto mais perto de cada sentido das suas linhas, mesmo quando
  há outros pontos no caminho.

## 0.526.0

- **Hora de sair com antecedência**: "Saia às 17:34 (em 5 min) para pegar a 059", contando a
  caminhada. Pode chegar um pouco antes de você ficar livre. O "Saia agora" continua. O
  tempo muda em Ajustes, e 0 desliga.
- **Qual linha chega antes**: em "Fico livre", o App escolhe o ônibus que deve chegar primeiro
  ao destino, mesmo que passe depois, se o ganho for de 3 min ou mais. O cartão e o mapa dizem
  a hora de chegar e comparam com a outra linha. Antes valia o primeiro a passar.
- **Último ônibus da noite**: um aviso quando só resta mais um provável, pelo que o App viu.
  Só em trajetos com "Saio de", se você esteve lá e não chegou. Pode sair depois do horário
  do trajeto, uma vez por noite, nunca entre 1h e 5h.
- **Avisar alguém**: cada trajeto pode ter um celular que recebe a linha em que você embarcou
  e a hora prevista de chegada, em toda viagem ou só quando você tocar em Avisar.
- **Linha sem ônibus na rua**: um aviso no horário do trajeto quando a linha está há 20 min
  sem nenhum ônibus e costuma ter. Se a cidade não responde, não avisa.
- **Últimos 7 dias**: espera média, viagem mais rápida e quanto a previsão errou, em Ajustes
  e num resumo sem som no sábado de manhã.
- O último ônibus e a linha sem ônibus precisam de 3 dias parecidos gravados.

## 0.525.0

- **Para onde você vai?**: digite um endereço, escolha um lugar salvo ou toque no mapa. O
  App monta a rota: quando sair, até qual ponto andar, quanto esperar, qual ônibus pegar,
  onde descer e a hora de chegar, com até uma troca de ônibus. Dá para escolher outra hora.
- **Confiança de cada parte**: a espera e o tempo no ônibus mostram confiança alta, média ou
  baixa, e o motivo. A da rota é a da parte menos certa.
- **Pontos no mapa**: de longe aparecem só os mais perto de você. Aproximando, entram os das
  suas linhas e depois os outros, sem um cobrir o outro. Com uma rota, um ônibus ou um ponto
  aberto, os demais somem.
- O endereço digitado só é enviado, ao OpenStreetMap, quando você toca em buscar.

## 0.524.0

- **Pontos perto de você**: a aba Mapa abre com os pontos mais próximos, os minutos a pé e
  os ônibus que estão vindo em cada um. Tocar num ponto mostra tudo o que vem nele, com
  destaque para o primeiro ônibus que dá para pegar e a hora de sair a pé.
- **Costuma passar mais tarde**: hora provável e chance de cada linha marcada passar no
  ponto, contando só os dias em que o app viu ("5 de 6 dias úteis"). O quadro oficial não
  entra. Com menos de 3 dias parecidos, aparece "Ainda aprendendo".
- **Outras linhas**: aparecem com a previsão da cidade para aquele ponto.
- **Busca de pontos**: usa também as paradas de cada linha marcada. Antes, em alguns
  lugares, a cidade não devolvia nenhum ponto.
- **Feriados** passam a contar como domingo no que o app aprende, não como dia útil.

## 0.523.0

- **Responder pelo mapa**: "Peguei", "Não peguei" e "Já desci" também aparecem no mapa
  durante a viagem. No iPhone, os botões da notificação só aparecem com o dedo pressionado
  nela. Agora a pergunta diz para tocar, e o toque abre o App.

## 0.522.0

- **Seta nos ônibus do mapa**: cada ônibus tem uma seta grande apontando para onde ele
  vai, visível sem aproximar. Ela segue o caminho da linha, então continua certa com o
  ônibus parado ou sem sinal.

## 0.521.0

- **Aviso para descer com antecedência**: "Prepare-se para descer" toca quando faltam
  3 min. O tempo muda em Ajustes, e 0 desliga. Perto do ponto continua tocando "Chegando
  ao destino". Antes, só este existia, cerca de 1 min antes.
- **Previsão a bordo pelo ritmo da viagem**: usa a velocidade média desde o embarque,
  contando as paradas, em vez da velocidade do momento.
- **GPS do ônibus e do celular juntos**: vale o que mostrar a posição mais avançada no
  caminho da linha.
- **Perguntas opcionais**: quando o ônibus passa com você no ponto, o cartão pergunta se
  você pegou. Sem confirmação em 2 min, toca uma vez. A bordo e no aviso de descer há o
  botão "Já desci", e a hora fica no diário.

## 0.520.1

- **Mapa fora do horário**: um trajeto com horário só mostra ônibus, rota e caminhada no
  horário dele ou com a viagem em andamento. Antes aparecia a qualquer hora.
- **Perto do destino**: se ir a pé ao destino é mais curto do que ir até o ponto, o app
  não sugere ônibus, no mapa nem nos avisos. Antes só valia a menos de 200 m.

## 0.520.0

- **Aba Memória**: mostra o que o app aprendeu de cada linha e sentido, por tipo de dia e
  por horário. Tem o mapa do caminho, uma tabela de paradas por faixa de 2 horas, as
  saídas reais do terminal, a duração da viagem e a lista das viagens gravadas.
- **Cada viagem vira um registro**: por onde o ônibus passou, a que horas e o que ele
  pulou. Assim dá para ver que a linha não vai a um lugar em certo horário. Com 3 dias
  parecidos o app conclui. Posição congelada ou ônibus que sumiu do mapa não conta como
  "não passou". As viagens começam a ser gravadas nesta versão e ficam por 45 dias.
- Nenhum aviso muda: por enquanto o app só grava e mostra.

## 0.519.0

- **Ônibus sem sinal enquanto você espera**: a cidade às vezes repete a mesma posição por
  muitos minutos, e o cartão ficava em "7 min" sem parar. Agora ele diz desde quando
  não há sinal novo, mantém a hora prevista e, 5 min depois dela, procura outro ônibus.
  O mapa e a lista também mostram "sem sinal".
- **Diário de viagem** (em Ajustes): para cada viagem, a hora prevista e a hora em que o
  ônibus passou no ponto, o embarque, os avisos enviados e os períodos sem sinal.
  Guarda as últimas 60.
- **Botão do olho**: só enquadra o que está no mapa. Antes trocava as linhas monitoradas
  pelas que estavam rodando naquela hora.
- **Os dois sentidos da linha**: uma consulta incompleta à cidade tirava um sentido do
  mapa por até 10 min.
- **Tocar na notificação** abre o painel. O endereço enviado antes estava errado.
- **Celular inexistente**: o app não salva mais uma pessoa com um serviço de notificação
  que o Home Assistant não tem, e marca em vermelho as que já estavam assim.
- O registro de atividade não perde mais os eventos importantes quando o log detalhado
  está ligado.
- **Removidos**: botão e lista de pontos de embarque no mapa, avisos antigos por linha,
  cartão ao vivo (Live Activity), descoberta de linhas da cidade, cadastro da casa e a
  maior parte dos ajustes. Os valores já salvos desses ajustes continuam valendo.
- O horário de saída que só existe no quadro da cidade não aparece mais no cartão. Vale
  a saída que o app já viu acontecer.

## 0.518.0

- **Barra no topo**: ônibus, pessoas, online e hora ficam numa barra só, encostada no
  topo em todas as abas. O "carregando…" que cobria esses números virou uma linha
  fina embaixo da barra.
- **Painel junto com o menu**: as informações da linha abrem coladas nas abas de
  baixo, sem pedaço de mapa entre os dois.
- No iPhone, o painel somava margens que o Home Assistant já desconta, e por isso o
  topo e o menu ficavam longe das bordas.
- Ao tocar num ônibus, a rota é enquadrada na parte do mapa que fica visível.

## 0.517.0

- **Horários reais**: o app grava a hora em que cada ônibus sai do terminal. Depois de
  3 dias parecidos (úteis, sábados ou domingos), só mostra a saída que aconteceu em
  pelo menos metade deles. Até lá, o horário da cidade aparece como não confirmado.
- **Teresina (PI)** na lista de cidades.

## 0.516.1

- **Cartão que aparece no iPhone**: o cartão da viagem agora é uma notificação comum,
  que se atualiza no mesmo lugar. O cartão ao vivo (Live Activity) pode não aparecer
  ou congelar no iPhone com o app do Home Assistant 2026.12 e iOS 27, sem erro no
  HA. Ele virou opção em Ajustes, desligada.
- **Contagem**: o cartão mostra quantos minutos faltam e se atualiza a cada 2 min
  quando o ônibus está perto.
- **Embarque percebido antes**: se você estava no ponto quando o ônibus passou, basta
  uma posição sua junto dele, longe do ponto. Antes eram duas, e no iPhone a segunda
  pode demorar minutos.
- **Ônibus sem sinal no meio da viagem**: a cidade às vezes repete a mesma posição do
  ônibus por muitos minutos, e o app concluía que você tinha descido. Agora ele segue
  pelo seu celular e, perto do destino, avisa para você se preparar.
- **Mapa sem ponto de embarque depois que você embarca** ou quando a viagem já
  terminou. A hora no topo do mapa acompanha os dados mostrados.
- **Painel sempre atual**: um proxy na frente do Home Assistant pode mandar o celular
  guardar a página e os dados por 1 h. O painel agora busca sempre do app e se
  recarrega sozinho quando o app é atualizado.
- "Saia agora" e "chegando" tocam no próprio cartão, em vez de abrir outra
  notificação.
- No iPhone, tocar no aviso abre o painel, e os avisos importantes passam pelo modo
  Foco. Os campos enviados antes eram os do Android.

## 0.516.0

- **Resumo na hora de sair** (trajetos "fico livre"): no horário chega uma
  mensagem com o próximo ônibus e a hora de sair. Se não houver ônibus vindo, ela
  diz isso, mostra a próxima saída do terminal quando a cidade informa, e avisa
  quando aparecer um.
- **Um cartão só**: o mesmo cartão ao vivo acompanha a viagem inteira (esperando,
  saia agora, a caminho do ponto, a bordo). "Saia agora", "ônibus chegando" e
  "desça" também tocam numa notificação comum, uma por vez.
- **Começa quando você sai**: novo campo **Saio de** no trajeto, com as zonas do
  Home Assistant. Vale a saída real, até 90 min antes ou 3 h depois do horário. Nos
  dias em que você não foi ao local, não avisa.
- **Não perde a viagem ao reiniciar**: a viagem em andamento fica gravada e volta no
  mesmo ônibus e na mesma fase depois de uma atualização ou reinício. Com o Home
  Assistant fora do ar, os avisos são tentados de novo por até 10 min; o de descer,
  também.
- **Ponto acompanha você**: se você andar para perto de outro ponto da linha, o cartão
  troca de ponto e mantém o ônibus. Antes ficava no primeiro e dizia que não dava.
- **Previsão com tempos reais**: o app aprende quanto os ônibus levam em cada
  trecho, por faixa de horário. Enquanto há pouca medição, usa a previsão da cidade
  e, sem ela, a velocidade.
- **"Fico livre" conta a caminhada**: só vale ônibus que dá para pegar saindo no
  horário. Antes o app podia mandar sair antes dele.
- **Rota real refeita**: a linha aprendida tinha atalhos em diagonal. Agora ela é a
  oficial, trocada só nos trechos em que os ônibus desviam. Paradas que os ônibus
  pulam nesses desvios não são mais sugeridas para embarque.
- **Mapa mais limpo**: mostra só a rota do ônibus da sua viagem. Ao tocar em outro,
  mostra a dele, com o traçado oficial pontilhado se for diferente. A opção "Rotas
  no mapa" saiu.
- Paradas do ônibus selecionado na ordem da viagem; antes o destino saía errado.
- Trajeto sem nenhuma linha para acompanhar agora aparece no log.

## 0.515.0

- **Avisos só no horário do trajeto**: desde a 0.47.0 o app avisava sobre
  qualquer ônibus indo ao destino, a qualquer hora e em qualquer dia. Agora só
  avisa nos dias e horários cadastrados. **Trajeto sem horário não avisa mais**,
  só aparece no mapa.
- **Fim da repetição**: quando o rastreio terminava, o ciclo seguinte criava
  outro e notificava de novo. "Parar", "Agora não" e a chegada ao destino agora
  valem para o horário inteiro.
- **Embarque detectado de verdade**: a regra antiga exigia duas leituras seguidas
  a 15 km/h com 15 s entre elas, mas o iPhone manda a posição a cada 1 a 5 min, e
  a atividade "Unknown" bloqueava a detecção. Agora cada posição é comparada com
  o lugar onde o ônibus estava naquele instante.
- **Não perde mais a viagem no meio**: um GPS atrasado parecia "longe do ônibus" e
  encerrava o modo a bordo. Uma falha pontual da API também não derruba mais o
  rastreio, e a viagem pode durar até 150 min.
- **Destino final**: o aviso de descer também usa a posição do ônibus. Linhas que
  só passam a mais de 500 m do destino não contam mais (antes eram 2 km).
- **Menos notificações**: o cartão ao vivo só é reenviado quando algo muda, e há
  um limite por dia e por pessoa (padrão 100, em Ajustes).
- **Regras antigas da aba Avisos** (removida na 0.30.0) continuavam disparando
  sem ter onde desligar. Não disparam mais.

## 0.514.0

- **Rota real × rota do sistema**: o app agora **aprende o caminho que os ônibus
  de fato fazem** (gravando as posições observadas por linha/itinerário) e
  desenha a **rota real (mais percorrida)** no mapa, reconstruída a partir desse
  caminho. Em **Ônibus → Rotas no mapa** você escolhe **Sistema**, **Real** ou
  **Ambas** para comparar. Serve para quando o motorista desvia do traçado
  oficial: a linha roxa mostra o corredor real, a laranja o do sistema.
- **Finalizar ao chegar perto do destino**: a viagem (a bordo) passa a ser
  encerrada pela **sua** posição — quando você chega a `raio_chegada_destino_m`
  (padrão 200 m) do destino, o app avisa **“Chegou!”** e **para o rastreio e a
  rota** do trajeto, mesmo que o ônibus tenha desviado do traçado.
- **Aviso “sair agora” com hora-limite**: cada trajeto pode ter uma **hora
  limite** (opcional); passada essa hora, o app para de avisar “sair agora”
  naquele dia. E se você já estiver no destino, o aviso de saída **não é
  disparado** (e o destaque da rota some).
- Novos ajustes no painel: **raio de chegada ao destino** e **aprender a rota
  real** (liga/desliga).

## 0.513.0

- **O ponto bate com o ônibus que aparece**: entre as paradas próximas, o app
  agora prefere a **mais próxima (a pé) que tenha um ônibus indo ao destino**.
  Antes ele podia escolher a parada mais próxima "no papel" — que aquele ônibus
  não atende — e então o ônibus **aparecia no mapa sem destaque**. Se nenhuma
  parada próxima tiver ônibus, continua usando a mais próxima.

## 0.512.0

- **Embarque detectado mesmo sem ônibus no momento**: antes a detecção só rodava
  se já houvesse um **rastreio ativo** (um ônibus candidato antes de você
  embarcar). Agora, quando a **pessoa passa a se mover como veículo** (≥ 15 km/h,
  ou ≥ 8 km/h com o sensor de atividade indicando veículo) **e está perto do
  traçado das linhas do trajeto**, o app marca **"a bordo"** — mesmo sem ter
  visto o ônibus. Quando um veículo da linha aparece perto, ele é associado
  automaticamente.
- O modo **"a bordo"** funciona mesmo sem saber o veículo: mostra o aviso ao
  vivo e segue até o destino.

## 0.511.0

- **Cancelar a seleção no mapa**: ao usar **"Escolher no mapa"** (destino) ou
  marcar a casa, aparece um **aviso no próprio mapa** com instruções e o botão
  **Cancelar**. Antes as instruções iam para a aba Trajetos (invisível no mapa),
  por isso parecia que nada acontecia.
- **Cancelar edição do trajeto**: botão **"Cancelar edição"** no formulário
  (aparece só quando você está editando).
- **Otimização de requisições** (sem tirar nenhuma funcionalidade):
  - **Paradas e traçados** ficam em cache por linha/destino (30 min) — não
    refazem projeções nem chamadas de API a cada atualização; só a **posição
    atual dos ônibus** continua sendo buscada a cada ciclo.
  - **Rota a pé** (OSRM) com cache em ~11 m de precisão, para aproveitar melhor
    o cache enquanto a pessoa anda.
  - **Estado das entidades do HA** (posição da pessoa etc.) com cache de 10 s.
  - Resultado: a segunda avaliação do mesmo trajeto caiu de ~5 s para ~0 s.

## 0.510.0

- **Ponto de embarque só aparece quando há ônibus**: no **mapa** e no painel
  **Trajetos**, o ponto (com a caminhada) só é mostrado quando existe um ônibus
  indo ao destino chegando — na cor do risco. **Sem ônibus**, não aparece ponto
  nenhum: só o destino e a mensagem "sem ônibus indo ao destino agora".

## 0.509.0

- **Corrigido o erro `KeyError: 'rota'`** em `avaliar_avisos`, que **derrubava o
  ciclo** de leitura (e com ele os trajetos/avisos paravam naquele ciclo). A rota
  do veículo agora é obtida pelo itinerário dele.

## 0.508.0

- **Sempre paradas oficiais**: o ponto de embarque passa a ser **só paradas de
  ônibus de verdade** (onde o veículo para). Removido o "onde o ônibus passa"
  (ponto do traçado), que às vezes mandava para um lugar onde o ônibus não para.
- A parada é sempre a **mais próxima da pessoa pela caminhada a pé** (entre as
  mais próximas em linha reta), considerando as ruas.
- O **"Sugerir pontos"** também lista apenas as paradas oficiais.

## 0.507.0

- **Embarque mais rígido**: além de ficar junto do ônibus por ~20 s, agora exige
  a pessoa **a ≥ 15 km/h** (velocidade calculada pela posição do GPS) e o
  **sensor de atividade** (derivado do acelerômetro) indicando **veículo**
  (`automotive`/`in_vehicle`/`driving`). Se o sensor de atividade não existir, o
  app usa só a velocidade.
- Novo campo **"Sensor de atividade"** na pessoa (aba Pessoas). Em branco, o app
  tenta automaticamente `sensor.<dispositivo>_activity` (ex.: `device_tracker.iphone`
  → `sensor.iphone_activity`).
- O app **não** tem acesso ao acelerômetro bruto — o Home Assistant não expõe
  isso como entidade; o que existe é o sensor de **atividade** do app Companion,
  que já é derivado do acelerômetro.

## 0.506.0

- **Detecção de embarque**: quando a pessoa fica **junto do ônibus** (a ≤ 100 m
  dele) por ~20 s **enquanto ele anda**, o app entende que ela **embarcou**.
  (Parada no ponto o ônibus se afasta; caminhando não dá para acompanhar.)
- **Modo "a bordo"**: ao embarcar, o aviso ao vivo passa a mostrar
  **"🚌 a bordo · chega ~X min · → destino"** e, ao chegar no destino, envia
  **"🏁 Chegou! Desça aqui."**. Enquanto a bordo, o app **para de avisar para
  sair** e **não encerra** o rastreio quando o ônibus passa do ponto — segue até
  o destino. A lista de trajetos mostra **A BORDO**.

## 0.505.0

- **Escolher o ponto de embarque**: no cadastro do trajeto há o botão
  **"Sugerir pontos"**, que lista os pontos possíveis da(s) linha(s) no sentido
  do destino, com a **distância a pé** de cada um (paradas oficiais e o ponto do
  traçado onde o ônibus passa). Você pode **fixar** um ponto (ou deixar no
  automático). O app passa a usar o ponto escolhido, sempre recalculando a
  caminhada pelas ruas. Fica indicado "ponto de embarque fixo" na lista.

## 0.504.0

- A escolha do ponto de embarque agora compara a **caminhada a pé** de **todos**
  os candidatos próximos (até 5, dentro de 350 m em linha reta do mais perto),
  não só os 3 primeiros. Ex.: na Getúlio Vargas o app confere 3417 (1040 m) e
  2801-2969 (1069 m) e escolhe o menor.

## 0.503.0

- **Caminhada calculada a pé de verdade**: o roteamento deixou de usar o perfil
  de **carro** (que inflava a distância a pé — ex.: 1302 m quando a pé são
  1040 m) e passou a usar um roteador **a pé** (FOSSGIS `routed-foot`). Ajustes
  feitos à mão que apontavam para outro servidor são respeitados.
- **Ponto de embarque escolhido pela caminhada real**: quando há mais de um
  candidato perto (parada oficial e/ou ponto do traçado), o app compara a
  **distância a pé** entre eles e escolhe a menor, em vez de comparar só a linha
  reta — evita mandar você atravessar a avenida quando há um ponto melhor.
- O **log de diagnóstico** agora lista os **candidatos** de cada linha, com a
  distância a pé, para dar para ver por que um ponto foi escolhido.

## 0.502.0

- **Tocar na notificação abre o App no mapa**: os avisos agora levam um
  `clickAction` apontando para o painel do App (via ingress). Ao tocar na
  notificação do Home Assistant, abre direto a aba **Mapa**.

## 0.501.0

- **Ponto de encontro em destaque na lateral**: o painel **Trajetos** (lado
  direito do mapa) agora marca o **ponto de encontro** da pessoa com o ônibus
  com uma **borda na cor do risco** e mostra as informações relevantes (ponto,
  distância, tempo a pé, ETA do ônibus, risco).
- **Selo "AGORA"** na lista **Trajetos cadastrados**: quando as condições do
  trajeto valem naquele momento (tem ônibus indo ao destino), aparece um selo
  verde/laranja/vermelho **AGORA · ~X min**; senão, "sem ônibus agora".
- **Card de informações no celular** agora para **acima do menu** inferior (não
  fica mais atrás da barra de abas) e o balão do ônibus/ponto é deslocado para
  não ficar atrás do menu.

## 0.50.1

- **Ônibus "perdeu" continua destacado, em vermelho**: quando nenhum ônibus do
  trajeto dá mais tempo de você chegar no ponto, o app agora **mantém o próximo
  destacado em vermelho** ("não dá mais") em vez de sumir com o destaque. Antes,
  ao virar de "corra" (laranja) para "perdeu", o destaque desaparecia e não
  aparecia mais nada.

## 0.50.0

- **Campos de busca com lista própria**: os campos de digitar/escolher (pessoa,
  linha, ponto de destino, celular e localização do HA) agora abrem uma **lista
  de opções dentro da tela** e vão **filtrando conforme você digita** — o
  `datalist` nativo quase não abre no celular. Tocar numa opção preenche o campo.

## 0.49.0

- **Selects funcionando no celular**: os campos de seleção (cidade, tipo de
  horário e "trajeto sem linha") agora abrem um **dropdown próprio, dentro da
  tela e legível** — o dropdown nativo aparecia invisível no tema escuro ou fora
  da tela no WebView.
- **Chips do mapa não voltam mais sozinhos**: ao remover/adicionar linhas em
  "O que exibir no mapa", a atualização automática não desfaz mais a seleção
  antes de salvar; aparece um aviso **"alterações não salvas"** e só o botão
  **Salvar exibição** aplica.
- **Desktop sem painel atrás**: nas abas que não são o Mapa, o painel translúcido
  (sombra/bordas) atrás dos cards foi removido — ficam só os cards da aba sobre o mapa.

## 0.48.1

- O indicador de **"no ponto"** agora é **estático** (verde, sem pulsar), para
  não poluir o mapa. O balão do ponto continua mostrando "você já está no ponto"
  e a animação de caminhada continua parando quando a pessoa chega.

## 0.48.0

- **Localização com idade**: o app passa a mostrar **há quanto tempo o Home
  Assistant atualizou** a localização da pessoa (no balão da pessoa no mapa e no
  log de diagnóstico). Se ficar parada por mais de 30 min, a Atividade avisa
  `⚠ localização parada` — ajuda a ver se o GPS/HA está realmente atualizando.
- **Pessoa no ponto**: quando a pessoa chega ao ponto de embarque, o mapa **para
  a animação de caminhada** e marca a pessoa em **verde com um anel pulsante** e
  o rótulo **"no ponto"** (o balão do ponto também diz "você já está no ponto").

## 0.47.0

- **O trajeto agora monitora o ônibus o tempo todo**, não só na janela do
  horário: assim que existe um ônibus **indo ao destino** e chegando perto do
  ponto de embarque, o app envia o aviso ao vivo com **distância/tempo do ônibus
  até o ponto**, **seu tempo a pé** e o **risco**. A janela do horário deixou de
  ser obrigatória para avisar (dentro dela, o ônibus escolhido continua sendo o
  do tipo de horário).
- O aviso acompanha o ônibus **até ele passar pelo ponto** (antes parava 200 m
  antes e encerrava).
- **Ônibus que sai do início da linha** (a parada de "SAIDA" perto de casa)
  voltou a ser considerado: o filtro de "já passou da parada" estava com o lado
  invertido e descartava ônibus que estavam **no/antes** do ponto.
- **Primeiro aviso do rastreio volta a alertar** (som/vibração). Antes o
  primeiro "ônibus a X km" chegava **silencioso** no iPhone (as atualizações
  seguintes é que devem ser silenciosas).
- O aviso **"🚌 Ônibus chegando!"** não é mais apagado logo em seguida: ao
  chegar/passar, o app mantém esse aviso na tela e para só a atualização do
  rastreio.
- O **ponto de embarque e o ônibus destacado** agora são sempre da **mesma
  linha** (antes, quando não havia ônibus no horário, o ponto podia ser de uma
  linha e o ônibus de outra).

## 0.46.0

- **Ponto de embarque não fica mais longe do que o necessário**: quando não há
  parada oficial perto de você, o trajeto passa a usar o **ponto do traçado onde
  o ônibus passa** (no sentido do destino), em vez de te mandar para a parada
  oficial mais próxima — que às vezes ficava a mais de 1 km. Exemplo real: o
  ônibus passa a ~190 m e o app mandava andar ~1,2 km até a parada.
- A **parada oficial** continua sendo preferida quando ela não fica muito mais
  longe que o ponto do traçado (o ônibus para de verdade nela).

## 0.45.0

- **Painéis do mapa no celular viram gavetas**: arraste o puxador **para baixo**
  para recolher (fica só o título, ocupando pouco da tela) e **para cima** para
  abrir. Um toque curto no puxador também alterna.
- **Tocar no mapa recolhe o card** no celular (em vez de fechá-lo), mantendo a
  rota/ônibus selecionado — toque de novo para fechar de vez.
- **Ao abrir um ônibus** o painel volta a aparecer inteiro, mesmo se estiver
  recolhido.
- **Layout do mapa**: os contadores de ônibus/pessoas ficam no **canto superior
  esquerdo** e os **botões de controle em uma única coluna** no lado direito
  (no celular também), deixando o mapa mais livre.

## 0.44.0

- **Linha do tempo das paradas**: ao selecionar um ônibus, o painel mostra
  **todas as paradas** até o fim — as que **já passaram** (apagadas) e as que
  **faltam**, com a **próxima destacada** ("próximo"). Rola com **barra
  invisível** para ver tudo.
- **Clicar numa parada realça ela no mapa** (centraliza e põe um anel pulsante).

## 0.43.1

- O **destaque prefere o ônibus que dá tempo** (você chega no ponto antes dele).
  Antes podia ficar em vermelho ("perdeu") mostrando um ônibus atrasado mesmo
  havendo outro que dava tempo. Se nenhum der tempo, não destaca.
- Para o tipo **passa no ponto** sem horário no dia, destaca o próximo ônibus
  que dá tempo (em vez de não destacar nada).
- Diagnóstico agora mostra **de onde veio a localização** usada (GPS da pessoa ou
  a casa) — ajuda a entender quando o ponto mais próximo parece longe.

## 0.43.0

- **Tipo de horário no trajeto**: ao criar/editar você escolhe o que o horário
  informado significa:
  - **Passa no ponto** (padrão): o ônibus passa no seu ponto naquele horário.
  - **Fico livre**: você fica disponível naquele horário — o app pega o **próximo
    ônibus** no ponto mais próximo depois disso.
  - **Chegar no destino**: você quer chegar no destino naquele horário — o app
    acha o **melhor horário para sair** (o ônibus que ainda chega a tempo).
- O **destaque do ônibus** só aparece quando faz sentido para o tipo escolhido.
- No painel o trajeto mostra o tipo e, no caso de "chegar", **quando sair** e
  **quando chega**.

## 0.42.0

- **Ponto de encontro fixo**: é sempre a parada válida **mais próxima** (não muda
  conforme o ônibus anda). O que muda é o ônibus: quando o atual passa, o
  **próximo que passar** naquele ponto assume o destaque e a cor.
- O trajeto continua aparecendo mesmo **sem ônibus indo agora** (mostra o ponto
  e espera o próximo).
- **Notificação live** (Live Activity) com **cor pelo risco**: verde (dá tempo),
  laranja (corra) e vermelho (não dá mais). Mostra a **distância/tempo do ônibus
  até o ponto** e a **distância/tempo de você até o ponto** (atualizados conforme
  você anda).

## 0.41.0

- **Ponto de embarque correto**: a parada agora é casada pelo **itinerário** do
  ônibus (não por projeção geométrica). Antes podia escolher uma parada de rua
  paralela onde o ônibus não para; agora é sempre um ponto em que o ônibus que
  vai ao destino realmente para.
- Escolhe a **parada mais próxima que tenha um ônibus indo ao destino** (se
  nenhuma tiver ônibus agora, mostra a mais próxima ainda).
- **Destaque em verde**: o ônibus e o ponto ficam verdes; ficam **laranja** em
  "corra" e **vermelho** quando não dá mais tempo.
- A rota destacada mostra só o **trecho do ônibus até o seu ponto** (não o
  itinerário inteiro).
- Anel pulsante do ônibus **centralizado**.

## 0.40.0

- **Destaque independe do horário**: o **próximo ônibus** que passa no ponto indo
  ao destino fica destacado sempre que existir (antes só destacava dentro da
  janela de horário, por isso "não aparecia"). A janela agora controla apenas os
  avisos/rastreio automático.
- Corrigido o **padrão de dias** do trajeto: era ter–sáb (excluía a segunda);
  agora é **seg–sex**.
- A janela de horário tolera o mesmo tempo **depois** do horário (antes eram só
  5 min), então o trajeto continua ativo enquanto o ônibus chega.
- Diagnóstico passa a dizer **por que** está fora do horário (dia da semana ou
  próximo horário).

## 0.39.0

- **Limite de caminhada configurável** (Ajustes → *Distância máxima até o ponto
  de embarque*, padrão 2 km).
- Trajetos cujo ponto de embarque fica **além do limite** aparecem em **cinza**
  ("longe"), no mapa e na lista, sem destaque de ônibus — informando a distância
  e o limite. Se houver um ponto dentro do limite, ele é preferido.

## 0.38.0

- **Ponto de embarque fixo**: a parada não muda mais conforme o ônibus anda
  (antes o ponto "pulava" para a parada à frente do veículo). Agora ele é
  calculado só pela **sua localização + destino** e permanece o mesmo.
- **Destaque é o próximo ônibus** a passar nesse ponto (menor ETA), não mais o
  ponto recalculado na frente do ônibus.
- Destaque mais visível: anel **azul pulsante**, rótulo azul e o ônibus
  destacado fica **por cima** dos demais.
- Se um trajeto está no horário e **não há** ônibus indo ao ponto, isso aparece
  no log de **Atividade** (com o modo diagnóstico detalhado).

## 0.37.0

- **Ponto de embarque no sentido do destino**: agora só entram paradas de
  itinerários que **passam no destino** e que ficam **antes** dele. Antes o app
  podia mandar você para uma parada onde passam ônibus que **não** vão ao seu
  destino (direção contrária).
- **Destaque é o próximo ônibus**: o veículo e a rota em destaque são o **próximo
  ônibus que vai passar na sua parada** indo para o destino.
- **Logs de diagnóstico**: novo botão **Copiar logs** em Ajustes → Atividade e um
  switch **Log detalhado dos trajetos** mostrando destino, direções, parada
  escolhida, ônibus e motivo quando nada é encontrado.

## 0.36.0

- **Configuração só no painel**: removidas todas as opções do App no Home
  Assistant; cidade, intervalos, linhas e demais ajustes ficam na aba Ajustes.
- **Botões do mapa no canto** também no mobile (grade 2×3 no canto superior
  direito, em vez de uma faixa no meio da tela).
- **Rota com animação no sentido do ônibus** ao selecionar o veículo (tracinhos
  em movimento na direção do trajeto).
- Clicar no mapa **volta para a aba Mapa e fecha os painéis** abertos.
- **Destaque do trajeto ativo** agora marca **todos os ônibus candidatos** da
  linha (não só o melhor), além do ponto de embarque e da rota.
- Escondida a **barra de rolagem** dos cards/painéis.
- Explicação na interface das opções de **Trajeto sem linha escolhida**
  (monitoradas x cidade).

## 0.35.0

- **Criar trajeto por uma parada da rota**: ao tocar no ônibus, cada parada do
  painel e do mapa tem um botão **+ trajeto** que abre o cadastro já com aquela
  linha e aquele ponto como destino.
- **Busca de destino no mapa** agora junta as paradas próximas do toque com as
  paradas das **linhas monitoradas dentro do raio** — como a API ignora o raio
  pedido, antes vinham só ~7 pontos; agora vêm todos os das linhas monitoradas.
- **Indicador de carregamento global**: barra no topo e um selo *carregando…* no
  topo para **todas as requisições** (API e imagens do mapa).

## 0.34.1

- Corrigido o **ponto de embarque**: agora ele é a parada **sobre o traçado que o
  ônibus percorre** (mesma lógica do ETA), em vez da lista genérica de paradas da
  linha — que muitas vezes apontava para uma parada distante/fora da rota.
- Cache de `paradasProximas` (10 min) para não sobrecarregar a API ao varrer o
  traçado.

## 0.34.0

- **Destino só por ponto existente**: ao tocar no mapa, o app carrega as paradas
  num **raio configurável** (Ajustes → *Raio de busca do destino no mapa*,
  padrão 3 km) e você toca na parada desejada; não dá mais para salvar uma
  coordenada solta — o destino é sempre um ponto real.
- **Topo enxuto**: removido o cabeçalho com nome do app e linhas; ficaram só o
  **horário** e o status **online/offline**.

## 0.33.0

- **Trajetos sem linha obrigatória**: dá para escolher **várias linhas**
  (multiselect) ou deixar vazio. Sem linha, o app usa as **linhas monitoradas
  que passam pelo destino** (padrão) ou **descobre as linhas da cidade** que
  atendem o destino — configurável em **Ajustes → Comportamento**.
- **Destino direto no mapa**: botão **Escolher no mapa** no cadastro do trajeto;
  toque no ponto desejado (ou em qualquer lugar) para definir onde descer.
- **Rastreio automático**: acabou a seleção manual de "Rastrear". A **Live
  Activity** começa sozinha quando o ônibus cumpre as condições do trajeto e
  encerra na chegada/expiração. A lista em Ajustes virou **Rastreios
  automáticos** (só acompanhamento).
- **Modais com ícones**: popups do ônibus/ponto e o painel da linha ficaram mais
  bonitos, com ícones de veículo, relógio, destino, acessibilidade e paradas.
- Corrigido o **toque/pan do mapa**: os traçados das linhas não capturam mais o
  gesto (touch-action) quando estão exibidos.
- **Ajustes → Comportamento** agora com as opções **uma embaixo da outra**.
- Corrigido o **empilhamento do mapa**: os painéis de informação (rota do ônibus,
  trajetos e pontos) não ficam mais atrás dos panes do Leaflet.

## 0.32.0

- **Mapa em tela cheia**: no mapa o topo virou um leve degradê (sem barra sólida)
  e o menu inferior flutuante ficou mais colado na base da tela.
- Corrigida a **animação da caminhada** e o **brilho da rota** (as classes do
  Leaflet não eram aplicadas quando o traçado não era interativo).
- Trajeto **no horário** agora destaca de verdade: o **ônibus** e o **ponto de
  embarque mais próximo** piscam em **azul**, a **rota** fica azul animada e o
  **caminho até o ponto** ganha animação de deslocamento. O ônibus do trajeto
  aparece no mapa mesmo que a linha não esteja selecionada.

## 0.31.0

- Trajetos agora usam **ponto de destino** (onde a pessoa vai descer) em vez de
  ida/volta. O cálculo (embarque, tempo a pé, ônibus e risco) continua igual.
- UI reformulada: **menu inferior flutuante e arredondado** (só ícones no
  celular), **switches**, ícones nos títulos, foco nos campos e espaçamentos
  melhores.
- Campo de **destino pesquisável**, com as paradas da linha escolhida.

## 0.30.0

- Removida a aba **Avisos** (os trajetos cobrem os avisos).
- Lista de **trajetos agrupada por pessoa**.
- Corrigido o **gesto** no mapa: as rotas desenhadas não capturam mais o toque.
- Menu do celular só com **ícones**; topo mais compacto (hora do ciclo minúscula).
- **Modal estilo Uber**: painel sobe de baixo sem tomar a tela e o mapa continua
  visível.
- Notificação **ao vivo** mais enxuta (só ícone/cor).
- Quando o trajeto está no horário, o **ônibus pisca** e a **rota dele fica azul
  em destaque**; a **caminhada até o ponto** ganhou animação de deslocamento.

## 0.29.0

- **Zoom por gesto** (pinça) e por duplo toque no mapa, além de botões +/−.
- **Interface mobile** mais enxuta: usa a altura toda, botões/menus menores.
- **Campos de linha/pessoa/celular/local** agora são pesquisáveis (datalist).
- **Zona da casa**: cadastre a casa por entidade do HA (`zone.home`) ou marcando
  no mapa; os trajetos passam a saber o que é **ida** e **volta**.
- **Deslocamento por ruas** (OSRM) no lugar da linha reta, com fallback.
- **Tempo a pé até a parada mais próxima** da linha (não mais o ponto do traço):
  o ETA do ônibus passa a ser calculado para a parada onde a pessoa embarca.
- Marcador de **pessoa** e da **casa** no mapa (em vez de um círculo simples).

## 0.28.0

- **Trajetos**: nova aba para cadastrar quais ônibus cada pessoa pega e os
  horários (ida/volta), com vários horários por trajeto e por pessoa.
- **Mapa** mostra onde estão as pessoas cadastradas, a distância até o ponto, o
  **tempo a pé** e a linha de caminhada até a parada, o ETA do ônibus e o
  **tempo total** para conseguir pegá-lo.
- **Risco de perder o ônibus** calculado em tempo real (dá tempo / corra / pode
  perder), com notificação para **sair de casa a tempo** e atualização ao vivo.
- Ajustes novos: velocidade a pé, fator de rota, margem de embarque e janela de
  aviso de saída.

## 0.27.0

- **Desktop**: o mapa também ocupa a tela toda e as opções abrem num painel
  lateral ao lado de uma trilha de navegação vertical (sem barra inferior).
- Ícones **SVG** no lugar dos emojis (navegação, ações do mapa e topo).
- Quando um ônibus é selecionado, a rota e as **informações de cada ponto**
  aparecem num painel lateral sobre o mapa (desktop) ou em bottom sheet (mobile).
- Visual mais moderno: painéis com desfoque (glass), cantos e sombras suaves.

## 0.26.0

- **Interface mobile**: mapa em tela cheia, barra de navegação inferior e
  painéis deslizantes (bottom sheets) para a rota e os pontos de embarque.
- Mesmo no desktop o mapa ocupa a tela toda, mantendo os botões.
- **Ícone de ônibus** no mapa em vez do quadrado laranja.
- A rota selecionada **não pisca mais** ao atualizar (só troca quando os dados
  novos chegam).

## 0.25.0

- Ao **tocar num ônibus no mapa**, o painel desenha a **rota do itinerário**
  (linha azul), mostra as paradas e o **tempo estimado** até cada uma.
- Detalhes extraídos da API: sentido/apelido da linha, destino, previsão
  ("X Minutos" ou "SAÍDA: HH:MM"), acessibilidade e rumo do veículo.
- Novos endpoints internos da API SIUMobile: paradas por itinerário
  (com coordenadas) e previsões por parada.

## 0.24.4

- Agora dá para **escolher a cidade pelo painel**; a lista de linhas passa a
  refletir a cidade selecionada (e a escolha fica salva).
- Notificações de aviso e de rastreio ao vivo ajustadas para funcionar tanto no
  **Android** quanto no **iPhone** (Live Activity/Live Update e botões de ação).
- Versão renumerada para abaixo de 1.

## 3.0.3

- Remove arquiteturas obsoletas (`armv7`, `armhf`, `i386`): agora só `aarch64` e
  `amd64`.
- Troca o tipo de mapa legado `addon_config` por `app_config`.
- Remove o `build.yaml` (não é mais usado) e usa a imagem base explícita no
  Dockerfile.

## 3.0.2

- `linhas_monitoradas` volta a ser uma lista com botão de adicionar (formato
  `["str?"]`), que a UI do HA renderiza corretamente.

## 3.0.1

- Ajuste interno ao ler `linhas_monitoradas`.

## 3.0.0

- App renomeado de "VIA Feira Tracker" para **Bus Tracker** (`slug: bus_tracker`).
- Agora é **genérico**: qualquer cidade que use o sistema SIUMobile. Inclui
  **Feira de Santana (BA)** e **Belo Horizonte (MG)** na lista, com opção de
  informar URL base, praça e pacote manualmente para outras cidades.
- Novo App dentro do repositório multi-App `ha-appeasy`.

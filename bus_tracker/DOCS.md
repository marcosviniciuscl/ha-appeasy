# Bus Tracker

Rastreia ônibus **ao vivo** das cidades que usam o sistema **SIUMobile**
(TACOM / CIT-Siu) e mostra tudo num **painel dentro do Home Assistant**, além de
enviar avisos no celular e acompanhar a viagem até você descer.

Funciona com **Feira de Santana (BA)**, **Belo Horizonte (MG)** e **Teresina (PI)**, e aceita
qualquer outra cidade que use o mesmo sistema por configuração manual.

## Primeiro uso

Ao abrir o painel pela primeira vez, o App pede quatro coisas, quase todas já preenchidas pelo Home Assistant:

1. **Casa e cidade.** Confirme o pino ou arraste. A posição vale só para o App. A cidade sugerida é a mais próxima, até
   50 km em linha reta. Sem nenhuma, você escolhe outra da lista ou informa o endereço da API (veja **Cidades**). Nada é
   consultado na cidade antes disso.
2. **Quem recebe os avisos.** O App reconhece você pelo usuário do Home Assistant. O botão **Enviar** manda um aviso de
   teste.
3. **Para onde você vai.** O App procura pontos a até 1,5 km da casa e do destino e mostra as linhas que passam nos dois,
   no sentido certo, sem troca. A ordem é pela menor nota: minutos no ônibus, a 18 km/h, + 1,3 x minutos a pé. As duas
   primeiras já vêm marcadas. O caminho de uma linha só aparece quando há ônibus dela previsto; até lá o trajeto fica
   salvo e o App confere a cada 10 min o que descobriu, por 7 dias.
4. **Ajustes.** Ritmo a pé, antecedência do aviso e a previsão do tempo.

Para ver de novo, abra **Mais > Rever o começo**.

## Como usar

O painel tem quatro abas: **Agora**, **Trajetos**, **Linhas** e **Mais**. No computador, a lista e o
detalhe ficam lado a lado.

1. Em **Mais > Pessoas**, cadastre quem recebe avisos (celular + localização do HA).
2. Em **Trajetos**, cadastre os ônibus que cada pessoa pega e os horários.
3. Em **Linhas**, escolha quais linhas acompanhar. Toque numa delas para ver o que o App aprendeu.
4. Em **Mais > Avisos**, diga sua velocidade a pé, a folga no ponto e o limite de avisos.
5. Abra **Agora**. **Toque em um ônibus** no mapa para ver a rota, as paradas e o tempo até cada uma.
   A lista sobe com o ônibus: o fim da linha no topo, o ônibus embaixo e as que já passaram depois dele.

## A tela Agora

No horário de um trajeto, ela começa pela viagem: **Saia em X min**, a hora em que o ônibus passa, uma
faixa com o tempo a pé, a espera e o ônibus, e o próximo se você perder este. No ponto, com o ônibus
vindo e a tempo, o cartão fica verde. No ônibus ela vira
**Desça em X min**, com as paradas que faltam e os botões **Avisar** e **Já desci**. Se o App não souber
se você embarcou, ele pergunta ali mesmo. Com mais de um trajeto na mesma hora, os outros ficam numa
linha embaixo: toque para trocar. Fora de hora, ela mostra os ônibus perto de você e o próximo trajeto.

**Cada um vê a sua tela.** O App reconhece o usuário do Home Assistant que abriu a tela. Só quem viaja vê as perguntas e
os botões da própria viagem. A viagem de outra pessoa aparece em **Acompanhando**: toque para ver o mapa e a hora em que ela
desce. Se as viagens aparecem sem botões para você, ligue o seu usuário à sua pessoa em **Configurações > Pessoas** no
Home Assistant.

Se no horário do trajeto não houver ônibus vindo, ela mostra mesmo assim o **caminho a pé até o ponto**, com
os minutos e a distância. Em "Fico livre às 17:30", isso vale das 17:30, ou de quando você sai do local de
saída, até 1 h depois; com local de saída, até 3 h depois. Perto do destino o caminho não aparece.

As cores querem dizer sempre a mesma coisa: **laranja** é o seu ônibus, **azul** é você e o trecho a pé,
**verde** é "dá tempo" ou ao vivo, **vermelho** é "não dá tempo" ou erro. Ônibus **cinza** está sem
posição nova. Se a cidade parar de responder, o topo mostra **sem dados** e desde quando.

Os dois botões do mapa são **Ver todos os ônibus** e **Onde estou**, que também volta para a lista perto
de você. O tema claro ou escuro, inclusive do mapa, segue o do aparelho.

### Esconder o menu do Home Assistant

O App abre com o menu lateral do Home Assistant escondido; no celular, some a barra com o nome do App. O botão no canto
esquerdo do topo mostra: no computador o menu volta ao lugar, e outro toque esconde; no celular ele abre por cima do App.
Para a barra do celular voltar de vez, desligue **Mais > Esconder o menu do HA**.

A escolha fica guardada em cada aparelho. Ao sair do App, o Home Assistant mostra o menu de novo. O botão não aparece quando
o App é aberto fora do Home Assistant.

## Pontos perto de você

A gaveta de baixo de **Agora** lista os ônibus que dá para pegar perto de você, um por linha e
destino, no ponto mais perto a pé. O que passa antes de dar tempo de chegar fica de fora.
**Ver os pontos perto** abre a lista de pontos e a busca em outra área do mapa. Arraste para
baixo para recolher.

No mapa, só esses pontos têm etiqueta, com o número das linhas. Os demais são ícones
cinza menores, que aparecem bem de perto. Tocar em qualquer um abre o ponto.

Quando um ponto tem outro do outro lado da rua (mesmo nome a até 150 m, com "(SAIDA)" e "(CHEGADA)" ou ônibus em sentido
contrário), os dois dividem um ícone com um **2**. Um toque nele mostra as duas paradas, cada uma no seu lado da rua, e
o toque numa delas abre o card só daquela parada. O App nunca junta duas paradas numa só.

No ponto escolhido:

- **Lado da chegada / da saída**: aparece embaixo do nome quando a cidade cadastrou a parada assim.
- **Todas as linhas deste ponto**: todas as linhas do ponto no cadastro da cidade, mesmo sem ônibus agora.
- **No alto**, em laranja: o primeiro ônibus que dá para pegar, com até quando você pode sair a pé.
- **Embaixo dele**: os outros. A cadeira de rodas marca o ônibus acessível, segundo a cidade. São três tipos:
  - **ao vivo**: de linha marcada em **Linhas**, com a posição lida o tempo todo;
  - **a caminho**: a cidade já vê o ônibus, mas o App não acompanha a linha;
  - **previsto**: só a hora do quadro da cidade, ainda sem ônibus. Os 5 pontinhos dizem quanto confiar.
- **Mais tarde, pelo que o app já viu**: só linhas marcadas, nas próximas 4 h, com os mesmos pontinhos. O que passou
  em até 20% dos dias não aparece.

Toque num ônibus para ver a rota, as paradas e onde ele está. No **previsto** ainda não há ônibus para mostrar: aparecem a
rota, mais fraca, e em quantos dias ele passou.

**Os pontinhos** vêm dos dias parecidos em que um ônibus passou a até 10 min daquela hora, com a margem de erro já
descontada (limite inferior de Wilson, 95%): 1 pontinho é menos de 15%, 2 a partir de 15%, 3 a partir de 30%, 4 a partir de
50% e 5 a partir de 80%. Poucos dias valem menos: 1 de 1 dá 2 pontinhos, 7 de 8 dá 4 e 16 de 16 dá 5. Dias em que o App não
estava olhando ficam fora da conta. Todos vazios: o App não tem dias para contar.

Feriados nacionais, e os locais de Feira de Santana, contam como domingo.

## Rota até um lugar

Toque na **lupa** no alto de **Agora**, ou num dos atalhos ao lado dela. Dá para escolher uma zona do Home
Assistant, um ponto, um endereço ou um lugar no mapa. O endereço só sai do App quando você
toca em buscar: ele vai para a busca do OpenStreetMap (Nominatim). Muitos números de casa não
estão no mapa; nesse caso a lista avisa, e a rota vai até a rua.

O App sugere até 5 opções, diretas ou com uma troca, e ir a pé quando é perto. Toque em uma
para ver cada etapa. A confiança vem de onde saiu o número:

- **Espera**: alta com o ônibus visto ao vivo ou com um horário que quase sempre se repete;
  média com a previsão da cidade; baixa com hora só anunciada, pouco aprendizado ou troca
  apertada.
- **Tempo no ônibus**: alta com 3 ou mais viagens medidas naquele horário; baixa quando é só
  uma conta pela distância.

Linhas não marcadas em **Linhas** só entram com a previsão da cidade, que cobre os próximos
minutos. Para sair mais tarde, valem só as linhas marcadas, pelo que o App aprendeu.
Se uma linha passa perto, mas o App ainda não conhece o caminho dela, a tela diz qual é.

A rota considera todas as linhas da cidade. Ao instalar, o App consulta uma por uma, durante o dia, e
guarda por onde elas passam; depois confere cada uma cerca de uma vez por semana. Enquanto não termina,
a tela diz quantas já conhece. Linha que vai até o lugar mas não tem ônibus previsto aparece em
separado, sem hora. Posição ao vivo e aprendizado continuam só nas linhas marcadas.

## Modelos

A tela **Mais > Previsão** acompanha dois modelos que tentam corrigir a hora de chegada: árvores
de decisão somadas e uma rede neural pequena. A cada 3 min, para cada ônibus na rua, o App anota
quanto prevê até 1, 2,5, 5 e 8 km adiante e depois grava a hora real.

1. **Juntando dados**: até ter 3 dias, 40 viagens e 800 comparações.
2. **Em teste**: os modelos preveem junto, sem mudar o que você vê, e treinam de novo toda
   madrugada, entre 1h e 5h. **Mais > Rede neural** mostra as etapas ao vivo e guarda as do último.
   O erro de cada treino é medido nos últimos dias encerrados; o dia em andamento só entra na versão final.
3. **Em uso**: cada linha aprova sozinha, quando um modelo cumpre os seis itens nas viagens dela dos
   últimos 14 dias. Se deixar de errar menos numa linha, só ela volta para a conta atual.

Cada parte abre ao tocar: as regras de cada linha, a chuva, as trocas de modelo e os dados gravados.

### Rede neural

**Mais > Rede neural** mostra a rede por dentro, em quatro abas. As contas são feitas no seu aparelho, com os pesos que o
App treinou, e nada do que você mexe ali fica gravado.

- **Previsão**: quanto a rede corrigiu, se as três redes concordam e quanto pesou cada uma das 11 informações. Abra uma e
  arraste para ver a resposta mudar. O peso é o valor de Shapley: a rede responde com todos os 2.048 conjuntos possíveis
  de informações, com as que faltam no valor médio, e cada uma leva a média do que muda quando ela entra. Os pesos somados
  dão a resposta antes do corte.
- **Por dentro**: o caminho do sinal. Cada linha é o peso vezes o valor que chegou, a cor é o sinal e a espessura é o
  tamanho. Toque num neurônio para ver o que ele somou. Embaixo ficam todos os pesos.
- **Treino**: as etapas ao vivo, o erro e o desenho época por época, os dias usados e o que mais faz falta.
- **Acertos**: previsto e real, de que lado erra, onde erra mais e as seis regras. Toque num ponto para abrir aquela
  previsão. O gráfico das regras são 400 sorteios das viagens, com repetição: a rede só passa se 97,5% derem ganho.

Antes do primeiro treino aparecem só o formato, o que falta e o erro da conta atual.

Ao iniciar, o App escreve no log a versão do numpy ou o erro, e depois o resultado de cada treino.

A chuva vem da entidade `weather.` escolhida no primeiro uso, ou da primeira do Home Assistant. O App lê a previsão
por hora a cada 30 min e dá aos modelos a chuva média até o ônibus chegar ao ponto e a das últimas 2 horas. As duas ficam
em zero até haver 5 dias e 40 viagens na chuva e a prova dar certo: o App treina sem um dia de chuva por vez, com e sem
elas, e só as usa se o erro na chuva cair 2% ou mais, com ganho em 97,5% dos sorteios de dias, sem subir mais de 1% no tempo seco. O item
**Chuva** mostra tudo isso. Nuvens, temperatura e vento são só gravados. O treino usa o numpy; se
ele não puder ser instalado, a tela avisa e o App segue com a conta atual.

## Trajetos e caminhada

Na aba **Trajetos** você cadastra **quais ônibus cada pessoa pega**, em **quais
horários** e o **ponto de destino** (onde vai descer). É possível ter **vários
trajetos** por pessoa e **vários horários** por trajeto.

A linha **não é obrigatória**: dá para escolher **várias linhas** e, deixando
vazio, o app usa as **linhas monitoradas que passam pelo destino**. O ponto de destino
sai da lista pesquisável ou é escolhido **direto no mapa** (botão *Escolher no mapa*):
toque no mapa para carregar as paradas num raio de 3 km e toque na parada desejada. Só é
aceito um ponto que existe de verdade.

A frase no topo do cadastro diz o que o trajeto faz. Confira por ela antes de salvar. Na lista, a
chave de cada cartão desliga o trajeto sem apagar.

### O que o horário significa

Cada trajeto tem um **tipo de horário** (padrão *fico livre*):

| Tipo | O horário é… | O que o app faz |
| --- | --- | --- |
| **Ônibus passa** | a hora que o ônibus passa no seu ponto | destaca o ônibus que passa perto desse horário |
| **Fico livre** | a hora que você fica disponível | pega o **próximo ônibus** no ponto mais próximo depois disso |
| **Quero chegar** | a hora que você quer chegar | acha o **melhor horário para sair** e o ônibus que ainda chega a tempo |

O ponto de embarque é escolhido **para cada ônibus**, entre as paradas mais perto de
você por onde ele ainda vai passar: ganha a que dá mais folga entre você chegar e ele
passar. Se várias dão tempo de sobra, fica a que pede menos caminhada. O **mapa e o
aviso usam sempre o mesmo ponto**, que só muda se outro ficar claramente melhor. Um
ponto escolhido por você no trajeto é sempre respeitado.

Em Feira de Santana, parada com nome começado em **"PC"** (parece ser ponto de controle da operação, como *PC VIADUTO DA
GETÚLIO*) não é sugerida para subir se a mesma linha tem uma parada comum a até 600 m dela. Você ainda pode escolhê-la.

Às vezes falta no mapa de ruas a travessia de uma avenida, e um ponto do outro lado
parece longe. Quando você está na rua do ônibus e a volta é absurda, o App usa a linha
reta com folga, mais 1,5 min para atravessar. Em **via expressa** vale sempre a rota do mapa.
O tipo da rua vem do OpenStreetMap, só com a posição do ponto.

Com isso o App calcula e mostra:

- o **ponto de embarque** (sempre **no sentido do seu destino** — só entram itinerários que passam no destino e pontos antes dele,
  sejam paradas oficiais ou o ponto do traçado onde o ônibus passa) e a
  **distância** até ele;
- o **tempo a pé** calculado por **ruas** (OSRM) e a **linha da caminhada** no
  mapa, sempre até o **ponto de embarque**. Sem localização da pessoa, parte de
  `zone.home`;
- o **ETA do ônibus** no ponto e o **tempo total** para conseguir pegá-lo;
- o **risco** de perder o ônibus: *dá tempo*, *corra* ou *pode perder*.

Se o destino está mais perto de você do que o ponto, o App não sugere ônibus.

Os avisos só saem **no horário e nos dias do trajeto**. Um trajeto **sem
horário** aparece no mapa, mas não avisa. A tolerância é de 30 min:

| Tipo | Quando pode avisar |
| --- | --- |
| **Ônibus passa** | da tolerância antes até a tolerância depois do horário |
| **Fico livre** | do horário até 60 min depois; com **Saindo de**, veja abaixo |
| **Quero chegar** | até 3 h antes, só para o ônibus que chega dentro da tolerância |

Se o horário acabar com você no ponto, a viagem segue aberta enquanto você estiver nele, até 5 h depois do horário (ou
até o limite que você pôs no trajeto). Quando você sai do ponto, o App espera mais 10 min para confirmar o embarque.

Em **Fico livre**, um resumo chega no horário: o próximo ônibus e a hora de sair.
Se não houver ônibus vindo, ele diz isso e avisa quando aparecer um. Nos outros
tipos, o App começa quando faltam uns 10 min para você sair (ou quando o ônibus
chega à distância de aviso).

Daí em diante **um cartão** acompanha a viagem, da espera até você descer. É uma
notificação que se atualiza no mesmo lugar, com os minutos que faltam. Só toca quando
importa: resumo, ônibus novo, **saia agora** e **chegando**. **Desça** vem numa
notificação própria. **Parar** vale para aquele horário inteiro.

Às vezes a cidade repete a mesma posição do ônibus por muitos minutos. Nesse caso o
cartão diz **sem sinal novo desde** tal hora e mantém a hora prevista pela última posição.
Se ela passar em 5 min e nada mudar, o App avisa que o ônibus já pode ter passado e
procura outro.

A viagem em andamento fica gravada. Depois de uma atualização ou de um reinício, o App
retoma o mesmo ônibus, sem repetir os avisos. Se ficar mais de 3 h desligado, só tira
o cartão do celular.

### Começar quando você sai

Em **Fico livre**, o campo **Saindo de** aceita uma zona do Home Assistant, como o
trabalho. O horário vira referência e vale a saída de verdade:

- saiu até 90 min antes: a viagem começa na hora;
- ainda está lá no horário: chegam o resumo e um "saia agora"; depois o App fica
  quieto e mostra o próximo ônibus quando você sair, até 3 h depois do horário;
- não esteve lá: não avisa nada.

A saída é percebida pelo GPS do celular, então pode atrasar alguns minutos.

### Hora de sair e qual linha pegar

O cartão toca uns minutos antes da hora de sair ("Saia às 17:34 (em 5 min) para pegar a
059") e de novo na hora. A conta usa a caminhada até o ponto e a folga de Avisos.

Em **Fico livre**, o App compara as linhas do trajeto e escolhe a que deve chegar antes ao
destino, mesmo que passe depois. Se o ganho for menor que 3 min, fica com a primeira. A
comparação usa só ônibus que já estão na rua ou com saída marcada pela cidade.

### Último ônibus e linha sem ônibus

- **Último ônibus provável**: em trajetos com **Saindo de**, avisa quando resta só mais um
  ônibus até o destino, até 2 h antes de ele passar. Sai uma vez por noite, e só se você
  esteve no local de saída e ainda não chegou.
- **Linha sem ônibus na rua**: no horário do trajeto, avisa se a linha está há 20 min sem
  nenhum ônibus e teve em pelo menos 80% dos dias parecidos nessa hora.

Os dois usam só o que o App gravou e precisam de 3 dias parecidos. Os dois desligam em
**Mais > Avisos**.

Há um **limite de notificações por dia** por pessoa (padrão 100, em Mais > Avisos).

No mapa aparece só a viagem aberta em **Agora**: o ônibus e a rota dele em laranja, o seu caminho até
o ponto pontilhado em azul e o destino. Quando não dá mais tempo de pegar o ônibus, ele, a rota e o
ponto ficam vermelhos.

## O que o App aprende

O App grava por onde os ônibus passam e quanto tempo levam. Usa isso para:

- **prever a chegada** com o tempo real de cada trecho naquela faixa de horário.
  Enquanto há pouca medição, usa a previsão da cidade e, sem ela, a velocidade;
- **desenhar a rota real**: o traçado oficial encaixado nas ruas, trocado só onde os ônibus desviam;
- **não sugerir paradas** que ficam num trecho que os ônibus pulam;
- **dizer a próxima saída do terminal** quando não há ônibus vindo, só com saídas que
  costumam acontecer mesmo.

Em **Linhas**, toque numa linha para ver isso por sentido e tipo de dia:

- **onde ele não costuma passar** e, em **Ver as paradas**, cada parada, em faixas de 2 horas,
  aparece como *vai*, *depende*, *não costuma ir* ou *ainda aprendendo*. Toque numa parada
  para ver em quantas viagens ele passou e a última vez;
- **caminho real no mapa**, por horário: os trechos em roxo, com o percentual em cada horário, e em
  quantas viagens o ônibus seguiu depois do ponto final;
- **saídas do terminal**: quanto mais alta a barra, mais dias se repetiu. Toque na próxima para ver todas;
- **quanto demora até o fim** em cada horário;
- **viagens gravadas**, com as paradas em que cada ônibus não passou.

O App lê os ônibus a cada 30 segundos, mesmo sem você viajar, mas só das linhas
monitoradas. Ele conclui depois de 3 dias parecidos (úteis, sábados ou domingos e feriados): *vai* se
passou em 80% das viagens ou mais, *não costuma ir* em 20% ou menos. Se a posição congelou
ou o ônibus sumiu do mapa, a parada fica *sem leitura* e não conta. As viagens ficam
guardadas por 45 dias. Dos avisos, só o último ônibus, a linha sem ônibus e o tempo dos
desvios confirmados usam as viagens gravadas.

Algumas variações começam longe do desenho que a cidade publica. Enquanto o ônibus não entra
na rota, a hora soma o caminho pelas ruas, a 18 km/h, com o tempo já aprendido na rota, e o
cartão avisa que ela é aproximada. Depois de 3 viagens medidas no mesmo lugar e sentido, vale
a mediana do tempo delas.

O mapa mostra só a rota do ônibus da sua viagem, até o destino. Toque em outro
ônibus para ver a dele; o traçado oficial aparece pontilhado quando é diferente.

Quando os ônibus saem da rota sempre no mesmo lugar, como num retorno mais adiante que o
do traçado, esse trecho aparece em **roxo** com o percentual das viagens que passam por ele. Variações da linha que a cidade desenha com o mesmo caminho somam as viagens nessa conta.
Aparece a partir de 3 viagens e 10% delas, e fica tracejado até ser visto em 3 dias. Toque
nele para ver os detalhes. Com 10 viagens em 3 dias, e 80% delas por ali, o tempo desse
trecho entra na previsão e nos avisos; abaixo de 60% ele deixa de valer.

## Rotinas: linhas aprendidas e trajeto sugerido

Você não precisa conhecer as linhas. O App lê, a cada 15 minutos, o GPS que o Home Assistant já guarda de cada pessoa (até
10 dias na primeira vez) e faz a conta depois da chegada:

1. separa os deslocamentos: saltos de mais de 250 m com menos de 15 min entre eles;
2. compara cada um com o caminho das linhas da cidade. Conta quando segue uma linha por 1 km ou mais e por pelo menos 55%
   do que a pessoa andou, sempre no sentido do ônibus;
3. procura uma espera de 2 min ou mais ao lado de um ponto da linha, antes de andar. Com a espera, a chance de ter sido
   ônibus é de 95%; sem ela, 44%, porque um carro pode fazer o mesmo caminho. Suas respostas ajustam essas contas.
   Se da chegada ao ponto até a saída passam 60 min ou mais, é um lugar, e não uma espera;
4. junta as viagens com os mesmos pontos (até 300 m) e a mesma hora (até 1 h da do meio). Vira rotina com 3 dias
   diferentes e frequência mínima de 30%, com margem para poucos dias (limite inferior de Wilson, z = 1,28). Só contam os
   dias com GPS, nas últimas 5 semanas. Feriado conta como domingo.

Servem todas as linhas que passam no ponto onde a pessoa sobe e depois no ponto onde ela desce.

- **Sugestão**: aparece em **Agora** e em **Trajetos**. **Criar** salva o trajeto, **Ajustar** abre a edição já preenchida e
  **Não** some com ela por 60 dias. Se já existe trajeto para o mesmo destino e hora, não há sugestão.
- **Linhas aprendidas**: acompanhadas só até 1 h antes e depois da hora da rotina. Se o trajeto dela já tem linhas
  escolhidas, valem as escolhidas. Saem com um toque ou depois de 30 dias sem uso.
- **Mais > Rotinas**: cada viagem reconhecida, por dia. Toque em uma para ver o motivo e dizer se foi ou não de ônibus, mesmo
  nas que o App dá como certas. A resposta vale só para aquela viagem, e dá para desfazer. Um "não" tira a viagem das rotinas
  e das linhas aprendidas. Já a pergunta "Você faz este caminho de ônibus?" vale para o caminho todo. Ali também se
  desliga o aprendizado de cada pessoa, o que apaga o que foi aprendido dela.

O **mapa da viagem** mostra o caminho do GPS por cima da rota da linha, com:

- **média**, da última posição no ponto até a primeira na chegada; **pico**, o trecho mais rápido entre duas posições com
  20 s ou mais entre elas; e o tempo no caminho. O celular manda posição a cada poucos minutos, então o pico real pode ser
  maior;
- **ônibus junto**: um ônibus que o App já acompanhava passou pelos mesmos lugares com até 2 min de diferença, em pelo
  menos 3 posições e 1 km. A primeira e a última posição ficam de fora. Um traço quer dizer que não havia ônibus gravado
  nessa hora;
- **tempo da linha**: combina se ficou entre 70% e 150% do que os ônibus costumam levar nesse trecho e horário.

Esses sinais ajudam a responder, mas não mudam a chance. O caminho é lido do Home Assistant na hora, que por padrão guarda
10 dias; depois, o mapa mostra só a rota da linha.

O App guarda pontos, horas, velocidades e chances por até 60 dias, nunca o caminho do GPS. Se o celular ficar sem posição durante a
viagem ou a espera, ela pode não ser reconhecida.

## Consultas à cidade

O App pergunta o mínimo ao sistema da cidade. A posição dos ônibus que estão no mapa é lida
a cada 30 s. Linha sem ônibus é procurada a cada 5 min, ou a cada 1 min perto dos horários em
que ela costuma sair e no horário dos seus trajetos. Linhas, rotas e pontos ficam guardados e
são conferidos uma vez por dia. Em **Mais > Cidade e consultas** você vê quantas foram por
dia e pode mandar conferir tudo na hora.

## Compartilhar aprendizado

Em **Mais > Compartilhar aprendizado** você exporta um arquivo com o que o App viu dos
ônibus e manda para outra pessoa que use o Bus Tracker na mesma cidade. Nada é enviado pela
internet pelo App.

- **Vai no arquivo**: viagens dos ônibus, saídas do terminal, tempo por trecho, caminho
  percorrido e previsto x real, das linhas que você deixar marcadas, e um código sorteado que
  identifica a instalação.
- **Não vai**: sua posição, pessoas, trajetos, zonas, diário, avisos e endereços.
- **Dá para deduzir**: quais linhas você acompanha e em que horas o App estava ligado.

Ao importar, o App mostra o que há no arquivo antes de usar. Arquivo de outra cidade é recusado.
Um arquivo novo da mesma pessoa entra no lugar do anterior. O que é importado fica separado do
seu, não é exportado de novo e sai no botão **Remover**; um modelo já treinado com ele só muda no
próximo treino. O tempo importado só completa trechos que o seu App ainda não mediu.

Se o download não começar no app do celular, abra o Home Assistant no navegador do computador.

## Diário de viagem

Em **Mais > Histórico** ficam as últimas 60 viagens: a hora prevista e a hora
em que o ônibus passou no ponto, quando o embarque foi percebido, os períodos sem sinal
e cada aviso enviado. A etiqueta diz quanto a previsão errou. A hora prevista é a de pelo menos 5 min antes. Se o
ônibus estava sem sinal, a passagem aparece como um intervalo. Nenhuma posição sua é
guardada no diário.

Acima do diário, **Últimos 7 dias** mostra a espera média no ponto, a viagem mais rápida e o
erro médio da previsão. No sábado, a partir das 9h, o mesmo resumo chega no celular sem som.

## Sensores para perguntar por voz

O App publica quatro sensores para cada pessoa. Um assistente ligado ao Home Assistant pode ler e responder
enquanto você anda, sem abrir a tela. `<nome>` é o nome da pessoa no App, sem acento.

| Sensor | Estado | Atributos |
| --- | --- | --- |
| `sensor.bus_tracker_<nome>` | dá tempo, apertado, não dá tempo, no ponto, no ônibus, sem ônibus, sem GPS ou fora do horário | `resumo` (a resposta pronta), `folga_min` |
| `sensor.bus_tracker_<nome>_proximo_onibus` | minutos até passar | linha, hora, ponto, sem sinal desde, os que você não alcança e os que vêm depois |
| `sensor.bus_tracker_<nome>_caminhada` | minutos até o ponto, no pior caso | metros que faltam, ritmo, idade do GPS |
| `sensor.bus_tracker_<nome>_viagem` | esperando, a bordo ou sem viagem | destino, onde e a que horas descer |

Eles mudam a cada 30 s no horário de um trajeto. Todos têm `calculado_as`: se essa hora for antiga no horário do
trajeto, o App parou. Os números são os do trajeto, então fora do horário dele não há resposta.

**Dá tempo** é chegar com a folga de **Mais > Avisos** ou mais, mesmo no pior caso. **Não dá tempo** é chegar depois do
ônibus mesmo no melhor. O resto é **apertado**.

A resposta fala do primeiro ônibus que ainda dá para pegar, mesmo apertado, e cita antes os que você não alcança mais. Se
nenhum der, fala do primeiro que passa.

A caminhada usa o sensor de distância do app do Home Assistant no iPhone (`sensor.<celular>_distance`), que precisa estar
ligado no app. Com 3 caminhadas do mesmo lugar (a casa ou o local de saída) ao mesmo ponto, o que falta é a mediana dos
metros delas menos o que você já andou. O ritmo é o dos últimos 5 min, misturado com o de costume. Sem as 3
caminhadas ou por outro caminho, a resposta é uma faixa. O App guarda só metros, minutos, o ponto e o nome do local.
Quem desliga o aprendizado em **Mais > Rotinas** não tem caminhadas gravadas.

## A bordo e chegada ao destino

O App percebe que você **embarcou** comparando as posições do seu celular com o
lugar onde cada ônibus do trajeto estava **no mesmo instante**. O iPhone manda a
localização a cada 1 a 5 min em movimento, então a confirmação leva uns minutos.
Vale qualquer ônibus que vá ao destino, não só o que estava sendo acompanhado.

Quando o ônibus chega com você no ponto, o App assume que você subiu: **Você deve estar na 059**. Enquanto confirma pelo
GPS, ele não manda correr nem troca de ônibus. Sem confirmação em 2 min, pergunta se você **pegou**. Responder é opcional:
**Peguei** confirma na hora e **Não peguei** faz o App procurar o próximo. Sem prova em 6 min, ele volta a procurar.

Se o seu GPS mostrar você em um veículo, **longe de todos os ônibus** do mapa, o App mostra **Em outro transporte** (van,
carona ou carro; ele não sabe qual) e a chegada aproximada. Os avisos de ônibus ficam em pausa e voltam se você ficar
5 min parado longe do destino. Se era um ônibus que a cidade não mostrou, toque em **Estou num ônibus**.
Uma van colada num ônibus ainda pode confundir.

O App guarda a linha, o ponto e a hora do ônibus que você confirmou. Nos dias parecidos, ele mostra **Talvez a 059 passe
às 10:13**, separado do que vem ao vivo e sem avisar no celular: com poucas viagens, é só uma pista. Se você chegou pelo
caminho de uma linha sem dizer nada, a tela pergunta depois se era ônibus.

Se o celular não mandar posição depois que o ônibus passou por você, o App pede uma em silêncio,
no máximo 3 vezes por hora. Nada aparece no celular, e o pedido não conta na cota do Home Assistant.
Responder ajuda: um cálculo novo, ainda em teste, compara a chance de embarque com a sua resposta.

No mapa, você e o ônibus viram **um marcador só**: o da linha, com a sua inicial junto (duas
pessoas no mesmo ônibus, duas iniciais). Ele usa a posição mais avançada entre os dois. O trecho já
percorrido fica apagado. Se o ônibus ficar sem sinal, o marcador segue **pelo celular** e avisa.
Ao descer, você volta a ter o seu marcador.

As pessoas aparecem com a foto que têm no Home Assistant, ou com a inicial. Quem está junto divide um
marcador só. O desenho se escolhe em **Mais > Desenhos no mapa**: foto com ponta, cartão ou inicial.

O desenho do ônibus se escolhe em **Mais > Desenhos no mapa**: seta de navegação, disco com seta,
placa com seta ou ônibus visto de cima. Quando a rota dele está desenhada, ele fica preso ao traço;
a mais de 60 m, aparece onde o GPS diz.

O ponto de ônibus se escolhe na mesma tela: placa, gota, abrigo ou etiqueta. Laranja é o da sua viagem,
vermelho quando não dá mais tempo de pegar o ônibus, escuro o que está perto de você e cinza os demais.

A bordo há dois avisos:

- **Prepare-se para descer**, quando faltam 3 min (mude em **Mais > Avisos**; 0 desliga). A
  previsão usa a velocidade média da sua viagem, com as paradas, e a posição mais
  avançada entre o GPS do ônibus e o do celular.
- **Chegando ao destino**, quando **você ou o ônibus** chega perto (200 m). Pelo ônibus,
  o App soma o que ele anda até a próxima leitura, para não avisar tarde. Depois disso o
  rastreio termina e não recomeça naquele horário.

No iPhone, os botões da notificação só aparecem com o dedo pressionado nela. Os mesmos
botões ficam em **Agora** durante a viagem: toque na notificação para abrir o App.

**Já desci** encerra a viagem antes da hora ou, depois do último aviso, anota no diário
quando você desceu de verdade. No App, aperte e segure o botão por 2 segundos. Se mesmo assim foi sem querer, toque em
**Voltar à viagem**, em **Agora**, em até 10 minutos: a viagem continua de onde estava. Pela notificação não há
confirmação, mas o cartão dela passa a ter o mesmo botão de voltar.

### Você está neste ônibus?

Vem ligado; para desligar, **Mais > Avisos > Perguntar se estou num ônibus**. Com o app aberto, se você e um ônibus
andarem 300 m juntos, ou se a chance de você ter embarcado chegar a 95%, ele pergunta em **Agora**. **Sim** começa a viagem já a bordo, mesmo fora do
horário do trajeto. **Não** vale por 30 min para aquele ônibus. Só entram os ônibus que o App já acompanha.

O celular pede permissão para ler o GPS na primeira vez que você abre o App fora de casa. Sem ela, e no app do Home Assistant para Android, vale a posição
que o Home Assistant recebe, que demora mais. O seu usuário do Home Assistant precisa estar ligado à sua pessoa.

### Avisar alguém

No trajeto, **Avisar alguém quando eu embarcar** escolhe um celular do Home Assistant. A
pessoa recebe a linha em que você está e a hora prevista de chegada, uma vez por viagem:

- **Só quando eu tocar em Avisar**: o cartão pergunta e o botão fica no mapa;
- **Em toda viagem deste trajeto**: vai sozinho quando o App percebe o embarque.

Cada trajeto pode ter uma **hora limite** (opcional) para parar de avisar.

## Cidades

Você escolhe a cidade **dentro do painel**, em **Mais > Cidade e consultas**. A lista
de linhas (e tudo o mais) passa a usar a cidade escolhida, e a seleção fica
salva.

| Cidade | Valor |
| --- | --- |
| Feira de Santana (BA) | `feira_de_santana` |
| Belo Horizonte (MG) | `belo_horizonte` |
| Teresina (PI) | `teresina` |

### Outra cidade (SIUMobile)

No painel, escolha **Outra cidade…** e preencha URL base, praça e pacote.

| Campo | Para que serve |
| --- | --- |
| URL base | URL da API, ex.: `http://xxx.siumobile.com.br:6060/siumobile-ws-v01/rest/ws` |
| Praça | Código da praça usado nos endpoints V3 (ex.: `BHZ`; em Feira é `null`) |
| Pacote | Pacote do app oficial, enviado no cabeçalho `X-Requested-With` (ex.: `com.tacom.siumobilebh`) |

> Use as ferramentas de desenvolvedor do navegador ou a captura de tráfego do
> app oficial para descobrir esses três valores.

## Configuração

**Toda a configuração é feita dentro do painel** (aba **Mais**) — o App não
tem mais opções na tela de configuração do Home Assistant. Em **Mais > Avisos** cada mudança
salva sozinha. Ali ficam:

- velocidade a pé e folga para chegar ao ponto;
- quantos minutos antes avisar a hora de sair e a de descer;
- avisos de último ônibus e de linha sem ônibus, e o resumo da semana;
- distância máxima até o ponto de embarque (mais longe não avisa);
- máximo de notificações por dia;
- não enviar avisos (o App faz todo o resto) e log detalhado.

A cidade e as linhas monitoradas ficam em **Mais > Cidade e consultas** e em **Linhas**.

## Simular uma viagem

Serve para achar erros. Em **Mais**, ligue **Modo desenvolvedor** e abra **Simular viagem**. Escolha um ônibus que já
passou, quem viaja, onde sobe e onde desce. A simulação começa 12 min antes de o ônibus passar no ponto, com o relógio
daquele dia. A faixa roxa no topo pausa, muda a velocidade e sai.

- As posições do ônibus vêm do histórico do Home Assistant (cerca de 10 dias).
- O GPS da pessoa é inventado, com uma posição a cada 1 a 5 min. Em **GPS real**, o App repete as posições que o celular
  mandou naquele dia, com os trajetos cadastrados.
- Nada chega ao celular, à cidade ou ao que o App aprendeu.
- A previsão que a cidade deu na hora não fica guardada: vale a conta do App, que pode sair um pouco melhor que no dia.

## Observações

- Os avisos usam o serviço `notify.mobile_app_*` do Home Assistant; instale o
  app do HA no celular para receber.
- Os veículos também são publicados como `device_tracker.bustracker_<veiculo>`.
- A configuração do painel fica salva em `/data/bus_tracker.json` e sobrevive a
  reinícios e atualizações.
- A API do SIUMobile é pública e sem autenticação; evite consultas agressivas.

/* ------------------------------------------------ ônibus selecionado */
const nomeCurto = s => { s = String(s||""); return s.length>42 ? s.slice(0,41).trim()+"…" : s; };
let onibusSelD = null, verPassadas = false, verResto = false;
/* `o` vem da lista de um ponto e não é acompanhado: um veículo que só a cidade vê, ou uma saída ainda sem veículo */
let previstoSel = null;
const abrirPrevisto = o => selecionarOnibus(o.id || `saida-${o.cod_it}-${o.hora_saida}`, {...o, em:Date.now(), cod:((pontoSel||{}).cods||[])[0]});
async function selecionarOnibus(id, o){
  previstoSel = o || null;
  onibusSel = id;
  onibusSelD = null;
  rotaAjustada = verPassadas = verResto = false;
  const info = document.getElementById("rota-info");
  restaurarPainel(info);       // ao escolher um ônibus, garante o painel aberto
  abrirPainel(info);
  info.scrollTop = 0;
  renderOnibusSel();
  if (mapaD) desenharMapa();
  desenharPontos(); desenharRota();
  await desenharRotaSel();
}
async function desenharRotaSel(){
  if (!rotaSelLayer) return;
  if (!onibusSel){ rotaSelLayer.clearLayers(); return; }
  const id = onibusSel;
  let d;
  const px = previstoSel;
  try { d = await api(px ? "/api/previsto?"+new URLSearchParams({linha:px.linha, cod_it:px.cod_it, id:px.id||"", hora:px.hora_saida||"", cod:px.cod||"", eta:Math.max(0, (px.eta_min||0)-(Date.now()-px.em)/60000).toFixed(1)}) : "/api/onibus/"+encodeURIComponent(id)); }
  catch(e){ return; }
  if (id !== onibusSel) return;                 // trocou de ônibus enquanto a resposta vinha
  if (!d || !d.ok){ limparSelecao(); return; }
  onibusSelD = d;
  const o = d.onibus||{}, paradas = d.paradas||[];
  paradasSelList = paradas.map(p=>({cod: p.cod, nome: p.nome, lat: p.lat, lon: p.lon}));
  paradasSelLinha = o.linha || "";

  refazerMarcas();
  rotaSelLayer.clearLayers();
  let bounds = null;
  // caminho que os ônibus fazem de verdade; o oficial só aparece se for diferente
  const pontilhada = pts => L.polyline(pts, {weight:3, dashArray:"2 7", className:"r-oficial", interactive:false}).addTo(rotaSelLayer);
  if (d.desvios) pontilhada(d.rota);
  (d.apagadas||[]).forEach(pontilhada);           // trecho oficial que quase nenhum ônibus faz
  // o que ele já fez fica mais fraco, por baixo do que falta
  const {feito, falta} = partirRota((mkOnibus[id]||{}).b || (o.lat != null ? o : null), d.linhas||[], paradas.filter(p=>p.passou));
  feito.forEach(pts=>linhaRota(pts, "r-bus feita", rotaSelLayer));
  // sem veículo ainda não há viagem: a rota aparece fraca
  const semVeic = px && o.lat == null;
  falta.forEach(pts=>linhaRota(pts, semVeic ? "r-bus fraca" : "r-bus", rotaSelLayer));
  if (px && !semVeic){ const b = noTraco(o, d.linhas||[]); L.marker([b.lat,b.lon], {icon:busIcon(b, true), interactive:false, zIndexOffset:1000}).addTo(rotaSelLayer); }
  (d.linhas||[]).forEach(pts=>{ if (pts.length > 1) bounds = bounds ? bounds.extend(pts) : L.latLngBounds(pts); });
  (d.caminhos||[]).forEach((x,i)=>{ desenharDesvio(x, x, rotaSelLayer, i < 3); if (bounds) bounds.extend(x.pts); });
  rotaSelMarkers = paradas.map((p, idx)=>L.circleMarker([p.lat,p.lon], {radius:5, weight:3, className:"r-parada"+(p.passou?" foi":""), bubblingMouseEvents:false})
    .bindPopup(popIco(esc(nomeBonito(p.nome)), p.passou ? "Já passou" : p.eta_min!=null || p.prev ? "Passa "+textoEta(p) : "")
      + `<div style="margin-top:10px"><button class="bt sm" onclick="criarTrajetoNoPonto(${idx})">Descer aqui num trajeto</button></div>`)
    .addTo(rotaSelLayer));
  renderOnibusSel();
  if (bounds && !rotaAjustada){
    mapa.fitBounds(bounds, margensMapa(document.getElementById("rota-info")));
    rotaAjustada = true;
  }
}
/* Quanto falta, sempre do mesmo jeito. A cidade manda "2 Minutos" ou "SAÍDA: 17:30"; a conta do app, minutos */
function textoEta(p){
  const m = /^\s*(\d+)\s*min/i.exec(p.prev||""), h = /(\d{1,2}:\d{2})/.exec(p.prev||"");
  if (h) return "sai "+h[1];
  const n = m ? +m[1] : p.eta_min!=null ? Math.round(p.eta_min) : null;
  return n == null ? esc(p.prev||"") : n < 1 ? "agora" : "em "+n+" min";
}
function renderOnibusSel(){
  const d = onibusSelD, px = previstoSel, o = (d && d.onibus) || px || {}, vivo = (mkOnibus[onibusSel]||{}).b || (px && d && o.lat != null ? o : null);
  if (!o.linha && vivo) o.linha = vivo.linha;
  const onde = !vivo ? (px ? px.hora_saida ? `Sai do terminal às ${esc(px.hora_saida)}, sem ônibus definido ainda` : "A cidade não mandou a posição agora" : "") : vivo.sem_sinal ? textoSemSinal(vivo)
    : vivo.lido_s != null ? "Posição de "+(vivo.lido_s < 90 ? "agora" : fmtIdade(vivo.lido_s)+" atrás")
    : (vivo.vel_kmh ? Math.round(vivo.vel_kmh)+" km/h" : "Parado")+", posição de "+(vivo.parado_s < 90 ? "agora" : fmtIdade(vivo.parado_s)+" atrás");
  const nd = nomeEDestino(o.linha||"", o.destino);
  const topo = `<div class="grab" aria-hidden="true"></div><div class="lh" style="align-items:flex-start"><span class="pt-l a g">${esc(o.linha||"")}</span>
    <div class="c"><div class="st">${esc(nd.a)}</div>${nd.b ? `<div class="meta">${esc(nd.b)}</div>` : ""}<div class="meta">${onde}${o.acessivel===true ? ACESSIVEL : ""}</div></div>
    <button class="btn-x" type="button" title="Fechar" onclick="limparSelecao()">${ic("close")}</button></div>`;
  const info = document.getElementById("rota-info");
  if (!d) return porHtml(info, topo + `<div class="corpo">${ESQUELETO}</div>`);
  const ps = d.paradas||[], foi = ps.filter(p=>p.passou).length, prox = ps.findIndex(p=>!p.passou);
  // o ponto da viagem aberta, o que a pessoa estava olhando ou o mais perto dela onde este ônibus passa
  const v = viagemAberta(), perto = ((pontosD||{}).por_linha||[]).find(x=>(x.vindo||[]).some(y=>String(y.id)===String(onibusSel)));
  const pp = perto && pontosD.pontos[perto.ponto];
  const alvo = pontoSel || (v && v.estado !== "bordo" && v.t.ponto) || (pp && {lat:pp.lat, lon:pp.lon, tempo_min:(pp.pe||{}).min});
  let meu = -1;
  if (alvo) ps.forEach((p,i)=>{ const m = distM([p.lat,p.lon],[alvo.lat,alvo.lon]); if (m < 45 && (meu<0 || m < distM([ps[meu].lat,ps[meu].lon],[alvo.lat,alvo.lon]))) meu = i; });
  const linha = i => { const p = ps[i], eu = i===meu;
    const sub = eu ? `<b>Seu ponto</b>${alvo.tempo_min ? `, ${Math.max(1,Math.round(alvo.tempo_min))} min a pé` : ""}` : i===prox ? "Próxima parada" : i===ps.length-1 ? "Fim da linha" : "";
    return `<button type="button" class="pr${p.passou?" f":""}${eu?" eu meu":""}" onclick="focarParada(${i})"><span class="lh"><span class="c">${esc(ruaComNumero(p.nome))}</span>
    <span class="fim">${p.passou ? "" : textoEta(p)}</span></span>${sub ? `<span class="meta">${sub}</span>` : ""}</button>`; };
  const ver = (txt, acao, cls) => `<button type="button" class="pr${cls}" onclick="${acao}"><span class="lh"><span class="c">${txt}</span><span class="fim meta">mostrar</span></span></button>`;
  /* De baixo para cima, como o ônibus anda no mapa: o fim da linha no topo, o ônibus embaixo e, depois
     dele, o que já passou. Ficam à vista as próximas, o ponto da pessoa e o fim; o resto se junta. */
  const vista = i => verResto || i < foi+(EH_CELULAR() ? 3 : 5) || i===meu || i===ps.length-1;
  let falta = "";
  for (let i = foi; i < ps.length;){
    let k = i; while (k < ps.length && !vista(k)) k++;
    if (k-i > 1){ falta = ver(`Mais ${k-i} paradas`, "verResto=true;renderOnibusSel()", " mais") + falta; i = k; }
    else falta = linha(i++) + falta;
  }
  const bus = vivo ? `<div class="pr bus"><span class="lh"><span class="c">${vivo.sem_sinal ? "Última posição do ônibus" : "O ônibus está aqui"}</span></span></div>` : "";
  const antes = !foi ? "" : verPassadas || foi < 2 ? ps.slice(0, foi).map((_,i)=>linha(i)).reverse().join("") : ver(foi+" paradas já passaram", "verPassadas=true;renderOnibusSel()", " f");
  porHtml(info, topo + `<div class="corpo">${px && !px.id ? `<div class="no conf-p">${confiancaLonga(px.chance)}</div>` : ""}<div style="margin-top:20px">${ps.length ? falta + bus + antes : '<div class="vazio">Sem paradas previstas.</div>'}</div>
    <button class="bt sec larga" type="button" onclick="criarTrajetoNoPonto(-1)">Criar trajeto com esta linha</button></div>`);
}

function focarParada(idx){
  const p = paradasSelList[idx]; if (!p || p.lat == null) return;
  // a parada fica no meio da parte do mapa que o painel não cobre
  if (mapa) mapa.fitBounds(L.latLngBounds([[p.lat,p.lon]]), {...margensMapa(document.getElementById("rota-info")), maxZoom:Math.max(mapa.getZoom(), 15), animate:true});
  if (focoParadaMk && mapa) mapa.removeLayer(focoParadaMk);
  focoParadaMk = L.circleMarker([p.lat,p.lon], {radius:16, weight:4, className:"r-foco pontoFoco", interactive:false}).addTo(mapa);
  setTimeout(()=>{ if (focoParadaMk && mapa){ mapa.removeLayer(focoParadaMk); focoParadaMk = null; } }, 3500);
}
/* idx < 0: só a linha, o destino fica para a pessoa escolher */
function criarTrajetoNoPonto(idx){
  const p = paradasSelList[idx];
  if (!largarTrajeto()) return;
  novoTrajeto();
  if (paradasSelLinha) tj.linhas = new Set([paradasSelLinha]);
  if (p && p.lat != null) definirDestino(p); else mudouTrajeto();
  carregarDestinos();
  limparSelecao();
  trocarAba("trajeto");
}
function limparSelecao(){
  onibusSel = onibusSelD = previstoSel = null;
  rotaAjustada = false;
  if (rotaSelLayer) rotaSelLayer.clearLayers();
  fecharPainel(document.getElementById("rota-info"));
  if (mapaD) desenharMapa();
  voltarPontos();
}

/* ------------------------------------------------ a viagem de agora */
const ACESSIVEL = '<svg class="pt-ac" viewBox="0 0 24 24" role="img" aria-label="Ônibus acessível"><title>Ônibus acessível</title><use href="#ic-wheel"/></svg>';
const ESQUELETO = '<div role="status" aria-label="Carregando"><div class="esq" style="width:62%;height:18px"></div><div class="esq"></div><div class="esq" style="width:80%"></div><div class="esq" style="width:46%"></div></div>';
const artigo = l => "a "+esc(l);          // "a 085", como nos avisos do celular
let viagemSel = null, viagemVista = "";
const respondendo = {};                    // resposta enviada, esperando o app confirmar
/* o que está acontecendo agora, em ordem: pergunta, a bordo, no horário e trajetos sem hora.
   A situação vem do servidor; aqui só se escolhe o que mostrar */
/* quem abriu a tela vem do servidor (`eu`), nunca é escolhido aqui. Só quem viaja vê "você" e os botões */
const euId = () => ((mapaD||{}).eu||{}).id;
const ehMinha = x => !!euId() && x.pessoa_id === euId();
function viagens(){
  const vs = [];
  trajetosLive.forEach(t=>{
    const r = rastreiosLive.find(x=>String(x.trajeto_id)===String(t.id)), semHora = !(t.horarios||[]).length;
    if (!r && (t.chegou || t.encerrada || t.fora_do_horario || t.longe || t.perto_destino || (!semHora && !t.agora) || (semHora && !t.bus_id))) return;
    const bordo = !!(r && r.a_bordo), outro = !!(r && r.outro && !bordo), pergunta = !!(r && r.passou && !r.bus_id && !bordo && !outro);
    const bus_id = bordo ? r.bus_id : pergunta || outro ? null : (r && r.bus_id) || t.bus_id;
    const b = bordo || !bus_id ? null : (t.onibus||[]).find(x=>String(x.id)===String(bus_id)) || null;
    vs.push({id:String(t.id), t, r, b, bus_id, semHora:semHora && !r, noPonto:!!(t.ponto && t.ponto.dist_m <= PONTO_M),
      estado: bordo ? "bordo" : outro ? "outro" : pergunta ? "pergunta" : b ? "espera" : "procurando",
      peso: (pergunta ? 0 : bordo || outro ? 1 : r ? 2 : semHora ? 4 : 3) + (ehMinha(t) ? 0 : 10)});
  });
  return vs.sort((a,b)=>a.peso-b.peso);
}
function viagemAberta(){
  const vs = viagens();
  return vs.find(v=>v.id===viagemSel) || vs.find(v=>!v.semHora && ehMinha(v.t)) || null;
}
function abrirViagem(id){
  viagemSel = id; mapaMexido = false; viagemVista = "";
  painelPontos().scrollTop = 0;
  renderPontos(); desenharMapa(); enquadrarViagem();
}
const destinoDe = v => nomeBonito((v.t.destino||{}).nome || (v.r||{}).destino_nome || "");
/* sem ônibus para pegar, o caminho a pé até o ponto continua na tela enquanto vale o horário do trajeto
   ("fico livre às 17:30": das 17:30 em diante, ou de quando a pessoa saiu), menos perto do destino */
const mostraPe = v => v.estado==="procurando" && v.t.agora && (v.t.tipo_horario!=="liberado" || v.t.alvo_min <= 0) && !!v.t.ponto && !v.t.perto_destino && !v.t.chegou && !v.t.longe;
const caixaPe = v => !mostraPe(v) ? "" : caixa("walk", v.noPonto ? `${quemE(v) ? esc(quemE(v)) : "Você"} está no ponto.` :
  `${Math.max(1,Math.round(v.t.ponto.tempo_min))} min a pé até o ponto, em ${esc(ruaDoPonto(v.t.ponto.nome))}, ${fmtDist(v.t.ponto.dist_m)}.`);
const quemE = v => ehMinha(v.t) ? "" : v.t.pessoa;
/* a viagem de outra pessoa só abre com um toque; este botão a fecha */
const botaoMinhaTela = () => `<button class="bt lk" type="button" onclick="minhaTela()">${euId() ? "Voltar para a minha tela" : "Voltar"}</button>`;
function minhaTela(){ abrirViagem(null); carregarPontos(); }
/* horas da viagem, com a mesma conta que o app usa nos avisos */
function horasDa(v){
  const b = v.b, base = mapaD.agora, livre = v.t.tipo_horario === "liberado" ? Math.max(v.t.alvo_min||0, 0) : 0;
  const pe = v.noPonto ? 0 : (b.ponto||v.t.ponto).tempo_min;
  const passa = base + (b.eta_min - (b.sem_sinal ? b.atraso_min||0 : 0))*60;
  return {pe, passa, sair: base + Math.max(b.sair_min!=null ? b.sair_min : b.eta_min-pe, livre)*60,
          chega: b.chega_min!=null && b.tempo_viagem_min!=null ? base + b.chega_min*60 : null};
}
const emMin = ts => Math.round((ts - agoraSrv())/60);
const daquiA = (ts, antes, ja, as) => { const m = emMin(ts); return m < 1 ? ja : m < 60 ? `${antes} ${m} min` : `${as} ${fmtHora(ts)}`; };
/* com o cartão ativo neste ônibus, quem decide o "agora" é o App: tela e notificação dizem o mesmo */
function saiaDe(v, sair){
  const r = v.r, segue = r && v.b && String(r.bus_id) === String(v.b.id) && ["esperando","preparar","sair"].includes(r.fase);
  const sai = quemE(v) ? "Sai" : "Saia";
  if (segue && r.sair) return sai+" agora";
  return daquiA(segue ? Math.max(sair, agoraSrv()+60) : sair, sai+" em", sai+" agora", sai+" às");
}
/* faixa proporcional: a pé (azul), espera (pontilhado) e ônibus (laranja) */
function fita(partes, horas, cls=""){
  const larg = {pe:"46px", es:"14px", bu:"58px"};
  return `<div class="fita ${cls}" aria-hidden="true"><div class="b">${partes.filter(p=>p[1] > .4).map(([c,min,l])=>
    `<span class="${c}" style="flex:${Math.max(1,min)} 1 ${larg[c]}">${c==="pe" ? ic("walk")+Math.max(1,Math.round(min)) : c==="bu" ? ic("bus")+esc(l) : ""}</span>`).join("")}</div>
    <div class="h">${horas.map(h=>`<span>${h}</span>`).join("")}</div></div>`;
}
const botaoDesci = v => respondendo[v.r.chave]==="DESCI" ? '<button class="bt" type="button" disabled>Encerrando…</button>'
  : `<button class="bt sec seg" type="button"${respondendo[v.r.chave] ? " disabled" : ""} data-seg="desci" data-k="${esc(v.r.chave)}" data-aviso="A viagem termina e os avisos dela param.">Já desci</button>`;
/* Com o app aberto, o servidor compara o GPS desta tela com os ônibus e diz o que perguntar.
   A posição só é lida com a opção ligada, a página visível e ninguém a bordo. */
let aquiD = null, aquiPos = null, aquiVigia = null, aquiNegou = false, aquiErro = "", aquiIndo = "", aquiOnde = null, aquiTodas = false, aquiSeq = 0, aquiDesde = 0, aquiVeio = false, aquiFalha = false;
const aquiLigado = () => !!(est.ajustes||{}).perguntar_onibus && !document.hidden;
const aquiBordo = () => !!aquiD && rastreiosLive.some(r=>r.a_bordo && r.pessoa_id===aquiD.pessoa);
const aquiPode = () => !!navigator.geolocation && window.isSecureContext;
const aquiPrecisa = () => !SIM && aquiLigado() && !!aquiD && !!aquiD.gps && !aquiBordo() && matchMedia("(pointer:coarse)").matches;
/* o que contar em Atividade quando a posição desta tela não chega */
const aquiEstado = () => !aquiPrecisa() ? null : !aquiPode() ? "sem" : aquiNegou ? "negado" : aquiFalha ? "falhou" : !aquiVeio && aquiVigia !== null && Date.now()-aquiDesde > 30000 ? "calado" : null;
function aquiGps(){
  // no computador a posição vem da rede e atrapalha: ali vale só a do Home Assistant
  const quer = aquiPrecisa() && !aquiNegou && aquiPode();
  if (quer && aquiVigia === null){
    aquiDesde = Date.now(); aquiVeio = aquiFalha = false;
    aquiVigia = navigator.geolocation.watchPosition(p=>{ aquiPos = p; aquiVeio = true; aquiFalha = false; },
      e=>{ if (e.code === 1){ aquiNegou = true; aquiGps(); renderAjustes(); } else aquiFalha = true; }, {enableHighAccuracy:true, maximumAge:5000});
  }
  if (!quer && aquiVigia !== null){ navigator.geolocation.clearWatch(aquiVigia); aquiVigia = aquiPos = null; }
}
async function aquiVez(){
  aquiGps();
  if (!aquiLigado() || aquiBordo()){
    if (aquiD && aquiD.pergunta || aquiOnde){ aquiD = {...aquiD, pergunta:null}; aquiOnde = null; renderPontos(); }
    return;
  }
  if (aquiIndo || aquiOnde) return;
  const p = aquiPos, seq = ++aquiSeq, sem = !!aquiD && !aquiD.pessoa; aquiPos = null;
  let d;
  try { d = await api("/api/aqui", {pos: p && {lat:p.coords.latitude, lon:p.coords.longitude, acc:p.coords.accuracy, idade_s:Math.max(0, (Date.now()-p.timestamp)/1000)}, gps:aquiEstado()}, true); } catch(e){ return; }
  if (seq !== aquiSeq || aquiIndo || aquiOnde || !d || !d.ok) return;
  aquiD = d; aquiGps(); renderPontos();
  if (sem !== !d.pessoa) renderAjustes();
}
async function aquiResponde(chave, dados){
  if (aquiIndo) return;
  aquiIndo = chave; aquiErro = ""; aquiSeq++; renderPontos();
  let r; try { r = await api("/api/no_onibus", dados); } catch(e){ r = {}; }
  if (r.ok){
    aquiOnde = r.escolher || null; aquiTodas = false;
    if (!aquiOnde && aquiD) aquiD.pergunta = null;
    if (r.trajeto){ viagemSel = String(r.trajeto); mapaMexido = false; await carregarMapa(); }
  } else aquiErro = r.erro || "Não consegui falar com o app. Toque de novo.";
  aquiIndo = ""; renderPontos();
}
function aquiCancela(){ aquiOnde = null; aquiErro = ""; renderPontos(); }
function htmlNoOnibus(){
  const q = (aquiD||{}).pergunta, erro = aquiErro ? `<span class="meta" role="alert">${esc(aquiErro)}</span>` : "";
  const bt = (k, txt, dados, sec) => `<button class="bt${sec?" sec":""}" type="button"${aquiIndo?" disabled":""} onclick="aquiResponde('${esc(k)}',${esc(JSON.stringify(dados))})">${aquiIndo===k ? "Enviando…" : esc(txt)}</button>`;
  const cartao = (tit, sub, bts) => `<div class="conf volta" role="status"><b>${tit}</b><span class="meta">${sub}</span>${erro}${bts}</div>`;
  if (aquiOnde){
    const o = aquiOnde, lin = (k, nome, dados) => `<button type="button" class="li"${aquiIndo?" disabled":""} onclick="aquiResponde('${esc(k)}',${esc(JSON.stringify({sim:true, id:o.id, ...dados}))})"><span class="c"><b class="q">${esc(nomeBonito(nome))}</b></span><span class="ir">${ic("ir")}</span></button>`;
    const ps = aquiTodas ? o.paradas : o.paradas.slice(0, 6), resto = o.paradas.length - ps.length;
    return cartao(`Onde você desce ${"d"+artigo(o.linha)}?`, o.paradas.length || o.trajetos.length ? "O app avisa antes de chegar." : "Não achei as próximas paradas deste ônibus.",
      `<div>${o.trajetos.map(t=>lin("t"+t.id, t.nome, {trajeto:t.id})).join("")}${ps.map(p=>lin("p"+p.cod, p.nome, {cod:p.cod})).join("")}</div>
      <div class="bts">${resto > 0 ? `<button class="bt sec" type="button" onclick="aquiTodas=true;renderPontos()">Mais ${resto} ${resto===1?"parada":"paradas"}</button>` : ""}<button class="bt sec" type="button" onclick="aquiCancela()">Cancelar</button></div>`);
  }
  if (!q) return "";
  if (q.voltar) return cartao(`Você ainda está n${artigo(q.linha)}?`, `A viagem foi encerrada às ${fmtHora(q.ts)}, mas você e o ônibus continuam andando juntos.`,
    `<div class="bts">${botaoResposta({r:{chave:q.voltar}},"VOLTAR","Voltar à viagem")}${botaoResposta({r:{chave:q.voltar}},"DESCIMESMO","Desci mesmo",true)}</div>`);
  const os = q.onibus, nao = {sim:false, ids:os.map(o=>o.id)};
  if (os.length > 1) return cartao("Em qual ônibus você está?", (os[0].metros ? "Dois ônibus estão andando junto com você." : "Pelo seu GPS, você está em um destes dois.")
      + [...new Set(os.map(o=>o.linha).filter(Boolean))].map(l=>linhaComNome(l)).join(""),
    `<div class="bts">${os.map(o=>bt("s"+o.id, o.rotulo, {sim:true, id:o.id})).join("")}${bt("nao", "Nenhum", nao, true)}</div>`);
  const o = os[0];
  return cartao(`Você está n${artigo(o.linha)}?`, `${o.metros ? `Você e o ônibus ${esc(o.id)} andaram ${fmtDist(o.metros)} juntos.` : `Pelo seu GPS, a chance de você estar no ônibus ${esc(o.id)} é de ${o.chance}%.`}${o.desce ? ` Desce em ${esc(nomeBonito(o.desce))}.` : ""}`,
    `<div class="bts">${bt("s"+o.id, "Sim, estou nela", {sim:true, id:o.id})}${bt("nao", "Não", nao, true)}</div>`);
}
/* chegou por outro transporte, mas pelo caminho de uma linha: quem responde ensina o app para a próxima vez */
let foiIndo = "", foiErro = "";
async function foiOnibus(id, linha){
  if (foiIndo) return;
  foiIndo = id; foiErro = ""; renderPontos();
  let r; try { r = await api("/api/foi_onibus", {id, linha}); } catch(e){ r = {}; }
  if (!r.ok) foiErro = r.erro || "Não consegui falar com o app. Toque de novo.";
  await carregarMapa(); foiIndo = ""; renderPontos();
}
const htmlFoi = () => (mapaD.foi_onibus||[]).filter(ehMinha).map(q=>{
  const uma = q.linhas.length === 1;
  const bt = (l, txt, sec) => `<button class="bt${sec ? " sec" : ""}" type="button"${foiIndo ? " disabled" : ""} onclick="foiOnibus(${esc(JSON.stringify(q.id))},${esc(JSON.stringify(l))})">${esc(txt)}</button>`;
  return `<div class="conf volta" role="status"><b>Você foi de ônibus ou em outro transporte?</b>
    <span class="meta">Chegou às ${fmtHora(q.ts)} pelo caminho ${uma ? "da "+esc(q.linhas[0]) : "das linhas "+esc(q.linhas.join(", "))}, mas nenhum ônibus aparecia no mapa. A resposta ajuda na próxima viagem.</span>
    ${foiErro ? `<span class="meta" role="alert">${esc(foiErro)}</span>` : ""}
    <div class="bts">${q.linhas.map(l=>bt(l, (uma ? "Ônibus, na " : "Na ")+l)).join("")}${bt(null, "Outro transporte", true)}</div></div>`; }).join("");
/* ônibus sem GPS que alguém já pegou: só uma pista, sempre separada do que vem ao vivo */
const jaPegou = x => { const eu = ((mapaD||{}).eu||{}).nome, q = x.quem.map(n=>n===eu ? "você" : n), s = juntarNomes(q.length ? q : ["alguém"]);
  return `${esc(s.charAt(0).toUpperCase()+s.slice(1))} já ${x.quem.length > 1 ? "pegaram" : "pegou"} aqui ${x.vezes===1 ? "1 vez" : x.vezes+" vezes"}, sem GPS no mapa.`; };
const caixaTalvez = v => (v.t.talvez||[]).slice(0,1).map(x=>caixa("clock", `<b>Talvez a ${esc(x.linha)} passe às ${ptHora(x.min)}.</b> ${jaPegou(x)}`)).join("");
const htmlVoltar = () => (mapaD.encerrou||[]).filter(e=>ehMinha(e) && e.ate > agoraSrv() && e.chave !== ((aquiD||{}).pergunta||{}).voltar).map(e=>`<div class="conf volta" role="status"><b>Viagem da ${esc(e.linha)} encerrada</b>
    <span class="meta">Você avisou que desceu às ${fmtHora(e.ts)}. Dá para voltar até ${fmtHora(e.ate)}.</span>
    <div class="bts">${botaoResposta({r:e},"VOLTAR","Voltar à viagem")}${botaoResposta({r:e},"DESCIMESMO","Desci mesmo",true)}</div></div>`).join("");
const caixa = (icone, txt, cls="") => `<div class="no ${cls}">${ic(icone)}<span>${txt}</span></div>`;
function botaoResposta(v, acao, txt, sec){
  const k = v.r.chave;
  return `<button class="bt${sec?" sec":""}" type="button"${respondendo[k] ? " disabled" : ""} onclick="responder('${esc(k)}','${acao}')">${respondendo[k]===acao ? "Enviando…" : txt}</button>`;
}
function caixaErro(){
  const ts = !mapaFalhou && mapaD && mapaD.ultimo_ok;
  return caixa("ale", mapaFalhou ? "<b>O app não respondeu.</b> O que está aqui pode ter mudado."
    : `<b>A cidade não responde${ts ? " desde "+fmtHora(ts) : " agora"}.</b> A hora é uma estimativa com a última posição.`, "vm")
    + '<div class="bts"><button class="bt sec" type="button" onclick="tentarAgora(this)">Tentar agora</button></div><p class="hint">O app tenta de novo sozinho.</p>';
}
async function tentarAgora(b){ b.disabled = true; b.textContent = "Tentando…"; await carregarMapa(); document.getElementById("pt-conteudo")._h = null; renderPontos(); }
/* em outro transporte, mas era um ônibus que a cidade não mostrou: o app segue pelo traçado da linha */
let outroEscolhe = null, outroIndo = false, outroErro = null;
const erroEra = k => outroErro && outroErro.k===k ? `<p class="meta" role="alert">${esc(outroErro.txt)}</p>` : "";
const botaoEra = (k, linha, txt, sec) => `<button class="bt${sec ? " sec" : ""}" type="button"${outroIndo ? " disabled" : ""} onclick="eraOnibus(${esc(JSON.stringify(k))},${esc(JSON.stringify(linha))})">${outroIndo && sec ? "Enviando…" : txt}</button>`;
async function eraOnibus(k, linha){
  if (outroIndo) return;
  outroIndo = true; outroErro = null; renderPontos();
  let r; try { r = await api("/api/era_onibus/"+encodeURIComponent(k), {linha}); } catch(e){ r = {}; }
  outroEscolhe = r.escolher ? {k, linhas:r.escolher} : null;
  if (!r.ok) outroErro = {k, txt:r.erro || "Não consegui falar com o app. Toque de novo."};
  else if (!r.escolher) await carregarMapa();
  outroIndo = false; renderPontos();
}
function htmlViagem(v){
  const {t, r, b} = v, linha = v.estado==="bordo" ? r.linha : v.estado==="pergunta" ? r.passou.linha : b ? b.linha : t.linha;
  const quem = quemE(v), para = destinoDe(v);
  const cab = (sub, tag="") => `<div class="lh">${linha ? `<span class="pt-l a">${esc(linha)}</span>` : ""}<span class="c cab-l">${linha && nomeLinha(linha) ? `<b class="nl">${esc(nomeLinha(linha))}</b><span class="meta uma">${sub}</span>` : `<span class="meta">${sub}</span>`}</span>${tag}</div>`;
  const parar = quem ? botaoMinhaTela() : r ? `<button class="bt lk seg" type="button" data-seg="pararViagem" data-k="${esc(r.chave)}" data-aviso="Os avisos desta viagem param por hoje.">Parar de acompanhar</button>` : "";
  const erro = semDados() ? caixaErro() : "";
  const deQuem = quem ? esc(quem)+", " : "", paraTxt = para ? (quem ? "para " : "Para ")+esc(para) : t.tipo_horario ? "Sem destino" : "";

  if (v.estado === "pergunta"){
    const prox = proximoDepois(v, null), deve = r.fase === "passou";      // provisório: assume que subiu e confirma pelo GPS
    return cab(`${deve ? "Chegou" : "Passou"} ${quem ? `${deve ? "ao" : "no"} ponto de ${esc(quem)}` : `${deve ? "ao" : "no"} seu ponto`} às ${fmtHora(r.passou.ts)}`) + `<div class="hero${quem ? " md" : ""}">${deve ? `${quem ? esc(quem)+" deve" : "Você deve"} estar n${artigo(linha)}` : quem ? `Vendo se ${esc(quem)} pegou ${artigo(linha)}` : `Você pegou ${artigo(linha)}?`}</div>
      ${deve ? '<p class="meta sub">Confirmando pelo GPS.</p>' : ""}
      ${quem ? (deve ? "" : `<p class="meta sub">A pergunta está no celular de ${esc(quem)}.</p>`) : `<div class="bts">${botaoResposta(v,"PEGUEI","Peguei")}${botaoResposta(v,"NAOPEGUEI","Não peguei",true)}</div>`}
      ${prox && !deve ? caixa("clock", `Se não pegou, ${prox}`) : ""}${erro}${parar}`;
  }
  if (v.estado === "bordo"){
    const fim = r.chega_ts, ini = r.bordo_ts, m = fim ? emMin(fim) : null;
    const aviso = fim ? fim - 60*(+(est.ajustes||{}).aviso_descer_min||0) : 0;
    const pct = fim && ini && fim > ini ? Math.max(3, Math.min(100, 100*(agoraSrv()-ini)/(fim-ini))) : 0;
    const desca = quem ? "Desce" : "Desça", contato = esc(r.contato_nome||""), nota = !contato || quem ? "" : r.contato==="enviado" ? `${contato} já sabe a hora em que você chega.` : r.contato==="falhou" ? `Não consegui avisar ${contato}.` : "";
    const bp = r.bordo_pos||{}, idade = bp.ts ? agoraSrv()-bp.ts : 0;
    const parou = (mapaD.onibus||[]).some(x=>String(x.id)===String(r.bus_id) && x.sem_sinal), de = idade < 90 ? "agora" : fmtIdade(idade)+" atrás";
    const mudo = bp.so_celular ? `A ${esc(linha)} está sem sinal. O mapa segue pelo ${quem ? "celular de "+esc(quem) : "seu celular"}, com a posição de ${de}.`
      : parou ? `A ${esc(linha)} está sem sinal. O mapa mostra a última posição dela, de ${de}.` : "";
    return cab(quem ? `${esc(quem)} está no ônibus` : "Você está no ônibus") +
      `<div class="hero">${m==null ? "No ônibus" : m < 1 ? desca+" agora" : m < 60 ? `${desca} em ${m} min` : `${desca} às ${fmtHora(fim)}`}</div>
      <p class="meta sub">${para ? "Em "+esc(para) : ""}${fim ? `, às ${fmtHora(fim)}` : ""}.${r.faltam ? ` ${r.faltam===1 ? "Falta 1 parada" : `Faltam ${r.faltam} paradas`}.` : ""}</p>
      ${pct ? `<div class="prog"><i style="width:${pct.toFixed(1)}%"></i></div><div class="fita" style="margin:0"><div class="h"><span><b>${fmtHora(ini)}</b> subiu</span>${
        aviso > agoraSrv() && aviso < fim ? `<span>aviso às <b>${fmtHora(aviso)}</b></span>` : ""}<span><b>${fmtHora(fim)}</b> descer</span></div></div>` : ""}
      ${mudo && !semDados() ? caixa("ale", mudo, "am") : ""}${nota ? caixa("bell", nota) : ""}
      ${quem ? "" : `<div class="bts">${contato && !r.contato ? botaoResposta(v,"AVISAR","Avisar "+contato) : ""}${botaoDesci(v)}</div>`}${erro}
      ${(r.proximas||[]).length ? `<div class="sec">Próximas paradas</div>${r.proximas.map((p,i)=>`<div class="pr"><div class="lh"><span class="c">${esc(ruaComNumero(p.nome))}</span><span class="fim">${
        p.eta_min < 1 ? "agora" : Math.round(p.eta_min)+" min"}</span></div>${i===r.faltam-1 ? `<div class="meta">${desca} aqui</div>` : ""}</div>`).join("")}` : ""}${quem ? botaoMinhaTela() : ""}`;
  }
  if (v.estado === "outro"){
    const fim = r.outro.chega_ts, onde = para ? "Em "+esc(para)+". " : "", linhas = outroEscolhe && outroEscolhe.k===r.chave ? outroEscolhe.linhas : null;
    const cabO = `<div class="lh"><span class="car-g">${ic("car")}</span><span class="c cab-l"><b class="nl">${quem ? esc(quem)+" está" : "Você está"} em outro transporte</b><span class="meta uma">Van, carona ou carro</span></span></div>`;
    if (linhas) return cabO + `<div class="hero md">Em qual linha você está?</div><div class="bts">${linhas.map(l=>botaoEra(r.chave, l, esc(l))).join("")}<button class="bt sec" type="button" onclick="outroEscolhe=null;renderPontos()">Cancelar</button></div>${erroEra(r.chave)}`;
    return cabO + (fim ? `<div class="hero">Chega às ${fmtHora(fim)}</div><p class="meta sub">${onde}Hora aproximada, pelo ritmo do GPS.</p>` : `<div class="hero md">A caminho</div><p class="meta sub">${onde}Ainda sem hora de chegada.</p>`)
      + caixa("bus", `Os avisos de ônibus estão em pausa. Eles voltam se ${quem ? esc(quem) : "você"} parar no caminho.`)
      + (quem ? "" : `<div class="bts">${botaoEra(r.chave, null, "Estou num ônibus", true)}</div>${erroEra(r.chave)}`) + erro + parar;
  }
  if (v.estado === "procurando"){
    // o texto é o mesmo do cartão no celular: a primeira frase é o título
    const dela = s => !quem ? s : s.replace("Quando você sair", `Quando ${quem} sair`).replace("Saia às", "Sai às");
    const txt = dela(r && r.texto && ["procurando","aguardando"].includes(r.fase) ? r.texto : "Procurando o ônibus. Aviso quando aparecer.");
    const i = txt.indexOf(". "), tit = i > 0 ? txt.slice(0, i) : txt.replace(/\.$/, "");
    return cab(deQuem+paraTxt) + `<div class="hero md">${esc(tit)}</div>${i > 0 ? `<p class="meta sub">${esc(txt.slice(i+2))}</p>` : ""}${caixaPe(v)}${caixaTalvez(v)}${erro}${parar}`;
  }
  const h = horasDa(v), espera = Math.max(0, (h.passa - (v.noPonto ? agoraSrv() : h.sair))/60 - h.pe);
  const foi = v.noPonto || (r && ["indo","ponto","chegando"].includes(r.fase));
  const tag = semDados() ? "" : v.noPonto ? '<span class="tag v">no ponto</span>' : {ok:'<span class="tag v">dá tempo</span>', correr:'<span class="tag a">corra</span>',
    perdeu:'<span class="tag e">não dá tempo</span>'}[b.risco]||"";
  const titulo = semDados() ? (foi ? "Passa às "+fmtHora(h.passa) : (quem ? "Sai às " : "Saia às ")+fmtHora(h.sair))
    : foi ? daquiA(h.passa, "Passa em", "Passa agora", "Passa às") : b.risco==="perdeu" ? (quem ? "Não deve dar tempo" : "Corra") : saiaDe(v, h.sair);
  const partes = foi ? [["es", Math.max(0,(h.passa-agoraSrv())/60)]] : [["pe", h.pe], ["es", espera]];
  const horas = foi ? [`<b>${fmtHora(h.passa)}</b> ônibus`] : [`<b>${fmtHora(h.sair)}</b> sair`, `<b>${fmtHora(h.passa)}</b> ônibus`];
  if (h.chega) { partes.push(["bu", (h.chega-h.passa)/60, linha]); horas.push(`<b>${fmtHora(h.chega)}</b> chegar`); }
  const prox = proximoDepois(v, h.passa), antes = (t.onibus||[]).some(o=>o.linha!==linha && o.eta_min < b.eta_min && o.risco!=="perdeu");
  const topo = !v.noPonto ? cab(deQuem+paraTxt, tag) : `<div class="nop"><i><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></i>
    <span class="c"><b>${quem ? esc(quem)+" está" : "Você está"} no ponto certo</b><span class="meta">${esc(ruaComNumero((b.ponto||t.ponto).nome))}</span></span><span class="pt-l a">${esc(linha)}</span></div>`;
  return topo + `<div class="hero">${titulo}</div>
    <p class="meta sub">A ${esc(linha)} ${v.noPonto && para ? "para "+esc(para)+" " : ""}${b.sem_sinal && b.atraso_min >= 1 ? "devia passar" : "passa"} às ${fmtHora(h.passa)} ${v.noPonto ? "aqui" : "em "+esc(ruaDoPonto((b.ponto||t.ponto).nome))}.</p>${v.noPonto && nomeLinha(linha) ? `<p class="meta sub">Linha ${esc(nomeLinha(linha))}</p>` : ""}
    ${h.chega ? fita(partes, horas) : ""}
    ${erro || (b.sem_sinal ? caixa("ale", `Sem posição nova desde ${fmtHora(b.sem_sinal)}. A hora é uma estimativa.`, "am") : b.aprox ? caixa("ale", "Hora aproximada: o ônibus vem por um trecho que o App ainda não mediu.", "am") : "")}
    ${antes && t.comparacao ? caixa("bus", esc(t.comparacao).replace(/~/g, "às ").replace("Chega às", quem ? "Chega às" : "Você chega às")) : ""}
    ${prox ? caixa("clock", `Se perder, ${prox}`) : ""}${parar}`;
}
/* verde só quando dá para confiar: no ponto, com o ônibus vindo ao vivo e a tempo */
const noPontoCerto = v => !!(v && v.estado === "espera" && v.noPonto && !semDados() && !v.b.sem_sinal && v.b.risco !== "perdeu" && (v.b.risco !== "correr" || v.t.ponto.dist_m <= 40));
/* o próximo ônibus da mesma viagem, em palavras */
function proximoDepois(v, passa){
  const base = mapaD.agora, lim = passa==null ? 0 : (passa-base)/60;
  const o = (v.t.onibus||[]).filter(x=>x.eta_min!=null && x.eta_min > lim+1 && x.risco!=="perdeu" && !(v.b && x.id===v.b.id)
      && !(v.r && v.r.passou && x.id===v.r.passou.bus_id))
    .sort((a,b)=>a.eta_min-b.eta_min)[0];
  return o ? `${artigo(o.linha)} passa às ${fmtHora(base+o.eta_min*60)}${o.chega_min!=null && o.tempo_viagem_min!=null ? ` e chega às ${fmtHora(base+o.chega_min*60)}` : ""}.` : "";
}
function linhaViagem(v){
  const l = v.estado==="bordo" ? v.r.linha : v.b ? v.b.linha : v.t.linha, h = v.b && horasDa(v);
  const dir = v.estado==="bordo" ? (v.r.chega_ts ? "desce às "+fmtHora(v.r.chega_ts) : "no ônibus") : v.estado==="outro" ? (v.r.outro.chega_ts ? "chega às "+fmtHora(v.r.outro.chega_ts) : "em outro transporte") : v.estado==="pergunta" ? (quemE(v) ? "no ponto" : "pegou?")
    : !h ? "procurando" : v.noPonto ? daquiA(h.passa,"passa em","passa agora","passa às") : daquiA(h.sair,"sair em","sair agora","sair às");
  return `<button type="button" class="li" onclick="abrirViagem('${esc(v.id)}')">${v.estado==="outro" ? ic("car") : l ? `<span class="pt-l">${esc(l)}</span>` : ic("bus")}
    <span class="c"><b>${esc(v.t.pessoa)}</b>${l && nomeLinha(l) ? `<span class="meta uma">${esc(nomeLinha(l))}</span>` : ""}<span class="meta">${destinoDe(v) ? "Para "+esc(destinoDe(v)) : ""}</span></span><span class="fim" style="font-weight:650;font-size:14px">${dir}</span></button>`;
}
/* enquadra a viagem quando ela aparece ou muda de fase, a não ser que a pessoa tenha mexido no mapa */
function enquadrarViagem(){
  const v = viagemAberta(), chave = v ? v.id+v.estado+(v.bus_id||"") : "";
  if (chave === viagemVista) return;
  if (!v || onibusSel || rotaDest || vendoPonto() || marcandoDestino || marcandoRota || mapaMexido || document.body.dataset.tab !== "mapa") return;
  viagemVista = chave;
  const t = v.t, pts = [];
  if (v.estado !== "bordo" && t.pos) pts.push([t.pos.lat,t.pos.lon]);
  if (v.estado === "bordo") pts.push(...(t.rota||[]));
  else if (t.ponto && (v.b || mostraPe(v))) pts.push([t.ponto.lat,t.ponto.lon], ...((v.b && v.b.trecho)||[]));
  const bus = mkOnibus[v.estado === "bordo" ? idBordo(v.r) : v.bus_id]; if (bus) pts.push([bus.b.lat, bus.b.lon]);
  if (pts.length) requestAnimationFrame(()=>{
    const m = margensMapa(painelPontos());
    if (pontoDaViagem && t.pos && pessoasEscolhida()!=="inicial"){           // espaço para a foto, em cima ou embaixo da posição
      if (t.pos.lat < pontoDaViagem[0]+.0002) m.paddingBottomRight[1] += 34; else m.paddingTopLeft[1] += 30;
    }
    if (v.estado === "bordo"){ m.paddingTopLeft[0] += 12; m.paddingBottomRight[0] += 22; m.paddingBottomRight[1] += 32; }   // o marcador com as iniciais e o rótulo ocupa mais
    mapa.fitBounds(L.latLngBounds(pts), {...m, maxZoom:16});
  });
}


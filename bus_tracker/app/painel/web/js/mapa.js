/* ------------------------------------------------ mapa */
/* Quatro desenhos do ônibus, à escolha em Mais > Desenhos no mapa (`marcador_onibus`). Todos
   ficam centrados na posição (0,0), mostram o número na horizontal e giram só a seta. */
const MARCAS = {
  seta:["Seta de navegação", "Como no GPS do carro, com o número ao lado"],
  disco:["Disco com seta", "O número no círculo e a seta do lado para onde vai"],
  placa:["Placa com seta", "O número maior, como no letreiro"],
  onibus:["Ônibus visto de cima", "O para-brisa mostra a frente"]};
const marcaEscolhida = () => MARCAS[(est.ajustes||{}).marcador_onibus] ? est.ajustes.marcador_onibus : "seta";
let outrosApagados = false;         // a bordo, os outros ônibus ficam menores
function busIcon(b, meu){
  // com alguém dentro, o celular segue a viagem quando o ônibus fica sem sinal
  const cls = ((b.sem_sinal && b.fonte !== "celular") || semDados() ? "parado" : meu ? "vivo" : "")
    + (!meu && !b.gente && outrosApagados ? " longe" : "");
  return icone(htmlMarca(b, cls, marcaEscolhida()));
}
function htmlMarca(b, cls, desenho){
  const l = String(b.linha||""), tem = b.rumo != null, r = tem ? +b.rumo : 90, a = r*Math.PI/180, s = Math.sin(a), k = Math.cos(a);
  const quem = (b.gente||[]).map(g=>(g.nome||"?").trim().charAt(0).toUpperCase()), n = quem.length;
  const num = (x, y, tam) => `<text x="${x.toFixed(1)}" y="${(y+tam*.36).toFixed(1)}" style="font-size:${l.length>3 ? tam-2 : tam}px">${esc(l)}</text>`;
  const pessoa = (i, x, y, raio) => `<circle class="ge" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${raio}"/><text class="gt" x="${x.toFixed(1)}" y="${(y+3.7).toFixed(1)}" style="font-size:10.5px">${esc(quem[i])}</text>`;
  const placa = (x, y, w, h, tam, passo, raio) => `<rect class="co" x="${(x-w/2).toFixed(1)}" y="${(y-h/2).toFixed(1)}" width="${w}" height="${h}" rx="${(h/2.9).toFixed(1)}"/>`
    + quem.map((_,i)=>pessoa(i, x-w/2+raio+4.5+i*passo, y, raio)).join("") + num(x+n*passo/2+(n ? 1 : 0), y, tam);
  // número ao lado: em cima se ele anda na horizontal, à direita se anda na vertical
  const aoLado = (dx, dy) => { const w = 36+n*17, h = 22, vert = tem && Math.abs(k) > .72; return placa(vert ? dx+w/2 : 0, vert ? 0 : -dy-h/2, w, h, 13, 17, 7.6); };
  let d = "", baixo = 26;
  if (desenho === "disco"){
    // as iniciais ficam na borda, longe da seta
    const longe = g => !tem || Math.abs((((r-g) % 360) + 540) % 360 - 180) >= 38+24*n, meio = [315, 225, 135].find(longe) || 315;
    d = (tem ? `<path class="se" transform="rotate(${r})" d="M0 -35.5L11.5 -21Q0 -26.5 -11.5 -21Z"/>` : "") + '<circle class="co" r="17.5"/>' + num(0, 0, 14)
      + quem.map((_,i)=>{ const g = (meio+(i-(n-1)/2)*50)*Math.PI/180; return pessoa(i, 23*Math.sin(g), -23*Math.cos(g), 9); }).join("");
    if (tem && k < -.5) baixo = 40;
  } else if (desenho === "placa"){
    const w = 42+n*18, h = 27, t = Math.min(w/2/Math.max(.001, Math.abs(s)), h/2/Math.max(.001, Math.abs(k)))+4;
    d = (tem ? `<path class="se" transform="translate(${(s*t).toFixed(1)} ${(-k*t).toFixed(1)}) rotate(${r})" d="M0 -10.5L11 3L-11 3Z"/>` : "") + placa(0, 0, w, h, 15, 18, 8.4);
    if (tem && k < -.5) baixo = 34;
  } else if (desenho === "onibus"){
    d = `<g transform="rotate(${r})"><rect class="co" x="-10.5" y="-22" width="21" height="44" rx="6.5"/>${tem ? '<path class="vi" d="M-7.5 -12.5V-15.5Q-7.5 -18.7 -4.3 -18.7H4.3Q7.5 -18.7 7.5 -15.5V-12.5Q0 -14.6 -7.5 -12.5Z"/>' : ""}
      <rect class="ja" x="-5" y="-6" width="10" height="7" rx="2"/><rect class="ja" x="-5" y="5" width="10" height="7" rx="2"/>${tem ? '<rect class="vi" x="-6.5" y="16.3" width="13" height="2.6" rx="1.3"/>' : ""}</g>`
      + aoLado(Math.abs(s)*22+Math.abs(k)*10.5+4, Math.abs(k)*22+Math.abs(s)*10.5+4);
    baixo = 30;
  } else d = '<circle class="co" r="15"/>' + (tem ? `<path class="de" transform="rotate(${r})" d="M0 -9.5L7.6 7.6Q0 3.4 -7.6 7.6Z"/>` : '<circle class="de" r="4.5"/>') + aoLado(19, 19);
  return `<div class="busmark ${cls}"><svg viewBox="-50 -50 100 100" aria-hidden="true">${d}</svg>${b.so_celular ? `<span class="et" style="top:${baixo}px">pelo celular</span>` : ""}</div>`;
}
/* O GPS do ônibus erra alguns metros para o lado. Quando a rota dele está desenhada, ele fica
   preso ao traço e aponta pela rua em que está. A mais de 60 m, está mesmo fora da rota. */
const PRESO_M = 60;
function noTraco(b, linhas){
  if (!linhas || !linhas.length) return b;
  const my = 110540, mx = 111320*Math.cos(b.lat*Math.PI/180), xy = p => [(p[1]-b.lon)*mx, (p[0]-b.lat)*my];
  const ang = (p, q) => (Math.atan2(q[0]-p[0], q[1]-p[1])*180/Math.PI + 360) % 360;
  let m = null;
  for (const [n, P] of linhas.map(l=>l.map(xy)).entries()) for (let i = 1; i < P.length; i++){
    const [x, y] = P[i-1], dx = P[i][0]-x, dy = P[i][1]-y, c = dx*dx+dy*dy;
    if (c < 1) continue;
    const f = Math.max(0, Math.min(1, -(x*dx+y*dy)/c)), q = [x+f*dx, y+f*dy], dist = Math.hypot(q[0], q[1]);
    // na rua de ida e volta, vale o lado que segue no rumo dele
    if (dist > PRESO_M || (m && dist >= m.dist) || (b.rumo != null && Math.abs(((ang(P[i-1], P[i])-b.rumo) % 360 + 540) % 360 - 180) > 100)) continue;
    m = {P, n, i, q, dist, rumo:ang(P[i-1], P[i])};
  }
  if (!m) return b;
  let resta = 40, de = m.q, fim = m.q;             // 40 m à frente: segue a curva sem tremer
  const P = m.P;
  for (let i = m.i; i < P.length && resta > 0; i++){
    const c = Math.hypot(P[i][0]-de[0], P[i][1]-de[1]), f = c > resta ? resta/c : 1;
    fim = [de[0]+(P[i][0]-de[0])*f, de[1]+(P[i][1]-de[1])*f]; resta -= c; de = P[i];
  }
  return {...b, corte:{n:m.n, i:m.i}, lat:b.lat+m.q[1]/my, lon:b.lon+m.q[0]/mx, rumo:Math.round(Math.hypot(fim[0]-m.q[0], fim[1]-m.q[1]) > 5 ? ang(m.q, fim) : m.rumo)};
}
/* Separa a rota no lugar em que o ônibus está: o que ele já fez e o que falta. Os pedaços vêm na
   ordem da viagem. Com o ônibus fora do traço, o corte é na última parada que ele já passou. */
function partirRota(b, linhas, passadas){
  const u = passadas[passadas.length-1], corta = x => { const p = x && noTraco(x, linhas); return p && p.corte ? p : null; };
  const p = corta(b) || corta(u && {lat:u.lat, lon:u.lon});
  if (!p) return {feito:[], falta:linhas};
  const {n, i} = p.corte, l = linhas[n], q = [p.lat, p.lon];
  return {feito:[...linhas.slice(0, n), [...l.slice(0, i), q]], falta:[[q, ...l.slice(i)], ...linhas.slice(n+1)]};
}
/* as linhas que estão desenhadas para este ônibus: a rota e os desvios dele */
function tracoDe(b){
  const id = String(b.id);
  if (onibusSel){ const d = onibusSelD; return id !== String(onibusSel) || !d ? null : [...(d.linhas||[]), ...(d.caminhos||[]).map(x=>x.pts)]; }
  if (vendoPonto()) return pontoD && pontoD.destaque && String(pontoD.destaque.id) === id ? [pontoD.trecho||[]] : null;
  if (!busesDestaque.has(id)) return null;
  const v = viagemAberta(); if (!v) return null;
  return [v.estado === "bordo" ? [...(v.t.feito||[]), ...(v.t.rota||[])] : (v.t.rota||[]).length > 1 ? v.t.rota : (v.b||{}).trecho||[]];
}
function porMarca(e){
  const p = noTraco(e.b, tracoDe(e.b));
  e.mk.setLatLng([p.lat,p.lon]);
  e.mk.setIcon(busIcon(p, ehMeu(e.b)));
}
/* Ponto de ônibus, também em Mais > Desenhos no mapa (`marcador_pontos`). O lugar exato é o zero do
   desenho: o pé do poste, a ponta ou o centro. tipo: "eu" o da viagem ou o aberto, "" perto, "mini" os demais. */
const PONTOS_MAPA = {placa:["Placa de ponto", "O pé do poste marca o lugar exato"], gota:["Gota", "A ponta marca o lugar exato"],
  abrigo:["Abrigo", "Centrado no lugar exato"], etiqueta:["Etiqueta", "Ônibus e linhas numa peça só"]};
const pontoEscolhido = () => PONTOS_MAPA[(est.ajustes||{}).marcador_pontos] ? est.ajustes.marcador_pontos : "placa";
function htmlMarcaPonto(tipo, txt="", k=pontoEscolhido(), qt=0){
  // `qt`: paradas dos dois lados da rua que dividem este ícone; o número diz que um toque abre as duas
  if (qt > 1) return htmlMarcaPonto(tipo, txt, k).replace(/<\/div>$/, `<span class="qt">${qt}</span></div>`);
  const bus = (x, y, s, c="var(--g)") => `<use href="#ic-bus" x="${x-s/2}" y="${y-s/2}" width="${s}" height="${s}" fill="${c}" style="color:${c}"/>`;
  const svg = (w, h, x, y, d) => `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="left:${x}px;top:${y}px" aria-hidden="true">${d}</svg>`;
  if (tipo === "mini") return `<div class="pto mini">${svg(18, 18, -9, -9, `<rect x="1" y="1" width="16" height="16" rx="${k==="gota" || k==="abrigo" ? 8 : 5}" fill="var(--card3)" stroke="var(--txt2)" stroke-width="1.3"/>${bus(9, 9, 10.5, "var(--txt2)")}`)}</div>`;
  const d = k==="gota" ? svg(32, 42, -16, -40, `<path d="M16 40C16 40 29.5 26.5 29.5 15.5A13.5 13.5 0 1 0 2.5 15.5C2.5 26.5 16 40 16 40Z" fill="var(--f)" stroke="#fff" stroke-width="2.2" stroke-linejoin="round"/>${bus(16, 15.5, 17)}`)
    : k==="abrigo" ? svg(36, 36, -18, -18, `<circle cx="18" cy="18" r="16.5" fill="var(--f)" stroke="#fff" stroke-width="2.2"/><g fill="none" stroke="var(--g)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 12.5H24.5M10.5 13V26M22 13V26M13.5 21H19M27.6 15V26"/></g><circle cx="27.6" cy="12.4" r="2.9" fill="var(--g)"/>`)
    : k==="etiqueta" ? `<span class="rb"></span><span class="eq${txt ? " tx" : ""}">${ic("bus")}${txt}</span>`
    : svg(30, 47, -15, -44, `<ellipse cx="15" cy="44" rx="6" ry="3" fill="#14171c" stroke="#fff" stroke-width="1.6"/><path d="M15 28V43" stroke="#fff" stroke-width="7" stroke-linecap="round"/><path d="M15 27V43" stroke="#14171c" stroke-width="3.6" stroke-linecap="round"/><rect x="2" y="2" width="26" height="26" rx="7" fill="var(--f)" stroke="#fff" stroke-width="2.2"/>${bus(15, 15, 18)}`);
  return `<div class="pto ${k} ${tipo}">${d}${txt && k!=="etiqueta" ? `<span class="et">${txt}</span>` : ""}</div>`;
}
const refazerMarcas = () => Object.values(mkOnibus).forEach(porMarca);
/* Pessoas no mapa, em Mais > Desenhos no mapa (`marcador_pessoas`). A foto vem do Home Assistant;
   sem ela, fica a inicial. Quem se sobrepõe na tela divide um marcador, refeito a cada zoom. */
const PESSOAS_MAPA = {
  foto:["Foto com ponta", "A ponta mostra o lugar exato"],
  cartao:["Cartão", "Foto, nome e se a posição é recente"],
  inicial:["Inicial", "O menor, sem foto"]};
const pessoasEscolhida = () => PESSOAS_MAPA[(est.ajustes||{}).marcador_pessoas] ? est.ajustes.marcador_pessoas : "foto";
const corPessoa = id => Math.max(0, (est.pessoas||[]).findIndex(p=>p.id===id)) % 4;
const emCasa = p => !!((mapaD||{}).casa) && distM([p.lat,p.lon], [mapaD.casa.lat,mapaD.casa.lon]) <= Math.max(60, mapaD.casa.raio||0);
const idadePessoa = p => p.idade_s == null ? "" : p.idade_s < 90 ? "Agora" : "Há "+fmtIdade(p.idade_s);
const juntarNomes = ns => ns.length > 1 ? ns.slice(0,-1).join(", ")+" e "+ns[ns.length-1] : ns[0]||"";
let foraDoOnibus = [], mkPessoas = {}, pontoDaViagem = null;
function htmlPessoas(ps, desenho, casa, nomear=true, baixo=false){
  const rosto = p => `<span class="av g${corPessoa(p.id)}">${esc((p.nome||"?").trim().charAt(0).toUpperCase())}${p.foto && desenho!=="inicial"
    ? `<img src="${BASE}api/foto/${encodeURIComponent(p.id)}?v=${esc(p.foto)}" alt="" onerror="this.remove()">` : ""}</span>`;
  const rostos = (ps.length > 3 ? ps.slice(0,2) : ps).map(rosto).join("") + (ps.length > 3 ? `<span class="av mais">+${ps.length-2}</span>` : "");
  const nomes = esc(juntarNomes(ps.map(p=>p.nome))), txt = ps.length > 1 && casa ? "Em casa" : nomes;
  const onde = casa ? "Em casa" : idadePessoa([...ps].sort((a,b)=>(b.idade_s||0)-(a.idade_s||0))[0]);
  return `<div class="gnt ${desenho}${baixo ? " baixo" : ""} g${corPessoa(ps[0].id)}"><i class="aq"></i><div class="cx">${desenho==="cartao"
    ? `<span class="fs">${rostos}</span><span class="tx"><b>${nomes}</b>${onde ? `<span>${onde}</span>` : ""}</span>` : rostos}${ps.some(p=>p.outro) ? `<span class="car">${ic("car")}</span>` : ""}</div>${
    desenho!=="cartao" && (nomear || casa) ? `<span class="et">${casa ? ic("home") : ""}${txt}</span>` : ""}</div>`;
}
/* o ponto em laranja que a foto não pode cobrir: o de embarque da rota, o que está aberto ou o da viagem */
function pontoEmDestaque(){
  const e = rotaDest && vendoRota() && ((rotaNoMapa()||{}).etapas||[]).find(e=>e.tipo==="onibus");
  return rotaDest ? e && e.pos_de : vendoPonto() ? [pontoSel.lat, pontoSel.lon] : pontoDaViagem;
}
function desenharPessoas(){
  if (!mapa || !mapaD) return;
  const dst = pontoEmDestaque();
  const desenho = pessoasEscolhida(), perto = desenho==="inicial" ? 32 : 48, grupos = [];
  foraDoOnibus.forEach(p=>{
    const xy = mapa.latLngToLayerPoint([p.lat,p.lon]), g = grupos.find(g=>g.xy.distanceTo(xy) < perto);
    if (g) g.ps.push(p); else grupos.push({xy, ps:[p]});
  });
  const vistos = new Set();
  let casaCoberta = false;
  grupos.forEach(({ps})=>{
    const k = ps.map(p=>p.id).join(), casa = ps.every(emCasa), pos = ["lat","lon"].map(c=>ps.reduce((s,p)=>s+p[c],0)/ps.length);
    // um ponto logo acima, ou no mesmo lugar, ficaria atrás da foto: ela vai para baixo, e a ponta para cima
    const xy = mapa.latLngToLayerPoint(pos), pt = dst && mapa.latLngToLayerPoint(dst), dy = pt ? xy.y-pt.y : 0;
    const baixo = desenho!=="inicial" && pt && dy > -12 && dy < 76 && Math.abs(pt.x-xy.x) < (desenho==="cartao" ? 90 : 42);
    const html = htmlPessoas(ps, desenho, casa, (mapaD.lugares||[]).length > 1, baixo);
    const pop = ps.map(p=>popIco(esc(p.nome), (p.outro ? "Em outro transporte. " : "")+(p.idade_s==null ? "" : "Posição de "+(p.idade_s<90 ? "agora" : fmtIdade(p.idade_s)+" atrás")))).join("<br>");
    vistos.add(k); casaCoberta = casaCoberta || casa;
    const e = mkPessoas[k] || (mkPessoas[k] = {mk:L.marker(pos, {bubblingMouseEvents:false, zIndexOffset:200}).bindPopup("").addTo(camadaPessoas)});
    e.mk.getPopup().options.offset = [0, desenho==="inicial" ? -14 : -48];
    e.mk.setLatLng(pos).setPopupContent(pop);
    if (e.html !== html) e.mk.setIcon(icone(e.html = html));        // só troca quando muda, para a foto não piscar
  });
  Object.keys(mkPessoas).forEach(k=>{ if (!vistos.has(k)){ camadaPessoas.removeLayer(mkPessoas[k].mk); delete mkPessoas[k]; } });
  casaLayer.clearLayers();
  if (mapaD.casa && !casaCoberta) L.marker([mapaD.casa.lat,mapaD.casa.lon], {bubblingMouseEvents:false, icon:icone(`<div class="lugar"><i>${ic("home")}</i></div>`)})
    .bindPopup(popIco("Casa", "Zona do Home Assistant")).addTo(casaLayer);
}
/* Pessoa e ônibus são um marcador só: quem está a bordo sai do mapa como bolinha e entra
   no ônibus. A posição (`bordo_pos`) vem do servidor, a mais avançada entre os dois. */
const idBordo = r => r.bus_id ? String(r.bus_id) : "v:"+r.chave;
function onibusComGente(d){
  const g = {};
  (d.rastreios||[]).forEach(r=>{
    if (!r.a_bordo) return;
    const id = idBordo(r), b = (d.onibus||[]).find(x=>String(x.id)===id), pos = r.bordo_pos || b;
    if (!pos) return;
    const l = (d.lugares||[]).find(x=>x.id===r.pessoa_id), t = (d.trajetos||[]).find(x=>String(x.id)===String(r.trajeto_id));
    const eu = {id:r.pessoa_id, nome:(l||{}).nome || (t||{}).pessoa || nomePessoa(r.pessoa_id)}, s = r.s_bordo||0, ja = g[id];
    if (ja && !ja.gente.some(x=>x.id===eu.id)) ja.gente.push(eu);
    if (ja && ja.s >= s) return;
    g[id] = {...(b||{}), id, linha:r.linha, lat:pos.lat, lon:pos.lon, rumo:pos.rumo, fonte:pos.fonte, so_celular:!!pos.so_celular,
             s, noMapa:!!b, viagem:String(r.trajeto_id), gente:ja ? ja.gente : [eu]};
  });
  return g;
}
const ehMeu = b => String(b.id)===String(onibusSel) || (!onibusSel && busesDestaque.has(String(b.id)));
const textoSemSinal = b => "Sem posição nova há " + fmtIdade(b.parado_s);
const popIco = (titulo, sub) => `<b>${titulo}</b>${sub||""}`;
const etiqueta = t => t ? `<span class="et">${esc(t)}</span>` : "";
const icone = html => L.divIcon({className:"", iconSize:[0,0], html});
/* rota com borda, para ler bem no mapa claro e no escuro. As cores estão no CSS (.r-*) */
function linhaRota(pts, cls, camada, peso=6){
  if (!pts || pts.length < 2) return null;
  if (cls !== "r-pe") L.polyline(pts, {weight:peso+4, className:"r-borda "+cls, interactive:false}).addTo(camada);
  return L.polyline(pts, {weight:cls==="r-pe" ? 5 : peso, className:cls==="r-pe" ? "r-pe caminhando" : cls, interactive:false}).addTo(camada);
}
const marcaDestino = (d, camada) => L.marker([d.lat,d.lon], {bubblingMouseEvents:false, zIndexOffset:300,
  icon:icone(`<div class="dst"><svg viewBox="0 0 30 36" aria-hidden="true"><path fill="currentColor" d="M15 1C7.8 1 2 6.8 2 14c0 9 13 21 13 21s13-12 13-21C28 6.8 22.2 1 15 1Z"/><circle cx="15" cy="14" r="5"/></svg>${etiqueta(nomeCurto(ruaDoPonto(d.nome)))}</div>`)}).addTo(camada);
/* Caminho que os ônibus fazem fora do traçado, com o percentual das viagens que passam por lá. */
const COR_DESVIO = "#8b5cf6";
const txtViagens = c => `${c.foi} de ${c.total} ${c.total===1 ? "viagem" : "viagens"}`;
function txtDesvio(x, c){
  const min = x.mais_s >= 30 ? Math.max(1, Math.round(x.mais_s/60)) : 0;
  return `Passou em ${txtViagens(c)}, em ${c.dias} ${c.dias===1 ? "dia" : "dias"}.`
    + (min ? `<br>Leva cerca de ${min} min a mais.` : "")
    + (x.uso ? "<br>Já entra na previsão." : x.prova && c.dias < 3 ? "<br>Confirmado por outro horário desta linha." : c.aprendendo ? "<br>Ainda aprendendo: conclui com 3 dias." : "");
}
function desenharDesvio(x, c, camada, rotulo){
  // com poucos dias fica tracejado: ainda não dá para concluir
  L.polyline(x.pts, {color:"#fff", weight:9, opacity:.9, interactive:false}).addTo(camada);
  const l = L.polyline(x.pts, {color:COR_DESVIO, weight:6, opacity:1, dashArray:c.aprendendo ? "10 8" : null,
    lineCap:c.aprendendo ? "butt" : "round", bubblingMouseEvents:false})
    .bindPopup(popIco("Caminho real, fora do traçado", txtDesvio(x, c))).addTo(camada);
  if (!rotulo) return;
  L.marker(l.getBounds().getCenter(), {opacity:0, interactive:false, keyboard:false, icon:L.divIcon({className:"", iconSize:[0,0]})})
    .bindTooltip(`${c.pct}% · ${c.foi} de ${c.total}`, {permanent:true, direction:"top", offset:[0,-12], className:"desvio", opacity:1})
    .addTo(camada);
}
function centroMapa(){
  return (est.cidade && est.cidade.centro) || [-12.2664,-38.9663];
}

/* ------------------------------------------------ escolher destino no mapa */
function raioDestino(){
  const r = +(est.ajustes && est.ajustes.raio_destino_m);
  return r > 0 ? r : 3000;
}
function mostrarModoMapa(txt){
  document.getElementById("mapa-modo-txt").textContent = txt || "";
  document.getElementById("mapa-modo").style.display = "flex";
  document.body.classList.add("no-modo");
}
function esconderModoMapa(){
  document.getElementById("mapa-modo").style.display = "none";
  document.body.classList.remove("no-modo");
}
function cancelarModoMapa(){
  const eraDestino = marcandoDestino;
  marcandoDestino = marcandoRota = false;
  if (destinoPickLayer) destinoPickLayer.clearLayers();
  esconderModoMapa();
  voltarPontos();
  desenharPontos();
  if (eraDestino && document.body.dataset.tab === "mapa") trocarAba("trajeto");   // volta ao cadastro
}
function marcarDestino(){
  marcandoDestino = true;
  fecharPainel(painelPontos());
  desenharPontos();
  // se já existem linhas escolhidas, mostra as paradas delas para tocar
  destinosPick = destinosLinha.filter(p=>p.lat != null);
  if (!MAPA_AO_LADO()) trocarAba("mapa");
  desenharDestinosPick();
  mostrarModoMapa("Toque num ponto para escolher o destino. Se não aparecer nenhum, toque no mapa para buscar paradas por perto.");
  // já busca os pontos ao redor da área visível, para não ficar vazio
  if (mapa) carregarPontosProximos(mapa.getCenter());
}
function desenharDestinosPick(){
  if (!destinoPickLayer) return;
  destinoPickLayer.clearLayers();
  destinosPick.forEach(p=>{
    if (p.lat == null) return;
    const mk = L.circleMarker([p.lat,p.lon], {radius:9, weight:3, className:"r-pick", bubblingMouseEvents:false});
    mk.on("click", ()=>escolherDestinoPonto(p));
    const dist = p.dist != null ? p.dist : p._d;
    mk.bindTooltip(esc(p.nome) + (dist != null ? " · " + fmtDist(dist) : ""),
                   {direction:"top", offset:[0,-6]});
    destinoPickLayer.addLayer(mk);
  });
}
function escolherDestinoPonto(p){
  if (p.lat == null || !p.nome) return;
  marcandoDestino = false;
  definirDestino(p);
  if (destinoPickLayer) destinoPickLayer.clearLayers();
  esconderModoMapa();
  voltarPontos();
  trocarAba("trajeto");
}
async function carregarPontosProximos(latlng){
  const raio = raioDestino();
  mostrarModoMapa("Buscando paradas num raio de " + fmtDist(raio) + "…");
  try {
    const r = await api("/api/paradas_proximas?lat="+latlng.lat+"&lon="+latlng.lng+"&raio="+raio);
    if (!r || !r.ok || !marcandoDestino) return;
    destinosPick = (r.paradas||[]).filter(p=>p.lat != null);
    desenharDestinosPick();
    mostrarModoMapa(destinosPick.length
      ? `${destinosPick.length} ${destinosPick.length===1?"parada":"paradas"}. Toque na que é o seu destino.`
      : "Nenhuma parada nesse raio. Toque em outro lugar do mapa.");
  } catch(e){
    if (marcandoDestino) mostrarModoMapa("Não deu para buscar as paradas agora. Toque no mapa para tentar de novo.");
  }
}
/* toque no mapa: no celular recolhe o painel aberto; se já estiver recolhido
   (ou no computador), limpa a seleção. */
function recolherOuFecharPaineis(){
  if (EH_CELULAR()){
    const el = painelAberto();
    if (el && !painelMinimizado(el)) return minimizarPainel(el);
  }
  if (onibusSel) limparSelecao();
}
function aoClicarMapa(e){
  if (marcandoRota){
    cancelarModoMapa();
    return escolherLugar({nome:"Lugar no mapa", lat:+e.latlng.lat.toFixed(6), lon:+e.latlng.lng.toFixed(6), tipo:"mapa"});
  }
  if (marcandoDestino){
    // toque no mapa (fora de um ponto): carrega os pontos próximos
    carregarPontosProximos(e.latlng);
    return;
  }
  if (parAberto){ parAberto = null; desenharParadas(); }
  if (document.body.dataset.tab === "mapa") recolherOuFecharPaineis();
}
function iniciarMapa(){
  if (mapa) return;
  // os balões sobem o suficiente para não ficarem atrás do topo e do menu
  L.Popup.prototype.options.autoPanPaddingTopLeft = L.point(24, 80);
  L.Popup.prototype.options.autoPanPaddingBottomRight = L.point(24, 110);
  mapa = L.map("mapa", {
    zoomControl:false, attributionControl:true,
    touchZoom:true, scrollWheelZoom:true, doubleClickZoom:true, boxZoom:true, keyboard:true,
    zoomSnap:0.5, zoomDelta:0.5, wheelPxPerZoomLevel:80
  }).setView(centroMapa(), 13);
  const tiles = L.tileLayer(BASE + "api/tile/{z}/{x}/{y}.png", {
    maxZoom:19, attribution:"© OpenStreetMap"
  }).addTo(mapa);
  // conta os tiles no loading global (o "load" dispara quando o lote termina)
  tiles.on("loading", ()=>{ _tilesCarregando = 1; atualizarLoading(); });
  tiles.on("load", ()=>{ _tilesCarregando = 0; atualizarLoading(); });
  destaqueLayer = L.layerGroup().addTo(mapa);
  camadaOutros = L.layerGroup().addTo(mapa);
  camadaPessoas = L.layerGroup().addTo(mapa);
  destinoPickLayer = L.layerGroup().addTo(mapa);
  camadaOnibus = L.layerGroup().addTo(mapa);
  rotaSelLayer = L.layerGroup().addTo(mapa);
  casaLayer = L.layerGroup().addTo(mapa);
  pontosLayer = L.layerGroup().addTo(mapa);
  paradasLayer = L.layerGroup().addTo(mapa);
  rotaLayer = L.layerGroup().addTo(mapa);
  mapa.on("dragstart", ()=>{ mapaMexido = true; });
  mapa.on("moveend", ()=>{ desenharParadas(); clearTimeout(areaTimer); areaTimer = setTimeout(carregarArea, 400); });
  mapa.on("zoomend", desenharPessoas);
  mapa.on("click", aoClicarMapa);
  PAINEIS.forEach(id=>{ const el = document.getElementById(id); ligarArrastoPainel(el); if (obsFolha) obsFolha.observe(el); });
}

/* sem dados: o app não respondeu a esta tela, ou a cidade não responde a ele há mais de 90 s */
let mapaD = null, mapaEm = 0, mapaFalhou = false;
const agoraSrv = () => SIM && simD ? simAgora() : mapaD ? mapaD.agora + (Date.now()-mapaEm)/1000 : Date.now()/1000;
const semDados = () => mapaFalhou || !!(mapaD && mapaD.erro && agoraSrv() - (mapaD.ultimo_ok||0) > 90);
function renderTopo(){
  const st = est.status||{}, ruim = semDados(), dot = document.getElementById("dot"), ha = document.getElementById("hdr-ha");
  dot.className = "dot" + (ruim || !st.escutador ? " off" : "");
  ha.textContent = ruim ? "sem dados" : st.escutador ? "online" : "offline";
  ha.className = ruim ? "ruim" : "";
  const ts = (mapaD && (mapaD.ultimo_ok || mapaD.ultimo_ciclo)) || st.ultimo_ciclo;
  document.getElementById("hdr-ciclo").textContent = ts ? fmtHora(ts) : "—";
  if (!mapaD) return;
  const nb = (mapaD.onibus||[]).length, np = (mapaD.lugares||[]).length;
  document.getElementById("m-onibus").textContent = nb+" ônibus";
  document.getElementById("m-pessoas").textContent = np+(np===1 ? " pessoa" : " pessoas");
}
const PONTO_M = 90;                      // daqui para perto, a pessoa já está no ponto
let mapaSeq = 0;
async function carregarMapa(primeiro){
  iniciarMapa();
  const seq = ++mapaSeq;
  let d;
  try { d = await api("/api/mapa"); if (!d || !d.onibus) throw 0; }
  catch(e){ if (seq === mapaSeq){ mapaFalhou = true; if (mapaD) desenharMapa(); renderTopo(); renderPontos(); } return; }
  if (seq !== mapaSeq) return;
  // o app foi atualizado com a página aberta (ou guardada em cache): abre a nova
  if (d.painel && d.painel !== PAINEL && new URLSearchParams(location.search).get("v") !== d.painel){
    location.replace(location.pathname + "?v=" + d.painel);
    return;
  }
  mapaD = d; mapaEm = Date.now(); mapaFalhou = false;
  trajetosLive = d.trajetos||[];
  rastreiosLive = d.rastreios||[];
  if (viagemSel && !viagens().some(v=>v.id===viagemSel)) viagemSel = null;   // acabou: a de amanhã não abre sozinha
  renderTopo();
  renderPontos();
  desenharMapa();
  if (primeiro && !(d.onibus||[]).length) mapa.setView(centroMapa(), 13);
  if (onibusSel) desenharRotaSel();
  renderTrajetos(); renderLinhas(); renderLog(d);   // o "agora" das listas
  enquadrarViagem();
}
function desenharMapa(){
  const noTrajeto = document.body.dataset.aba === "trajetos" && MAPA_AO_LADO();   // o mapa ao lado do cadastro
  const d = mapaD, norm = s => String(s||"").replace(/^0+/,"") || "0";
  const sel = new Set(((est.mapa||{}).onibus||[]).map(norm));
  const v = viagemAberta(), limpo = vendoPonto() || vendoRota();
  // laranja é só o ônibus da viagem aberta
  busesDestaque = new Set(!v || limpo ? [] : v.estado === "bordo" ? [idBordo(v.r)] : v.bus_id ? [String(v.bus_id)] : []);
  // não dá tempo: o ônibus, a rota dele e o ponto ficam vermelhos. A rota de outro ônibus aberto no mapa continua laranja
  const cx = mapa.getContainer().classList;
  cx.toggle("outro", !!onibusSel && !(v && String(onibusSel) === String(v.bus_id)));
  cx.toggle("perdeu", !!(v && v.b) && v.b.risco === "perdeu" && !v.noPonto && !limpo && !noTrajeto && !semDados());
  outrosApagados = !!v && v.estado === "bordo" && !limpo && !onibusSel;
  const comGente = onibusComGente(d), aBordo = new Set(Object.values(comGente).flatMap(b=>b.gente.map(g=>g.id)));
  const doTrajeto = new Set(viagens().map(x=>String(x.bus_id||"")));
  // com uma rota aberta, só os ônibus que ela usa
  const daRota = vendoRota() ? new Set(((rotaD||{}).opcoes||[]).flatMap(o=>o.etapas.map(e=>String(e.id||"")))) : null;
  const exibidos = (d.onibus||[]).filter(b=> comGente[b.id] ? false : daRota ? daRota.has(String(b.id)) :
    sel.size===0 || sel.has(norm(b.linha)) || doTrajeto.has(String(b.id)) || String(b.id)===String(onibusSel)).concat(Object.values(comGente));
  const vistos = new Set();
  exibidos.forEach(b=>{
    vistos.add(String(b.id));
    const e = mkOnibus[b.id], z = ehMeu(b) ? 1000 : b.gente ? 500 : 0;
    if (!e){
      const mk = L.marker([b.lat,b.lon], {icon:busIcon(b, ehMeu(b)), bubblingMouseEvents:false, zIndexOffset:z,
        title:"Linha "+b.linha+", ver a rota"});
      mk.on("click", ()=>{
        const x = (mkOnibus[b.id]||{}).b || b;
        if (document.body.dataset.tab !== "mapa") trocarAba("mapa");
        if (x.gente && !x.noMapa) abrirViagem(x.viagem); else selecionarOnibus(x.id);   // fora do mapa da cidade não há ônibus a abrir
      });
      mkOnibus[b.id] = {mk, b};
      porMarca(mkOnibus[b.id]);
      camadaOnibus.addLayer(mk);
    } else {
      e.b = b;
      porMarca(e);
      e.mk.setZIndexOffset(z);
    }
  });
  Object.keys(mkOnibus).forEach(id=>{
    if (!vistos.has(id)){ camadaOnibus.removeLayer(mkOnibus[id].mk); delete mkOnibus[id]; }
  });

  camadaOutros.clearLayers();
  foraDoOnibus = (d.lugares||[]).filter(p=>!aBordo.has(p.id));
  pontoDaViagem = v && !limpo && !onibusSel && !noTrajeto && v.estado !== "bordo" && v.t.ponto && (v.b || mostraPe(v)) ? [v.t.ponto.lat,v.t.ponto.lon] : null;
  desenharPessoas();

  // só a viagem aberta: do ônibus ao ponto, do ponto ao destino, e a caminhada
  destaqueLayer.clearLayers();
  if (noTrajeto) return desenharTrajeto();
  if (!v || limpo || onibusSel) return;
  const t = v.t, bordo = v.estado === "bordo";
  if (bordo) linhaRota(t.feito, "r-bus feita", destaqueLayer);
  if ((t.rota||[]).length > 1) linhaRota(t.rota, bordo ? "r-bus" : "r-bus fraca", destaqueLayer);
  if (!bordo && t.ponto && (v.b || mostraPe(v))){
    if (v.b) linhaRota(v.b.trecho, "r-bus", destaqueLayer);
    if (!v.noPonto) linhaRota((t.caminho||[]).length > 1 ? t.caminho : t.pos ? [[t.pos.lat,t.pos.lon],[t.ponto.lat,t.ponto.lon]] : [], "r-pe", destaqueLayer);
    marcaPonto(t.ponto, "", camadaOutros).on("click", ()=>abrirPonto({cods:[String(t.ponto.cod)], ...t.ponto}));
  }
  if (t.destino && t.destino.lat != null) marcaDestino(t.destino, camadaOutros);
}


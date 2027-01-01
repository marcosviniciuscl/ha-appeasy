/* ------------------------------------------------ rota até um lugar */
const ICONE_LUGAR = {casa:"ic-home", zona:"ic-flag", ponto:"ic-bus", endereco:"ic-marker", mapa:"ic-marker", recente:"ic-clock"};
let buscaItens = [], buscaTimer = null, buscaSeq = 0;
function recentes(){
  try { return JSON.parse(localStorage.getItem("bt_recentes")||"[]").filter(x=>x && x.lat && x.nome); } catch(e){ return []; }
}
function guardarRecente(p){
  const lista = [{nome:p.nome, sub:p.sub||"", lat:p.lat, lon:p.lon, tipo:"recente"},
    ...recentes().filter(x=>distM([x.lat,x.lon],[p.lat,p.lon]) > 40)].slice(0,5);
  try { localStorage.setItem("bt_recentes", JSON.stringify(lista)); } catch(e){}
}
/* passos de uma espera: feito, agora ou na fila */
const htmlPassos = ps => `<div class="passos" role="status">${ps.map(p=>`<div class="ps ${p.estado}"><i></i><span>${esc(p.nome)}${p.detalhe ? `<span class="meta">${esc(p.detalhe)}</span>` : ""}</span></div>`).join("")}</div>`;
let buscaFim = null;
const semAtalhos = l => l.filter(p=>!atalhos.some(a=>distM([a.lat,a.lon],[p.lat,p.lon]) < 60));   // eles já estão logo acima
async function abrirBusca(){
  const cx = document.getElementById("busca"), q = document.getElementById("busca-q");
  clearTimeout(buscaFim);
  cx.classList.remove("digitando", "escolheu");
  cx.classList.add("on");
  document.body.classList.add("buscando");
  cx.getBoundingClientRect();                    // parte da lupa: sem isto a primeira posição não é desenhada
  cx.classList.add("aberta");
  q.value = "";
  q.focus({preventScroll:true});                 // no mesmo toque, senão o iPhone não abre o teclado
  renderBusca(semAtalhos(recentes()));
  const seq = ++buscaSeq;
  try {
    const d = await api("/api/lugares");
    if (seq === buscaSeq) renderBusca(semAtalhos([...d.lugares, ...recentes().filter(r=>!d.lugares.some(x=>distM([x.lat,x.lon],[r.lat,r.lon]) < 60))]));
  } catch(e){}
}
/* volta a ser a lupa; com um lugar escolhido, a barra fica aberta com o nome dele */
function fecharBusca(escolheu, teclado){
  const cx = document.getElementById("busca"), q = document.getElementById("busca-q");
  buscaSeq++; clearTimeout(buscaTimer); q.blur();
  if (!cx.classList.contains("aberta")) return;
  cx.classList.toggle("escolheu", !!escolheu);
  cx.classList.remove("aberta", "digitando");
  clearTimeout(buscaFim);
  buscaFim = setTimeout(()=>{ cx.classList.remove("on", "escolheu"); document.body.classList.remove("buscando");
    if (teclado) document.getElementById("busca-pill").focus({preventScroll:true}); }, 330);
}
document.getElementById("busca").addEventListener("keydown", e=>{ if (e.key === "Escape"){ e.preventDefault(); fecharBusca(false, true); } });
document.addEventListener("pointerdown", e=>{       // no computador o mapa continua à vista: tocar nele fecha
  if (!EH_CELULAR() && !document.getElementById("busca").contains(e.target)) fecharBusca(); });
function digitouBusca(){
  clearTimeout(buscaTimer);
  const t = document.getElementById("busca-q").value.trim();
  if (!t){ buscaSeq++; return abrirBusca(); }
  const seq = ++buscaSeq;
  document.getElementById("busca").classList.add("digitando");
  renderBusca([], t, {passos:[{nome:"Procurando nos seus lugares e nos pontos de ônibus", estado:"agora"}]});
  buscaTimer = setTimeout(async ()=>{
    let d = null;
    try { d = await api("/api/lugares?q="+encodeURIComponent(t)); } catch(e){}
    if (seq !== buscaSeq) return;
    const n = d ? (d.lugares||[]).length : 0;
    renderBusca(d ? d.lugares||[] : [], t, {linhas:d && d.linhas,
      nota: !d ? "Não consegui ler os pontos agora. A busca de endereço ainda funciona." : n ? "" : `Nenhum lugar salvo ou ponto de ônibus tem “${t}” no nome. Toque em buscar para procurar na cidade toda.`});
  }, 250);
}
async function buscarEndereco(e){
  if (e) e.preventDefault();
  const t = document.getElementById("busca-q").value.trim();
  if (t.length < 3) return renderBusca([], t, {nota:"Escreva pelo menos 3 letras."});
  clearTimeout(buscaTimer);
  document.getElementById("busca-q").blur();
  const seq = ++buscaSeq, url = "/api/lugares?q="+encodeURIComponent(t);
  const passos = [{nome:"Seus lugares e pontos de ônibus", estado:"agora"}, {nome:"Endereços da cidade, no OpenStreetMap", estado:"agora"}];
  let aqui = null, fora = null;
  const mostrar = () => { if (seq !== buscaSeq) return;
    const lista = [...(fora && fora.lugares||[]), ...(aqui && aqui.lugares||[])];
    const fim = passos.every(p=>p.estado !== "agora");
    renderBusca(lista, t, {passos, buscou:true, falhou:fim && (!fora || !fora.ok), linhas:aqui && aqui.linhas,
      nota: !fim ? "" : !fora || !fora.ok ? "O OpenStreetMap não respondeu. Tente de novo ou escolha no mapa."
        : !lista.length ? "Não achei esse lugar. Tente a rua e o bairro, ou escolha no mapa." : "Escolha um lugar para ver os ônibus."}); };
  const fechar = (i, d, um, varios) => { const n = d ? (d.lugares||[]).length : 0;
    passos[i] = {...passos[i], estado: d && d.ok ? "feito" : "erro", detalhe: d && d.ok ? (n ? `${n} ${n===1?um:varios}` : "Nada com esse nome") : "Não respondeu"}; mostrar(); };
  mostrar();
  // o OpenStreetMap às vezes demora: diz isso em vez de parecer travado
  const demora = setTimeout(()=>{ if (passos[1].estado === "agora"){ passos[1].detalhe = "Ainda esperando a resposta…"; mostrar(); } }, 3500);
  await Promise.all([
    api(url).catch(()=>null).then(d=>{ aqui = d; fechar(0, d, "lugar", "lugares"); }),
    api(url+"&buscar=1").catch(()=>null).then(d=>{ fora = d; clearTimeout(demora); fechar(1, d, "endereço", "endereços"); })]);
}
function renderBusca(lista, texto, o={}){
  buscaItens = lista;
  const linha = (icone, nome, sub, acao, ir="") => `<button type="button" class="li" onclick="${acao}">${ic(icone)}
    <span class="c"><b class="q">${esc(nome)}</b>${sub ? `<span class="meta">${esc(sub)}</span>` : ""}</span>${ir}</button>`;
  const item = (p, i) => linha((ICONE_LUGAR[p.tipo]||"ic-marker").slice(3), nomeBonito(p.nome), p.sub, `escolherLugar(buscaItens[${i}])`);
  // o que já é seu primeiro, depois os endereços da cidade
  const grupo = (titulo, serve) => { const h = lista.map((p,i)=>serve(p) ? item(p,i) : "").join(""); return h ? `<div class="sec">${titulo}</div>${h}` : ""; };
  const nomes = o.linhas||[];
  document.getElementById("busca-lista").innerHTML =
    (texto && (!o.buscou || o.falhou) ? `<button type="button" class="bt larga bs-ir" onclick="buscarEndereco()">${ic("search")}<span>${o.falhou ? "Tentar de novo" : `Buscar “${esc(texto)}” na cidade`}</span></button>` : "") +
    (o.passos ? htmlPassos(o.passos) : "") +
    (o.passos && o.buscou && o.passos.some(p=>p.estado==="agora") ? '<div class="esq" style="width:72%"></div><div class="esq" style="width:46%"></div>' : "") +
    (o.nota ? `<p class="hint">${esc(o.nota)}</p>` : "") +
    grupo("Seus lugares e pontos", p=>p.tipo !== "endereco") + grupo("Endereços da cidade", p=>p.tipo === "endereco") +
    `<div class="sec">No mapa</div>` + linha("map", "Escolher no mapa", "Toque no lugar para onde você vai", "escolherNoMapa()", `<span class="ir">${ic("ir")}</span>`) +
    (nomes.length ? `<p class="hint">Linhas com “${esc(texto)}” no nome: ${esc(nomes.slice(0,12).join(", "))}${nomes.length > 12 ? ` e mais ${nomes.length-12}` : ""}. Escolha o lugar para ver qual pegar.</p>` : "") +
    (o.buscou && o.nota && !o.falhou && lista.length ? '<p class="hint">Endereços © OpenStreetMap</p>' : "");
}
/* atalhos em cima do mapa: Casa e o lugar seguinte. Vêm do próprio Home Assistant */
let atalhos = [];
async function carregarAtalhos(){
  let d; try { d = await api("/api/lugares"); } catch(e){ return; }
  const ls = d.lugares||[];
  atalhos = [...ls.filter(p=>p.tipo==="casa"), ...ls.filter(p=>p.tipo==="zona")].slice(0,2);
  document.getElementById("atalhos").innerHTML = document.getElementById("bs-atalhos").innerHTML = atalhos.map((p,i)=>`<button type="button" onclick="escolherLugar(atalhos[${i}])">${ic(p.tipo==="casa" ? "home" : "flag")}<span>${esc(nomeBonito(p.nome))}</span></button>`).join("");
}
function escolherNoMapa(){
  fecharBusca();
  trocarAba("mapa");
  sairDaRota(true);
  marcandoRota = true;
  if (onibusSel) limparSelecao();
  fecharPainel(painelPontos());
  desenharPontos();
  mostrarModoMapa("Toque no mapa no lugar para onde você vai.");
}
function escolherLugar(p){
  fecharBusca(true);
  if (p.tipo !== "mapa" && p.tipo !== "casa") guardarRecente(p);
  pontoSel = pontoD = null;
  if (onibusSel) limparSelecao();
  rotaDest = {nome:p.nome, lat:p.lat, lon:p.lon};
  rotaD = rotaSel = rotaSair = null; rotaEscolhe = false;
  rotaErro = false;
  document.getElementById("busca-txt").textContent = "Para " + nomeBonito(p.nome);
  document.body.classList.add("com-destino");
  abrirRota();
  painelRota().scrollTop = 0;
  carregarRota().then(enquadrarRota);
  if (mapaD) desenharMapa();
}
function abrirRota(){
  abrirPainel(painelRota());
  renderPontos();
  renderRota();
  desenharRota();
}
function sairDaRota(quieto){
  if (!rotaDest) return;
  rotaDest = rotaD = rotaSel = null;
  rotaSeq++; rotaEscolhe = false; viagemVista = "";
  document.getElementById("busca-txt").textContent = "";
  document.body.classList.remove("com-destino");
  fecharPainel(painelRota());
  desenharRota();
  if (quieto) return;
  voltarPontos();
  renderPontos();
  if (mapaD) desenharMapa();
  enquadrarViagem();
}
async function carregarRota(){
  if (!rotaDest) return;
  if (rotaSair && rotaSair < agoraSrv()) rotaSair = null;     // a hora escolhida já passou
  const seq = ++rotaSeq, pedido = Date.now().toString(36)+seq;
  // só na primeira vez: as atualizações trocam a lista sem apagar o que está na tela
  let ver = null;
  if (!rotaD){
    rotaErro = false;
    rotaPassos = [{nome:"Falando com o app", estado:"agora"}];
    renderRota();
    const olhar = async ()=>{
      try { const p = (await api("/api/rota_andamento?pedido="+pedido, null, true)).passos;
        if (seq === rotaSeq && ver && p.length){ rotaPassos = p; renderRota(); } } catch(e){}
      if (seq === rotaSeq && ver) ver = setTimeout(olhar, 450);
    };
    ver = setTimeout(olhar, 200);
  }
  const parar = ()=>{ clearTimeout(ver); ver = null; if (seq === rotaSeq) rotaPassos = null; };
  try {
    const d = await api(`/api/rota?pedido=${pedido}&lat=${rotaDest.lat}&lon=${rotaDest.lon}&pessoa=${encodeURIComponent(pontosPessoa)}`
      + (rotaSair ? "&sair="+Math.round(rotaSair) : ""));
    parar();
    if (seq !== rotaSeq) return;
    rotaD = d; rotaErro = false;
    if (mapaD) desenharMapa();
  } catch(e){
    parar();
    if (seq !== rotaSeq) return;
    rotaErro = true;
  }
  renderRota();
  desenharRota();
}
function atualizarRota(){
  if (document.hidden || document.body.dataset.tab !== "mapa" || !vendoRota() || rotaPassos) return;
  carregarRota();
}
const rotaAberta = () => rotaD && rotaD.ok ? rotaD.opcoes.find(o=>o.chave===rotaSel) : null;
/* o caminho desenhado: a opção aberta, a linha sem hora escolhida ou a primeira */
const rotaNoMapa = () => !rotaD || !rotaD.ok ? null : rotaAberta() || rotaD.sem_hora.find(o=>o.chave===rotaSel) || rotaD.opcoes[0] || rotaD.sem_hora[0];
function verSemHora(i){ const c = rotaD.sem_hora[i].chave; rotaSel = rotaSel === c ? null : c; renderRota(); desenharRota(); enquadrarRota(); }
function abrirOpcao(i){
  rotaSel = rotaD.opcoes[i].chave;
  painelRota().scrollTop = 0;
  renderRota(); desenharRota(); enquadrarRota();
}
function voltarOpcoes(){ rotaSel = null; painelRota().scrollTop = 0; renderRota(); desenharRota(); }
function mudarHoraRota(v){
  if (!v) rotaSair = null;
  else {
    const [h, m] = v.split(":").map(Number), d = new Date(agoraSrv()*1000);
    d.setHours(h, m, 0, 0);
    if (d < agoraSrv()*1000 - 60000) d.setDate(d.getDate()+1);          // hora que já passou é a de amanhã
    rotaSair = d/1000;
  }
  rotaD = rotaSel = null;
  renderRota(); desenharRota();
  carregarRota().then(enquadrarRota);
}
function desenharRota(){
  if (!rotaLayer) return;
  rotaLayer.clearLayers();
  desenharParadas(); desenharPessoas();
  if (!vendoRota()) return;
  const o = rotaNoMapa();
  if (o) o.etapas.forEach(e=>{
    if (e.tipo === "pe") linhaRota(e.caminho, "r-pe", rotaLayer);
    if (e.tipo !== "onibus") return;
    linhaRota(e.caminho, "r-bus", rotaLayer);
    [[e.pos_de, e.linha], [e.pos_ate, ""]].forEach(([p, txt])=>L.marker(p, {interactive:false, zIndexOffset:400,
      icon:icone(htmlMarcaPonto("eu", esc(txt)))}).addTo(rotaLayer));
  });
  marcaDestino(rotaDest, rotaLayer);
}
function enquadrarRota(){
  if (!vendoRota()) return;
  const pts = [[rotaDest.lat, rotaDest.lon]];
  const o = rotaNoMapa();
  if (rotaD && rotaD.origem) pts.push(rotaD.origem);
  if (o) o.etapas.forEach(e=>pts.push(...(e.caminho||[])));
  const m = margensMapa(painelRota());
  if (pessoasEscolhida()!=="inicial") m.paddingBottomRight[1] += 40;       // a foto fica embaixo do ponto de embarque
  mapa.fitBounds(L.latLngBounds(pts), {...m, maxZoom:16});
}
const CONF_TXT = {alta:'<span class="bom">Confiança alta</span>', media:'<span class="medio">Confiança média</span>', baixa:'<span class="ruim">Confiança baixa</span>'};
const minusc = s => { s = String(s||""); return s ? s[0].toLowerCase()+s.slice(1) : s; };
const minTxt = m => { m = Math.round(m); return m < 1 ? "menos de 1 min" : m < 60 ? m+" min" : Math.floor(m/60)+" h"+(m%60 ? " "+m%60+" min" : ""); };
function saiaTxt(o){
  const m = Math.floor((o.sair - agoraSrv())/60);
  return m < 1 ? "Saia agora" : m < 60 ? `Saia em ${m} min` : "Saia às "+fmtHora(o.sair);
}
function renderRota(){
  if (!rotaDest) return;
  // não troca o campo de hora enquanto a pessoa mexe nele
  if (document.activeElement && document.activeElement.id === "rt-hora") return;
  const o = rotaAberta();
  porHtml(document.getElementById("rt-conteudo"), o ? htmlOpcao(o) : htmlRota());
}
/* abre o campo de hora já com a hora de agora, para só ajustar */
let rotaEscolhe = false;
function escolherHoraRota(){
  rotaEscolhe = true; renderRota();
  const c = document.getElementById("rt-hora"); if (c){ c.focus(); try { c.showPicker(); } catch(e){} }
}
const fitaDe = (o, horas) => fita(o.etapas.map(e=>e.tipo==="pe" ? ["pe", e.min] : e.tipo==="espera" ? ["es", Math.max(1,(e.min+e.max)/2)] : ["bu", e.min, e.linha]), horas, "p");
function htmlRota(){
  const d = rotaD;
  const sub = rotaErro ? "Não deu para calcular. Tento de novo em instantes." : !d ? "" : !d.ok ? esc(d.erro||"Não deu para calcular agora.")
    : d.opcoes.length ? "" : d.sem_hora.length ? "Nenhum ônibus com hora prevista agora" : "Nenhum caminho encontrado";
  const topo = `<div class="lh"><h1 class="tt" style="font-size:22px">Para ${esc(nomeBonito(rotaDest.nome))}</h1>
    <button class="btn-x" type="button" title="Fechar a rota" onclick="sairDaRota()">${ic("close")}</button></div>${sub ? `<p class="meta sub">${sub}</p>` : ""}`;
  const hora = rotaEscolhe || rotaSair;
  const quando = `<div class="sg"><button type="button" class="${hora?"":"on"}" onclick="rotaEscolhe=false;mudarHoraRota('')">Sair agora</button><button type="button" class="${hora?"on":""}" onclick="escolherHoraRota()">Escolher a hora</button></div>
    ${hora ? `<div class="lh" style="margin-top:10px"><label class="meta" for="rt-hora">Sair às</label><input id="rt-hora" type="time" style="width:auto" value="${fmtHora(rotaSair||agoraSrv())}" onchange="this.blur(); mudarHoraRota(this.value)" onblur="setTimeout(renderRota)"></div>` : ""}`;
  if (!d || !d.ok) return topo + `<div class="corpo">${quando}${rotaPassos ? htmlPassos(rotaPassos)+`<div class="card dn2">${ESQUELETO}</div>` : ""}
    ${rotaErro ? caixa("ale", "O app não respondeu.", "vm")+'<div class="bts"><button class="bt sec" type="button" onclick="carregarRota().then(enquadrarRota)">Tentar de novo</button></div>' : ""}</div>`;
  const cards = d.opcoes.map((o,i)=>`<button type="button" class="card dn2${i || rotaSel?"":" on"}" onclick="abrirOpcao(${i})">
      <span class="lh"><span class="st c">${saiaTxt(o)}</span><span class="st">${minTxt(o.min)}</span></span>
      ${fitaDe(o, [`<b>${fmtHora(o.sair)}</b>`, `chega às <b>${fmtHora(o.chegar)}</b>`])}
      ${o.linhas.map(l=>linhaComNome(l)).join("")}
      <span class="meta" style="display:block;margin-top:8px">${CONF_TXT[o.conf]}, ${esc(minusc(o.porque))}</span></button>`).join("");
  const temBus = d.opcoes.some(o=>o.linhas.length), falta = d.cidade.total - d.cidade.vistas;
  const nada = temBus ? "" : `<p class="hint" style="margin-top:12px">${d.sem_hora.length
    ? "Estas linhas vão até lá, mas a cidade não prevê a hora de nenhum ônibus delas agora."
    : rotaSair ? "Não achei um ônibus com hora conhecida nesse horário."
    : "Nenhuma linha que o app conhece passa perto de você e de lá, nem com uma troca."}</p>`;
  const fD = d.faltam.dos_dois, fO = d.faltam.outras, nomes = (ls, n) => ls.slice(0,n).map(esc).join(", ") + (ls.length > n ? ` e mais ${ls.length-n}` : "");
  const faltam = (fD.length ? `<p class="hint" style="margin-top:12px"><b>${nomes(fD,8)}</b> ${fD.length>1?"passam":"passa"} perto de você e do destino, mas o app ainda não sabe por qual caminho nem em que sentido.</p>` : "")
    + (fO.length ? `<p class="hint" style="margin-top:12px">Também ${fO.length>1?"faltam os caminhos":"falta o caminho"} de ${nomes(fO,6)}, que ${fO.length>1?"passam":"passa"} perto de um dos dois lados.</p>` : "");
  const quandoVista = ts => ts ? (agoraSrv()-ts < 5400 ? "" : ` Vista pela última vez ${new Date(ts*1000).toDateString()===new Date().toDateString() ? "às "+fmtHora(ts) : "em "+new Date(ts*1000).toLocaleDateString("pt-BR",{day:"2-digit",month:"2-digit"})}.`) : "";
  const sem = d.sem_hora.map((o,i)=>{
    const bus = o.etapas.filter(e=>e.tipo==="onibus"), so = bus.length === 1 ? bus[0] : null;
    return `<button type="button" class="card dn2${rotaSel===o.chave?" on":""}" aria-pressed="${rotaSel===o.chave}" onclick="verSemHora(${i})">
      ${fitaDe(o, [`<b>${minTxt(o.min)}</b>, mais a espera`])}
      ${bus.map(e=>linhaComNome(e.linha)+`<span class="meta" style="display:block;margin-top:2px">${so?"":`<b>${esc(e.linha)}</b>: `}Pegue em ${esc(ruaComNumero(e.de))}, desça em ${esc(ruaComNumero(e.ate))}</span>`).join("")}
      <span class="meta" style="display:block">Sem hora prevista agora.${so ? (so.minha ? " O app ainda aprende os horários dela." : quandoVista(so.vista)) : ""}</span></button>`;
  }).join("");
  return topo + `<div class="corpo">${quando}${d.aviso ? caixa("ale", esc(d.aviso), "am") : ""}${nada}${cards}
    ${sem ? `${temBus ? '<div class="sec">Também vão até lá, sem hora agora</div>' : ""}${sem}` : ""}
    ${faltam}
    ${falta > 0 ? `<p class="hint" style="margin-top:12px">O app já consultou ${d.cidade.vistas} das ${d.cidade.total} linhas da cidade. Novos caminhos podem aparecer aqui.</p>` : ""}
    ${d.idade_s >= 90 ? `<p class="hint" style="margin-top:10px">Saindo da sua posição de ${fmtIdade(d.idade_s)} atrás.</p>` : ""}</div>`;
}
function htmlOpcao(o){
  // linha do tempo: a cor do traço diz o que é (azul a pé, laranja no ônibus, cinza espera)
  const passo = (cls, hora, titulo, linhas) => `<div class="pr ${cls}"><div class="lh"><span class="c">${titulo}</span><span class="fim">${hora}</span></div>
    ${linhas.filter(Boolean).map(l=>`<span class="meta">${l}</span>`).join("")}</div>`;
  const nome = s => esc(ruaComNumero(s));
  const conf = e => CONF_TXT[e.conf]+", "+esc(minusc(e.porque));
  const linhas = o.etapas.map((e,i)=>{
    if (e.tipo === "pe"){
      if (e.min < .5 && o.etapas.length > 1) return "";
      return passo("pe", fmtHora(e.ini), e.final ? `Ande até ${nome(rotaDest.nome)}` : `Ande até ${nome(e.ate)}`,
        [`${minTxt(e.min)}, ${fmtDist(e.dist_m)}${e.troca ? ", para trocar de ônibus" : ""}`]);
    }
    if (e.tipo === "espera"){
      const a = Math.round(e.min), b = Math.round(e.max);
      return passo("w", fmtHora(e.ini), a >= b ? `Espere ~${minTxt(b)}` : `Espere de ${a} a ${b} min`,
        [conf(e), e.proximo ? `Se perder, o próximo passa às ${fmtHora(e.proximo)}` : "Se perder, não há outro previsto"]);
    }
    const [de, ate] = e.faixa;
    return passo("", fmtHora(e.ini), `Pegue a <b class="amt">${esc(e.linha)}</b>${e.destino ? " para "+nome(e.destino) : ""}`,
      [esc(nomeLinha(e.linha)), ate - de >= 240 ? `Costuma passar entre ${fmtHora(de)} e ${fmtHora(ate)}` : e.fonte==="vivo" ? vivoTxt("Vindo agora") : "",
       e.minha ? "" : "Linha que o app não acompanha: a hora é a previsão da cidade",
       `${minTxt(e.min)}, ${e.paradas} ${e.paradas===1?"parada":"paradas"}. Desça em ${nome(e.ate)}`, conf(e)]);
  }).join("");
  return `<div class="lh" style="align-items:flex-start"><button class="btn-x v" type="button" title="Voltar às opções" onclick="voltarOpcoes()">${ic("vo")}</button>
    <div class="c"><div class="st">${saiaTxt(o)}</div><div class="meta">Chega às ${fmtHora(o.chegar)}, ${minTxt(o.min)} no total</div></div></div>
    <div class="corpo" style="margin-top:20px">${linhas}${passo("w", fmtHora(o.chegar), nome(rotaDest.nome), ["Chegada prevista"])}</div>`;
}

/* ------------------------------------------------ painel do mapa */
/* No celular os painéis do mapa são "gavetas": arraste para baixo para
   recolher (fica só o começo) e para cima para abrir. Tocar no mapa também
   recolhe, para o mapa ocupar a tela sem fechar a seleção. No computador
   ficam presos à esquerda. */
const PAINEIS = ["rota-info", "pontos-sheet", "rota-sheet"];
const painelAberto = () => PAINEIS.map(id=>document.getElementById(id)).find(el=>el.style.display === "block");
function painelMinimizado(el){ return !!el && el.classList.contains("min"); }
/* a altura da gaveta posiciona os botões do mapa logo acima dela */
const obsFolha = window.ResizeObserver ? new ResizeObserver(()=>{
  const el = painelAberto(), h = EH_CELULAR() && el ? el.offsetHeight : 0;
  document.documentElement.style.setProperty("--folha", h+"px");
  document.body.classList.toggle("folha-alta", h > innerHeight*.62);
}) : null;

function abrirPainel(el){
  if (!el) return;
  // ocupam o mesmo lugar: abre um, fecha os outros
  PAINEIS.filter(id=>id!==el.id)
    .forEach(id=>fecharPainel(document.getElementById(id)));
  const jaAberto = el.style.display === "block";
  el.style.display = "block";
  // só volta ao estado inicial quando o painel é reaberto do zero
  if (EH_CELULAR() && !jaAberto) el.classList.remove("min", "oculto", "grande");
}
function fecharPainel(el){
  if (!el) return;
  if (el.id === "pontos-sheet" && el.style.display === "block") pontosMin = painelMinimizado(el);
  el.style.display = "none";
  el.classList.remove("min", "oculto", "grande");
}
function minimizarPainel(el){
  if (!el || !EH_CELULAR() || painelMinimizado(el)) return;
  el.classList.remove("grande");
  el.classList.add("min");
  clearTimeout(el._minTimer);
  // esconde o conteúdo só quando a animação termina (evita rolagem dentro do título)
  el._minTimer = setTimeout(()=>{ if (painelMinimizado(el)) el.classList.add("oculto"); }, 300);
}
function restaurarPainel(el){
  if (!el || !painelMinimizado(el)) return;
  clearTimeout(el._minTimer);
  el.classList.remove("oculto");
  requestAnimationFrame(()=>el.classList.remove("min"));
}
function alternarPainelVertical(el, dir){
  if (!el) return;
  if (dir < 0){                              // arrastou para baixo
    if (el.classList.contains("grande")){ el.classList.remove("grande"); return; }
    minimizarPainel(el);
  } else {                                   // arrastou para cima
    if (painelMinimizado(el)){ restaurarPainel(el); return; }
    if (EH_CELULAR()) el.classList.add("grande");
  }
}
function ligarArrastoPainel(el){
  if (!el || el._arrasto) return;
  el._arrasto = true;
  let y0 = null, mevi = false;
  el.addEventListener("pointerdown", e=>{
    if (!EH_CELULAR() || !e.target.closest(".grab")) return;
    y0 = e.clientY; mevi = false;
    try { e.target.closest(".grab").setPointerCapture(e.pointerId); } catch(_){}
  });
  el.addEventListener("pointermove", e=>{
    if (y0 === null) return;
    if (Math.abs(e.clientY - y0) > 6) mevi = true;
  });
  el.addEventListener("pointerup", e=>{
    if (y0 === null) return;
    const dy = e.clientY - y0; y0 = null;
    if (dy > 36) return alternarPainelVertical(el, -1);
    if (dy < -36) return alternarPainelVertical(el, 1);
    if (!mevi) alternarPainelVertical(el, painelMinimizado(el) ? 1 : -1); // toque curto alterna
  });
  el.addEventListener("pointercancel", ()=>{ y0 = null; });
}

/* só enquadra o que já está no mapa: as linhas acompanhadas se mudam em Linhas */
function mostrarTudo(){
  if (!mapa) return;
  const pts = Object.values(mkOnibus).map(e=>e.mk.getLatLng());
  [camadaOutros, camadaPessoas, casaLayer].forEach(c=>c.eachLayer(l=>{ if (l.getLatLng) pts.push(l.getLatLng()); }));
  if (!pts.length) return;
  if (onibusSel) limparSelecao();
  mapaMexido = true;      // a pessoa escolheu ver tudo: não volta sozinho para a viagem
  const m = margensMapa(painelAberto()||painelPontos());
  m.paddingTopLeft[1] += 40;                 // a foto das pessoas fica acima da posição
  mapa.fitBounds(L.latLngBounds(pts), {...m, maxZoom:16});
}


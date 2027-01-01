/* ------------------------------------------------ aprendizado */
const mesmaLinha = (a, b) => String(a).replace(/^0+/,"").toUpperCase() === String(b).replace(/^0+/,"").toUpperCase();
let apItens = null, apItensEm = 0, apItensErro = false;
/* linhas e sentidos com algo gravado. Vem do que o app já guardou; vale 5 min na tela */
async function listarItinerarios(){
  if (apItens && Date.now()-apItensEm < 3e5) return apItens;
  let r; try { r = await api("/api/aprendizado", null, true); } catch(e){ r = null; }
  apItensErro = !(r && r.ok);
  if (apItensErro) return apItens||[];
  apItensEm = Date.now();
  return apItens = r.itinerarios||[];
}
const AP_TIPOS = ["Dias úteis","Sábado","Domingo"], AP_TIPO_TXT = ["dia útil","sábado","domingo ou feriado"], AP_TIPO_PL = ["dias úteis","sábados","domingos e feriados"];
const AP_COR = {vai:"#2fae74", as_vezes:"#ffb224", nao_vai:"#ef5a5f", aprendendo:"#5b9dff", "":"#8a919d"};
const AP_TXT = {vai:"vai", as_vezes:"depende", nao_vai:"não costuma ir", aprendendo:"ainda aprendendo", "":"sem leitura"};
const AP_SINAL = {vai:"✓", as_vezes:"~", nao_vai:"✕", aprendendo:"·"};
let ap = {linha:"", id:"", tipo:"", hoje:null, faixa:"", parada:null, d:null, falha:"", paradasAbertas:false};
let apMapa = null, apCamada = null, apPedido = 0;
const apCel = s => `<span class="ap-c ${s||"nada"}">${AP_SINAL[s]||""}</span>`;
const apHoras = f => { const h = (ap.d&&ap.d.faixa_h)||2; return [f*h, (f*h+h)%24]; };
const apFaixa = f => { const [a,b] = apHoras(+f); return `${a}h às ${b}h`; };
const apNum = (n, um, varios) => `${n} ${n===1?um:varios}`;
const apMin = s => s<90 ? Math.round(s)+" s" : Math.round(s/60)+" min";
const apNome = n => { const p = ap.d.paradas[n]; return p ? nomeCurto(ruaComNumero(p.nome)) : "?"; };

async function carregarAprendizado(){
  const n = ++apPedido;
  if (!ap.d) renderAprendizado();                     // desenha o topo e o carregando
  await listarItinerarios();
  if (n !== apPedido) return;
  if (!ap.linha) ap.linha = linhasAcompanhadas().sort((a,b)=>vistasNa(b)-vistasNa(a))[0]||"";
  if (!ap.linha) return falhaAp("Procure uma linha na lista para começar a acompanhar.");
  if (!ap.id) ap.id = (sentidosDaLinha(ap.linha)[0]||{}).id||"";
  renderLinhas();
  if (!ap.id && !apItens) return falhaAp("Não consegui ler o que foi visto desta linha agora. Tente de novo daqui a pouco.");
  if (!ap.id) return falhaAp("O app ainda não viu nenhuma viagem desta linha. A primeira aparece quando um ônibus terminar o percurso com o app ligado.");
  let r;
  try { r = await api("/api/aprendizado?id="+encodeURIComponent(ap.id)+"&tipo="+ap.tipo); } catch(e){ r = null; }
  if (n !== apPedido) return;                         // já pediram outra linha ou outro dia
  if (!r || !r.ok) return falhaAp("Não consegui ler o que foi visto desta linha agora.");
  if (ap.tipo === "") ap.hoje = r.tipo;               // sem tipo pedido, o app responde com o de hoje
  ap.id = r.id; ap.tipo = r.tipo;
  if (!r.detalhe.ok) return falhaAp("Não deu para mostrar: "+r.detalhe.erro+".");
  ap.d = r.detalhe; ap.falha = "";
  renderAprendizado();
}
const vistasNa = l => (apItens||[]).filter(x=>mesmaLinha(x.linha, l)).reduce((t,x)=>t+x.viagens, 0);
function falhaAp(txt){ ap.d = null; ap.falha = txt; renderAprendizado(); }
function apMudou(x){
  if ("id" in x) ap.parada = null;
  Object.assign(ap, x);
  if ("id" in x || "tipo" in x){ ap.d = null; ap.falha = ""; carregarAprendizado(); } else renderAprendizado();
}
function apFaixas(){          // faixas em que algo foi visto, sem buracos no meio
  const v = new Set();
  ap.d.paradas.forEach(p=>Object.keys(p.faixas).forEach(f=>f!=="" && v.add(+f)));
  ap.d.saidas.forEach(s=>v.add(Math.floor(s.min/60/ap.d.faixa_h)));
  Object.keys(ap.d.tempo_total).forEach(f=>f!=="" && v.add(+f));
  if (!v.size) return [];
  const a = Math.min(...v), b = Math.max(...v);
  return Array.from({length:b-a+1}, (_,i)=>a+i);
}
/* [16h às 18h, 18h às 20h] vira "das 16h às 20h" */
function apJuntaFaixas(fs){
  const g = [];
  fs.forEach(f=>{ const u = g[g.length-1]; if (u && u[1]===f-1) u[1] = f; else g.push([f, f]); });
  return juntar(g.map(([a,b])=>`das ${apHoras(a)[0]}h às ${apHoras(b)[1]}h`), "e");
}
/* trechos seguidos de paradas em que a linha não costuma ir, juntando os horários iguais */
function apFora(faixas){
  const achados = new Map();
  faixas.forEach(f=>{
    let ini = null;
    for (let i=0; i<=ap.d.paradas.length; i++){
      const p = ap.d.paradas[i], nao = p && (p.faixas[f]||{}).situacao==="nao_vai";
      if (nao && ini===null) ini = i;
      if (!nao && ini!==null){ const k = ini+"-"+(i-1); achados.set(k, [...(achados.get(k)||[]), f]); ini = null; }
    }
  });
  return [...achados].map(([k, fs])=>{
    const [a,b] = k.split("-").map(Number);
    // [passou, viagens] em cada parada do trecho; mostra a que mais recebeu ônibus
    const c = ap.d.paradas.slice(a, b+1).map(p=>fs.reduce((s,f)=>{
      const x = p.faixas[f]; return [s[0]+x.foi, s[1]+x.foi+x.pulou]; }, [0,0])).sort((x,y)=>y[0]-x[0])[0];
    return `<div class="li">${ic("ale")}<span class="c"><b class="q">${apNum(b-a+1,"parada","paradas")}, ${apJuntaFaixas(fs)}</b><span class="meta">${
      a===b ? esc(apNome(a)) : `De ${esc(apNome(a))} até ${esc(apNome(b))}`}</span></span><span class="fim tag e" title="viagens que passaram ali">${c[0]} de ${c[1]}</span></div>`;
  }).join("");
}
function renderAprendizado(){
  const l = ap.linha||"", d = ap.d, topo = document.getElementById("ap-topo"), corpo = document.getElementById("ap-corpo"), filtros = document.getElementById("ap-filtros");
  const sentidos = sentidosDaLinha(l), it = (apItens||[]).find(x=>x.id===ap.id);
  porHtml(topo, `${l ? `<span class="pt-l a g">${esc(l)}</span>` : ""}<div class="c"><div class="st">${nomeLinha(l) ? esc(nomeLinha(l)) : it ? "Para "+esc(fimDaLinha(it.para)) : l ? "Linha "+esc(l) : "Linhas"}</div>
    <div class="meta">${d ? (d.viagens_tipo ? `${apNum(d.viagens_tipo,"viagem","viagens")} em ${apNum(d.dias, AP_TIPO_TXT[ap.tipo], AP_TIPO_PL[ap.tipo])}` : `Nenhuma viagem em ${AP_TIPO_TXT[ap.tipo]} ainda`) : ap.falha ? "" : "Lendo o que já foi visto"}</div></div>`);
  if (sentidos.length && it && !sentidos.includes(it)) sentidos.push(it);
  const bt = (on, acao, t) => `<button type="button" class="${on?"on":""}" aria-pressed="${!!on}" onclick="${acao}">${t}</button>`;
  porHtml(filtros, !ap.id ? "" : (sentidos.length > 2 ? `<select aria-label="Sentido" onchange="apMudou({id:this.value})">${sentidos.map(x=>`<option value="${esc(x.id)}"${x.id===ap.id?" selected":""}>Para ${esc(fimDaLinha(x.para))}</option>`).join("")}</select>`
      : sentidos.length > 1 ? `<div class="sg">${sentidos.map(x=>bt(x.id===ap.id, `apMudou({id:'${esc(x.id)}'})`, "Para "+esc(fimDaLinha(x.para)))).join("")}</div>` : "")
    + `<div class="sg">${AP_TIPOS.map((t,i)=>bt(i===ap.tipo, `apMudou({tipo:${i}})`, t)).join("")}</div>`);
  filtros.querySelectorAll("select").forEach(aprimorarSelect);
  if (!d){
    if (apMapa){ apMapa.remove(); apMapa = null; }
    corpo._h = null;
    corpo.innerHTML = `<div class="card int">${ap.falha ? `<div class="vazio">${esc(ap.falha)}</div>` : ESQUELETO}</div>${l && ap.falha ? apLargar(l) : ""}`;
    return;
  }
  const faixas = apFaixas(), fora = apFora(faixas), falta = d.dias_min - d.dias;
  if (ap.faixa!=="" && !faixas.includes(+ap.faixa)) ap.faixa = "";
  const abre = (id, icone, tit, sub, dentro) => `<details class="db" id="${id}" ontoggle="if(this.open)apAbriu('${id}')"><summary class="li">${ic(icone)}<span class="c"><b>${tit}</b><span class="meta">${sub}</span></span><span class="ir">${ic("ir")}</span></summary><div class="dn">${dentro}</div></details>`;
  const ult = d.viagens[0], desvios = d.caminhos.filter(x=>(x.faixas[""]||{}).foi).length;
  // guarda o que estava aberto: mudar o horário não fecha nada
  const abertos = [...corpo.querySelectorAll("details[open]")].map(x=>x.id);
  if (apMapa){ apMapa.remove(); apMapa = null; }
  corpo.innerHTML = `${d.iguais ? `<p class="hint">Soma ${apNum(d.iguais+1,"variação","variações")} desta linha que a cidade desenha com o mesmo caminho.</p>` : ""}<div class="card"><h2>Onde ele não costuma passar</h2>${
      fora || `<p class="meta" style="margin:0">${falta > 0 ? `Ainda aprendendo. Com mais ${apNum(falta,"dia parecido","dias parecidos")} o app começa a concluir.` : "Pelo que foi visto, ele passa em todas as paradas."}</p>`}
      ${d.paradas.length ? `<button type="button" class="bt sec larga" style="margin-top:12px" aria-expanded="${!!ap.paradasAbertas}" onclick="ap.paradasAbertas=!ap.paradasAbertas;renderApParadas(apFaixas());this.setAttribute('aria-expanded',ap.paradasAbertas);this.textContent=apVerParadas()">${apVerParadas()}</button><div id="ap-paradas"></div>` : ""}</div>
    <div class="card"><h2>Saídas do terminal</h2><div id="ap-saidas"></div></div>
    <div class="card"><h2>Quanto demora até o fim</h2><div id="ap-tempos"></div></div>
    <div class="gr">
      ${abre("apd-viagens", "clock", d.viagens_tipo ? apNum(d.viagens_tipo,"viagem gravada","viagens gravadas") : "Viagens gravadas", ult ? `A última ${quandoFoi(ult.ini)}, veículo ${esc(ult.veiculo)}` : "Nenhuma neste tipo de dia", '<div id="ap-viagens"></div>')}
      ${abre("apd-como", "learn", "Como o app conclui", apNum(d.dias_min,"dia parecido","dias parecidos")+" para começar", AP_COMO)}
      ${(((est.mapa||{}).onibus)||[]).some(x=>mesmaLinha(x, l)) ? `<button type="button" class="li seg" data-seg="largarLinha" data-k="${esc(l)}">${ic("close")}<span class="c"><b>Parar de acompanhar</b><span class="meta">O que já foi aprendido fica guardado</span></span></button>` : ""}</div>
    <div class="gr int">${abre("apd-mapa", "map", "Caminho real no mapa", desvios ? apNum(desvios,"desvio visto","desvios vistos")+", com o percentual das viagens" : "Por onde os ônibus passaram de verdade",
      `<div class="chips" id="ap-faixas"></div><div id="ap-mapa"></div><div class="ap-leg" id="ap-leg-mapa"></div><div id="ap-desvios"></div>`)}</div>`;
  renderApParadas(faixas); renderApSaidas(); renderApTempos(faixas); renderApViagens();
  // no computador há lugar: o mapa já vem aberto
  if (!EH_CELULAR() && !ap.mapaFechado) abertos.push("apd-mapa");
  abertos.forEach(id=>{ const x = document.getElementById(id); if (x) x.open = true; });
}
const apLargar = l => (((est.mapa||{}).onibus)||[]).some(x=>mesmaLinha(x, l)) ? `<div class="gr int"><button type="button" class="li seg" data-seg="largarLinha" data-k="${esc(l)}">${ic("close")}<span class="c"><b>Parar de acompanhar</b><span class="meta">O que já foi aprendido fica guardado</span></span></button></div>` : "";
const apVerParadas = () => ap.paradasAbertas ? "Esconder as paradas" : `Ver as ${ap.d.paradas.length} paradas`;
const AP_COMO = `<div class="meta"><p style="margin:0 0 8px">A cada 30 segundos o app lê a posição dos ônibus das linhas que você acompanha, mesmo sem você viajar, e encaixa cada posição na rota da linha.</p>
  <p style="margin:0 0 8px"><b>Passou:</b> o ônibus foi visto na parada, ou logo antes e logo depois dela.<br><b>Não passou:</b> ele andou por outra rua, voltou antes do fim ou apareceu adiante cedo demais para ter feito o caminho.<br><b>Sem leitura:</b> a posição congelou ou o ônibus sumiu do mapa. Isso não conta contra a linha.</p>
  <p style="margin:0 0 8px">Com 3 dias parecidos ele conclui: <b>vai</b> se passou em 80% das viagens ou mais, <b>não costuma ir</b> se passou em 20% ou menos. A conta usa as viagens dos últimos 45 dias.</p>
  <p style="margin:0"><b>Fora do traçado:</b> quando vários ônibus saem da rota no mesmo lugar, o caminho aparece em roxo com o percentual das viagens que passaram por ele. Com 10 viagens em 3 dias, e 80% delas por ali, o tempo desse caminho passa a valer na previsão e nos avisos. O resto desta tela não muda os avisos.</p></div>`;
function apAbriu(id){
  if (id !== "apd-mapa") return;
  document.getElementById("ap-faixas").innerHTML = ["", ...apFaixas()].map(f=>
    `<button type="button" class="chip ${String(f)===String(ap.faixa)?"on":""}" onclick="ap.faixa='${f}';renderApParadas(apFaixas());apAbriu('apd-mapa')">${f===""?"Dia todo":apFaixa(f)}</button>`).join("");
  renderApMapa();
}
function quandoFoi(ts){
  const d = new Date(ts*1000), dia = x => new Date(x).toDateString(), hoje = agoraSrv()*1000;
  return (dia(d)===dia(hoje) ? "hoje" : dia(d)===dia(hoje-864e5) ? "ontem" : d.toLocaleDateString("pt-BR",{day:"2-digit",month:"2-digit"}))+", "+fmtHora(ts);
}
function renderApParadas(faixas){
  const d = ap.d;
  const cx = document.getElementById("ap-paradas");
  if (!cx) return;
  if (!ap.paradasAbertas){ cx.innerHTML = ""; return; }
  const com = faixas.filter(f=>d.paradas.some(p=>p.faixas[f]));
  const cols = `style="grid-template-columns:minmax(0,1fr) repeat(${com.length||1},21px)"`;
  const fraco = f => ap.faixa!=="" && +ap.faixa!==f ? " fraco" : "";
  cx.innerHTML = `<p class="hint">Cada coluna é uma faixa de 2 horas. Toque numa parada para ver os números.</p>` + (com.length ? `<div class="ap-l cab" ${cols}><span></span>${
      com.map(f=>`<span class="${fraco(f)}">${apHoras(f)[0]}h</span>`).join("")}</div>` : "")
    + d.paradas.map((p,i)=>{
      const aberto = ap.parada===i;
      const cels = com.length ? com.map(f=>`<span class="${fraco(f)}" title="${apFaixa(f)}: ${AP_TXT[(p.faixas[f]||{}).situacao||""]}">${apCel((p.faixas[f]||{}).situacao)}</span>`).join("")
        : apCel("");
      return `<button type="button" class="ap-l" ${cols} aria-expanded="${aberto}" onclick="apParada(${i})"><span class="n">${esc(ruaComNumero(p.nome))}</span>${cels}</button>`
        + (aberto ? apDetalheParada(p, i, com) : "");
    }).join("") + `<div class="ap-leg">${["vai","as_vezes","nao_vai","aprendendo",""].map(s=>`<span>${apCel(s)}${AP_TXT[s]}</span>`).join("")}</div>`;
}
function apDetalheParada(p, i, faixas){
  const l = faixas.filter(f=>p.faixas[f]).map(f=>{
    const c = p.faixas[f];
    return `<div class="meta"><b>${apFaixa(f)}</b>: passou em ${c.foi} de ${apNum(c.foi+c.pulou,"viagem","viagens")}, em ${apNum(c.dias,"dia","dias")}${
      c.ultima ? `. Última: ${new Date(c.ultima*1000).toLocaleDateString("pt-BR",{day:"2-digit",month:"2-digit"})} às ${fmtHora(c.ultima)}` : ""}.</div>`;
  });
  const t = p.tempo[ap.faixa] || p.tempo[""];
  if (t && (p.faixas[ap.faixa]||{}).situacao!=="nao_vai") l.push(`<div class="meta">Da parada anterior até aqui: ${apMin(t[0])}${ap.faixa!=="" && p.tempo[ap.faixa] ? ", das "+apFaixa(ap.faixa) : ", em média"} (${apNum(t[1],"medição","medições")}).</div>`);
  return `<div class="ap-det">${l.join("") || '<div class="meta">Nada visto aqui ainda neste tipo de dia.</div>'}</div>`;
}
function apParada(i){
  ap.parada = ap.parada===i ? null : i;
  renderApParadas(apFaixas()); renderApMapa();
}
const hhmm = m => String(Math.floor(m/60)).padStart(2,"0")+":"+String(m%60).padStart(2,"0");
function renderApSaidas(){
  const l = ap.d.saidas, el = document.getElementById("ap-saidas");
  if (!l.length){ el.innerHTML = '<div class="vazio">Nenhuma saída vista neste tipo de dia.</div>'; return; }
  const a = Math.floor(Math.min(...l.map(s=>s.min))/60)*60, b = Math.max(a+180, Math.ceil(Math.max(...l.map(s=>s.min))/60)*60), x = m => (100*(m-a)/(b-a)).toFixed(2);
  const passo = Math.max(1, Math.ceil((b-a)/60/5)), marcas = [];
  for (let h=a/60; h<=b/60; h+=passo) marcas.push(h);
  const n = new Date(agoraSrv()*1000), agora = n.getHours()*60+n.getMinutes(), hoje = ap.tipo===ap.hoje;
  const prox = hoje && l.find(s=>s.habitual && s.min >= agora);
  el.innerHTML = `<div class="meta">Quanto mais alta, mais dias se repetiu.</div>
    <div class="eixo" role="img" aria-label="${esc(l.length+" saídas entre "+hhmm(l[0].min)+" e "+hhmm(l[l.length-1].min))}">${l.map(s=>`<i class="${s.habitual?"":"f"}" title="${hhmm(s.min)}, ${s.dias} de ${apNum(s.olhados,"dia","dias")}" style="left:${x(s.min)}%;height:${Math.max(6, 42*s.dias/Math.max(1,s.olhados)).toFixed(0)}px"></i>`).join("")}${
      hoje && agora>=a && agora<=b ? `<em style="left:${x(agora)}%"></em>` : ""}${marcas.map(h=>`<span style="left:${x(h*60)}%">${h%24}h</span>`).join("")}</div>
    <details class="db" style="margin-top:10px"><summary class="li">${ic("clock")}<span class="c"><b>${prox ? `Próxima perto das ${hhmm(prox.min)}` : apNum(l.length,"saída vista","saídas vistas")}</b><span class="meta">${
      prox ? `Saiu em ${prox.dias} de ${apNum(prox.olhados,"dia","dias")}` : "Ver as horas"}</span></span><span class="ir">${ic("ir")}</span></summary>
      <div class="dn">${[["Costuma sair", l.filter(s=>s.habitual)], ["Visto poucas vezes", l.filter(s=>!s.habitual)]].map(([t,y])=>y.length ? `<div class="sec">${t}</div><div class="horas">${y.map(s=>`<span><b>${hhmm(s.min)}</b> <span class="meta">${s.dias} de ${s.olhados}</span></span>`).join("")}</div>` : "").join("")}</div></details>`;
}
function renderApTempos(faixas){
  const t = ap.d.tempo_total, com = faixas.filter(f=>t[f]), maior = Math.max(...com.map(f=>t[f][0]), 1);
  const agora = Math.floor(new Date(agoraSrv()*1000).getHours()/ap.d.faixa_h);
  document.getElementById("ap-tempos").innerHTML = com.map(f=>`<div class="ba${f===agora?" on":""}" title="${apNum(t[f][1],"medição","medições")} por trecho"><span class="meta">${apFaixa(f)}</span><i><u style="width:${Math.round(100*t[f][0]/maior)}%"></u></i><b>${apMin(t[f][0])}</b></div>`).join("")
    || (t[""] ? `<div class="meta">Em média ${apMin(t[""][0])}. Ainda há pouca medição para separar por horário.</div>` : '<div class="vazio">Ainda há pouca medição para somar a viagem inteira.</div>');
}
function renderApViagens(){
  const itens = ap.d.viagens.map(v=>{
    const l = [];
    if (v.de!=null) l.push(`Visto de ${esc(apNome(v.de))} até ${esc(apNome(v.ate))}.`);
    if (v.pulou.length) l.push(`<b style="color:var(--txt)">Não passou</b> em ${v.pulou.slice(0,4).map(n=>esc(apNome(n))).join("; ")}${v.pulou.length>4 ? ` e mais ${v.pulou.length-4}` : ""}.`);
    if (v.sem_leitura) l.push(`${apNum(v.sem_leitura,"parada","paradas")} sem leitura.`);
    return `<div class="item"><div class="nome">${maiuscula(quandoFoi(v.ini))} a ${fmtHora(v.fim)}</div><div class="meta">Veículo ${esc(v.veiculo)}. ${l.join(" ")}</div></div>`;
  });
  document.getElementById("ap-viagens").innerHTML = itens.slice(0,6).join("")
    + (itens.length > 6 ? `<details><summary class="bt sec larga">Ver mais ${itens.length-6}</summary>${itens.slice(6).join("")}</details>` : "")
    || '<div class="vazio">Nenhuma viagem gravada neste tipo de dia.</div>';
}
function renderApMapa(){
  const d = ap.d, el = document.getElementById("ap-mapa");
  if (!el || !el.offsetWidth) return;                       // aba escondida: não dá para medir
  if (!apMapa){
    // com um dedo a página rola; o mapa anda com dois dedos ou com o mouse
    apMapa = L.map(el, {dragging:!L.Browser.mobile, scrollWheelZoom:false, zoomSnap:.25});
    L.tileLayer(BASE + "api/tile/{z}/{x}/{y}.png", {maxZoom:19, attribution:"© OpenStreetMap"}).addTo(apMapa);
    apCamada = L.layerGroup().addTo(apMapa);
  }
  apMapa.invalidateSize();
  apCamada.clearLayers();
  const vistas = new Set();
  let pts = [], sit = null;
  const desenha = ()=>{
    if (pts.length > 1) L.polyline(pts, {color:AP_COR[sit], weight:5, opacity:.95, interactive:false,
      dashArray: sit==="nao_vai" ? "3 8" : null}).addTo(apCamada);
  };
  const todos = [];
  d.trechos.forEach(t=>{
    const s = t.faixas[ap.faixa]||"";
    vistas.add(s);
    if (s!==sit){ desenha(); pts = pts.slice(-1); sit = s; }
    pts.push(...t.pts); todos.push(...t.pts);
  });
  desenha();
  // cada desvio com a conta do horário escolhido; com uma viagem só, sem rótulo no mapa
  const desvios = d.caminhos.filter(x=>(x.faixas[ap.faixa]||{}).foi);
  desvios.forEach(x=>desenharDesvio(x, x.faixas[ap.faixa], apCamada, x.faixas[ap.faixa].foi > 1));
  desvios.forEach(x=>todos.push(...x.pts));
  const alem = ap.faixa==="" && d.alem_do_fim[0]
    ? `<div class="item"><div style="min-width:0"><div class="nome">Depois do ponto final</div><div class="meta">Seguiu adiante em ${d.alem_do_fim[0]} de ${apNum(d.alem_do_fim[1],"viagem","viagens")} que chegaram lá. Não conta como desvio.</div></div></div>` : "";
  document.getElementById("ap-desvios").innerHTML = desvios.length || alem
    ? `<div class="sec">Fora do traçado da cidade</div>` + desvios.map(x=>{
        const c = x.faixas[ap.faixa];
        return `<div class="item"><div style="min-width:0"><div class="nome">${c.pct}% das viagens, perto de ${esc(nomeCurto(x.perto))}</div>
          <div class="meta">${txtDesvio(x, c)}</div></div></div>`; }).join("") + alem : "";
  d.paradas.forEach((p,i)=>{
    const s = (p.faixas[ap.faixa]||{}).situacao||"", foco = i===ap.parada;
    L.circleMarker([p.lat,p.lon], {radius:foco?9:4, color:foco?"#12151a":AP_COR[s], weight:foco?3:2, fillColor:"#fff", fillOpacity:1})
      .bindTooltip(`${esc(p.nome)}: ${AP_TXT[s]}`).addTo(apCamada);
  });
  const chave = ap.id + "|" + ap.parada;
  if (apMapa._chave !== chave){                      // mudar o horário não mexe no enquadramento
    if (ap.parada!=null) apMapa.setView([d.paradas[ap.parada].lat, d.paradas[ap.parada].lon], 15);
    else if (todos.length) apMapa.fitBounds(todos, {padding:[18,18]});
    apMapa._chave = chave;
  }
  const risco = (cor, txt) => `<span><i style="width:18px;height:4px;border-radius:2px;background:${cor}"></i>${txt}</span>`;
  document.getElementById("ap-leg-mapa").innerHTML = ["vai","as_vezes","nao_vai","aprendendo",""].filter(s=>vistas.has(s))
    .map(s=>risco(AP_COR[s], AP_TXT[s])).join("") + (desvios.length ? risco(COR_DESVIO, "caminho real, fora do traçado") : "");
}
/* mesmas perguntas da notificação: no iPhone os botões dela ficam escondidos */
async function responder(chave, acao){
  if (respondendo[chave]) return;
  respondendo[chave] = acao; renderPontos();
  try { await api("/api/responder/"+encodeURIComponent(chave), {acao}); await carregarMapa(); }
  catch(e){}
  delete respondendo[chave]; if (aquiD && aquiD.pergunta && aquiD.pergunta.voltar===chave) aquiD.pergunta = null; renderPontos();
}
async function pararViagem(chave){
  try { await api("/api/parar/"+encodeURIComponent(chave), {}); } catch(e){}
  carregarMapa();
}
let logD = [], logFiltro = "tudo";
const LOG_ERRO = /falha|falhou|falharam|erro|não consegui|inválid|não respond|sem serviço|⚠/i, LOG_AVISO = /sugerida|SIMULAÇÃO|notifica|aviso|embarcou|chegou a|Viagem iniciada|confirmou/i;
const LOG_TIPOS = [["tudo","Tudo",()=>true], ["avisos","Avisos",x=>LOG_AVISO.test(x.msg) && !LOG_ERRO.test(x.msg)], ["erros","Erros",x=>LOG_ERRO.test(x.msg)]];
const logVisivel = () => logD.filter(LOG_TIPOS.find(x=>x[0]===logFiltro)[2]);
function renderLog(d){
  if (d) logD = d.log||[];
  const l = logVisivel(), erros = logD.filter(LOG_TIPOS[2][2]).length;
  porHtml(document.getElementById("log-filtro"), LOG_TIPOS.map(([k,t])=>`<button type="button" class="${k===logFiltro?"on":""}" aria-pressed="${k===logFiltro}" onclick="logFiltro='${k}';renderLog()">${t}${k==="erros" && erros ? ` (${erros})` : ""}</button>`).join(""));
  porHtml(document.getElementById("log"), l.length ? l.map(x=>`<div class="log-l"><span class="meta">${esc(String(x.hora).slice(0,5))}</span><span${LOG_ERRO.test(x.msg) ? ' class="ruim"' : ""}>${esc(maiuscula(x.msg))}</span></div>`).join("")
    : `<div class="vazio">${logFiltro==="erros" ? "Nenhum erro recente." : logFiltro==="avisos" ? "Nenhum aviso recente." : "Nada registrado ainda."}</div>`);
}
function copiarLogs(){
  const txt = logVisivel().map(x=>`${x.hora} ${x.msg}`).join("\n");
  if (!txt) return msg("log-msg", "Sem logs para copiar.", false);
  const pronto = ()=>msg("log-msg", "Copiado.");
  if (navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(txt).then(pronto).catch(()=>fallbackCopia(txt));
  } else fallbackCopia(txt);
}
function fallbackCopia(txt){
  const ta = document.createElement("textarea");
  ta.value = txt; ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.focus(); ta.select();
  try { document.execCommand("copy"); msg("log-msg", "Copiado."); }
  catch(e){ msg("log-msg", "Não deu para copiar automaticamente.", false); }
  document.body.removeChild(ta);
}


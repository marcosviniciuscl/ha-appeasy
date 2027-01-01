/* O painel roda dentro do ingress do HA (/api/hassio_ingress/<token>/),
   então TODO caminho daqui para baixo precisa ser relativo. */
const BASE = location.pathname.replace(/\/$/, "") + "/";
const PAINEL = "__PAINEL__";
/* na simulação a mesma tela conversa com a cópia do app (simulador.py), e nunca com o app de verdade */
const SIM = new URLSearchParams(location.search).get("sim") === "1";
const RAIZ = BASE + (SIM ? "sim/" : "");
let est = {ajustes:{},pessoas:[],mapa:{},linhas:[],ha:{}};
let mapa, camadaOnibus, camadaOutros, camadaPessoas, rotaSelLayer, casaLayer, destaqueLayer, destinoPickLayer;
let mkOnibus = {};
let busesDestaque = new Set();
let onibusSel = null, rotaAjustada = false;
let marcandoDestino = false, destinosPick = [];
let editandoPessoa = null;
let paradasSelList = [], paradasSelLinha = "";
let rotaSelMarkers = [], focoParadaMk = null;
let pontosLayer, pontosD = null, pontoSel = null, pontoD = null;   // lista, ponto aberto e o que vem nele
let parAberto = null;       // o par de paradas que a pessoa abriu no mapa: aparecem separadas
let pontosCentro = null, pontosMin = false, pontosSeq = 0, pontosVez = 0;
let pontosPessoa = "", pontosErro = false, pontosTodos = false, pontosOutros = [];
let paradasLayer, areaD = [], areaChave = null, areaTimer = null, mapaMexido = false;
let rotaPassos = null, rotaLayer, rotaDest = null, rotaD = null, rotaSel = null, rotaSair = null, rotaSeq = 0, rotaErro = false;
let marcandoRota = false;

/* ------------------------------------------------ menu do Home Assistant */
/* O painel do HA escuta mensagens do iframe (ha-panel-app.ts). Ao assinar, ele responde com "properties":
   é a prova de que estamos dentro dele, e só então o botão aparece. kioskMode esconde o menu lateral e a
   barra do topo; ao sair do App o próprio HA os traz de volta. A escolha é de cada aparelho; o padrão é esconder.
   O app do HA no iPhone manda "kiosk_mode/set" desligado a cada reconexão (updateFrontendKioskMode), e a barra
   volta. Quando ela volta, a altura (ou a largura) do iframe muda: por isso o pedido se repete no "resize".
   Repetir é seguro: com o quiosque já ligado, o HA não faz nada. */
const menuHA = {
  tem:false, estreito:false, some:true, guia:false,
  diz(tipo, d={}){ if (window.parent !== window) window.parent.postMessage({type:"home-assistant/"+tipo, ...d}, location.origin); },
  assina(){ this.diz("subscribe-properties", this.some && !this.guia ? {kioskMode:true} : {}); },
  comeca(){ try { this.some = localStorage.getItem("bt_menu_ha2") !== "1"; } catch(e){} this.assina(); },
  repete(){ if (this.tem && this.some && !this.guia) this.assina(); },
  aplica(){ if (!this.some || this.guia) this.diz("unsubscribe-properties"); this.assina(); },   // só a saída tira do quiosque
  /* o primeiro uso cobre o botão: o menu fica à mostra até ele acabar */
  noGuia(v){ if (v !== this.guia){ this.guia = v; this.aplica(); } },
  ouve(e){
    const d = e.data;
    if (window.parent === window || e.source !== window.parent || !d || d.type !== "home-assistant/properties") return;
    this.tem = true; this.estreito = !!d.narrow; this.desenha();
  },
  muda(some){
    this.some = some;
    try { localStorage.setItem("bt_menu_ha2", some ? "0" : "1"); } catch(e){}
    this.aplica(); this.desenha();
  },
  /* no celular, com a barra escondida, o toque só abre o menu por cima: a barra volta pela chave em Mais */
  toca(){ if (this.some && this.estreito) this.diz("toggle-menu"); else this.muda(!this.some); },
  desenha(){
    const b = document.getElementById("hdr-menu"), n = this.some ? "Mostrar o menu do Home Assistant" : "Esconder o menu do Home Assistant";
    b.hidden = !this.tem; b.title = n; b.setAttribute("aria-label", n);
    b.querySelector("use").setAttribute("href", this.some ? "#ic-menu" : "#ic-recolhe");
    if (document.body.dataset.aba === "mais") renderMais();
  }};
window.addEventListener("message", e=>menuHA.ouve(e)); menuHA.comeca();
window.addEventListener("resize", ()=>menuHA.repete());

/* ------------------------------------------------ navegação */
/* 4 abas. Cada uma tem uma tela de lista; as outras telas são detalhes dela.
   No celular aparece uma por vez; no computador, a lista e o detalhe lado a lado. */
const LISTA_DE = {trajeto:"trajetos", aprendizado:"onibus", ajustes:"mais", pessoas:"mais", rotinas:"mais", historico:"mais",
                  modelos:"mais", rede:"mais", compartilhar:"mais", marcador:"mais", cidade:"mais", atividade:"mais", simular:"mais"};
const DETALHE_DE = {trajetos:"trajeto", onibus:"aprendizado", mais:"ajustes"};
const ABA_DE = {mapa:"agora", trajetos:"trajetos", onibus:"linhas", mais:"mais"};
const AO_ABRIR = {mais:()=>carregarMais(), marcador:()=>renderMarcador(), pessoas:()=>renderPessoas(), trajetos:()=>preverTrajeto(), trajeto:()=>desenharTrajeto(), onibus:()=>carregarOnibus(), aprendizado:()=>carregarAprendizado(), modelos:()=>carregarModelos(), rede:()=>RedeTela.abrir(),
                  historico:()=>carregarDiario(), rotinas:()=>carregarRotinas(), cidade:()=>carregarConsultas(), simular:()=>carregarSimular(), compartilhar:()=>carregarCompartilhar()};
const EH_CELULAR = () => window.matchMedia("(max-width: 899px)").matches;
/* no computador largo, o mapa fica ao lado da tela de trajetos */
const MAPA_AO_LADO = () => window.matchMedia("(min-width: 1181px)").matches;
function trocarAba(t){
  const lista = LISTA_DE[t]||t, par = t===lista ? DETALHE_DE[lista] : lista;
  if (t !== document.body.dataset.tab) window.scrollTo(0, 0);
  const antes = document.body.dataset.aba;
  document.body.dataset.tab = t;
  document.body.dataset.aba = ABA_DE[lista];
  document.querySelectorAll(".tab-btn").forEach(x=>{
    x.classList.toggle("on", x.dataset.t===lista);
    if (x.dataset.t===lista) x.setAttribute("aria-current", "page"); else x.removeAttribute("aria-current");
  });
  document.querySelectorAll("main section").forEach(x=>{
    x.classList.toggle("on", x.id==="s-"+t);
    x.classList.toggle("junto", x.id==="s-"+par);
  });
  document.getElementById("s-mapa").classList.toggle("on", t==="mapa");
  if (t!=="mapa"){
    fecharBusca();
    if ((marcandoDestino && !(lista==="trajetos" && MAPA_AO_LADO())) || marcandoRota) cancelarModoMapa();
  }
  setTimeout(()=>mapa && mapa.invalidateSize(), 80);
  renderMais(); renderTrajetos();
  if (antes !== document.body.dataset.aba && mapaD){ tjVisto = viagemVista = ""; setTimeout(()=>{ desenharMapa(); enquadrarViagem(); }, 90); }
  [t, EH_CELULAR() ? "" : par].forEach(x=>AO_ABRIR[x] && AO_ABRIR[x]());
}
document.querySelectorAll(".tab-btn").forEach(b=>{ b.onclick = ()=>trocarAba(b.dataset.t); });
const ic = (n, cls="ic") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><use href="#ic-${n}"/></svg>`;
/* só troca o que mudou: não perde a rolagem nem o toque no meio de uma atualização */
/* Apertar e segurar, no lugar do "tem certeza?", em tudo o que apaga ou encerra. No HTML:
   class="bt seg" data-seg="ação" data-aviso="o que acontece". Enquanto o dedo está no botão a tela
   não é refeita (porHtml); soltar antes ou sair do botão desiste */
const SEGURAR_MS = 2000;
const ACOES_SEG = {desci:b=>responder(b.dataset.k, "DESCI"), pararViagem:b=>pararViagem(b.dataset.k), apagarTrajeto:()=>apagarTrajeto(),
  apagarPessoa:()=>apagarPessoa(), largarLinha:b=>largarLinha(b.dataset.k), removerImportado:b=>removerImportado(b)};
let segurando = null, fimDica = null;
const textoSeg = (b, txt) => b.querySelectorAll(b.matches(".li") ? "b" : "span").forEach(s=>{ s.textContent = txt; });
function segurar(b, id){
  if (segurando || b.disabled) return;
  if (fimDica) fimDica();
  if (!b.dataset.txt && b.matches(".li")){             // linha de lista: enche por trás do texto
    b.dataset.txt = b.querySelector("b").textContent;
    b.insertAdjacentHTML("afterbegin", '<i aria-hidden="true"></i>');
  } else if (!b.dataset.txt){
    b.dataset.txt = b.textContent;
    b.innerHTML = `<span>${esc(b.dataset.txt)}</span><i aria-hidden="true"><span>${esc(b.dataset.txt)}</span></i>`;
  }
  if (id != null) try { b.setPointerCapture(id); } catch(_){}
  const enche = b.querySelector("i").animate([{clipPath:"inset(0 100% 0 0)"}, {clipPath:"inset(0 0 0 0)"}], {duration:SEGURAR_MS, fill:"forwards"});
  const aviso = b.dataset.aviso ? document.createElement("p") : null;
  if (aviso){ aviso.className = "seg-av"; aviso.setAttribute("role", "status"); aviso.textContent = b.dataset.aviso; document.body.append(aviso);
    // flutua acima do dedo, sem empurrar o botão que está sendo apertado
    const r = b.getBoundingClientRect(), w = aviso.offsetWidth;
    aviso.style.left = Math.max(10, Math.min(innerWidth-w-10, r.left+(r.width-w)/2))+"px";
    aviso.style.top = Math.max(10, r.top-aviso.offsetHeight-10)+"px"; }
  segurando = {b, enche, aviso};
  b.classList.add("on"); textoSeg(b, "Segure…");
  enche.onfinish = ()=>{
    if (!segurando || segurando.enche !== enche) return;
    segurando = null;
    b.classList.remove("on"); textoSeg(b, b.dataset.txt);
    if (aviso) aviso.remove();
    enche.cancel();
    if (navigator.vibrate) navigator.vibrate(30);
    ACOES_SEG[b.dataset.seg](b);
  };
}
function soltar(){
  if (!segurando) return;
  const {b, enche, aviso} = segurando;
  segurando = null;
  enche.onfinish = null;
  enche.playbackRate = -5;                   // esvazia rápido, de onde parou
  b.classList.remove("on"); b.classList.add("dica"); textoSeg(b, "Segure por 2 s");
  const t = setTimeout(()=>fimDica && fimDica(), 1800);
  fimDica = ()=>{ fimDica = null; clearTimeout(t); enche.cancel(); b.classList.remove("dica"); textoSeg(b, b.dataset.txt); if (aviso) aviso.remove(); };
}
const botaoSeg = e => e.target.closest && e.target.closest(".seg");
document.addEventListener("pointerdown", e=>{ const b = botaoSeg(e); if (b && !e.button) segurar(b, e.pointerId); });
document.addEventListener("pointermove", e=>{
  if (!segurando) return;
  const r = segurando.b.getBoundingClientRect(), f = 24;
  if (e.clientX < r.left-f || e.clientX > r.right+f || e.clientY < r.top-f || e.clientY > r.bottom+f) soltar();
});
["pointerup","pointercancel","keyup","focusout"].forEach(n=>document.addEventListener(n, soltar));
window.addEventListener("blur", soltar);
document.addEventListener("keydown", e=>{ const b = botaoSeg(e); if (b && (e.key===" " || e.key==="Enter")){ e.preventDefault(); if (!e.repeat) segurar(b); } });
document.addEventListener("contextmenu", e=>{ if (botaoSeg(e)) e.preventDefault(); });
function porHtml(el, h){ if (el && el._h !== h && !(segurando && el.contains(segurando.b))){ el._h = h; el.innerHTML = h; } }
/* resumo de cada tela em "Mais". São leituras do próprio app, nada vai à cidade; valem 5 min */
let maisD = {}, maisEm = 0;
async function carregarMais(){
  if (Date.now()-maisEm < 3e5) return;
  maisEm = Date.now();
  const le = (u, f) => api(u, null, true).then(d=>{ f(d); renderMais(); }).catch(()=>{ maisEm = 0; });
  le("/api/diario", d=>{ const n = (d.resumo||[]).reduce((t,x)=>t+x.viagens, 0); maisD.historico = n ? apNum(n,"viagem","viagens")+" nos últimos 7 dias" : "Nenhuma viagem nos últimos 7 dias"; });
  le("/api/modelos", d=>{ const f = (d.falta||[]).find(x=>x.nome==="dias") || (d.falta||[])[0];
    maisD.previsao = d.fase==="juntando" ? "Juntando dados"+(f ? `, ${Math.min(f.tem,f.alvo)} de ${f.alvo} ${f.nome}` : "") : d.fase==="teste" ? "Modelos em teste" : "Modelo em uso";
    const r = d.linhas.filter(x=>x.uso==="rede").length;
    maisD.rede = d.treinando ? "Treinando agora" : d.fase==="juntando" ? "Ainda sem treino" : r ? "Em uso em "+apNum(r,"linha","linhas") : "Em teste"; });
  le("/api/consultas", d=>{ const h = (d.dias||[]).find(x=>x.dia===d.hoje); maisD.consultas = h ? `, ${h.total.toLocaleString("pt-BR")} consultas hoje` : ""; });
}
function renderMais(){
  const a = est.ajustes||{}, n = x => +x||0;
  const atual = document.body.dataset.tab === "mais" ? DETALHE_DE.mais : document.body.dataset.tab;
  const li = (icone, nome, sub, t) => `<button type="button" class="li${t===atual?" sel":""}" onclick="trocarAba('${t}')">${ic(icone)}
    <span class="c"><b>${nome}</b><span class="meta">${sub}</span></span><span class="ir">${ic("ir")}</span></button>`;
  const nomes = (est.pessoas||[]).map(p=>esc(p.nome));
  porHtml(document.getElementById("mais-lista"), `<div class="gr">
      ${li("bell", "Avisos", `${n(a.avisar_saida_min)} min antes de sair, ${n(a.aviso_descer_min)} antes de descer`, "ajustes")}
      ${li("account", "Pessoas", nomes.length ? nomes.slice(0,-1).join(", ")+(nomes.length>1?" e ":"")+nomes.slice(-1) : "Ninguém cadastrado", "pessoas")}</div>
    <div class="sec">Seus dados</div><div class="gr">
      ${li("learn", "Rotinas", resumoRotinas(), "rotinas")}
      ${li("clock", "Histórico", maisD.historico||"Viagens e o que o app acertou", "historico")}
      ${li("gra", "Previsão", maisD.previsao||"Conta atual, árvores e rede neural", "modelos")}
      ${li("gra", "Rede neural", maisD.rede||"Como ela decide e aprende", "rede")}
      ${li("env", "Compartilhar aprendizado", "Exportar ou importar", "compartilhar")}</div>
    <div class="sec">O app</div><div class="gr">
      ${li("map", "Desenhos no mapa", "Ônibus, pessoas e pontos", "marcador")}
      ${li("cid", "Cidade e consultas", esc(((est.cidade||{}).nome||"Escolher a cidade").replace(/ \([A-Z]{2}\)$/, ""))+(maisD.consultas||""), "cidade")}
      ${menuHA.tem ? `<div class="li">${ic("menu")}<span class="c"><b>Esconder o menu do HA</b><span class="meta">Só neste aparelho</span></span><button type="button" class="sw" role="switch" aria-checked="${menuHA.some}" aria-label="Esconder o menu do Home Assistant" onclick="menuHA.muda(!menuHA.some)"></button></div>` : ""}
      ${li("log", "Atividade", (e=>e ? apNum(e,"erro recente","erros recentes") : "Nenhum erro recente")(logD.filter(x=>LOG_ERRO.test(x.msg)).length), "atividade")}
      <button type="button" class="li" onclick="iniAbrir('rever')">${ic("flag")}<span class="c"><b>Rever o começo</b><span class="meta">Casa, celular, trajeto e como o app funciona</span></span><span class="ir">${ic("ir")}</span></button>
      ${SIM ? "" : `<div class="li">${ic("cog")}<span class="c"><b>Modo desenvolvedor</b><span class="meta">Ferramentas para achar erros</span></span><button type="button" class="sw" role="switch" aria-checked="${!!a.modo_dev}" aria-label="Modo desenvolvedor" onclick="smLigar(${!a.modo_dev})"></button></div>
      ${a.modo_dev ? li("toca", "Simular viagem", "Com um ônibus que já passou", "simular") : ""}`}</div>`);
}
/* escolher a viagem a simular */
let smD = null, smV = null, smSel = {pessoa:"", modo:"pega"}, smErro = "", smEtapa = "", smSeq = 0;
const SM_MODOS = [["pega","Pega"], ["perde","Perde"], ["real","GPS real"]];
function smLigar(v){ ajMudar("modo_dev", v); if (!v && document.body.dataset.tab === "simular") trocarAba("mais"); }
async function carregarSimular(dia="", linha=""){
  if (!(est.ajustes||{}).modo_dev || SIM) return;
  if (ajPend.modo_dev || ajEnviando){ setTimeout(()=>carregarSimular(dia, linha), 300); return; }      // a chave ainda está sendo salva
  const seq = ++smSeq;
  if (!smD){ smErro = ""; renderSimular(); }
  let d; try { d = await api("/api/simular?"+new URLSearchParams({dia, linha})); } catch(e){ d = {}; }
  if (seq !== smSeq) return;
  if (d.ok){ smD = d; smErro = ""; if (smV && !d.viagens.some(v=>v.id===smV.id)) smV = null; }
  else smErro = d.erro || "O app não respondeu. Tente de novo.";
  renderSimular();
}
async function smAbrir(id){
  const seq = ++smSeq; smV = {id}; smErro = ""; renderSimular();
  let d; try { d = await api("/api/simular/viagem?"+new URLSearchParams({id})); } catch(e){ d = {}; }
  if (seq !== smSeq) return;
  if (!d.ok || d.paradas.length < 2){ smV = null; smErro = d.erro || "Não sei a hora em que ele passou nas paradas desta viagem."; }
  else { smV = d; smPadrao(); }
  renderSimular();
}
/* começa pelo trajeto que a pessoa já tem: desce no destino dele e sobe na parada mais perto da casa */
function smPadrao(){
  const ps = smV.paradas, n = ps.length, perto = (o, lista) => lista.reduce((m, p)=>{ const d = distM([o.lat,o.lon],[p.lat,p.lon]); return !m || d < m.d ? {p, d} : m; }, null);
  smSel.pessoa = smSel.pessoa || ((mapaD||{}).eu||{}).id || ((est.pessoas||[])[0]||{}).id || "";
  const alvo = (est.trajetos||[]).filter(t=>t.pessoa===smSel.pessoa && (t.destino||{}).lat).map(t=>perto(t.destino, ps)).filter(x=>x.d < 400 && x.p !== ps[0]).sort((a,b)=>a.d-b.d)[0];
  const desce = alvo ? alvo.p : ps[n-1], antes = ps.slice(0, ps.indexOf(desce)), casa = (mapaD||{}).casa;
  const c = casa && perto(casa, antes);
  smSel.desce = desce.i; smSel.sobe = (c && c.d < 1500 ? c.p : antes[Math.floor(antes.length/3)]).i;
}
function smMuda(k, v){
  smSel[k] = k==="sobe" || k==="desce" ? +v : v;
  if (k==="sobe" && smSel.desce <= smSel.sobe) smSel.desce = smV.paradas[smV.paradas.length-1].i;
  smErro = ""; renderSimular();
}
function renderSimular(){
  const el = document.getElementById("sm-corpo"), erro = smErro ? `<div class="no vm" role="alert">${ic("ale")}<span>${esc(smErro)}</span></div>` : "";
  if (!smD){ porHtml(el, smErro ? erro+'<button class="bt sec larga" type="button" style="margin-top:12px" onclick="carregarSimular()">Tentar de novo</button>' : ESQUELETO); return; }
  const dia = d => { const [a,m,x] = d.split("-").map(Number), h = new Date(); h.setHours(12,0,0,0); const n = Math.round((h - new Date(a, m-1, x, 12))/864e5);
    return n===0 ? "Hoje" : n===1 ? "Ontem" : `${["dom","seg","ter","qua","qui","sex","sáb"][new Date(a, m-1, x).getDay()]}, ${x}/${m}`; };
  const chip = (on, txt, f) => `<button type="button" class="chip${on?" on":""}" aria-pressed="${on}" onclick="${f}">${txt}</button>`;
  const vs = smD.viagens.map(v=>{ const on = smV && smV.id===v.id;
    return `<button type="button" class="li${on?" on":""}" aria-pressed="${!!on}" onclick="smAbrir('${esc(v.id)}')">${ic("bus")}<span class="c"><b>${esc(v.linha)} às ${fmtHora(v.ini)}</b><span class="meta">Para ${esc(nomeBonito(v.para))}</span><span class="meta">Ônibus ${esc(v.veiculo)}, até ${fmtHora(v.fim)}${v.sem_sinal_m > 500 ? `, ${fmtDist(v.sem_sinal_m)} sem sinal` : ""}</span></span></button>`; });
  const cab = `<div class="chips" style="margin-top:14px">${smD.dias.map(d=>chip(d===smD.dia, dia(d), `carregarSimular('${d}','${esc(smD.linha)}')`)).join("")}</div>
    ${smD.linhas.length > 1 ? `<div class="chips" style="margin-top:8px">${chip(!smD.linha, "Todas", `carregarSimular('${smD.dia}')`)}${smD.linhas.map(l=>chip(l.id===smD.linha, esc(l.linha), `carregarSimular('${smD.dia}','${esc(l.id)}')`)).join("")}</div>` : ""}`;
  if (!vs.length){ porHtml(el, cab+erro+'<div class="vazio">Nenhuma viagem guardada ainda. Elas aparecem aqui quando o ônibus termina a viagem.</div>'); return; }
  let escolha = "";
  if (smV && !smV.paradas) escolha = ESQUELETO;
  else if (smV){
    const real = smSel.modo==="real", op = (ps, k) => ps.map(p=>`<option value="${p.i}" data-t="${esc(nomeBonito(p.nome))}" data-sub="${fmtHora(p.ts)}"${p.i===smSel[k]?" selected":""}>${esc(nomeBonito(p.nome))}, ${fmtHora(p.ts)}</option>`).join("");
    const sobe = smV.paradas.find(p=>p.i===smSel.sobe), sel = (k, rotulo, ops) => `<label class="f" for="sm-${k}">${rotulo}</label><select id="sm-${k}" onchange="smMuda('${k}',this.value)">${ops}</select>`;
    escolha = `<div class="card">${sel("pessoa", "Quem viaja", (est.pessoas||[]).map(p=>`<option value="${esc(p.id)}"${p.id===smSel.pessoa?" selected":""}>${esc(p.nome)}</option>`).join(""))}
      <div class="sg" role="group" aria-label="O que acontece" style="margin-top:14px">${SM_MODOS.map(([k,t])=>`<button type="button" class="${k===smSel.modo?"on":""}" aria-pressed="${k===smSel.modo}" onclick="smMuda('modo','${k}')">${t}</button>`).join("")}</div>
      ${real ? '<p class="hint">O celular repete as posições que mandou naquele dia, com os trajetos cadastrados.</p>'
        : sel("sobe", smSel.modo==="perde" ? "Ponto em que perde" : "Sobe em", op(smV.paradas.slice(0,-1), "sobe"))+sel("desce", smSel.modo==="perde" ? "Destino" : "Desce em", op(smV.paradas.filter(p=>p.i > smSel.sobe), "desce"))
          +`<p class="hint">Começa às ${fmtHora(sobe.ts - smV.antes_min*60)}, ${smV.antes_min} min antes de passar no ponto.</p>`}
      ${erro}<button class="bt ini" type="button"${smEtapa?" disabled":""} onclick="smComecar()">${smEtapa ? esc(smEtapa)+"…" : "Começar a simulação"}</button></div>`;
  }
  porHtml(el, `${cab}<div class="duas" style="margin-top:14px"><div class="gr">${vs.join("")}</div><div id="sm-escolha">${escolha||erro||'<div class="vazio">Toque numa viagem.</div>'}</div></div>`);
  el.querySelectorAll("select").forEach(aprimorarSelect);
  if (smV && smV.paradas && smV.id !== smV.visto && EH_CELULAR()){ smV.visto = smV.id; document.getElementById("sm-escolha").scrollIntoView({block:"nearest", behavior:"smooth"}); }
}
async function smComecar(){
  smErro = ""; smEtapa = "Preparando"; renderSimular();
  try {
    let r = await api("/api/simular", {id:smV.id, pessoa:smSel.pessoa, sobe:smSel.sobe, desce:smSel.desce, modo:smSel.modo});
    if (!r.ok) throw r.erro;
    for (;;){
      await new Promise(f=>setTimeout(f, 400));
      r = await api("/api/simular/andamento", null, true);
      if (!r.etapa) break;
      smEtapa = r.etapa; renderSimular();
    }
    if (!r.rodando) throw r.erro || "A simulação não abriu. Tente de novo.";
    location.href = location.pathname + "?sim=1"; return;
  } catch(e){ smErro = typeof e === "string" ? e : "O app não respondeu. Tente de novo."; }
  smEtapa = ""; renderSimular();
}
/* dentro da simulação: a faixa, o relógio e os avisos que iriam para o celular */
let simD = null, simEm = 0, simTodos = false, simFim = false;
const simAgora = () => simD.agora + (simD.pausado || simD.acabou ? 0 : (Date.now()-simEm)/1000*simD.vel);
async function simVez(){
  let d; try { d = await api("/api/sim", null, true); } catch(e){ return; }
  if (d.sem_simulacao){ simFim = true; simDesenha(); return; }
  if (d.ok){ simD = d; simEm = Date.now(); simDesenha(); }
}
async function simMuda(o){
  const d = await api("/api/sim", o, true).catch(()=>({}));
  if (d.ok){ simD = d; simEm = Date.now(); simDesenha(); }
}
const simVel = () => { const v = simD.velocidades; simMuda({vel:v[(v.indexOf(simD.vel)+1)%v.length]}); };
async function simSair(){ await api("/api/simular/parar", {}).catch(()=>{}); location.replace(location.pathname); }
function simDesenha(){
  const f = document.getElementById("sim-faixa"), av = document.getElementById("sim-av"), sair = `<button type="button" title="Sair da simulação" aria-label="Sair da simulação" onclick="simSair()">${ic("close")}</button>`;
  if (simFim || !simD){ porHtml(f, `<b>SIMULAÇÃO</b><span class="h">${simFim ? "Terminou" : "Abrindo…"}</span>${sair}`); return; }
  const q = new Date(simAgora()*1000), dia = q.toLocaleDateString("pt-BR",{day:"2-digit",month:"2-digit"});
  porHtml(f, `<b>SIMULAÇÃO</b><span class="h">${dia}, ${simD.acabou ? "fim às " : ""}${fmtHora(simAgora())}</span>${simD.acabou ? "" : `<button type="button" title="${simD.pausado?"Continuar":"Pausar"}" aria-label="${simD.pausado?"Continuar":"Pausar"}" onclick="simMuda({pausado:${!simD.pausado}})">${ic(simD.pausado?"toca":"pausa")}</button><button type="button" title="Velocidade" aria-label="Velocidade: ${simD.vel} vezes. Toque para mudar" onclick="simVel()">${simD.vel}x</button>`}${sair}`);
  const a = simD.avisos, u = a[a.length-1], linha = x => `<span class="meta">${fmtHora(x.ts)}, para ${esc(x.quem)}${x.som ? ", com som" : ", sem som"}</span>${esc(x.texto)}`;
  av.hidden = !u;
  if (u) porHtml(av, simTodos ? `<span class="meta">${apNum(a.length,"aviso iria","avisos iriam")} para o celular. Toque para fechar.</span>${a.slice().reverse().map(x=>`<p>${linha(x)}</p>`).join("")}`
    : `<span class="meta">Iria para o celular de ${esc(u.quem)} às ${fmtHora(u.ts)}${u.som ? ", com som" : ", sem som"}</span>${esc(u.texto)}${a.length > 1 ? `<span class="meta" style="margin-top:4px">Ver todos (${a.length})</span>` : ""}`);
}
if (SIM) document.body.classList.add("sim");

function msg(id, texto, ok=true){
  const el = document.getElementById(id);
  el.className = "aviso " + (ok?"ok":"erro");
  el.textContent = texto;
  setTimeout(()=>{ el.className = "aviso"; }, 5000);
}
/* ------------------------------------------------ loading global */
let _pendentes = 0, _tilesCarregando = 0;
function atualizarLoading(){
  const on = _pendentes > 0 || _tilesCarregando > 0;
  const bar = document.getElementById("loading");
  if (bar) bar.classList.toggle("on", on);
}
function reqInicio(){ _pendentes++; atualizarLoading(); }
function reqFim(){ _pendentes = Math.max(0, _pendentes - 1); atualizarLoading(); }

async function api(url, dados, quieto){
  // proxies na frente do HA podem trocar o no-store por cache de 1 h: o número na
  // URL faz toda leitura chegar ao app
  let alvo = (/^\/api\/simular/.test(url) ? BASE : RAIZ) + String(url).replace(/^\//, "");
  if (!dados) alvo += (alvo.includes("?") ? "&" : "?") + "_=" + Date.now();
  if (!quieto) reqInicio();
  try {
    const r = await fetch(alvo, dados ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(dados)} : {cache:"no-store"});
    return await r.json();
  } finally {
    if (!quieto) reqFim();
  }
}
const esc = s => (s==null?"":String(s)).replace(/[&<>"]/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const fmtDist = m => m==null ? "?" : (m>=1000 ? (m/1000).toFixed(1).replace(".0","").replace(".",",")+" km" : Math.round(m)+" m");
const fmtIdade = s => s==null ? "?" : (s<90 ? Math.round(s)+" s" : (s<5400 ? Math.round(s/60)+" min" : (s/3600).toFixed(1).replace(".0","").replace(".",",")+" h"));
/* distância em metros entre [lat,lon] e [lat,lon] (haversine) */
function distM(a, b){
  const R=6371000, r=Math.PI/180;
  const dLat=(b[0]-a[0])*r, dLon=(b[1]-a[1])*r;
  const h=Math.sin(dLat/2)**2 + Math.cos(a[0]*r)*Math.cos(b[0]*r)*Math.sin(dLon/2)**2;
  return 2*R*Math.asin(Math.min(1, Math.sqrt(h)));
}
const fmtHora = ts => ts ? new Date(ts*1000).toLocaleTimeString("pt-BR",{hour:"2-digit",minute:"2-digit"}) : "—";

/* ------------------------------------------------ estado geral */
async function carregarEstado(){
  est = await api("/api/estado");
  renderPessoas(); renderAjustes(); preencherSelects();
  renderCidade(); renderTrajetos();
  renderTopo(); renderMais(); renderLinhas(); renderPontos();
  renderMarcador(); refazerMarcas();
}

function preencherSelects(){
  // listas pesquisáveis (datalist). O valor é o que o app usa no submit.
  document.getElementById("dl-linhas").innerHTML = (est.linhas||[]).map(l=>
    `<option value="${esc(l.sigla)}">${esc(l.sigla)} · ${esc(l.nome)}</option>`).join("");
  const nots = (est.ha&&est.ha.notificacoes)||[];
  document.getElementById("dl-notify").innerHTML = nots.map(n=>
    `<option value="notify.${esc(n.servico)}">${esc(n.nome)}</option>`).join("");
  const ras = (est.ha&&est.ha.rastreadores)||[];
  document.getElementById("dl-entidades").innerHTML = [
    ...ras.filter(r=>r.tem_gps).map(r=>`<option value="${esc(r.entity_id)}">${esc(r.nome)}</option>`)
  ].join("");
}
let destinosLinha = [];
async function carregarDestinos(){
  const dl = document.getElementById("dl-destinos"), linhas = [...tj.linhas], pedido = linhas.join();
  destinosLinha = [];
  dl.innerHTML = "";
  if (!linhas.length) return;
  try {
    const r = await api("/api/paradas?"+linhas.map(s=>"linha="+encodeURIComponent(s)).join("&"));
    if (r && r.ok && pedido === [...tj.linhas].join()){       // a pessoa pode ter mudado as linhas no meio
      destinosLinha = r.paradas||[];
      dl.innerHTML = destinosLinha.map(p=>`<option value="${esc(p.nome)}">${esc(nomeBonito(p.nome))}</option>`).join("");
    }
  } catch(e){}
}
function tirarLinhaTrajeto(s){ tj.linhas.delete(s); mudouTrajeto(); carregarDestinos(); }
function adicionarLinhaTrajeto(){
  const inp = document.getElementById("tr-linha"), v = inp.value.trim();
  if (!v) return;
  tj.linhas.add(v);
  inp.value = "";
  mudouTrajeto();
  carregarDestinos();
}

/* ------------------------------------------------ cidade */
function renderCidade(){
  const sel = document.getElementById("cid-sel");
  if (!sel) return;
  const cidades = est.cidades || {};
  const atual = (est.cidade && est.cidade.chave) || "";
  sel.innerHTML = Object.keys(cidades).map(k=>
      `<option value="${esc(k)}"${k===atual?" selected":""}>${esc(cidades[k])}</option>`).join("")
    + `<option value="custom"${atual==="custom"?" selected":""}>Outra cidade…</option>`;
  const c = est.cidade || {}, n = (est.linhas||[]).length;
  document.getElementById("cid-nome").textContent = c.nome || "Escolher a cidade";
  document.getElementById("cid-sub").textContent = n ? `${n} linhas, toque para trocar` : "Toque para trocar";
  mudouCidade();
  document.getElementById("cid-base").value = (atual==="custom" ? (c.base||"") : "");
  document.getElementById("cid-praca").value = (atual==="custom" ? (c.praca||"") : "");
  document.getElementById("cid-pacote").value = (atual==="custom" ? (c.pacote||"") : "");
}
const mudouCidade = () => { document.getElementById("cid-custom").style.display = document.getElementById("cid-sel").value==="custom" ? "" : "none"; };
async function salvarCidade(){
  const chave = document.getElementById("cid-sel").value;
  const corpo = {cidade: chave};
  if (chave === "custom") {
    corpo.api_base = document.getElementById("cid-base").value.trim();
    corpo.api_praca = document.getElementById("cid-praca").value.trim();
    corpo.app_package = document.getElementById("cid-pacote").value.trim();
  }
  const r = await api("/api/cidade", corpo);
  if (r.ok){
    document.getElementById("cid-abre").open = false;
    msg("cid-msg", "Agora o app usa " + ((r.cidade && r.cidade.nome) || "a cidade escolhida") + ".");
    apItens = null; ap.linha = ap.id = "";
    await carregarEstado(); carregarMapa(); carregarOnibus();
  } else msg("cid-msg", r.erro||"Não consegui trocar a cidade. Tente de novo.", false);
}


/* ------------------------------------------------ primeiro uso
   Quatro passos por cima do painel. `ini.d` vem de /api/inicio; cada passo grava ao avançar, para
   dar para parar no meio. `ini.modo`: tudo, curto (outra pessoa da casa) ou rever. */
let ini = {tela:"", d:null};
let iniMapa = null, iniMapaEl = null, iniPino = null, iniCam = null, iniSeq = 0, iniRelogio = null;
const INI_PASSO = {oi:0, casa:1, voce:2, falhou:2, onde:3, mapa:3, linhas:3, jeito:4, pronto:5};
const INI_VOLTA = {casa:"oi", voce:"casa", falhou:"voce", onde:"voce", mapa:"onde", linhas:"onde", jeito:"onde"};
const iniLi = (icone, cor, b, m, fim="") => `<div class="li"><span class="in-ic ${cor}">${ic(icone)}</span><span class="c"><b>${b}</b><span class="meta">${m}</span></span>${fim}</div>`;
const iniDica = t => `<div class="in-pq">${ic("learn")}<span>${t}</span></div>`;
const iniSw = (on, acao, nome) => `<button type="button" class="sw" role="switch" aria-checked="${!!on}" aria-label="${esc(nome)}" onclick="${acao}"></button>`;
const iniFoto = (g, i) => `<span class="av g${i%4}">${esc((g.nome||"?")[0].toUpperCase())}${g.id ? `<img src="${BASE}api/foto/${esc(g.id)}" alt="" onerror="this.remove()">` : ""}</span>`;
const iniEu = () => ini.d.gente.find(g=>g.entidade === ini.eu);
const iniCel = () => ini.d.aparelhos.find(a=>a.notify === ini.notify);
const iniArt = nome => esc(nomeBonito(nome));
const iniLa = () => ini.lugar.nome === "Lugar no mapa" ? "o lugar do mapa" : iniArt(ini.lugar.nome);

async function iniAbrir(modo){
  let d; try { d = await api("/api/inicio"); } catch(e){ return; }
  if (!d || !d.casa && !d.cidades) return;
  if (!modo) modo = !d.feito ? "tudo" : d.nova ? "curto" : "";
  if (!modo) return;
  const a = est.ajustes||{};
  ini = {tela:"", d, modo, eu:"", notify:"", outros:new Set(), teste:"", troca:"", cidade:"", erro:"", lugar:null, achados:[], texto:"",
    linhas:null, marcadas:new Set(), dias:[0,1,2,3,4], tipo:"chegar", hora:"08:00", volta:false, horaVolta:"17:00", ids:{}, salvo:false, pend:false, clima:d.clima,
    vel:+a.velocidade_caminhada_kmh||4.5, antes:+a.avisar_saida_min};
  iniReconhece();
  if (modo === "curto") return iniIr("voce");
  const onde = ["oi","casa","voce","onde","jeito"];
  iniIr(modo === "rever" ? "oi" : onde[d.passo]||"oi");
}
/* a pessoa e o celular dela: pelo usuário do Home Assistant; já cadastrada, vale o que ela escolheu */
function iniReconhece(){
  const d = ini.d, g = d.gente.find(x=>x.entidade === (ini.eu||d.eu)) || (d.gente.length === 1 ? d.gente[0] : null);
  ini.eu = g ? g.entidade : "";
  const p = g && g.id && (est.pessoas||[]).find(x=>x.id === g.id);
  if (!iniCel()) ini.notify = (p && g.notify) || (g && g.celulares.length ? g.celulares[0].notify : "");
}
function iniIr(t){
  ini.tela = t; ini.erro = ""; ini.troca = "";
  clearInterval(iniRelogio);
  document.getElementById("ini").classList.add("on"); menuHA.noGuia(ini.modo === "tudo");
  iniDesenha(true);
  if (ini.modo === "tudo" && INI_PASSO[t] < 5 && INI_PASSO[t] > ini.d.passo) iniManda({passo:INI_PASSO[t]});
  if (t === "onde") iniProcura();
  if (t === "linhas") iniLinhas();
  const h = document.querySelector("#ini h1"); if (h) h.focus({preventScroll:true});
}
async function iniManda(corpo){
  let r; try { r = await api("/api/inicio", corpo); } catch(e){ r = null; }
  if (r && r.cidades) ini.d = r;
  return r && r.cidades ? "" : (r && r.erro) || "O app não respondeu. Tente de novo.";
}
function iniFecha(){
  clearInterval(iniRelogio); iniSeq++;
  document.getElementById("ini").classList.remove("on"); menuHA.noGuia(false);
  ini.tela = "";
}
async function iniDepois(){
  if (ini.modo === "curto") await iniManda({dispensar:true});
  iniFecha(); renderPontos();
}
function iniVoltar(){ iniIr(INI_VOLTA[ini.tela]); }

function iniDesenha(novo){
  const [corpo, pe] = INI_TELAS[ini.tela](), n = INI_PASSO[ini.tela], q = id => document.getElementById(id);
  const curto = ini.modo === "curto", total = curto ? 2 : 4, k = curto ? n-1 : n;
  const volta = INI_VOLTA[ini.tela] && !(curto && ini.tela === "voce");
  porHtml(q("ini-tp"), n > 0 && n < 5 ? `${volta ? `<button type="button" class="btn-x v" title="Voltar" aria-label="Voltar" onclick="iniVoltar()">${ic("vo")}</button>` : ""}
    <div class="in-pg" aria-hidden="true">${Array.from({length:total}, (_, i)=>`<i class="${i<k?"on":""}"></i>`).join("")}</div><span class="meta">${k} de ${total}</span>`
    : ini.modo !== "tudo" && n === 0 ? `<button type="button" class="btn-x" style="margin-left:auto" title="Fechar" aria-label="Fechar" onclick="iniFecha()">${ic("close")}</button>` : "");
  if (iniMapaEl) iniMapaEl.remove();          // o mapa é um só e muda de lugar: não some com o HTML
  const cp = q("ini-cp"), y = cp.scrollTop;
  cp.innerHTML = corpo;
  q("ini-pe").innerHTML = (ini.erro ? `<div class="aviso erro" role="alert" style="margin:0 0 8px">${esc(ini.erro)}</div>` : "") + pe;
  cp.scrollTop = novo ? 0 : y;
  iniPorMapa(novo);
}
function iniPorMapa(novo){
  const lugar = EH_CELULAR() ? document.getElementById("ini-slot") : document.getElementById("ini-lt");
  if (!lugar) return;
  if (!iniMapaEl){ iniMapaEl = document.createElement("div"); iniMapaEl.id = "ini-mapa"; }
  lugar.append(iniMapaEl);
  if (!iniMapa){
    iniMapa = L.map(iniMapaEl, {zoomControl:false, zoomSnap:.5});
    L.tileLayer(BASE+"api/tile/{z}/{x}/{y}.png", {maxZoom:19, attribution:"© OpenStreetMap"}).addTo(iniMapa);
    iniMapa.on("click", e=>{ if (ini.tela === "mapa"){ ini.toque = {nome:"Lugar no mapa", lat:e.latlng.lat, lon:e.latlng.lng}; iniDesenha(); } });
    iniCam = L.layerGroup().addTo(iniMapa);
    novo = true;
  }
  iniMapa.invalidateSize({pan:false});
  const c = ini.d.casa, casa = c && [c.lat, c.lon], ponto = ini.tela === "mapa" ? ini.toque : ini.lugar;
  if (novo) iniMapa.setView(casa || (ini.d.cidade||{}).centro || [-12.26, -38.96], ini.tela === "mapa" ? 13.5 : 16, {animate:false});
  iniCam.clearLayers();
  const pino = cls => L.divIcon({className:"", iconSize:[52,52], iconAnchor:[26,48], html:`<div class="in-pino ${cls}">${ic("marker")}</div>`});
  if (casa){
    iniPino = L.marker(casa, {icon:pino(""), draggable:ini.tela === "casa", title:"Casa", alt:"Casa"}).addTo(iniCam);
    iniPino.on("dragend", async ()=>{ const p = iniPino.getLatLng(); ini.erro = await iniManda({casa:{lat:p.lat, lon:p.lng}}); if (ini.d.sugerida) ini.cidade = ""; iniDesenha(); });
  }
  if (ponto && INI_PASSO[ini.tela] === 3){
    L.marker([ponto.lat, ponto.lon], {icon:pino("o"), title:ponto.nome, alt:ponto.nome}).addTo(iniCam);
    if (novo && casa) iniMapa.fitBounds([casa, [ponto.lat, ponto.lon]], {padding:[60,60], maxZoom:16, animate:false});
  }
}
async function iniOcupado(b, f){
  if (b){ b.disabled = true; }
  ini.erro = "";
  try { await f(); } catch(e){ ini.erro = ini.erro || "O app não respondeu. Tente de novo."; }
  if (ini.erro) iniDesenha(); else if (b) b.disabled = false;
}

const INI_TELAS = {
  oi: () => [`<span class="in-ic gd">${ic("bus")}</span><h1 tabindex="-1">O ônibus na hora certa, sem conhecer as linhas</h1>
    <p class="sb">Você diz para onde vai. O app descobre quais ônibus servem.</p>
    <div class="gr">${iniLi("clock", "", "Avisa a hora de sair de casa", "Olha onde o ônibus está e quanto você anda até o ponto")}
      ${iniLi("bus", "az", "Acompanha a viagem", "Percebe que você embarcou e avisa antes de descer")}
      ${iniLi("learn", "ve", "Melhora com o uso", "Aprende os horários reais dos ônibus")}</div>
    ${iniDica("São 4 passos, uns 3 minutos. Quase tudo já vem preenchido do Home Assistant.")}`,
    `<button type="button" class="bt larga" onclick="iniIr('casa')">Começar</button>`],

  casa: () => { const d = ini.d, sug = d.sugerida, sem = !sug && !d.confirmada && !ini.cidade;
    const longe = !sem && ini.cidade && ini.cidade !== (sug||{}).chave;
    const nome = ini.cidade ? d.cidades[ini.cidade] : d.confirmada ? d.cidade.nome : sug && sug.nome;
    const lista = `<div class="gr">${Object.keys(d.cidades).map(k=>`<button type="button" class="li" onclick="ini.cidade='${esc(k)}';ini.troca='';iniDesenha()">${ic("cid")}<span class="c"><b>${esc(d.cidades[k])}</b></span><span class="mk${ini.cidade===k?" on":""}"></span></button>`).join("")}
      <details class="db"${ini.api ? " open" : ""}><summary class="li">${ic("cog")}<span class="c"><b>Minha cidade usa o SIUMobile</b><span class="meta">Informar o endereço da API</span></span><span class="ir">${ic("ir")}</span></summary>
        <div class="dn"><label class="f" for="ini-base">Endereço da API</label><input id="ini-base" autocapitalize="off" placeholder="http://minha-cidade.siumobile.com.br:6060/.../rest/ws" value="${esc((ini.api||{}).base||"")}">
        <label class="f" for="ini-praca">Praça</label><input id="ini-praca" placeholder="BHZ" value="${esc((ini.api||{}).praca||"")}">
        <label class="f" for="ini-pacote">Pacote do app</label><input id="ini-pacote" autocapitalize="off" placeholder="com.tacom.siumobilebh" value="${esc((ini.api||{}).pacote||"")}">
        <button type="button" class="bt sec larga" style="margin-top:12px" onclick="iniApi(this)">Testar e usar</button></div></details></div>`;
    return [`<h1 tabindex="-1">${sem ? "Sua cidade ainda não funciona aqui" : longe ? "Usar os ônibus de "+esc(nome.replace(/ \([A-Z]{2}\)$/, ""))+"?" : "Você mora aqui?"}</h1>
      <p class="sb">${sem ? "Se o pino está errado, arraste até a sua casa. Se está certo, veja se você pega ônibus em uma destas cidades." : longe ? "A sua casa fica longe dessa cidade. Os avisos só servem se você pegar ônibus nela." : "Veio do Home Assistant. Se o pino estiver errado, arraste."}</p>
      <div class="in-mp"><div id="ini-slot"></div></div>
      ${sem || ini.troca ? lista : `<div class="gr">${iniLi("cid", "", esc(nome||""), ini.cidade ? "Escolhida por você" : d.confirmada ? "A cidade em uso" : "A cidade com ônibus mais perto da sua casa",
        `<button type="button" class="mudar" onclick="ini.troca='cidade';iniDesenha()">Trocar</button>`)}</div>`}
      ${sem ? iniDica("O app só mostra ônibus de cidades com o sistema SIUMobile.") : iniDica("É a partir daqui que o app conta a caminhada até o ponto e a hora de sair.")}`,
      sem ? `<button type="button" class="bt sec larga" onclick="iniDepois()">Sair por enquanto</button>` : `<button type="button" class="bt larga" onclick="iniCasa(this)">${longe ? "Usar esta cidade" : "É aqui"}</button>`]; },

  voce: () => { const d = ini.d, g = iniEu(), c = iniCel(), curto = ini.modo === "curto";
    if (!d.aparelhos.length) return [`<h1 tabindex="-1">Falta o app no celular</h1><p class="sb">Os avisos chegam pelo aplicativo do Home Assistant.</p>
      <div class="gr">${iniLi("env", "", "Instale o Home Assistant no celular", "App Store ou Google Play")}${iniLi("account", "az", "Entre com o seu usuário", "O mesmo que você usa aqui")}${iniLi("bell", "ve", "Permita avisos e localização", "Na localização, escolha Sempre")}</div>`,
      `<button type="button" class="bt larga" onclick="iniOcupado(this, async()=>{ ini.erro = await iniManda({}); iniReconhece(); iniDesenha(); })">Já instalei, procurar</button><button type="button" class="bt lk" onclick="iniDepois()">Fazer depois</button>`];
    const gps = c ? c.gps_s : null;
    const local = !c || gps == null ? `<span class="fim tag e">Sem posição</span>` : gps <= 900 ? `<span class="fim tag v">Funcionando</span>` : `<span class="fim tag">Parada</span>`;
    const outros = d.gente.filter(x=>x.entidade !== ini.eu && x.celulares.length);
    const escolha = !g || ini.troca === "eu" ? `<div class="sec">Quem é você?</div><div class="chips">${d.gente.map((x,i)=>`<button type="button" class="chip${x.entidade===ini.eu?" on":""}" onclick="ini.eu=ini.d.gente[${i}].entidade;ini.notify='';ini.teste='';iniReconhece();iniDesenha()">${esc(x.nome)}</button>`).join("")}</div>
      <div class="sec">Qual é o seu celular?</div><div class="chips">${d.aparelhos.map((x,i)=>`<button type="button" class="chip${x.notify===ini.notify?" on":""}" onclick="ini.notify=ini.d.aparelhos[${i}].notify;ini.teste='';iniDesenha()">${esc(x.nome)}</button>`).join("")}</div>` : "";
    return [`<h1 tabindex="-1">Quem vai receber os avisos?</h1><p class="sb">${g && g.entidade === d.eu ? "Reconheci você pelo seu usuário do Home Assistant." : "Escolha quem é você e o seu celular."}</p>
      ${g ? `<div class="gr"><div class="li">${iniFoto(g, 0)}<span class="c"><b>${esc(g.nome)}</b><span class="meta">${c ? esc(c.nome) : "Escolha o celular"}</span></span><button type="button" class="mudar" onclick="ini.troca=ini.troca?'':'eu';iniDesenha()">${ini.troca ? "Fechar" : "Trocar"}</button></div>
        ${c ? `<div class="li"><span class="c"><b>Localização do celular</b><span class="meta">${gps == null ? "No app do Home Assistant, permita a localização como Sempre" : `Atualizada há ${fmtIdade(gps)}`}</span></span>${local}</div>
        <div class="li"><span class="c"><b>${ini.teste ? "Aviso de teste enviado" : "Aviso de teste"}</b><span class="meta">${ini.teste === "ok" ? "Chegou no celular" : ini.teste ? "Chegou no seu celular?" : "Para ter certeza de que chega"}</span></span>
          ${ini.teste === "ok" ? '<span class="fim tag v">Chegou</span>' : ini.teste ? `<span class="fim" style="display:flex;gap:6px"><button type="button" class="bt sec sm" onclick="iniIr('falhou')">Não</button><button type="button" class="bt sm" onclick="ini.teste='ok';iniDesenha()">Chegou</button></span>`
            : `<button type="button" class="bt sec sm" onclick="iniTeste(this)">Enviar</button>`}</div>` : ""}</div>` : ""}${escolha}
      ${outros.length && !curto ? `<div class="sec">Mais alguém da casa anda de ônibus?</div><div class="gr">${outros.map((x,i)=>`<div class="li">${iniFoto(x, i+1)}<span class="c"><b>${esc(x.nome)}</b><span class="meta">${esc(x.celulares[0].nome)}</span></span>${x.id ? '<span class="fim tag v">Cadastrada</span>'
        : iniSw(ini.outros.has(x.entidade), `iniOutro('${esc(x.entidade)}')`, x.nome)}</div>`).join("")}</div>` : ""}
      ${iniDica("A localização serve para calcular a caminhada e perceber que você embarcou.")}`,
      `<button type="button" class="bt larga"${g && c ? "" : " disabled"} onclick="iniOcupado(this, iniVoce)">Continuar</button>${curto ? '<button type="button" class="bt lk" onclick="iniDepois()">Agora não</button>' : ""}`]; },

  falhou: () => { const c = iniCel(), n = (k, b, m, cls="", fim="") => `<div class="li"><span class="passo ${cls}">${k}</span><span class="c"><b>${b}</b><span class="meta">${m}</span></span>${fim}</div>`;
    return [`<h1 tabindex="-1">Vamos achar o motivo</h1><p class="sb">Confira nesta ordem e teste de novo.</p><div class="gr">
      ${n("✓", "O celular existe no Home Assistant", esc(c ? c.nome : ""), "ok")}${n(2, "Notificações permitidas", "Nos ajustes do celular, em Home Assistant, Notificações", "ja")}
      ${n(3, "Modo Foco ou Não perturbe desligado", "Ou o Home Assistant liberado dentro dele")}${n(4, "É este o celular?", "Se trocou de aparelho, escolha o novo", "", `<button type="button" class="mudar" onclick="iniIr('voce');ini.troca='eu';iniDesenha()">Trocar</button>`)}</div>`,
      `<button type="button" class="bt larga" onclick="iniTeste(this)">Testar de novo</button><button type="button" class="bt lk" onclick="iniOcupado(this, iniVoce)">Continuar mesmo assim</button>`]; },

  onde: () => [`<h1 tabindex="-1">Para onde você mais vai?</h1><p class="sb">Trabalho, faculdade, escola. Um lugar basta para começar.</p>
    <form onsubmit="event.preventDefault();iniProcura(true)" style="margin-top:16px"><input id="ini-q" type="search" enterkeyhint="search" autocomplete="off" placeholder="Endereço, lugar ou ponto" aria-label="Para onde você vai" value="${esc(ini.texto)}" oninput="iniDigitou(this.value)"></form>
    <div id="ini-lista">${iniLista()}</div>${iniDica("Não precisa saber o número do ônibus. Na próxima tela eu mostro quais servem.")}`,
    `<button type="button" class="bt lk" onclick="iniPular()">Ainda não sei, pular</button>`],

  mapa: () => [`<h1 tabindex="-1">Toque no lugar</h1><p class="sb">${EH_CELULAR() ? "Arraste o mapa e toque" : "Toque no mapa ao lado"} para marcar aonde você vai.</p><div class="in-mp gd"><div id="ini-slot"></div></div>`,
    `<button type="button" class="bt larga"${ini.toque ? "" : " disabled"} onclick="iniLugar(ini.toque)">Usar este lugar</button>`],

  linhas: () => { const r = ini.linhas, nome = iniLa(), ls = r && r.linhas || [];
    if (!r) return [`<h1 tabindex="-1">Procurando os ônibus</h1><p class="sb">Da sua casa até ${nome}.</p><div id="ini-passos">${ESQUELETO}</div>`, `<button type="button" class="bt lk" onclick="iniPular()">Pular</button>`];
    const pend = r.pendente ? `<div class="li"><span class="esq" style="width:46px;height:28px;margin:0"></span><span class="c"><span class="meta">${r.falhou ? "A cidade não respondeu. Tento de novo sozinho" : r.madrugada ? "De madrugada a cidade não mostra o caminho das linhas. Continuo procurando de manhã"
      : `Conferindo as linhas da cidade${r.total ? `: ${r.vistas} de ${r.total}` : ""}`}</span></span></div>` : "";
    if (!ls.length && !r.pendente) return [`<h1 tabindex="-1">Nenhum ônibus direto até lá</h1><p class="sb">Não achei linha que saia de perto da sua casa e pare perto de ${nome} sem troca.</p>${iniDica("Para ver caminhos com troca, use a lupa do mapa em Agora.")}`,
      `<button type="button" class="bt larga" onclick="iniIr('onde')">Escolher outro lugar</button><button type="button" class="bt lk" onclick="iniPular()">Continuar sem trajeto</button>`];
    return [`<h1 tabindex="-1">${ls.length ? "Estes ônibus levam você" : "Ainda procurando os ônibus"}</h1><p class="sb">${ls.length ? `Destino: ${nome}.` : `Você já pode salvar. Quando eu achar os que vão até ${nome}, coloco no trajeto.`}</p>
      <div class="gr">${ls.map((x,i)=>`<div class="li"><span class="pt-l">${esc(x.linha)}</span><span class="c"><b class="nl">${esc(nomeLinha(x.linha)||"Linha "+x.linha)}</b><span class="meta">${x.pe_min} min a pé, ${x.desce_m < 120 ? "desce em frente" : "desce a "+fmtDist(x.desce_m)}</span></span>${iniSw(ini.marcadas.has(x.linha), `iniMarca(${i})`, "Linha "+x.linha)}</div>`).join("")}${pend}</div>
      <div class="card"><h2>Quando você vai?</h2><div class="in-d7">${DIA_LETRA.map((l,i)=>`<button type="button" class="${ini.dias.includes(i)?"on":""}" aria-pressed="${ini.dias.includes(i)}" aria-label="${DIA_NOME[i]}" onclick="iniDia(${i})">${l}</button>`).join("")}</div>
        <div class="in-hr"><div class="sg">${[["chegar","Chegar às"],["liberado","Sair às"]].map(([v,t])=>`<button type="button" class="${ini.tipo===v?"on":""}" aria-pressed="${ini.tipo===v}" onclick="ini.tipo='${v}';iniDesenha()">${t}</button>`).join("")}</div><input type="time" aria-label="Hora" value="${ini.hora}" onchange="ini.hora=this.value"></div></div>
      <div class="gr"><div class="li"><span class="c"><b>Avisar também na volta</b><span class="meta">De lá para casa, nos mesmos dias</span></span>${iniSw(ini.volta, "ini.volta=!ini.volta;iniDesenha()", "Avisar também na volta")}</div>
        ${ini.volta ? `<div class="li"><span class="c"><b>A partir das</b></span><span class="in-hr" style="margin:0"><input type="time" aria-label="Hora da volta" value="${ini.horaVolta}" onchange="ini.horaVolta=this.value"></span></div>` : ""}</div>`,
      `<button type="button" class="bt larga"${ini.marcadas.size || r.pendente ? "" : " disabled"} onclick="iniOcupado(this, iniSalvar)">Salvar trajeto</button><button type="button" class="bt lk" onclick="iniPular()">Pular</button>`]; },

  jeito: () => { const d = ini.d, sg = (ops, v, k) => `<div class="sg">${ops.map(([x,t])=>`<button type="button" class="${x===v?"on":""}" aria-pressed="${x===v}" onclick="ini.${k}=${x};iniDesenha()">${t}</button>`).join("")}</div>`;
    const c = d.climas.find(x=>x.entidade === ini.clima);
    return [`<h1 tabindex="-1">Do seu jeito</h1><p class="sb">Já funciona assim. Mude só se quiser.</p>
      <div class="card"><h2>Como você anda? <span class="meta">${String(ini.vel).replace(".",",")} km/h</span></h2>${sg([[3.6,"Devagar"],[4.5,"Normal"],[5.4,"Rápido"]], ini.vel, "vel")}</div>
      <div class="card"><h2>Avisar antes de sair</h2>${sg([[0,"Só na hora"],[5,"5 min"],[10,"10 min"]], ini.antes, "antes")}</div>
      <div class="gr"><div class="li"><span class="in-ic az">${ic("nuv")}</span><span class="c"><b>Previsão do tempo</b><span class="meta">${c ? esc(c.nome)+", do Home Assistant" : "Nenhuma no Home Assistant. Dá para adicionar depois em Configurações, Dispositivos e serviços, Meteorologisk institutt (Met.no)"}</span></span>${d.climas.length > 1 ? `<button type="button" class="mudar" onclick="ini.troca=ini.troca?'':'clima';iniDesenha()">${ini.troca ? "Fechar" : "Trocar"}</button>` : ""}</div>
        ${ini.troca === "clima" ? d.climas.map((x,i)=>`<button type="button" class="li" onclick="ini.clima=ini.d.climas[${i}].entidade;ini.troca='';iniDesenha()"><span class="c"><b>${esc(x.nome)}</b><span class="meta">${x.horaria ? "Tem previsão por hora" : "Só por dia"}</span></span><span class="mk${x.entidade===ini.clima?" on":""}"></span></button>`).join("") : ""}</div>
      ${iniDica(c ? "Com chuva o ônibus pode atrasar. O app usa essa informação para aprender quanto." : "Sem ela tudo funciona. O app só não separa os dias de chuva ao aprender.")}`,
      `<button type="button" class="bt larga" onclick="iniOcupado(this, iniJeito)">Terminar</button>`]; },

  pronto: () => { const g = iniEu(), passo = (b, m, f="") => `<div class="pr${f}">${b}<span class="meta">${m}</span></div>`;
    return [`<span class="in-ic ve gd"><svg class="ic" viewBox="0 0 24 24" style="fill:none;stroke:currentColor;stroke-width:3;stroke-linecap:round;stroke-linejoin:round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></span>
      <h1 tabindex="-1">Pronto${g ? ", "+esc(g.nome.split(" ")[0]) : ""}</h1><p class="sb">${iniQuando()}</p><div class="sec">O que vai acontecer</div><div style="margin-top:12px">
      ${passo("Na hora de sair", "Um aviso com o ônibus, o ponto e quanto você anda")}${passo("No ônibus", "O app percebe que você embarcou. Se tiver dúvida, pergunta")}${passo("Perto de descer", `Outro aviso, ${apNum(+(est.ajustes||{}).aviso_descer_min||3, "minuto", "minutos")} antes`)}${passo("Nas primeiras semanas", "As previsões ficam mais certas, e o app sugere trajetos pelos caminhos que você repete", " f")}</div>
      ${iniDica("O que você escolheu fica em Trajetos e em Mais. Dá para rever este começo em Mais.")}`,
      `<button type="button" class="bt larga" onclick="iniFim()">Ver os ônibus agora</button>`]; },
};

/* passo 1 */
const iniApiCampos = () => { const v = id => (document.getElementById(id)||{value:""}).value.trim(); return {base:v("ini-base"), praca:v("ini-praca"), pacote:v("ini-pacote")}; };
function iniApi(b){ ini.api = iniApiCampos();
  iniOcupado(b, async ()=>{
    if (!/^https?:\/\//.test(ini.api.base)){ ini.erro = "O endereço da API começa com http:// ou https://."; return; }
    const r = await api("/api/cidade", {cidade:"custom", api_base:ini.api.base, api_praca:ini.api.praca, app_package:ini.api.pacote, conferir:true});
    if (!r.ok){ ini.erro = r.erro; return; }
    ini.cidade = ""; await iniManda({}); await carregarEstado(); iniIr("voce"); }); }
function iniCasa(b){ iniOcupado(b, async ()=>{
  const d = ini.d, quer = ini.cidade || (d.confirmada ? "" : (d.sugerida||{}).chave);
  if (quer && !(d.confirmada && quer === d.cidade.chave)){
    const r = await api("/api/cidade", {cidade:quer});
    if (!r.ok){ ini.erro = r.erro||"Não consegui usar esta cidade."; return; }
    await iniManda({}); ini.cidade = ""; await carregarEstado();
  }
  iniIr("voce"); }); }

/* passo 2 */
function iniOutro(e){ ini.outros.has(e) ? ini.outros.delete(e) : ini.outros.add(e); iniDesenha(); }
async function iniPessoa(g, cel){
  const ja = (est.pessoas||[]).find(p=>p.id === g.id)||{};
  // o rastreador do próprio celular é mais novo que a pessoa, que junta vários
  const r = await api("/api/pessoas", {pessoa:{...ja, id:g.id||undefined, nome:ja.nome||g.nome, notify:cel.notify, ativo:true,
    entidade:ja.entidade && g.notify === cel.notify ? ja.entidade : cel.entidade||g.entidade}});
  if (!r.ok) throw new Error(ini.erro = r.erro||"Não consegui salvar.");
  g.id = r.pessoa.id; g.notify = cel.notify;
  await carregarEstado();
  return r.pessoa.id;
}
function iniTeste(b){ iniOcupado(b, async ()=>{
  const id = await iniPessoa(iniEu(), iniCel()), r = await api("/api/teste/"+id, {});
  if (!r.ok){ ini.erro = r.erro||"O teste não saiu."; return; }
  ini.teste = "foi"; iniIr("voce"); }); }
async function iniVoce(){
  await iniPessoa(iniEu(), iniCel());
  for (const g of ini.d.gente.filter(x=>ini.outros.has(x.entidade) && !x.id)) await iniPessoa(g, g.celulares[0]);
  ini.outros.clear();
  iniIr("onde");
}

/* passo 3 */
function iniLista(){
  const it = ini.achados.map((p,i)=>`<button type="button" class="li" onclick="iniLugar(ini.achados[${i}])">${ic((ICONE_LUGAR[p.tipo]||"ic-marker").slice(3))}<span class="c"><b>${iniArt(p.nome)}</b>${p.sub ? `<span class="meta">${esc(p.sub)}</span>` : ""}</span><span class="ir">${ic("ir")}</span></button>`).join("");
  return `${it ? `<div class="gr">${it}</div>` : ""}${ini.nota ? `<p class="hint">${esc(ini.nota)}</p>` : ""}
    ${ini.texto.length > 2 && !ini.buscou ? `<button type="button" class="bt sec larga" style="margin-top:12px" onclick="iniProcura(true)">${ic("search")}Buscar “${esc(ini.texto)}” na cidade</button>` : ""}
    <div class="gr"><button type="button" class="li" onclick="ini.toque=null;iniIr('mapa')">${ic("map")}<span class="c"><b>Escolher no mapa</b><span class="meta">Para quem não sabe o endereço</span></span><span class="ir">${ic("ir")}</span></button></div>`;
}
let iniEspera = null;
function iniDigitou(t){ ini.texto = t.trim(); ini.buscou = false; clearTimeout(iniEspera); iniEspera = setTimeout(iniProcura, 250); }
/* a cada letra, só o que o app já guarda; o OpenStreetMap só quando a pessoa pede */
async function iniProcura(fora){
  clearTimeout(iniEspera);
  const seq = ++iniSeq, t = ini.texto, url = "/api/lugares"+(t ? "?q="+encodeURIComponent(t) : "");
  if (fora === true && t.length < 3) return;
  const por = (ls, nota) => { if (seq !== iniSeq || ini.tela !== "onde") return; ini.achados = ls.filter(p=>p.tipo !== "casa").slice(0, 8); ini.nota = nota; document.getElementById("ini-lista").innerHTML = iniLista(); };
  if (fora === true){ ini.buscou = true; por([], "Procurando endereços no OpenStreetMap…"); }
  const [a, b] = await Promise.all([api(url).catch(()=>null), fora === true ? api(url+"&buscar=1").catch(()=>null) : null]);
  const ls = [...(b && b.lugares||[]), ...(a && a.lugares||[])];
  if (fora === true && (!b || !b.ok)) ini.buscou = false;
  por(ls, fora === true ? (!b || !b.ok ? "O OpenStreetMap não respondeu. Tente de novo ou escolha no mapa." : ls.length ? "Endereços © OpenStreetMap" : "Não achei esse lugar. Tente a rua e o bairro, ou escolha no mapa.") : "");
}
function iniLugar(p){ ini.lugar = p; ini.linhas = null; ini.marcadas = new Set(); iniIr("linhas"); }
async function iniLinhas(){
  const seq = ++iniSeq, l = ini.lugar, url = `/api/inicio/linhas?lat=${l.lat}&lon=${l.lon}`, vale = () => seq === iniSeq && ini.tela === "linhas";
  if (!ini.linhas){
    const pedido = "ini"+Date.now(), olha = setInterval(async ()=>{ let a; try { a = await api("/api/rota_andamento?pedido="+pedido, null, true); } catch(e){ return; }
      const el = document.getElementById("ini-passos"); if (vale() && el && !ini.linhas && a.passos.length) porHtml(el, htmlPassos(a.passos.slice(0,2))); }, 700);
    let r = null; try { r = await api(url+"&pedido="+pedido); } catch(e){}
    clearInterval(olha);
    if (!vale()) return;
    if (!r || !r.ok){ ini.linhas = {linhas:[], pendente:true, falhou:true}; ini.erro = r && r.erro || ""; }
    else { ini.linhas = r; ini.marcadas = new Set(r.linhas.filter(x=>x.marcada).map(x=>x.linha)); }
    iniDesenha();
  }
  // a fila da cidade segue trazendo linhas: relê só o que o app já guardou
  clearInterval(iniRelogio);
  if (ini.linhas.pendente) iniRelogio = setInterval(async ()=>{
    let r; try { r = await api(url+"&de_novo=1", null, true); } catch(e){ return; }
    if (!vale() || !r.ok) return;
    const tinha = new Set(ini.linhas.linhas.map(x=>x.linha)), antes = JSON.stringify(ini.linhas);
    r.linhas = [...r.linhas, ...ini.linhas.linhas.filter(x=>!r.linhas.some(y=>y.linha === x.linha))];
    // linha nova só entra marcada se ainda não havia nenhuma: não mexe no que a pessoa escolheu
    if (!tinha.size) r.linhas.filter(x=>x.marcada).forEach(x=>ini.marcadas.add(x.linha));
    ini.linhas = r;
    if (!r.pendente) clearInterval(iniRelogio);
    if (JSON.stringify(r) !== antes && (document.activeElement||{}).type !== "time") iniDesenha();
  }, 8000);
}
function iniMarca(i){ const l = ini.linhas.linhas[i].linha; ini.marcadas.has(l) ? ini.marcadas.delete(l) : ini.marcadas.add(l); iniDesenha(); }
function iniDia(i){ ini.dias = ini.dias.includes(i) ? ini.dias.filter(x=>x!==i) : [...ini.dias, i].sort(); iniDesenha(); }
async function iniSalvar(){
  const r = await api("/api/inicio/trajeto", {pessoa:iniEu().id, lugar:ini.lugar, linhas:[...ini.marcadas], dias:ini.dias, tipo:ini.tipo, hora:ini.hora, volta:ini.volta ? ini.horaVolta : "", ids:ini.ids});
  if (!r.ok){ ini.erro = r.erro||"Não consegui salvar o trajeto."; return; }
  ini.ids = r.ids; ini.salvo = true; ini.pend = !ini.marcadas.size; ini.pendVolta = !!r.volta_sem_linha;
  iniIr(ini.modo === "curto" ? "pronto" : "jeito");
}
function iniPular(){ iniIr(ini.modo === "curto" ? "pronto" : "jeito"); }

/* passo 4 e fim */
async function iniJeito(){
  const r = await api("/api/ajustes", {velocidade_caminhada_kmh:ini.vel, avisar_saida_min:ini.antes, clima:ini.clima});
  if (!r.ok){ ini.erro = "Não consegui salvar. Tente de novo."; return; }
  ini.erro = await iniManda({feito:true});
  if (!ini.erro) iniIr("pronto");
}
function iniQuando(){
  if (!ini.salvo) return "Falta só dizer para onde você vai. Quando souber, crie o trajeto em Agora.";
  if (ini.pend) return `Ainda procuro os ônibus até ${iniLa()}. Assim que achar, coloco no trajeto e os avisos começam.`;
  const [h, m] = ini.hora.split(":").map(Number), a = new Date(), dia = d => (d.getDay()+6)%7;
  for (let k = 0; k < 8; k++){
    const d = new Date(a); d.setDate(a.getDate()+k); d.setHours(h, m, 0, 0);
    if (d < a || !ini.dias.includes(dia(d))) continue;
    const q = k === 0 ? "Hoje" : k === 1 ? "Amanhã" : (dia(d) > 4 ? "No " : "Na ")+DIA_NOME[dia(d)];
    return `${q}, o celular avisa a hora de sair ${ini.tipo === "chegar" ? `para chegar às ${ini.hora}` : `perto das ${ini.hora}`}.${ini.pendVolta ? " Ainda procuro os ônibus da volta." : ""}`;
  }
  return "";
}
async function iniFim(){
  iniFecha(); trocarAba("mapa");
  await carregarEstado(); carregarMapa(true); carregarAtalhos(); carregarPontos().then(enquadrarPerto);
}

(async function init(){
  document.querySelectorAll("select").forEach(aprimorarSelect);
  document.querySelectorAll("input[list]").forEach(aprimorarDatalist);
  trocarAba("mapa");   // ao abrir (inclusive pela notificação) começa em Agora
  abrirPainel(painelPontos()); renderPontos();
  await carregarEstado();
  novaPessoa(); novoTrajeto();
  await iniAbrir();
  await carregarMapa(true);
  aquiVez();
  carregarAtalhos();
  voltarPontos();
  carregarPontos().then(()=>{ enquadrarPerto(); viagemVista = ""; enquadrarViagem(); });
})();

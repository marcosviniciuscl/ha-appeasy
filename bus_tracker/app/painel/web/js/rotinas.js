/* ------------------------------------------------ rotinas
   O que o app aprendeu do GPS de cada pessoa. A leitura é do próprio app: nada vai à cidade. */
let rotinaD = null, rotinaErro = false, rotinaIndo = "", rotinaMais = {};
const RO_MSG = () => document.body.dataset.tab === "rotinas" ? "ro-msg" : document.body.dataset.tab === "onibus" ? "ln-msg" : "tr-lista-msg";
const pontoDe = p => esc(ruaComNumero(p.nome));
const diasRotina = d => d.join("") === "01234" ? "em dias úteis" : textoDias(d);
const rotinasDe = estado => ((rotinaD||{}).pessoas||[]).flatMap(p=>p.rotinas.filter(r=>r.estado===estado).map(r=>({p, r})));
/* linhas que o app acompanha só na hora da rotina, sem ninguém ter marcado */
const linhasAprendidas = () => ((rotinaD||{}).pessoas||[]).flatMap(p=>p.rotinas.flatMap(r=>r.aprendidas.map(l=>({l, r, p}))));
function resumoRotinas(){
  const n = rotinasDe("sugerir").length + rotinasDe("perguntar").length, v = ((rotinaD||{}).pessoas||[]).reduce((s,p)=>s+p.viagens.length, 0);
  return n ? apNum(n, "sugestão esperando você", "sugestões esperando você") : v ? "Aprendendo os caminhos de cada pessoa" : "Os caminhos que o app reconheceu";
}
async function carregarRotinas(){
  try { const d = await api("/api/rotina", null, true); if (!d.ok) throw 0; rotinaD = d; rotinaErro = false; } catch(e){ rotinaErro = true; }
  renderRotinas();
}
function renderRotinas(){
  renderTelaRotinas(); renderMais(); renderLinhas(); renderPontos();
  porHtml(document.getElementById("ro-sugestoes"), rotinasDe("sugerir").map(cartaoSugestao).join(""));
}
const botaoRotina = (p, r, acao, txt, sec) => `<button class="bt${sec?" sec":""}" type="button"${rotinaIndo ? " disabled" : ""} onclick="agirRotina('${esc(p.id)}','${r.id}','${acao}')">${rotinaIndo===r.id+acao ? "Enviando…" : txt}</button>`;
function cartaoSugestao({p, r}){
  const so = rotinaD.pessoas.length === 1 || p.eu;
  return `<div class="conf volta" role="status"><b>${so ? "Você" : esc(p.nome)} costuma ir de ${pontoDe(r.a)} até ${pontoDe(r.b)}</b>
    <span class="meta">${maiuscula(diasRotina(r.dias))}, perto das ${r.horario}. Criar um trajeto para o app avisar a hora de sair?</span>
    <div class="bts">${botaoRotina(p, r, "criar", "Criar")}${botaoRotina(p, r, "ajustar", "Ajustar", true)}${botaoRotina(p, r, "recusada", "Não", true)}</div></div>`;
}
/* em Agora, só a de quem abriu a tela; sem saber quem é, a primeira */
function htmlSugestao(){
  const s = rotinasDe("sugerir"), eu = ((rotinaD||{}).pessoas||[]).some(p=>p.eu), x = eu ? s.find(q=>q.p.eu) : s[0];
  return x ? cartaoSugestao(x) : "";
}
const trajetoDaRotina = (p, r) => ({pessoa:p.id, ativo:true, tipo_horario:"liberado", linhas:r.linhas, dias:r.dias, horarios:[r.hora],
  destino:{cod:String(r.b.cod), nome:r.b.nome, lat:r.b.lat, lon:r.b.lon}});
async function agirRotina(pid, rid, acao){
  const x = ((rotinaD||{}).pessoas||[]).filter(p=>p.id===pid).flatMap(p=>p.rotinas.filter(r=>r.id===rid).map(r=>({p, r})))[0];
  if (!x || rotinaIndo) return;
  if (acao === "ajustar"){
    if (!largarTrajeto()) return;
    const t = trajetoDaRotina(x.p, x.r);
    tj = {...TJ_VAZIO(), pessoa:t.pessoa, linhas:new Set(t.linhas), destino:t.destino, horarios:t.horarios, dias:[...t.dias]};
    abrirFormTrajeto(); tj.sujo = true;
    return trocarAba("trajeto");
  }
  rotinaIndo = rid+acao; renderRotinas();
  let r; try { r = await (acao === "criar" ? api("/api/trajetos", {trajeto:trajetoDaRotina(x.p, x.r)}) : api("/api/rotina", {pessoa:pid, id:rid, acao})); } catch(e){ r = {}; }
  rotinaIndo = "";
  if (r.ok && acao === "criar"){ await carregarEstado(); trocarAba("trajetos"); carregarMapa(); }
  await carregarRotinas();
  msg(RO_MSG(), !r.ok ? r.erro||"Não consegui salvar. Tente de novo." : {criar:"Trajeto criado. Toque nele para mudar.",
    recusada:"Certo, não sugiro este por 60 dias.", sim:"Anotado: é de ônibus.", nao:"Anotado: não é de ônibus."}[acao], !!r.ok);
}
async function responderVista(pid, viagem, acao){
  let r; try { r = await api("/api/rotina", {pessoa:pid, viagem, acao}); } catch(e){ r = {}; }
  await carregarRotinas();
  msg("ro-msg", r.ok ? (acao === "desfazer" ? "Resposta desfeita." : "Anotado. Vale só para esta viagem.") : r.erro||"Não consegui salvar. Tente de novo.", !!r.ok);
}
async function tirarAprendida(pid, linha){
  let r; try { r = await api("/api/rotina", {pessoa:pid, linha, acao:"tirar"}); } catch(e){ r = {}; }
  await carregarRotinas();
  msg(RO_MSG(), r.ok ? `A ${linha} não é mais acompanhada sozinha.` : r.erro||"Não consegui salvar. Tente de novo.", !!r.ok);
}
let roPes = "", roSel = {};
const roDias = d => `<span class="dias" role="img" aria-label="${textoDias(d)}">${DIA_LETRA.map((l,i)=>`<i class="${d.includes(i)?"on":""}">${l}</i>`).join("")}</span>`;
const roNivel = w => [.15,.3,.5,.8].filter(x=>w >= x).length + 1;
function htmlRotina(p, r){
  const pede = r.estado === "sugerir" || r.estado === "perguntar", falta = Math.max(1, rotinaD.dias_min-r.k);
  const sit = {trajeto:"Já tem trajeto", recusada:"Você não quis o trajeto"}[r.estado]
    || (pede ? "" : r.k < rotinaD.dias_min ? `Falta${falta>1?"m":""} ${apNum(falta,"dia parecido","dias parecidos")} para sugerir` : "Ainda não se repete o bastante");
  const visto = r.n ? `Visto em ${r.k} de ${r.n} dias` : `Visto em ${apNum(r.k,"dia","dias")}`;
  return `<div class="card ro-c${pede?" pede":""}">${pede ? `<div class="t">${r.estado==="sugerir" ? "Criar este trajeto?" : p.eu ? "Você faz este caminho de ônibus?" : esc(p.nome)+" faz este caminho de ônibus?"}</div>` : ""}
    <div class="lh"><span class="mi">${r.horario}</span>${r.dias.length ? roDias(r.dias) : ""}</div>
    <div class="st">${pontoDe(r.b)}</div><div class="meta">Saindo de ${pontoDe(r.a)}</div>
    ${r.estado === "perguntar" ? htmlMapaVista(p.id, r.ultima, "p") : ""}
    ${r.aprendidas.length ? `<div class="lin">${r.aprendidas.map(l=>`<div class="ro-l"><span class="pt-l">${esc(l)}</span><span class="c">${esc(nomeLinha(l))}<span class="meta" style="display:block">O app acompanha só perto dessa hora</span></span><button type="button" class="btn-x" title="Não acompanhar a ${esc(l)}" data-l="${esc(l)}" onclick="tirarAprendida('${esc(p.id)}',this.dataset.l)">${ic("close")}</button></div>`).join("")}</div>` : ""}
    <div class="con">${pontinhos({pontinhos:r.k < rotinaD.dias_min ? 1 : roNivel(r.w)})}<span class="meta">${visto}${sit ? `. ${sit}` : ""}</span></div>
    ${r.estado === "sugerir" ? `<div class="bts">${botaoRotina(p, r, "criar", "Criar")}${botaoRotina(p, r, "ajustar", "Ajustar", true)}${botaoRotina(p, r, "recusada", "Não", true)}</div>`
      : r.estado === "perguntar" ? `<div class="bts">${botaoRotina(p, r, "sim", "Sim, de ônibus")}${botaoRotina(p, r, "nao", "Não", true)}</div>` : ""}</div>`;
}
/* o mapa de uma viagem: o GPS lido na hora do Home Assistant por cima da rota da linha, para a
   pessoa lembrar se foi de ônibus. `mvD` guarda o que já foi lido enquanto a tela está aberta */
const mvD = {}, mvMapas = {};
async function mvLer(pid, i){
  const k = pid+"|"+i;
  if (mvD[k]) return;
  mvD[k] = {lendo:true};
  let d; try { d = await api(`/api/rotina/mapa?pessoa=${encodeURIComponent(pid)}&viagem=${i}`); } catch(e){ d = {}; }
  mvD[k] = d.ok ? d : {erro:d.erro||"Não deu para carregar o mapa."};
  renderTelaRotinas();
}
function roAbrir(pid, i){
  const d = mvD[pid+"|"+i]||{};
  if (d.erro || d.sem_gps === "fora") delete mvD[pid+"|"+i];         // abrir de novo tenta de novo
  roSel[pid] = roSel[pid] === i && !RO_LADO() ? 0 : i;
  renderTelaRotinas();
}
const RO_LADO = () => window.matchMedia("(min-width: 1181px)").matches;
function htmlMapaVista(pid, i, onde, meio=""){
  const k = pid+"|"+i, d = mvD[k];
  if (!d){ if (document.getElementById("s-rotinas").offsetWidth) setTimeout(()=>mvLer(pid, i), 0); return `<div class="mv">${ESQUELETO}</div>`; }
  if (d.lendo) return `<div class="mv">${ESQUELETO}</div>`;
  if (d.erro) return `<div class="mv"><p class="hint">${esc(d.erro)}</p></div>`;
  const num = (n, u, t) => `<div>${n} <small>${u}</small><div class="meta">${t}</div></div>`, sinal = {s:"✓", n:"✕", "":"–"};
  const prova = (s, txt) => `<div class="mv-p ${s}"><i>${sinal[s]}</i><span>${txt}</span></div>`, r = d.ritmo, j = d.junto;
  const provas = prova(d.espera >= 120 ? "s" : "n", d.espera >= 120 ? `Esperou ${Math.round(d.espera/60)} min no ponto` : "Sem espera vista no ponto")
    + (!d.gps.length ? "" : j ? prova("s", `O ônibus ${esc(j.id)} da ${esc(j.linha)} fez o mesmo caminho junto, com até ${j.min} min de diferença`)
      : d.vistas.length ? prova("n", `Nenhum ônibus da ${esc(juntar(d.vistas, "ou"))} foi visto fazendo este caminho junto`)
      : prova("", "O app não tem ônibus gravado nessa hora para comparar"))
    + (r ? prova(r.ok ? "s" : "n", `A ${esc(r.linha)} costuma levar ${r.min} min nessa hora, e aqui foram ${d.vel[2]}`) : "");
  return `<div class="mv"><div class="mv-m" data-mv="${esc(k)}" id="mv-${onde}${i}"></div>${d.sem_gps ? `<p class="hint">${d.sem_gps === "fora" ? "O Home Assistant não respondeu, então falta o caminho do GPS." : "O Home Assistant não tem mais o GPS desta viagem. O mapa mostra só a rota da linha."}</p>` : ""}
    ${meio}${d.vel ? `<div class="mv-n">${num(d.vel[0], "km/h", "Média")}${num(d.vel[1], "km/h", "Pico")}${num(d.vel[2], "min", "No caminho")}</div>` : ""}${provas}</div>`;
}
function mvDesenhar(){
  Object.keys(mvMapas).forEach(id=>{ if (!document.body.contains(mvMapas[id].getContainer())){ mvMapas[id].remove(); delete mvMapas[id]; } });
  document.querySelectorAll("#ro-corpo .mv-m").forEach(el=>{
    const d = mvD[el.dataset.mv];
    if (!d || !d.ok || mvMapas[el.id] || !el.offsetWidth) return;
    // com um dedo a página rola; o mapa anda com dois dedos ou com o mouse
    const m = mvMapas[el.id] = L.map(el, {zoomControl:false, dragging:!L.Browser.mobile, scrollWheelZoom:false, zoomSnap:.25});
    m.fitBounds(L.latLngBounds([...d.gps, ...d.rota, d.sobe, d.desce]), {paddingTopLeft:[52,48], paddingBottomRight:[52,48], animate:false});
    L.tileLayer(BASE + "api/tile/{z}/{x}/{y}.png", {maxZoom:19, attribution:"© OpenStreetMap"}).addTo(m);
    if (d.rota.length) L.polyline(d.rota, {color:"#8b93a1", weight:7, opacity:.55, interactive:false}).addTo(m);
    if (d.gps.length) L.polyline(d.gps, {color:"#ffb224", weight:3.5, interactive:false}).addTo(m);
    d.gps.forEach(p=>L.circleMarker(p, {radius:4.5, color:"#14161a", weight:1.5, fillColor:"#ffb224", fillOpacity:1, interactive:false}).addTo(m));
    const cima = d.sobe[0] > d.desce[0];
    [[d.sobe, "subiu "+fmtHora(d.i), cima], [d.desce, "desceu "+fmtHora(d.f), !cima]].forEach(([p, txt, c])=>L.circleMarker(p, {radius:7, color:"#fff", weight:3, fillColor:"#2f7bff", fillOpacity:1, interactive:false})
      .addTo(m).bindTooltip(txt, {permanent:true, direction:c ? "top" : "bottom", offset:[0, c ? -6 : 6]}));
  });
}
/* cada viagem com o motivo: segue uma linha? esperou no ponto? */
const roCerta = v => v.chance >= rotinaD.certa;
const roMin = v => Math.max(1, Math.round((v.f-v.i)/60));
function htmlVista(p, v, sel){
  const st = v.resposta === "nao" ? "Não era ônibus" : v.resposta === "sim" || roCerta(v) ? '<b class="ro-ok">De ônibus</b>' : '<b class="ro-du">Foi de ônibus?</b>';
  const ls = v.linhas.length > 3 ? v.linhas.slice(0,3).join(", ")+` e mais ${v.linhas.length-3}` : juntar(v.linhas, "ou");
  return `<button type="button" class="li ro-v${sel?" sel":""}" aria-expanded="${sel}" onclick="roAbrir('${esc(p.id)}',${v.i})"><span class="hr">${fmtHora(v.i)}</span>
    <span class="c"><b class="q">${pontoDe(v.b)}</b><span class="meta">Saindo de ${pontoDe(v.a)}</span><span class="meta">${st}${v.resposta === "nao" ? "" : `, ${esc(ls)}`}</span></span>
    <span class="fim"><span class="mi">${roMin(v)} <small>min</small></span></span></button>`;
}
function htmlDetalhe(p, v){
  const b = (acao, txt, sec) => `<button class="bt${sec?" sec":""}" type="button" onclick="responderVista('${esc(p.id)}',${v.i},'${acao}')">${txt}</button>`;
  const esp = Math.round(v.espera/60), par = (nome, h, sub) => `<div class="pr"><span class="lh"><span class="c">${nome}</span><span class="fim">${h}</span></span><span class="meta">${sub}</span></div>`;
  return `<div class="ro-d">${htmlMapaVista(p.id, v.i, "v", `<div class="ro-t">${par(pontoDe(v.b), fmtHora(v.f), "Desceu")}${par(pontoDe(v.a), fmtHora(v.i), v.espera >= 120 ? `Subiu, depois de ${esp} min no ponto` : "Subiu")}</div>`)}
    ${v.resposta ? "" : `<p class="meta" style="margin:8px 0 0">Pela conta do app, ${v.chance}% de chance de ter sido ônibus.</p>`}
    ${v.resposta ? `<div class="no"><span class="c" style="flex:1">Você disse que ${v.resposta==="nao" ? "não era" : "era"} ônibus${v.so_esta ? ". Vale só para esta viagem" : " neste caminho"}.</span></div><div class="bts">${b("desfazer", "Desfazer", true)}</div>`
      : roCerta(v) ? `<div class="bts">${b("nao", "Não foi de ônibus", true)}</div>`
      : `<div class="ro-q">Foi de ônibus?</div><div class="bts">${b("sim", "Sim, de ônibus")}${b("nao", "Não", true)}</div>`}</div>`;
}
function roDia(ts){
  const d = new Date(ts*1000), dia = x => new Date(x).toDateString(), hoje = agoraSrv()*1000;
  return dia(d)===dia(hoje) ? "Hoje" : dia(d)===dia(hoje-864e5) ? "Ontem" : maiuscula(DIA_NOME[(d.getDay()+6)%7])+", "+d.toLocaleDateString("pt-BR",{day:"2-digit",month:"2-digit"});
}
function renderTelaRotinas(){
  const el = document.getElementById("ro-corpo"), ps = est.pessoas||[];
  if (!rotinaD) return porHtml(el, rotinaErro ? '<p class="hint">Não deu para carregar. Volte e abra de novo.</p>' : ESQUELETO);
  if (!est.pessoas) return porHtml(el, ESQUELETO);
  if (!ps.length) return porHtml(el, `<div class="card"><div class="st">Ninguém cadastrado</div><p class="meta" style="margin:6px 0 0">Adicione quem anda de ônibus em Mais, Pessoas.</p></div>`);
  const eu = rotinaD.pessoas.find(p=>p.eu), q = ps.find(x=>x.id===roPes) || ps.find(x=>eu && x.id===eu.id) || ps[0];
  const p = rotinaD.pessoas.find(x=>x.id===q.id), todas = rotinaMais[q.id];
  let h = ps.length < 2 ? "" : `<div class="sg" role="group" aria-label="De quem">${ps.map(x=>`<button type="button" class="${x===q?"on":""}" aria-pressed="${x===q}" onclick="roPes='${esc(x.id)}';renderTelaRotinas()">${esc(x.nome)}</button>`).join("")}</div>`;
  if (rotinaD.sem_cidade) h += caixa("ale", "O app ainda está guardando os caminhos das linhas da cidade. Sem eles, não reconhece viagens.", "am");
  if (p){
    const pede = p.rotinas.filter(r=>r.estado==="sugerir" || r.estado==="perguntar"), resto = p.rotinas.filter(r=>!pede.includes(r));
    if (pede.length) h += `<div class="sec">Esperando você</div><div class="ro-2c">${pede.map(r=>htmlRotina(p, r)).join("")}</div>`;
    const vs = [...p.viagens].sort((a,b)=>b.i-a.i).slice(0, todas ? 99 : 5), lado = RO_LADO();
    if (vs.length){
      const sel = p.viagens.find(v=>v.i===roSel[p.id]) || (lado ? vs.find(v=>!v.resposta && !roCerta(v)) || vs[0] : null);
      let dia = "", lista = "";
      vs.forEach(v=>{ const d = roDia(v.i); if (d !== dia){ lista += (dia ? "</div>" : "")+`<div class="sec">${d}</div><div class="gr">`; dia = d; } lista += htmlVista(p, v, v===sel) + (v===sel && !lado ? htmlDetalhe(p, v) : ""); });
      lista += "</div>" + (p.viagens.length > 5 ? `<button class="bt lk" type="button" onclick="rotinaMais['${esc(q.id)}']=${!todas};renderTelaRotinas()">${todas ? "Mostrar menos" : `Ver as ${p.viagens.length} viagens`}</button>` : "");
      h += `<h2 class="ro-h">Viagens</h2>` + (lado ? `<div class="ro-2"><div>${lista}</div><div class="gr lado">${htmlDetalhe(p, sel)}</div></div>` : lista);
    } else h += `<p class="hint">${!q.entidade ? "Sem posição: escolha de onde ela vem em Pessoas." : p.lido ? "Nenhuma viagem de ônibus reconhecida ainda." : "Lendo os últimos dias do Home Assistant. Leva alguns minutos."}</p>`;
    if (resto.length) h += `<h2 class="ro-h">Rotinas que o app já viu</h2><div class="ro-2c">${resto.map(r=>htmlRotina(p, r)).join("")}</div>`;
  }
  porHtml(el, h + `<div class="sec">Aprendizado</div><div class="gr"><div class="li"><span class="c"><b>Aprender as rotinas</b><span class="meta">Desligar apaga o que foi aprendido</span></span>
        <button type="button" class="sw" role="switch" aria-checked="${!!p}" aria-label="Aprender as rotinas de ${esc(q.nome)}" onclick="alternarAprender('${esc(q.id)}')"></button></div></div>
    <p class="meta" style="margin:10px 2px 0">O app guarda só pontos e horas, nunca o caminho do GPS. O mapa é lido do Home Assistant quando você abre a viagem.</p>`);
  setTimeout(mvDesenhar, 0);
}
async function alternarAprender(id){
  const p = est.pessoas.find(x=>x.id===id); if (!p) return;
  let r; try { r = await api("/api/pessoas", {pessoa:{...p, aprender:p.aprender===false}}); } catch(e){ r = {}; }
  if (r.ok) p.aprender = p.aprender===false;
  await carregarRotinas();
  if (!r.ok) msg("ro-msg", r.erro||"Não consegui salvar. Tente de novo.", false);
}


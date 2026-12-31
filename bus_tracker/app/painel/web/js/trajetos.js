/* ------------------------------------------------ trajetos
   `tj` é o trajeto aberto na edição. Tudo na tela é desenhado a partir dele. */
const TJ_VAZIO = () => ({id:null, ativo:true, pessoa:"", linhas:new Set(), destino:null, ponto:null, tipo:"liberado",
  horarios:[""], dias:[0,1,2,3,4], zona:"", limite:"", avisar:{}, sujo:false});
let tj = TJ_VAZIO();
const DIA_LETRA = ["S","T","Q","Q","S","S","D"], DIA_NOME = ["segunda","terça","quarta","quinta","sexta","sábado","domingo"];
const TJ_TIPOS = [["liberado","Fico livre"], ["ponto","Ônibus passa"], ["chegar","Quero chegar"]];
const elTr = id => document.getElementById(id);
const nomePessoa = id => ((est.pessoas||[]).find(p=>p.id===id)||{}).nome || "";
const nomeZona = z => (((est.ha&&est.ha.zonas)||[]).find(x=>x.entity_id===z)||{}).nome || z;
const juntar = (l, fim) => l.length < 2 ? l.join("") : l.slice(0,-1).join(", ")+` ${fim} `+l[l.length-1];
const maiuscula = s => s ? s[0].toUpperCase()+s.slice(1) : s;
function textoDias(d){
  d = [...d].sort(); const k = d.join("");
  if (k === "0123456") return "todos os dias";
  if (d.length > 2 && d[d.length-1]-d[0] === d.length-1) return `de ${DIA_NOME[d[0]]} a ${DIA_NOME[d[d.length-1]]}`;
  if (k === "56") return "sábado e domingo";
  if (d.length === 1) return (d[0] > 4 ? "todo " : "toda ")+DIA_NOME[d[0]];
  return juntar(d.map(x=>DIA_NOME[x]), "e");
}
function novoTrajeto(){
  tj = TJ_VAZIO();
  if ((est.pessoas||[]).length === 1) tj.pessoa = est.pessoas[0].id;
  abrirFormTrajeto();
}
/* há mudança não salva? pergunta antes de trocar de trajeto */
const largarTrajeto = () => !tj.sujo || confirm("Descartar as mudanças deste trajeto?");
function criarTrajeto(){ if (!largarTrajeto()) return; novoTrajeto(); trocarAba("trajeto"); }
function editarTrajeto(id){
  if (id !== tj.id && !largarTrajeto()) return;
  if (id !== tj.id || !tj.sujo) lerTrajeto(id);
  trocarAba("trajeto");
}
function lerTrajeto(id){
  const t = (est.trajetos||[]).find(x=>x.id===id); if (!t) return novoTrajeto();
  tj = {id, ativo:t.ativo!==false, pessoa:t.pessoa||"", linhas:new Set((t.linhas && t.linhas.length) ? t.linhas : t.linha ? [t.linha] : []),
    destino:t.destino && t.destino.lat!=null ? {...t.destino} : null, ponto:t.ponto && t.ponto.lat!=null ? {...t.ponto} : null,
    tipo:t.tipo_horario||"ponto", horarios:(t.horarios||[]).length ? [...t.horarios] : [""], dias:[...(t.dias||[])],
    zona:t.zona_saida||"", limite:t.limite||"", avisar:{...(t.avisar||{})}, sujo:false};
  abrirFormTrajeto();
}
function abrirFormTrajeto(){
  elTr("tr-linha").value = elTr("tr-destino").value = "";
  elTr("tr-pontos").innerHTML = "";
  elTr("tr-msg").className = "aviso";
  document.querySelectorAll("#s-trajeto details").forEach(d=>{ d.open = false; });
  renderZonas(tj.zona); renderAvisar(tj.avisar);
  mudouTrajeto(false);
  carregarDestinos();
}
/* no computador o detalhe já aparece ao lado da lista */
function preverTrajeto(){
  if (EH_CELULAR() || tj.sujo) return;
  const ts = est.trajetos||[];
  if (ts.length && !ts.some(t=>t.id===tj.id)){
    const v = viagens()[0];
    lerTrajeto(((v && ts.find(t=>String(t.id)===v.id)) || ts[0]).id);
    renderTrajetos();
  }
}
function mudouTrajeto(sujo=true){
  if (sujo) tj.sujo = true;
  const P = est.pessoas||[], b = x => `<b>${esc(x)}</b>`;
  const linhas = [...tj.linhas], hs = tj.horarios.filter(Boolean), quem = nomePessoa(tj.pessoa);
  elTr("tr-titulo").textContent = tj.id ? "Editar trajeto" : "Novo trajeto";
  elTr("tr-acoes").style.display = tj.id ? "" : "none";
  // a frase diz o que o trajeto faz, para conferir sem ler campo por campo
  const horas = juntar(hs.map(b), "e"), onde = tj.destino ? " até "+b(ruaComNumero(tj.destino.nome)) : "";
  const onibus = linhas.length ? "da "+juntar(linhas.map(b), "ou") : "do ônibus";
  const plural = hs.length && hs[0].startsWith("01") && hs.length===1 ? "a" : "as", perto = plural==="a" ? "da" : "das", as = plural==="a" ? "à" : "às";
  let frase;
  if (!quem || !tj.destino) frase = `Escolha ${!quem ? "quem vai" : ""}${!quem && !tj.destino ? " e " : ""}${!tj.destino ? "onde desce" : ""}.`;
  else if (!hs.length) frase = `Sem hora marcada: ${b(quem)} vê os ônibus ${onibus}${onde} no mapa, mas não recebe avisos.`;
  else {
    const d = maiuscula(textoDias(tj.dias));
    frase = tj.tipo==="liberado" ? `${d}, quando ${b(quem)} ${tj.zona ? `sair de ${b(nomeZona(tj.zona))} perto ${perto} ${horas}` : `ficar livre ${as} ${horas}`}, avisar ${onibus}${onde}.`
      : tj.tipo==="chegar" ? `${d}, avisar ${b(quem)} ${onibus} para chegar em ${b(ruaComNumero(tj.destino.nome))} ${as} ${horas}.`
      : `${d}, avisar ${b(quem)} ${onibus} que passa no ponto ${as} ${horas}${onde}.`;
  }
  porHtml(elTr("tr-frase"), `<span>${frase}</span>`);
  const nada = t => `<span class="amt">${t}</span>`;
  porHtml(elTr("trv-pessoa"), quem ? esc(quem) : nada("Escolher"));
  porHtml(elTr("trv-linhas"), linhas.length ? esc(juntar(linhas, "e")) : "As que você acompanha");
  porHtml(elTr("trv-destino"), tj.destino ? esc(ruaComNumero(tj.destino.nome)) : nada("Escolher"));
  porHtml(elTr("trv-ponto"), tj.ponto ? esc(ruaComNumero(tj.ponto.nome)) : "Ponto mais perto");
  porHtml(elTr("trv-avisar"), tj.avisar.notify ? esc(tj.avisar.nome)+(tj.avisar.modo==="sempre" ? ", em toda viagem" : ", quando eu tocar") : "Ninguém");
  porHtml(elTr("trv-limite"), tj.limite ? "Até "+esc(tj.limite) : "Sem limite");
  porHtml(elTr("tr-pessoas"), P.length ? P.map(p=>`<button type="button" class="chip${p.id===tj.pessoa?" on":""}" aria-pressed="${p.id===tj.pessoa}" onclick="escolherPessoa('${esc(p.id)}')">${esc(p.nome)}</button>`).join("")
    : `<button type="button" class="bt sec sm" onclick="novaPessoa(true);trocarAba('pessoas')">Adicionar pessoa</button>`);
  porHtml(elTr("tr-linhas"), linhas.map(s=>`<button type="button" class="chip on" data-l="${esc(s)}" title="Tirar a linha ${esc(s)}" onclick="tirarLinhaTrajeto(this.dataset.l)"><b>${esc(s)}</b><span class="uma">${esc(nomeLinha(s))}</span>${ic("close","ic x")}</button>`).join(""));
  porHtml(elTr("tr-dias"), DIA_LETRA.map((l,i)=>`<button type="button" class="chip${tj.dias.includes(i)?" on":""}" aria-label="${DIA_NOME[i]}" aria-pressed="${tj.dias.includes(i)}" onclick="alternarDia(${i})">${l}</button>`).join(""));
  porHtml(elTr("tr-tipo"), TJ_TIPOS.map(([k,t])=>`<button type="button" class="${k===tj.tipo?"on":""}" aria-pressed="${k===tj.tipo}" onclick="tj.tipo='${k}';mudouTrajeto()">${t}</button>`).join(""));
  porHtml(elTr("tr-horas"), tj.horarios.map((h,i)=>`<span class="tr-h"><input type="time" value="${esc(h)}" aria-label="Horário ${i+1}" onchange="tj.horarios[${i}]=this.value;mudouTrajeto()">${
      tj.horarios.length>1 ? `<button type="button" class="btn-x" title="Tirar este horário" onclick="tj.horarios.splice(${i},1);mudouTrajeto()">${ic("close")}</button>` : ""}</span>`).join("")
    + `<button type="button" class="bt sec sm" onclick="tj.horarios.push('');mudouTrajeto()">Outro horário</button>`);
  elTr("tr-tipo-hint").textContent = {liberado: tj.zona ? `Começa quando a pessoa sair de ${nomeZona(tj.zona)}, de 90 min antes até 3 h depois da hora. Se ela não foi lá no dia, não avisa.` : "Pega o próximo ônibus depois dessa hora.",
    ponto:"A hora em que o ônibus passa no ponto onde a pessoa pega.", chegar:"O app procura o ônibus que chega a tempo."}[tj.tipo];
  elTr("tr-zona-cx").style.display = tj.tipo==="liberado" ? "" : "none";
  elTr("tr-limite").value = tj.limite;
  const comContato = !!tj.avisar.notify;
  elTr("tr-avisar-modo").style.display = comContato ? "" : "none";
  porHtml(elTr("tr-avisar-modo"), [["perguntar","Quando eu tocar"],["sempre","Em toda viagem"]].map(([k,t])=>`<button type="button" class="${k===(tj.avisar.modo||"perguntar")?"on":""}" onclick="tj.avisar.modo='${k}';mudouTrajeto()">${t}</button>`).join(""));
  elTr("tr-salvar").disabled = !!tj.id && !tj.sujo;
  desenharTrajeto();
}
function escolherPessoa(id){ tj.pessoa = id; elTr("trd-pessoa").open = false; mudouTrajeto(); }
function alternarDia(i){
  tj.dias = tj.dias.includes(i) ? tj.dias.filter(x=>x!==i) : [...tj.dias, i].sort();
  if (!tj.dias.length) tj.dias = [i];            // sem dia nenhum o app entenderia "todos"
  mudouTrajeto();
}
/* só vale ponto que existe: da lista da linha ou tocado no mapa */
function digitouDestino(){
  const el = elTr("tr-destino"), v = el.value.trim(), p = destinosLinha.find(x=>x.nome===v);
  if (!v) return;
  if (!p || p.lat == null) return msg("tr-msg", tj.linhas.size ? "Escolha um ponto da lista ou toque em Escolher no mapa." : "Escolha a linha primeiro, ou toque em Escolher no mapa.", false);
  definirDestino(p);
}
function definirDestino(p){
  tj.destino = {cod: p.cod != null ? String(p.cod) : "", nome: p.nome, lat: p.lat, lon: p.lon};
  elTr("tr-destino").value = "";
  elTr("trd-destino").open = false;
  mudouTrajeto();
}
function renderZonas(sel){
  const zonas = [...((est.ha&&est.ha.zonas)||[])];
  if (sel && !zonas.some(z=>z.entity_id===sel)) zonas.push({entity_id:sel, nome:sel});
  const el = elTr("tr-zona");
  el.innerHTML = '<option value="">Qualquer lugar, só pela hora</option>' + zonas.map(z=>`<option value="${esc(z.entity_id)}">${esc(z.nome)}</option>`).join("");
  el.value = sel||"";
}
const nomeCelular = n => n.dono ? `${n.dono} (${n.nome})` : n.nome;
function renderAvisar(sel){
  const el = elTr("tr-avisar"), atual = String((sel && sel.notify)||"").replace("notify.","");
  const lista = [...((est.ha&&est.ha.notificacoes)||[])];
  if (atual && !lista.some(n=>n.servico===atual)) lista.push({servico:atual, nome:sel.nome+", não está no Home Assistant"});
  el.innerHTML = '<option value="">Ninguém</option>' + lista.map(n=>`<option value="${esc(n.servico)}">${esc(nomeCelular(n))}</option>`).join("");
  el.value = atual;
}
function mudouAvisar(){
  const v = elTr("tr-avisar").value, n = ((est.ha&&est.ha.notificacoes)||[]).find(x=>x.servico===v)||{};
  tj.avisar = v ? {notify:v, nome:n.dono||n.nome||tj.avisar.nome||v, modo:tj.avisar.modo||"perguntar"} : {};
  mudouTrajeto();
}
const corpoTrajeto = () => ({id:tj.id, ativo:tj.ativo, pessoa:tj.pessoa, linhas:[...tj.linhas], tipo_horario:tj.tipo, destino:tj.destino||{},
  dias:tj.dias, horarios:tj.horarios.filter(Boolean), ponto:tj.ponto, zona_saida:tj.tipo==="liberado" ? tj.zona : "", limite:tj.limite, avisar:tj.avisar.notify ? tj.avisar : {}});
async function sugerirPontosTrajeto(){
  if (!tj.pessoa) return msg("tr-msg", "Escolha quem vai antes de ver os pontos.", false);
  if (!tj.destino) return msg("tr-msg", "Escolha onde desce antes de ver os pontos.", false);
  const cx = elTr("tr-pontos"), bt = elTr("tr-sugerir"), de = tj;
  bt.disabled = true; cx.innerHTML = ESQUELETO;
  let r; try { r = await api("/api/trajeto_candidatos", {trajeto:corpoTrajeto()}); } catch(e){ r = null; }
  bt.disabled = false;
  if (de !== tj) return;
  if (!r || !r.ok){ cx.innerHTML = ""; return msg("tr-msg", (r&&r.erro)||"Não consegui calcular os pontos. Tente de novo.", false); }
  tj.pontos = r.pontos||[];
  renderPontosTrajeto();
}
function renderPontosTrajeto(){
  const ps = tj.pontos||[], e = p => tj.ponto && Math.abs(tj.ponto.lat-p.lat)<1e-5 && Math.abs(tj.ponto.lon-p.lon)<1e-5;
  const li = (on, t, sub, i) => `<button type="button" class="li" aria-pressed="${!!on}" onclick="fixarPonto(${i})"><span class="mk${on?" on":""}"></span><span class="c"><b>${t}</b><span class="meta">${sub}</span></span></button>`;
  elTr("tr-pontos").innerHTML = li(!tj.ponto, "Ponto mais perto", "O app escolhe na hora", -1)
    + (ps.length ? ps.map((p,i)=>li(e(p), esc(ruaComNumero(p.nome)), `Linha ${esc(p.linha)}, ${fmtDist(p.dist_m)} a pé`, i)).join("") : '<div class="vazio">Nenhum ponto no sentido do destino agora.</div>');
}
function fixarPonto(i){
  const p = i < 0 ? null : tj.pontos[i];
  tj.ponto = p ? {nome:p.nome, cod:p.cod||"", lat:p.lat, lon:p.lon} : null;
  renderPontosTrajeto(); mudouTrajeto();
}
function cancelarEdicaoTrajeto(){
  if (!largarTrajeto()) return;
  tj.sujo = false;
  if (tj.id) lerTrajeto(tj.id); else novoTrajeto();
  trocarAba("trajetos");
}
async function salvarTrajeto(){
  if (!tj.pessoa){ elTr("trd-pessoa").open = true; return msg("tr-msg", "Escolha quem vai.", false); }
  if (!tj.destino){ elTr("trd-destino").open = true; return msg("tr-msg", "Escolha onde desce.", false); }
  const bt = elTr("tr-salvar"); bt.disabled = true; bt.textContent = "Salvando…";
  let r; try { r = await api("/api/trajetos", {trajeto:corpoTrajeto()}); } catch(e){ r = {}; }
  bt.disabled = false; bt.textContent = "Salvar";
  if (!r.ok) return msg("tr-msg", r.erro||"Não consegui salvar. Tente de novo.", false);
  tj.sujo = false;
  const id = (r.trajeto||{}).id || tj.id;
  await carregarEstado(); carregarRotinas();
  lerTrajeto(id);
  trocarAba("trajetos");
  msg("tr-lista-msg", "Trajeto salvo.");
  carregarMapa();
}
async function apagarTrajeto(){
  if (!tj.id) return;
  try { await api("/api/trajetos/"+tj.id, {}); } catch(e){ return msg("tr-msg", "Não consegui excluir. Tente de novo.", false); }
  novoTrajeto();
  await carregarEstado();
  trocarAba("trajetos"); carregarMapa();
}
async function testarTrajeto(){
  if (tj.sujo) return msg("tr-msg", "Salve as mudanças antes de testar.", false);
  let r; try { r = await api("/api/trajeto_teste", {id:tj.id, pessoa:tj.pessoa}); } catch(e){ r = {}; }
  msg("tr-msg", r.ok ? "Aviso enviado. Confira o celular." : (r.erro||"Não deu para testar."), !!r.ok);
}
/* liga e desliga na própria lista, sem abrir o trajeto */
async function ligarTrajeto(id, ev){
  ev.stopPropagation();
  const t = (est.trajetos||[]).find(x=>x.id===id); if (!t) return;
  t.ativo = !t.ativo; renderTrajetos();
  let r; try { r = await api("/api/trajetos", {trajeto:t}); } catch(e){ r = {}; }
  if (!r.ok){ t.ativo = !t.ativo; renderTrajetos(); return msg("tr-lista-msg", r.erro||"Não consegui salvar. Tente de novo.", false); }
  if (tj.id === id) tj.ativo = t.ativo;
  carregarMapa();
}
/* quando ele avisa de novo: "Hoje", "Amanhã" ou o dia da semana */
function proximaVez(t){
  const d = new Date(agoraSrv()*1000), hoje = (d.getDay()+6)%7, hm = String(d.getHours()).padStart(2,"0")+":"+String(d.getMinutes()).padStart(2,"0");
  const ult = (t.horarios||[]).slice(-1)[0];
  if (!ult) return "Sem hora, não avisa";
  for (let i=0; i<8; i++) if ((t.dias||[]).includes((hoje+i)%7) && (i || ult >= hm)) return i===0 ? "Hoje" : i===1 ? "Amanhã" : maiuscula(DIA_NOME[(hoje+i)%7]);
  return "";
}
function situacaoTrajeto(t){
  if (!t.ativo) return {txt:"Desligado"};
  const v = viagens().find(x=>x.id===String(t.id)), live = trajetosLive.find(x=>String(x.id)===String(t.id))||{};
  if (v && !v.semHora){
    if (v.estado==="bordo") return {txt:"No ônibus", on:1};
    if (v.estado==="outro") return {txt:"Em outro transporte", on:1};
    if (v.estado==="pergunta") return {txt:"Pegou o ônibus?", on:1};
    if (v.estado==="procurando") return {txt:"Procurando ônibus", on:1};
    const h = horasDa(v), foi = v.noPonto || (v.r && ["indo","ponto","chegando"].includes(v.r.fase));
    if (semDados()) return {on:1, linha:v.b.linha, txt:foi ? "Passa às "+fmtHora(h.passa) : (quemE(v) ? "Sai às " : "Saia às ")+fmtHora(h.sair)};
    return {on:1, linha:v.b.linha, cls:v.b.risco==="perdeu" ? "ruim" : v.b.risco==="correr" ? "medio" : "bom",
      txt: v.b.risco==="perdeu" && !foi ? "Não dá tempo" : foi ? daquiA(h.passa, "Passa em", "Passa agora", "Passa às") : saiaDe(v, h.sair)};
  }
  if (live.chegou) return {txt:"Chegou", cls:"bom"};
  if (live.agora && live.longe) return {txt:"Ponto longe demais"};
  return {txt:proximaVez(t)};
}
function renderTrajetos(){
  const el = elTr("lista-trajetos-cad"), lista = est.trajetos||[];
  if (!lista.length) return porHtml(el, `<div class="card"><div class="st">Nenhum trajeto ainda</div><p class="meta" style="margin:6px 0 14px">Diga onde você desce e a que horas. O app avisa a hora de sair.</p>
    <button class="bt larga" type="button" onclick="criarTrajeto()">Criar o primeiro</button></div>`);
  const grupos = {};
  lista.forEach(t=>{ (grupos[t.pessoa] = grupos[t.pessoa]||[]).push(t); });
  const aberto = document.body.dataset.aba==="trajetos" && !EH_CELULAR() ? tj.id : null;
  porHtml(el, Object.keys(grupos).map(pid=>`<div class="sec">${esc(nomePessoa(pid)||pid)}</div>` + grupos[pid].map(t=>{
    const s = situacaoTrajeto(t), hs = t.horarios||[], z = t.zona_saida;
    const quando = {liberado: z ? "Quando sair de "+nomeZona(z) : "Quando ficar livre", ponto:"Hora em que o ônibus passa", chegar:"Hora de chegar lá"}[t.tipo_horario||"ponto"];
    const linhas = t.linhas && t.linhas.length ? t.linhas : [];
    const dias = `<span class="dias" role="img" aria-label="${textoDias(t.dias||[])}">${DIA_LETRA.map((l,i)=>`<i class="${(t.dias||[]).includes(i)?"on":""}">${l}</i>`).join("")}</span>`;
    return `<div class="card tj${s.on?" on":""}${t.id===aberto?" sel":""}${t.ativo?"":" off"}"><div class="lh"><button type="button" class="tj-a" aria-label="Abrir trajeto" onclick="editarTrajeto('${esc(t.id)}')"></button>
        <span class="mi">${hs.length ? esc(hs.slice(0,2).join(", "))+(hs.length>2 ? ` <small>+${hs.length-2}</small>` : "") : "Sem hora"}</span>${hs.length < 2 && hs.length ? dias : ""}
        <button type="button" class="sw fim" role="switch" aria-checked="${!!t.ativo}" aria-label="Trajeto ligado" onclick="ligarTrajeto('${esc(t.id)}',event)"></button></div>
      <div class="st">${esc(ruaComNumero((t.destino||{}).nome)||"Sem destino")}</div><div class="meta">${esc(quando)}</div>${hs.length < 2 && hs.length ? "" : `<div class="lh tj-p">${dias}</div>`}
      <div class="lh tj-p v">${linhas.length ? `<span class="c">${linhas.slice(0,3).map(l=>linhaComNome(l, s.linha===l?" a":"")).join("")}${linhas.length>3 ? `<span class="meta">e mais ${linhas.length-3}</span>` : ""}</span>` : '<span class="meta">Linhas que você acompanha</span>'}
        <span class="fim ${s.cls||"meta"}">${esc(s.txt)}</span></div></div>`;
  }).join("")).join(""));
}
/* no computador, o mapa ao lado mostra o trajeto aberto. A rota vem do que o app já guardou
   da linha: nenhuma consulta a mais à cidade */
const rotaDoTrajeto = {};
let tjVisto = "";
async function buscarRotaTrajeto(chave, linhas, d){
  rotaDoTrajeto[chave] = [];
  const fim = s => _semAcento(nomeBonito(s));
  try {
    const lista = await listarItinerarios();
    const servem = lista.filter(x=>!linhas.length || linhas.some(l=>mesmaLinha(l, x.linha))).sort((a,b)=>(fim(b.para)===fim(d.nome))-(fim(a.para)===fim(d.nome)) || b.viagens-a.viagens);
    for (const it of servem.slice(0,3)){
      const r = await api("/api/aprendizado?id="+encodeURIComponent(it.id), null, true), D = r && r.detalhe;
      if (!D || !D.ok || r.id !== it.id) continue;
      const pts = D.trechos.flatMap((t,i)=>i ? t.pts.slice(1) : t.pts);
      let m = 1e9, k = -1; pts.forEach((p,i)=>{ const x = distM(p,[d.lat,d.lon]); if (x < m){ m = x; k = i; } });
      if (m < 80 && k > 1){ rotaDoTrajeto[chave] = pts.slice(0, k+1); break; }
    }
  } catch(e){ delete rotaDoTrajeto[chave]; return; }
  desenharTrajeto();
}
function desenharTrajeto(){
  if (!mapa || document.body.dataset.aba !== "trajetos" || !MAPA_AO_LADO() || marcandoDestino) return;
  destaqueLayer.clearLayers(); camadaOutros.clearLayers(); foraDoOnibus = []; desenharPessoas();
  const d = tj.destino, live = trajetosLive.find(x=>String(x.id)===String(tj.id))||{};
  if (!d) return;
  const linhas = [...tj.linhas], chave = linhas.join()+"|"+d.lat+","+d.lon;
  if (!rotaDoTrajeto[chave]) buscarRotaTrajeto(chave, linhas, d);
  const pega = tj.ponto || live.ponto;
  let pts = rotaDoTrajeto[chave]||[];
  if (pega && pts.length){          // do ponto em diante, que é o que a pessoa anda de ônibus
    let m = 1e9, k = 0; pts.forEach((p,i)=>{ const x = distM(p,[pega.lat,pega.lon]); if (x < m){ m = x; k = i; } });
    if (m < 150) pts = pts.slice(k);
  }
  linhaRota(pts, "r-bus", destaqueLayer);
  marcaDestino(d, camadaOutros);
  if (pega && pega.lat != null) L.marker([pega.lat,pega.lon], {icon:icone(htmlMarcaPonto("eu", "Pega aqui"))}).addTo(camadaOutros);
  const visto = chave+pts.length+(pega ? pega.lat : "");
  if (visto === tjVisto) return;
  tjVisto = visto;
  const todos = [...pts, [d.lat,d.lon], ...(pega && pega.lat != null ? [[pega.lat,pega.lon]] : [])];
  setTimeout(()=>{ mapa.invalidateSize(); mapa.fitBounds(L.latLngBounds(todos), {padding:[60,60], maxZoom:15}); }, 100);
}

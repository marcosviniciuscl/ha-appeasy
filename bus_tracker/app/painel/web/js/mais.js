/* ------------------------------------------------ linhas
   A lista junta o que está na rua agora e o que o app já viu de cada linha. */
const normLinha = s => String(s||"").replace(/^0+/,"").toUpperCase() || "0";
const siglaBonita = s => ((est.linhas||[]).find(l=>normLinha(l.sigla)===normLinha(s))||{}).sigla || String(s);
let trajetosLive = [];   // estado ao vivo dos trajetos (de /api/mapa)
let rastreiosLive = [];  // rastreios ativos (para mostrar "a bordo")
function linhasAcompanhadas(){
  const m = new Map();
  [...((est.mapa||{}).onibus||[]), ...(est.linhas_observadas||[]), ...(est.trajetos||[]).filter(t=>t.ativo).flatMap(t=>t.linhas||[]), ...linhasAprendidas().map(x=>x.l)]
    .forEach(s=>{ if (!m.has(normLinha(s))) m.set(normLinha(s), siglaBonita(s)); });
  return [...m.values()].sort();
}
const fimDaLinha = s => /^unnamed road/i.test(String(s||"")) ? "Fim da linha" : ruaComNumero(s);
/* um sentido por destino: o itinerário mais usado de cada um */
function sentidosDaLinha(l){
  const vistos = new Map();
  (apItens||[]).filter(x=>mesmaLinha(x.linha, l)).forEach(x=>{
    const k = fimDaLinha(x.para), a = vistos.get(k);
    if (!a || x.viagens > a.viagens) vistos.set(k, x);
  });
  const todos = [...vistos.values()].sort((a,b)=>b.viagens-a.viagens), com = todos.filter(x=>x.viagens);
  return com.length ? com : todos.slice(0, 2);
}
function carregarOnibus(){
  renderLinhas();
  listarItinerarios().then(renderLinhas);
}
function renderLinhas(){
  const el = document.getElementById("lista-linhas"), linhas = linhasAcompanhadas(), bus = (mapaD||{}).onibus||[];
  if (!linhas.length) return porHtml(el, `<div class="card"><div class="st">Nenhuma linha ainda</div><p class="meta" style="margin:6px 0 0">Procure uma linha acima. O app passa a mostrar os ônibus dela e a aprender os horários de verdade.</p></div>`);
  const aberta = !EH_CELULAR() && document.body.dataset.aba==="linhas" ? ap.linha : "";
  const apr = linhasAprendidas();
  porHtml(el, '<div class="sec">Você acompanha</div>' + linhas.map(l=>{
    const meuApr = apr.filter(x=>mesmaLinha(x.l, l));
    const s = sentidosDaLinha(l), n = (apItens||[]).filter(x=>mesmaLinha(x.linha, l)).reduce((t,x)=>t+x.viagens, 0);
    const meus = bus.filter(b=>mesmaLinha(b.linha, l)).sort((a,b)=>a.sem_sinal-b.sem_sinal);
    const of = nomeLinha(l), fins = s.slice(0,2).map(x=>esc(fimDaLinha(x.para))).filter(x=>x!=="Fim da linha").join(" e ");
    const nome = of ? esc(of) : s.length ? s.slice(0,2).map(x=>esc(fimDaLinha(x.para))).join(", ") : esc(nomeBonito(((est.linhas||[]).find(x=>mesmaLinha(x.sigla, l))||{}).nome)||"Linha "+l);
    return `<div class="card ln-c${aberta && mesmaLinha(aberta,l)?" sel":""}"><button type="button" class="li semb" onclick="abrirLinha('${esc(l)}')"><span class="pt-l g">${esc(l)}</span>
        <span class="c"><b class="q">${nome}</b>${of && fins ? `<span class="meta">Vai para ${fins}</span>` : ""}<span class="meta">${!apItens ? (apItensErro ? "Não consegui ler o que já foi visto" : "Lendo o que já foi visto") : n ? apNum(n,"viagem vista","viagens vistas") : "Ainda não vi nenhuma viagem"}</span></span><span class="ir">${ic("ir")}</span></button>${
      meus.map(b=>{ const it = (apItens||[]).find(x=>x.id===normLinha(b.linha)+"|"+b.cod_it);
        return `<button type="button" class="li" onclick="trocarAba('mapa');selecionarOnibus('${esc(b.id)}')"><i class="dot${b.sem_sinal?" nada":""}" style="margin:0 2px 0 4px"></i><span class="c"><b>${it ? "Indo para "+esc(fimDaLinha(it.para)).replace("Fim da","o fim da") : "Veículo "+esc(b.id)}</b>
          <span class="meta">${b.sem_sinal ? textoSemSinal(b) : b.vel_kmh ? Math.round(b.vel_kmh)+" km/h, posição de agora" : "Parado, posição de agora"}</span></span><span class="ir">${ic("map")}</span></button>`; }).join("")
      || (meuApr.length ? "" : '<p class="meta" style="margin:10px 0 0">Nenhum ônibus na rua agora.</p>')}${meuApr.length ? `<div class="lh" style="margin-top:10px"><span class="tag a">aprendida</span>
        <span class="c meta">Só perto das ${juntar([...new Set(meuApr.map(x=>x.r.horario))], "e")}</span><button class="bt sec sm" type="button" data-l="${esc(meuApr[0].l)}" onclick="tirarAprendida('${esc(meuApr[0].p.id)}',this.dataset.l)">Tirar</button></div>` : ""}</div>`;
  }).join(""));
}
async function salvarLinhas(lista){
  const r = await api("/api/mapa", {onibus:lista});
  if (!r.ok) throw 0;
  est.mapa = r.mapa || {...est.mapa, onibus:lista};
  apItensEm = 0;
  await carregarEstado(); carregarMapa(); carregarOnibus();
}
async function acompanharLinha(){
  const el = document.getElementById("ln-nova"), v = el.value.trim();
  if (!v) return;
  const l = (est.linhas||[]).find(x=>mesmaLinha(x.sigla, v));
  if (!l && (est.linhas||[]).length) return msg("ln-msg", `Não achei a linha ${v} nesta cidade.`, false);
  el.value = ""; el.blur();
  const s = l ? l.sigla : v;
  if (((est.mapa||{}).onibus||[]).some(x=>mesmaLinha(x, s))) return msg("ln-msg", `Você já acompanha a ${s}.`);
  try { await salvarLinhas([...((est.mapa||{}).onibus||[]), s]); msg("ln-msg", `Agora o app acompanha a ${s}.`); }
  catch(e){ msg("ln-msg", "Não consegui salvar. Tente de novo.", false); }
}
async function largarLinha(l){
  try { await salvarLinhas(((est.mapa||{}).onibus||[]).filter(x=>!mesmaLinha(x, l))); trocarAba("onibus"); msg("ln-msg", `A ${l} saiu da lista.`); }
  catch(e){ msg("ln-msg", "Não consegui salvar. Tente de novo.", false); }
}
function abrirLinha(l){
  const s = sentidosDaLinha(l)[0];
  Object.assign(ap, {linha:l, id:s ? s.id : "", faixa:"", parada:null, d:null, paradasAbertas:false});
  trocarAba("aprendizado");
  if (!EH_CELULAR()) renderLinhas();
}

/* ------------------------------------------------ pessoas */
function renderPessoas(){
  const el = document.getElementById("lista-pessoas"), ps = est.pessoas||[], ha = est.ha||{};
  if (!ps.length) return porHtml(el, `<div class="card"><div class="st">Ninguém cadastrado</div><p class="meta" style="margin:6px 0 0">Adicione quem anda de ônibus e o celular que recebe os avisos.</p></div>`);
  porHtml(el, ps.map(p=>{
    const id = esc(p.id), lugar = ((mapaD||{}).lugares||[]).find(x=>x.id===p.id), on = p.ativo!==false, serv = String(p.notify||"").replace("notify.","");
    const cel = (ha.notificacoes||[]).find(n=>n.servico===serv), ent = [...(ha.pessoas||[]), ...(ha.rastreadores||[])].find(x=>x.entity_id===p.entidade);
    const pos = !on ? "Desligada, não recebe avisos" : !lugar ? "Sem posição agora" : lugar.idade_s==null || lugar.idade_s<90 ? "Posição de agora" : "Posição de "+fmtIdade(lugar.idade_s)+" atrás";
    return `<div class="card"><div class="lh"><div class="c"><div class="st">${esc(p.nome)}</div><div class="meta">${pos}</div></div>
        <button type="button" class="sw" role="switch" aria-checked="${on}" aria-label="${esc(p.nome)} recebe avisos" onclick="alternarPessoa('${id}')"></button></div>
      <div style="margin-top:10px"><button type="button" class="li" onclick="editarPessoa('${id}')">${ic("bell")}<span class="c"><b>${esc((cel||{}).nome||serv||"Sem celular")}</b><span class="meta">Recebe os avisos</span></span>${
          p.celular_ok===false ? '<span class="tag e">não existe</span>' : p.celular_ok ? '<span class="tag v">funciona</span>' : `<span class="ir">${ic("ir")}</span>`}</button>
        <button type="button" class="li" onclick="editarPessoa('${id}')">${ic("marker")}<span class="c"><b>${esc((ent||{}).nome||p.entidade||"Escolher")}</b><span class="meta">De onde vem a posição</span></span><span class="ir">${ic("ir")}</span></button></div>
      ${p.celular_ok===false ? `<div class="no vm">${ic("ale")}<span>Este celular não existe no Home Assistant, então nenhum aviso chega. Toque em Editar e escolha um da lista.</span></div>` : ""}
      <div class="bts"><button class="bt sec" type="button" onclick="testarPessoa('${id}')">Enviar teste</button><button class="bt sec" type="button" onclick="editarPessoa('${id}')">Editar</button></div></div>`;
  }).join(""));
}
// o rastreador tem o nome do celular que recebe os avisos, às vezes com "_2" no fim
function rastreadorDoCelular(){
  const cel = document.getElementById("pe-notify").value.trim().replace("notify.","").replace("mobile_app_","");
  return cel && ((est.ha||{}).rastreadores||[]).find(r=>r.tem_gps && r.entity_id.replace("device_tracker.","").replace(/_\d+$/,"") === cel.replace(/_\d+$/,""));
}
function posDoCelular(){
  const c = document.getElementById("pe-entidade"), r = rastreadorDoCelular();
  // trocou de celular: o rastreador do anterior vai junto; um escolhido à mão fica
  if (r && (!c.value.trim() || c.value === c.dataset.auto)) c.value = r.entity_id;
  c.dataset.auto = (r||{}).entity_id||"";
  avisoRastreador();
}
function avisoRastreador(){
  const v = document.getElementById("pe-entidade").value.trim(), r = rastreadorDoCelular();
  document.getElementById("pe-ras").innerHTML = v.startsWith("person.")
    ? `<div class="no am">${ic("ale")}<span class="c">A pessoa do Home Assistant não informa a velocidade, e o app demora mais a perceber o embarque. Prefira o rastreador do celular.</span></div>${r ? `<div class="bts"><button class="bt sec" type="button" onclick="document.getElementById('pe-entidade').value='${esc(r.entity_id)}';avisoRastreador()">Usar ${esc(r.nome)}</button></div>` : ""}`
    : `<p class="hint">Informa a posição e a velocidade, que o app usa para perceber o embarque.</p>`;
}
function formPessoa(p, aberto){
  editandoPessoa = p ? p.id : null;
  document.getElementById("pe-titulo").textContent = p ? "Editar "+p.nome : "Nova pessoa";
  Object.entries({"pe-nome":"nome", "pe-notify":"notify", "pe-entidade":"entidade", "pe-atividade":"atividade"}).forEach(([id,k])=>{ document.getElementById(id).value = (p||{})[k]||""; });
  document.getElementById("pe-entidade").dataset.auto = (rastreadorDoCelular()||{}).entity_id||"";
  avisoRastreador();
  document.getElementById("pe-excluir").style.display = p ? "" : "none";
  const f = document.getElementById("pe-form");
  f.style.display = aberto ? "block" : "none";
  if (aberto) f.scrollIntoView({block:"center", behavior:"smooth"});
}
const novaPessoa = (aberto=false) => formPessoa(null, aberto);
const editarPessoa = id => formPessoa(est.pessoas.find(x=>x.id===id), true);
async function salvarPessoa(){
  const v = id => document.getElementById(id).value.trim(), antes = est.pessoas.find(x=>x.id===editandoPessoa);
  const bt = document.getElementById("pe-salvar"); bt.disabled = true;
  let r; try { r = await api("/api/pessoas", {pessoa:{id:editandoPessoa, nome:v("pe-nome"), notify:v("pe-notify"), entidade:v("pe-entidade"),
    atividade:v("pe-atividade"), ativo:antes ? antes.ativo!==false : true, aprender:!antes || antes.aprender!==false}}); } catch(e){ r = {}; }
  bt.disabled = false;
  if (!r.ok) return msg("pe-msg", maiuscula(r.erro||"não consegui salvar. Tente de novo")+".", false);
  novaPessoa(); msg("pe-msg", "Pessoa salva."); await carregarEstado(); carregarMapa();
}
async function apagarPessoa(){
  if (!editandoPessoa) return;
  try { await api("/api/pessoas/"+editandoPessoa, {}); } catch(e){ return msg("pe-msg", "Não consegui excluir. Tente de novo.", false); }
  novaPessoa(); await carregarEstado(); carregarMapa();
}
async function testarPessoa(id){
  let r; try { r = await api("/api/teste/"+id, {}); } catch(e){ r = {}; }
  msg("pe-msg", r.ok ? "Aviso de teste enviado. Olhe o celular." : maiuscula(r.erro||"não consegui enviar")+".", !!r.ok);
}
async function alternarPessoa(id){
  const p = est.pessoas.find(x=>x.id===id); if (!p) return;
  const era = p.ativo;
  p.ativo = era===false; renderPessoas();
  let r; try { r = await api("/api/pessoas", {pessoa:p}); } catch(e){ r = {}; }
  if (!r.ok){ p.ativo = era; renderPessoas(); return msg("pe-msg", maiuscula(r.erro||"não consegui salvar. Tente de novo")+".", false); }
  carregarMapa();
}

/* ------------------------------------------------ avisos
   Cada toque salva sozinho. [chave, nome, para que serve, passo, menor, maior, unidade] */
const AJ_PASSOS = {
  sair:["avisar_saida_min","Hora de sair","Toca antes e de novo na hora",1,0,20,"min"],
  descer:["aviso_descer_min","Hora de descer","Toca antes e de novo perto do ponto",1,0,15,"min"],
  margem:["margem_embarque_min","Folga no ponto","Chegar antes do ônibus",1,0,30,"min"],
  vel:["velocidade_caminhada_kmh","Velocidade a pé","",.5,1,8,"km/h"],
  dist:["dist_max_embarque_m","Distância até o ponto","Mais longe que isso, não avisa",100,100,10000,"m"],
  max:["max_notificacoes_dia","Avisos por dia","Por pessoa. Com 0, sem limite",10,0,500,""]};
const AJ_CHAVES = {
  ultimo:["aviso_ultimo_onibus","Último ônibus da noite","Nos trajetos com lugar de saída, se você ainda não voltou"],
  parada:["aviso_linha_parada","Linha sem ônibus na rua","No horário do trajeto, quando ela costuma ter"],
  resumo:["resumo_semana","Resumo da semana","Sábado de manhã, sem som"],
  onibus:["perguntar_onibus","Perguntar se estou num ônibus","Com o app aberto, pelo GPS do celular"],
  sim:["simulacao","Não enviar avisos","O app faz todo o resto e anota em Atividade"],
  diag:["diagnostico","Registro detalhado","Anota cada decisão em Atividade"]};
let ajPend = {}, ajTimer = null, ajEnviando = false;
const ajNum = v => (+v||0).toLocaleString("pt-BR");
const aquiAviso = () => !(est.ajustes||{}).perguntar_onibus ? "" : aquiD && !aquiD.pessoa ? '<p class="hint">Não sei quem é você no app. No Home Assistant, ligue o seu usuário à sua pessoa.</p>'
  : aquiNegou ? '<p class="hint">Este celular não deixou ler o GPS. Vale a posição que o Home Assistant recebe, que demora mais.</p>' : "";
function renderAjustes(){
  est.ajustes = {...(est.ajustes||{}), ...ajPend};      // o que ainda está sendo salvo não volta atrás
  const a = est.ajustes, el = document.getElementById("aj-corpo");
  const passo = k => { const [c,nome,sub,,min,max,un] = AJ_PASSOS[k], v = +a[c]||0;
    return `<div class="li"><span class="c"><b class="q">${nome}</b>${sub ? `<span class="meta">${sub}</span>` : ""}</span><span class="ste"><button type="button" aria-label="Diminuir ${nome}" onclick="ajPasso('${k}',-1)"${v<=min?" disabled":""}>−</button><b>${ajNum(v)}${un?" "+un:""}</b><button type="button" aria-label="Aumentar ${nome}" onclick="ajPasso('${k}',1)"${v>=max?" disabled":""}>+</button></span></div>`; };
  const chave = k => { const [c,nome,sub] = AJ_CHAVES[k];
    return `<div class="li"><span class="c"><b class="q">${nome}</b><span class="meta">${sub}</span></span><button type="button" class="sw" role="switch" aria-checked="${!!a[c]}" aria-label="${nome}" onclick="ajMudar('${c}',${!a[c]})"></button></div>`; };
  const abre = (id, icone, tit, sub, dentro) => `<details class="db" id="${id}"><summary class="li">${ic(icone)}<span class="c"><b>${tit}</b><span class="meta">${sub}</span></span><span class="ir">${ic("ir")}</span></summary><div class="dn">${dentro}</div></details>`;
  const abertos = [...el.querySelectorAll("details[open]")].map(x=>x.id), foco = document.activeElement && el.contains(document.activeElement) ? document.activeElement.getAttribute("aria-label") : "";
  const max = +a.max_notificacoes_dia||0;
  porHtml(el, `${a.simulacao ? `<div class="no vm">${ic("ale")}<span><b>Avisos desligados.</b> Nenhum chega ao celular.</span></div>` : ""}<div class="duas">
    <div class="gr">${passo("sair")}${passo("descer")}${passo("margem")}</div>
    <div class="gr">${chave("ultimo")}${chave("parada")}${chave("resumo")}${chave("onibus")}${aquiAviso()}</div>
    <div class="gr">${abre("ajd-pe","walk","Caminhada",`${ajNum(a.velocidade_caminhada_kmh)} km/h, até ${fmtDist(+a.dist_max_embarque_m||0)}`, passo("vel")+passo("dist"))}
      ${abre("ajd-max","bell","Limite por dia", max ? ajNum(max)+" avisos por pessoa" : "Sem limite", passo("max")+'<p class="hint">O app do Home Assistant aceita 500 por dia em cada celular, somando tudo que ele envia. O aviso de descer sai mesmo depois do limite.</p>')}
      ${abre("ajd-diag","cog","Teste e diagnóstico", a.simulacao ? "Os avisos não são enviados" : "Avisos e registro", chave("sim")+chave("diag"))}</div></div>`);
  abertos.forEach(id=>{ const x = document.getElementById(id); if (x) x.open = true; });
  if (foco){ const x = [...el.querySelectorAll("button")].find(b=>b.getAttribute("aria-label")===foco); if (x) x.focus({preventScroll:true}); }
}
function ajPasso(k, d){
  const [c,,,passo,min,max] = AJ_PASSOS[k], v = Math.round((+(est.ajustes||{})[c]||0)/passo + d)*passo;
  ajMudar(c, Math.min(max, Math.max(min, v)));
}
function ajMudar(c, v){
  ajPend[c] = v; ajEstado("Salvando…"); renderAjustes(); renderMais();
  if (c === "marcador_onibus"){ renderMarcador(); refazerMarcas(); }
  if (c === "marcador_pessoas"){ renderMarcador(); desenharPessoas(); }
  if (c === "marcador_pontos"){ renderMarcador(); desenharMapa(); desenharPontos(); }
  if (c === "perguntar_onibus"){ aquiNegou = false; aquiVez(); }
  // em casa a tela não lê o GPS, mas quem liga a opção já responde à permissão neste toque
  if (c === "perguntar_onibus" && v && navigator.geolocation && matchMedia("(pointer:coarse)").matches)
    navigator.geolocation.getCurrentPosition(()=>{}, e=>{ if (e.code === 1){ aquiNegou = true; aquiGps(); renderAjustes(); } }, {maximumAge:60000});
  clearTimeout(ajTimer); ajTimer = setTimeout(ajEnviar, 500);     // junta toques seguidos num envio só
}
function ajEstado(t, cls=""){ ["aj-msg","mk-msg"].forEach(id=>{ const el = document.getElementById(id); el.className = "meta aj-est "+cls; el.textContent = t; }); }
/* qual desenho o ônibus usa no mapa: vale para todos os aparelhos */
/* ônibus, pessoas e pontos ficam numa tela só (pedido do dono): os botões trocam a lista */
let mkQual = "onibus";
const MK_QUAIS = {onibus:["Ônibus", "marcador_onibus", ()=>MARCAS, ()=>marcaEscolhida(), k=>exemplosOnibus(k)],
  pessoas:["Pessoas", "marcador_pessoas", ()=>PESSOAS_MAPA, ()=>pessoasEscolhida(), k=>exemplosPessoas(k)],
  pontos:["Pontos", "marcador_pontos", ()=>PONTOS_MAPA, ()=>pontoEscolhido(), k=>exemplosPonto(k)]};
function renderMarcador(){
  const [nome, chave, lista, atual, exemplos] = MK_QUAIS[mkQual], on = atual(), el = document.getElementById("mk-corpo"), foco = el.contains(document.activeElement);
  porHtml(document.getElementById("mk-qual"), Object.entries(MK_QUAIS).map(([k,[n]])=>`<button type="button" class="${k===mkQual?"on":""}" aria-pressed="${k===mkQual}" onclick="mkQual='${k}';renderMarcador()">${n}</button>`).join(""));
  porHtml(el, `<div class="mk-g" role="radiogroup" aria-label="Desenho: ${nome}">${Object.entries(lista()).map(([k,[t,sub]])=>`<button type="button" role="radio" aria-checked="${k===on}" class="mk-k${k===on?" on":""}" onclick="ajMudar('${chave}','${k}')">
    <span class="lh"><span class="c"><b>${t}</b><span class="meta">${sub}</span></span><i class="mk-o"></i></span>${exemplos(k)}</button>`).join("")}</div>${
    mkQual==="pessoas" ? '<p class="hint">A foto é a da pessoa no Home Assistant. Para trocar, mude lá, em Configurações, Pessoas.</p>' : ""}`);
  if (foco){ const x = el.querySelector('[aria-checked="true"]'); if (x) x.focus({preventScroll:true}); }
}
function exemplosOnibus(k){
  const m = (b, cls, txt) => `<span class="mk-c"><i class="mk-r${cls==="vivo" ? " on" : ""}" style="transform:rotate(${b.rumo-90}deg)"></i><i class="mk-p">${htmlMarca(b, cls, k)}</i><span class="meta">${txt}</span></span>`;
  return `<span class="mk-f">${m({linha:"085", rumo:90}, "vivo", "O seu")}${m({linha:"085", rumo:65, gente:[(est.pessoas||[])[0]||{nome:"V"}]}, "vivo", "A bordo")}${m({linha:"059", rumo:270}, "", "Outro")}${m({linha:"059", rumo:110}, "parado", "Sem sinal")}</span>`;
}
function exemplosPessoas(k){
  const reais = ((mapaD||{}).lugares||[]), ps = (est.pessoas||[]).slice(0,2).map(p=>({id:p.id, nome:p.nome, foto:(reais.find(x=>x.id===p.id)||{}).foto||"", idade_s:20}));
  while (ps.length < 2) ps.push({id:"exemplo"+ps.length, nome:ps.length ? "Outra" : "Você", idade_s:300});
  const m = (q, casa) => `<span class="mk-c"><i class="mk-p">${htmlPessoas(q, k, casa)}</i></span>`;
  return `<span class="mk-f p3 ${k}">${k==="cartao" ? "" : m([ps[0]], false)}${m([ps[1]], false)}${m(ps, true)}</span>`;
}
function exemplosPonto(k){
  const m = (cls, txt, linhas) => `<span class="mk-c"><i class="mk-p">${htmlMarcaPonto(cls, linhas, k)}</i><span class="meta">${txt}</span></span>`;
  return `<span class="mk-f pt ${k}">${m("eu", "O seu")}${m("eu perd", "Não dá tempo")}${m("", "Perto", "085")}${m("mini", "Outros")}</span>`;
}
async function ajEnviar(){
  if (ajEnviando){ ajTimer = setTimeout(ajEnviar, 300); return; }
  const vai = ajPend; ajPend = {}; ajEnviando = true;
  let r; try { r = await api("/api/ajustes", vai); } catch(e){ r = {}; }
  ajEnviando = false;
  if (r.ok){ est.ajustes = r.ajustes || est.ajustes; if (!Object.keys(ajPend).length) ajEstado("Salvo. Cada mudança vale na hora.", "bom"); }
  else { ajEstado("Não consegui salvar. Confira a conexão e toque de novo.", "ruim"); await carregarEstado().catch(()=>{}); }
  renderAjustes(); renderMais(); renderMarcador(); refazerMarcas(); desenharPessoas();
}

/* ------------------------------------------------ consultas à cidade */
const CONSULTA = {posicao:"Posição", previsao:"Previsões", linhas:"Linhas", tracado:"Rotas", paradas:"Pontos", outras:"Outras"};
const CONSULTA_FORA = {caminhada:"Caminho a pé", desenho:"Desenho da rota nas ruas", endereco:"Endereços", vias:"Tipo da rua dos pontos"};
const barra = (nome, pct, valor, on, cls="") => `<div class="ba${on?" on":""} ${cls}"><span class="meta">${nome}</span><i><u style="width:${Math.max(0,Math.min(100,pct)).toFixed(0)}%"></u></i><b>${valor}</b></div>`;
async function carregarConsultas(){
  const el = document.getElementById("consultas");
  if (!el.innerHTML) el.innerHTML = ESQUELETO;
  let d; try { d = await api("/api/consultas"); } catch(e){ el.innerHTML = '<div class="vazio">Não consegui ler a contagem agora.</div>'; return; }
  const n = x => (x||0).toLocaleString("pt-BR"), dias = d.dias||[];
  if (!dias.length){ el.innerHTML = '<div class="vazio">A contagem começa agora.</div>'; return; }
  const hoje = dias.find(x=>x.dia===d.hoje) || {total:0, tipos:{}}, de = m => Object.entries(hoje.tipos).filter(([t])=>m===CONSULTA_FORA ? t in m : !(t in CONSULTA_FORA)).sort((a,b)=>b[1]-a[1]);
  const tipos = de(CONSULTA), fora = de(CONSULTA_FORA), maior = Math.max(1, ...tipos.map(x=>x[1])), pico = Math.max(1, ...dias.map(x=>x.total));
  const dia = x => x.dia===d.hoje ? "Hoje" : maiuscula(new Date(x.dia+"T12:00").toLocaleDateString("pt-BR",{weekday:"short", day:"2-digit", month:"2-digit"}));
  el.innerHTML = `<div class="nu" style="display:block"><b>${n(hoje.total)}</b><span class="meta">hoje, até agora</span></div>
    <div style="margin-top:12px">${tipos.map(([t,q])=>barra(CONSULTA[t]||esc(t), 100*q/maior, n(q), 1)).join("")}</div>
    ${fora.length ? `<p class="hint">Em outros serviços: ${fora.map(([t,q])=>`${CONSULTA_FORA[t].toLowerCase()} ${n(q)}`).join(", ")}.</p>` : ""}
    ${dias.length > 1 ? `<div class="sec">Por dia</div>${dias.map(x=>barra(dia(x), 100*x.total/pico, n(x.total), x.dia===d.hoje)).join("")}` : ""}`;
}
async function renovarCidade(){
  let r; try { r = await api("/api/renovar", {}); } catch(e){ r = {}; }
  msg("cid-msg", r.ok ? "Vou conferir tudo de novo com a cidade." : "Não deu certo. Tente de novo.", !!r.ok);
}

/* ------------------------------------------------ compartilhar aprendizado */
let cpD = null, cpFora = new Set(), cpArq = null;
const cpN = (n, um, varios) => `${n.toLocaleString("pt-BR")} ${n===1?um:varios}`;
const cpDia = d => d.split("-").reverse().join("/");
const cpQuando = ts => new Date(ts*1000).toLocaleDateString("pt-BR");
const cpPeriodo = x => !x.de ? "" : x.de===x.ate ? `, de ${cpDia(x.de)}` : `, de ${cpDia(x.de)} a ${cpDia(x.ate)}`;
const cpNomes = x => (x.linhas.length===1 ? "Linha " : "Linhas ") + x.linhas.map(l=>esc(l.linha)).join(", ");
async function carregarCompartilhar(){
  let d; try { d = await api("/api/compartilhar"); } catch(e){ return; }
  if (d.ok) renderCompartilhar(d);
}
function renderCompartilhar(d){
  cpD = d;
  document.getElementById("cp-linhas").innerHTML = !d.linhas.length ? '<div class="vazio">O app ainda não gravou nada para exportar.</div>'
    : d.linhas.map(l=>`<div class="li"><span class="pt-l">${esc(l.linha)}</span><span class="c"><b class="nl">${esc(nomeLinha(l.linha)||"Linha "+l.linha)}</b><span class="meta">${cpN(l.viagens,"viagem","viagens")}</span></span><button type="button" class="sw" role="switch" aria-checked="${!cpFora.has(l.id)}" aria-label="Linha ${esc(l.linha)} no arquivo" data-l="${esc(l.id)}"></button></div>`).join("")
      + `<p class="hint">Gravado${cpPeriodo(d).slice(1)}. Quem recebe vê estas linhas e em que horas o app estava ligado.</p>`;
  document.querySelectorAll("#cp-linhas .sw").forEach(c=>c.onclick = ()=>{
    cpFora.has(c.dataset.l) ? cpFora.delete(c.dataset.l) : cpFora.add(c.dataset.l);
    renderCompartilhar(cpD);
  });
  document.getElementById("cp-exportar").disabled = !d.linhas.some(l=>!cpFora.has(l.id));
  document.getElementById("cp-importados").innerHTML = [...d.importados].sort((a,b)=>(b.criado||0)-(a.criado||0)).map(x=>{
    const u = x.usadas, repetidas = u ? x.viagens - u.viagens : 0;
    return `<div class="cp-item"><b>${cpNomes(x)}</b><div class="meta">Arquivo de ${cpQuando(x.criado)}, com ${cpN(x.viagens,"viagem","viagens")} e ${cpN(x.comparacoes,"comparação","comparações")}${cpPeriodo(x)}.${
      repetidas > 0 ? ` ${cpN(repetidas,"viagem não conta: o app já tinha visto, ou a rota mudou","viagens não contam: o app já tinha visto, ou a rota mudou")}.` : ""}${
      u && u.mudou.length ? ` Mudou a rota em: ${u.mudou.map(esc).join(", ")}.` : ""}</div>
      <button class="bt sec sm del seg" type="button" data-seg="removerImportado" data-o="${esc(x.origem)}" data-aviso="Sai tudo o que veio deste arquivo.">Remover</button></div>`; }).join("");
}
function exportarAprendizado(){
  // link comum: o app do celular só sabe baixar assim, não de um blob
  const a = document.createElement("a");
  a.href = RAIZ + "api/exportar?linhas=" + encodeURIComponent(cpD.linhas.map(l=>l.id).filter(l=>!cpFora.has(l)).join(",")) + "&_=" + Date.now();
  a.download = "";
  document.body.appendChild(a); a.click(); a.remove();
  msg("cp-msg", "Preparando o arquivo. Se o download não começar, abra o Home Assistant no navegador do computador.");
}
async function enviarArquivo(conferir){
  reqInicio();
  try {
    const r = await fetch(RAIZ + "api/importar" + (conferir ? "?conferir=1" : ""),
      {method:"POST", headers:{"Content-Type":"application/octet-stream"}, body:cpArq});
    return await r.json();
  } catch(e){ return {ok:false, erro:"Não consegui enviar o arquivo. Tente de novo."}; }
  finally { reqFim(); }
}
function cancelarImportar(){ cpArq = null; document.getElementById("cp-previa").innerHTML = ""; }
async function conferirArquivo(campo){
  const arq = campo.files[0]; campo.value = "";
  cancelarImportar();
  if (!arq) return;
  if (cpD && arq.size > cpD.max) return msg("cp-msg", "O arquivo é grande demais.", false);
  cpArq = arq;
  const r = await enviarArquivo(true);
  if (!r.ok){ cancelarImportar(); return msg("cp-msg", r.erro || "Não deu certo. Tente de novo.", false); }
  const x = r.arquivo;
  document.getElementById("cp-previa").innerHTML = `<div class="cp-item"><b>${cpNomes(x)}</b>
    <div class="meta">${cpN(x.viagens,"viagem","viagens")} e ${cpN(x.comparacoes,"comparação","comparações")}${cpPeriodo(x)}. Exportado em ${cpQuando(x.criado)}.${
      x.troca ? ` Entra no lugar do arquivo de ${cpQuando(x.troca)}, da mesma pessoa.` : ""} Fica separado do seu e dá para remover depois.</div>
    <div class="row"><button class="bt sm" onclick="importarArquivo(this)">Usar este arquivo</button><button class="bt sec sm" onclick="cancelarImportar()">Cancelar</button></div></div>`;
}
async function importarArquivo(b){
  b.disabled = true;
  const r = await enviarArquivo(false);
  cancelarImportar();
  if (r.ok) renderCompartilhar(r);
  msg("cp-msg", r.ok ? "Importado. O app já está usando." : r.erro || "Não deu certo. Tente de novo.", !!r.ok);
}
async function removerImportado(b){
  let r; try { r = await api("/api/importados", {remover:b.dataset.o}); } catch(e){ r = {}; }
  if (r.ok) renderCompartilhar(r);
  msg("cp-msg", r.ok ? "Removido." : r.erro || "Não deu certo. Tente de novo.", !!r.ok);
}

/* ------------------------------------------------ diário de viagem */
function quandoPassou(p){
  if (!p) return "";
  return p[1]-p[0] <= 180 ? fmtHora(p[1]) : `entre ${fmtHora(p[0])} e ${fmtHora(p[1])}`;
}
/* diferença em minutos entre a hora prevista e a hora em que passou; null se não dá para dizer.
   Vale a previsão de quando ainda dava para sair: a última até 5 min antes */
function erroDaPrevisao(b){
  const prev = b.previsoes||[], p = b.passou, ref = (p && prev.filter(x=>x[0] <= p[1]-300).pop()) || prev[0];
  return {ref, min: ref && p && p[1]-p[0] <= 180 ? Math.round((p[1]-ref[1])/60) : null};
}
const txtErro = d => d ? `${Math.abs(d)} min ${d>0 ? "depois" : "antes"}` : "na hora";
function linhaOnibusDiario(b){
  const p = b.passou, {ref, min} = erroDaPrevisao(b);
  let txt = `Linha ${esc(b.linha)}, veículo ${esc(b.id)}${b.ponto ? ", em "+esc(ruaComNumero(b.ponto)) : ""}.`;
  if (ref) txt += ` Previsto para ${fmtHora(ref[1])} (às ${fmtHora(ref[0])}).`;
  if (!p) return txt + " A passagem no ponto não foi vista.";
  return txt + ` Passou ${p[1]-p[0] <= 180 ? "às " : ""}${quandoPassou(p)}${min==null ? "" : min ? `, ${txtErro(min)} do previsto` : ", na hora prevista"}.`;
}
function renderResumo(rs){
  const num = (x, rot) => `<div><b>${x ? x.min+" min" : "—"}</b><span class="meta">${rot}</span></div>`;
  porHtml(document.getElementById("resumo-semana"), rs.length ? rs.map(s=>`<div class="sec">${rs.length>1 ? esc(s.pessoa)+", últimos 7 dias" : "Últimos 7 dias"}</div>
    <div class="card"><div class="nu q">${num(s.espera, "esperando no ponto, em média")}${num(s.rapida, "viagem mais rápida"+(s.rapida ? `, na ${esc(s.rapida.linha)}` : ""))}
      ${num(s.erro, "de erro na hora do ônibus")}${num(s.erro_chegada, "de erro na chegada")}</div></div>`).join("") : "");
}
async function carregarDiario(){
  const el = document.getElementById("lista-diario");
  if (!el.innerHTML) el.innerHTML = `<div class="card">${ESQUELETO}</div>`;
  let dd; try { dd = await api("/api/diario"); } catch(e){ el._h = null; el.innerHTML = '<div class="card"><div class="vazio">Não consegui ler o histórico agora.</div></div>'; return; }
  const abertas = new Set([...el.querySelectorAll("details[open]")].map(x=>x.dataset.id)), vs = dd.viagens||[];
  renderResumo(dd.resumo||[]);
  const varias = new Set(vs.map(v=>v.pessoa)).size > 1;
  porHtml(el, vs.length ? `<div class="sec">Viagens</div><div class="gr">${vs.map(v=>{
    const bs = v.onibus||[], e = v.embarque, b = (e && bs.find(x=>String(x.id)===String(e[1]))) || bs.find(x=>x.passou) || bs[0], id = String(v.inicio);
    const linha = (e && e[2]) || (b||{}).linha, fim = v.desceu || v.fim, dur = e ? Math.round((fim-e[0])/60) : 0, d = b ? erroDaPrevisao(b).min : null;
    // o mais recente em cima, como em todo registro do que já aconteceu
    const ev = bs.map(b=>[b.passou ? b.passou[1] : (erroDaPrevisao(b).ref||[0])[0], linhaOnibusDiario(b)]), av = [...(v.avisos||[])].sort((a,b)=>b[0]-a[0]);
    if (e) ev.push([e[0], `Embarque percebido às ${fmtHora(e[0])}, na linha ${esc(e[2])}${e[1] ? " (veículo "+esc(e[1])+")" : ""}.`]);
    if (v.desceu) ev.push([v.desceu, `Você avisou que desceu às ${fmtHora(v.desceu)}.`]);
    (v.sem_sinal||[]).forEach(x=>ev.push([x[0], `Ônibus sem posição nova de ${fmtHora(x[0])} a ${fmtHora(x[1])}.`]));
    const l = ev.sort((a,b)=>b[0]-a[0]).map(x=>x[1]);
    return `<details class="db" data-id="${esc(id)}"${abertas.has(id)?" open":""}><summary class="li">${linha ? `<span class="pt-l">${esc(linha)}</span>` : ic("bus")}<span class="c"><b class="q">${esc(ruaComNumero(v.destino)||"Sem destino")}</b>
        ${linha && nomeLinha(linha) ? `<span class="meta uma">${esc(nomeLinha(linha))}</span>` : ""}<span class="meta">${maiuscula(quandoFoi(e ? e[0] : v.inicio))}${dur > 0 ? `, ${dur} min` : ""}${varias ? ", "+esc(v.pessoa) : ""}</span></span>${d==null ? "" : `<span class="tag ${Math.abs(d) <= 3 ? "v" : "a"}">${txtErro(d)}</span>`}</summary>
      <div class="dn"><p class="meta" style="margin:0 0 6px"><b>${esc(maiuscula(v.resultado))}</b>, de ${fmtHora(v.inicio)} a ${fmtHora(v.fim)}.</p>${l.map(x=>`<p class="meta" style="margin:0 0 6px">${x}</p>`).join("")}
        ${av.length ? `<details><summary class="bt sec larga">Ver ${av.length===1 ? "o aviso" : `os ${av.length} avisos`}, ${av.filter(a=>a[1]).length} com som</summary>${av.map(a=>`<div class="log-l"><span class="meta">${fmtHora(a[0])}</span><span>${esc(a[2])}${a[1] ? ' <span class="tag">som</span>' : ""}</span></div>`).join("")}</details>` : ""}</div></details>`;
  }).join("")}</div><p class="hint">A etiqueta compara a hora prevista com a hora em que o ônibus passou. Ficam guardadas as últimas 60 viagens, e a espera vem do GPS do celular, então pode variar alguns minutos.</p>`
    : '<div class="card"><div class="st">Nenhuma viagem ainda</div><p class="meta" style="margin:6px 0 0">A primeira aparece quando uma viagem terminar.</p></div>');
}
/* ------------------------------------------------ modelos: previsto x real */
const MD = [["base","Conta atual"],["arvore","Árvores"],["rede","Rede neural"]];
const mdCor = n => `var(--md-${n})`;
const mdN = (v, c=1) => v == null ? "–" : (+v).toFixed(c).replace(".", ",");
const mdPct = v => v == null ? "–" : `${v > 0 ? "" : "−"}${mdN(Math.abs(v)*100, 0)}%`;
let mdD = null;
async function carregarModelos(){
  try { mdD = await api("/api/modelos"); }
  catch(e){ if (!mdD) document.getElementById("md-corpo").innerHTML = '<div class="card int"><div class="vazio">Não consegui ler os modelos agora.</div></div>'; return; }
  renderModelos();
}
function mdBarra(nome, tem, alvo, ok, txt){
  return `<div class="md-c">${apCel(ok ? "vai" : "aprendendo")}<span>${nome}</span><span class="meta">${txt}</span>
    ${alvo ? `<span class="md-pb${ok?" ok":""}"><i style="width:${Math.max(0, Math.min(100, 100*(tem||0)/alvo))}%"></i></span>` : ""}</div>`;
}
const mdAbre = (id, icone, tit, sub, dentro) => `<details class="db" id="${id}"><summary class="li">${icone}<span class="c"><b>${tit}</b><span class="meta">${sub}</span></span><span class="ir">${ic("ir")}</span></summary><div class="dn">${dentro}</div></details>`;
const mdData = ts => new Date(ts*1000).toLocaleDateString("pt-BR",{day:"2-digit",month:"2-digit"});
/* a chuva só entra na conta depois da prova de treino.provar_clima */
const CLIMA_NOME = {rainy:"Chuva", pouring:"Chuva forte", "lightning-rainy":"Chuva com raios", lightning:"Raios", cloudy:"Nublado", partlycloudy:"Parcialmente nublado", sunny:"Sol", "clear-night":"Céu limpo", fog:"Neblina", windy:"Vento", "windy-variant":"Vento e nuvens", hail:"Granizo", exceptional:"Tempo fora do comum"};
function mdClima(d){
  const c = d.clima || {}, a = c.agora, r = d.treino && d.treino.clima, p = r && r.prova, tem = d.dados;
  if (!c.entidade) return mdAbre("mdd-clima", ic("nuv"), "Chuva", "Sem entidade de clima", '<div class="meta">O Home Assistant não tem nenhuma entidade de previsão do tempo, então a chuva não entra no aprendizado.</div>');
  const sub = r && r.usa ? "Ajuda, já entra nos modelos" : p ? "Não ajudou até agora, fica de fora" : `${Math.min(tem.dias_chuva,5)} de 5 dias com chuva`;
  const linha = (n, v) => `<div class="md-c" style="grid-template-columns:1fr auto"><span>${n}</span><span class="meta">${v}</span></div>`;
  const mm = v => v == null ? "–" : mdN(v)+" mm";
  const max = Math.max(1, ...(c.horas||[]).map(x=>x[1]||0));
  return mdAbre("mdd-clima", ic("nuv"), "Chuva", sub,
    `<div class="sec">Previsão de agora</div>
     ${a ? linha(esc(c.nome), esc(CLIMA_NOME[c.estado] || c.estado)) + linha("Chuva nesta hora", mm(a[0])) + linha("Pista molhada (últimas 2 horas)", mm(c.molhada))
       + linha("Nuvens, temperatura e vento", `${a[1]==null ? "–" : mdN(a[1],0)+"%"}, ${a[2]==null ? "–" : mdN(a[2],0)+" °C"}, ${a[3]==null ? "–" : mdN(a[3],0)+" km/h"}`)
       : '<div class="meta">A última leitura é antiga demais. O app tenta de novo a cada 5 minutos.</div>'}
     ${c.por_hora && c.horas.length ? `<div class="sec">Chuva nas próximas horas</div>${c.horas.map(x=>barra(new Date(x[0]*1000).getHours()+"h", 100*(x[1]||0)/max, mm(x[1]))).join("")}` : ""}
     <div class="sec">Dados para a prova</div>
     ${mdBarra("Dias com chuva", tem.dias_chuva, 5, tem.dias_chuva>=5, tem.dias_chuva>=5 ? `${tem.dias_chuva}, o mínimo é 5` : `${tem.dias_chuva} de 5`)}${mdBarra("Viagens na chuva", tem.viagens_chuva, 40, tem.viagens_chuva>=40, tem.viagens_chuva>=40 ? `${tem.viagens_chuva}, o mínimo é 40` : `${tem.viagens_chuva} de 40`)}
     ${p ? `<div class="sec">Resultado da prova</div>
       ${linha("Erro na chuva, sem usar a chuva", mdN(p.chuva[0],2)+" min")}${linha("Erro na chuva, usando a chuva", mdN(p.chuva[1],2)+" min")}
       ${mdBarra("Erra pelo menos 2% menos na chuva", 0, 0, p.chuva[1] <= .98*p.chuva[0], p.chuva[0] ? mdPct(1 - p.chuva[1]/p.chuva[0]) : "–")}
       ${mdBarra("Ganho não é sorte (97,5%)", 0, 0, p.ganho[0]>0, `${mdN(p.ganho[0],2)} a ${mdN(p.ganho[1],2)} min`)}
       ${mdBarra("Não piora no tempo seco", 0, 0, p.seco_ok, p.seco ? `${mdN(p.seco[1],2)} contra ${mdN(p.seco[0],2)} min` : "sem dias secos")}
       ${linha("Dias em que ajudou", `${p.dias_melhor} de ${p.dias}`)}` : ""}
     <p class="hint">Até a prova dar certo, os modelos não olham a chuva. Toda madrugada o app treina sem um dia de chuva por vez, com e sem ela, e vê qual errou menos naquele dia. Nuvens, temperatura e vento ficam só gravados. É previsão para a sua casa, não medição.</p>`);
}
function renderModelos(){
  const d = mdD, nome = Object.fromEntries(MD), el = document.getElementById("md-corpo"), p = d.placar, comp = p.arvore.n > 0;
  const erroBase = comp ? p.arvore.erro_base : d.erro_base, usadas = Object.keys(d.uso).length;
  const fase = {juntando:"Juntando dados para o primeiro treino", teste:"Modelos em teste", uso:`Modelo em uso em ${usadas} de ${apNum(d.linhas.length,"linha","linhas")}`}[d.fase];
  const frase = {juntando:`Por enquanto a hora vem da conta atual${erroBase!=null ? `, que erra ${mdN(erroBase)} min em média` : ""}.`,
    teste:"Eles já preveem junto, mas a hora que você vê ainda vem da conta atual.", uso:"Se o modelo piorar numa linha, só ela volta para a conta atual."}[d.fase];
  const abertos = [...el.querySelectorAll("details[open]")].map(x=>x.id);
  let h = `<div class="card"><div class="st">${fase}</div><p class="meta" style="margin:4px 0 0">${frase}${d.treinando ? " Treinando agora." : ""}</p>
    ${d.numpy.erro ? `<div class="no vm">${ic("ale")}<span>O numpy não carregou, então os modelos não serão treinados: ${esc(d.numpy.erro)}</span></div>` : d.erro ? `<div class="no vm">${ic("ale")}<span>O último treino falhou: ${esc(d.erro)}</span></div>` : ""}
    ${d.fase==="juntando" ? `<div style="margin-top:12px">${d.falta.map(f=>barra(maiuscula(f.nome), 100*f.tem/f.alvo, `${f.tem} de ${f.alvo}`, 1, "lg")).join("")}</div>`
      : `<div style="margin-top:12px">${MD.map(([n,tit])=>{ const c = p[n], erro = n==="base" ? erroBase : comp ? c.erro : null, m = Math.max(erroBase||0, p.arvore.erro||0, p.rede.erro||0, .1);
          return `<div class="ba lg"><span class="meta">${tit}</span><i><u style="width:${erro==null ? 0 : 100*erro/m}%;background:${mdCor(n)}"></u></i><b>${erro==null ? "–" : mdN(erro)+" min"}</b></div>`; }).join("")}</div>
        <p class="hint">Erro médio da hora prevista${comp ? `, nas mesmas ${p.arvore.n} previsões dos últimos ${d.janela_dias} dias` : ""}. Quanto menor, melhor.</p>`}</div>`;
  if (d.por_distancia.length){
    const melhor = x => d.fase==="uso" ? Math.min(...[x.base,x.arvore,x.rede].filter(v=>v!=null)) : x.base, m = Math.max(...d.por_distancia.map(x=>x.base||0), .1);
    h += `<div class="card"><h2>${d.fase==="uso" ? "Menor erro" : "Erro da conta atual"}, por distância</h2>${d.por_distancia.map(x=>barra("até "+fmtDist(x.m), 100*(melhor(x)||0)/m, mdN(melhor(x))+" min")).join("")}
      ${d.fase==="juntando" ? "" : `<details style="margin-top:10px"><summary class="bt sec larga">Comparar os três</summary><table class="md-tab"><tr><th>Até o ponto</th><th>Atual</th><th>Árvores</th><th>Rede</th></tr>${d.por_distancia.map(x=>`<tr><td>${fmtDist(x.m)}</td><td>${mdN(x.base)}</td><td>${mdN(x.arvore)}</td><td>${mdN(x.rede)}</td></tr>`).join("")}</table></details>`}</div>`;
  }
  if (d.linhas.length){
    const nomes = {dias:"Dias em teste", viagens:"Viagens em teste", melhora:"Erra pelo menos 5% menos", certeza:"Ganho não é sorte (95%)", piores:"Não piora os erros grandes", maioria:"Melhor na maioria dos dias"};
    const val = c => ({dias:`${c.tem} de ${c.alvo}`, viagens:`${c.tem} de ${c.alvo}`, melhora:mdPct(c.tem), certeza:c.tem ? `${mdN(c.tem[0],2)} a ${mdN(c.tem[1],2)} min` : "–",
      piores:c.tem==null ? "–" : `${mdN(c.tem)} contra ${mdN(c.alvo)} min`, maioria:c.tem==null ? "–" : `${c.tem} de ${c.alvo}`}[c.nome]);
    h += `<div class="gr"><div class="sec">Linha por linha</div>${d.linhas.map((l,i)=>{
      const ok = n => l.placar[n].criterios.filter(c=>c.ok).length, n = l.uso || "base", m = l.uso && l.placar[l.uso];
      return mdAbre("mdl-"+i, `<span class="pt-l">${esc(l.linha)}</span>`, nome[n], (nomeLinha(l.linha) ? `<span class="uma" style="display:block">${esc(nomeLinha(l.linha))}</span>` : "") + (m ? `Erra ${mdPct(m.melhora)} menos: ${mdN(m.erro)} contra ${mdN(m.erro_base)} min` : `${Math.max(ok("arvore"), ok("rede"))} de 6 regras cumpridas`),
        ["arvore","rede"].map(n=>`<div class="md-leg"><span><i style="--c:${mdCor(n)}"></i><b style="color:var(--txt)">${nome[n]}</b></span></div>` + l.placar[n].criterios.map(c=>mdBarra(nomes[c.nome], c.tem, ["dias","viagens"].includes(c.nome) ? c.alvo : 0, c.ok, val(c))).join("")).join("")
        + '<p class="hint">Cada linha troca sozinha quando um modelo cumpre as seis regras nas viagens dela, para entrar e para sair.</p>');
    }).join("")}</div>`;
  }
  h += `<div class="gr"><button type="button" class="li" onclick="trocarAba('rede')">${ic("gra")}<span class="c"><b>Rede neural</b><span class="meta">Como ela decide, os treinos e onde erra</span></span><span class="ir">${ic("ir")}</span></button>
    ${mdClima(d)}
    ${d.historico.length ? mdAbre("mdd-trocas", ic("log"), "Trocas de modelo", apNum(d.historico.length,"troca","trocas"), d.historico.map(x=>`<div class="item"><div class="nome">${esc(x.linha)} ${x.para ? `passou a usar ${nome[x.para].toLowerCase()}` : "voltou para a conta atual"}</div><div class="meta">${mdData(x.ts)}, ${esc(x.motivo)}</div></div>`).join("")) : ""}
    ${mdAbre("mdd-dados", ic("learn"), "Dados gravados", `${ajNum(d.dados.comparacoes)} comparações de ${d.dados.viagens} viagens`, `<div class="meta">Em ${apNum(d.dados.dias,"dia","dias")}${d.dados.de_fora ? `, sendo ${d.dados.de_fora} de arquivos importados, que só ajudam no treino` : ""}. O app treina de novo toda madrugada. Isso muda só a hora de chegada; a chance de passar usa a contagem de dias.${d.numpy.versao ? ` numpy ${esc(d.numpy.versao)} instalado.` : ""}</div>`)}</div>`;
  el.innerHTML = h;
  abertos.forEach(id=>{ const x = document.getElementById(id); if (x) x.open = true; });
}

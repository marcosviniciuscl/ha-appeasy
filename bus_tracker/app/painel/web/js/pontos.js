/* ------------------------------------------------ pontos perto */
const painelPontos = () => document.getElementById("pontos-sheet");
const pontosVisiveis = () => painelPontos().style.display === "block";
const painelRota = () => document.getElementById("rota-sheet");
const vendoRota = () => !!rotaDest && !onibusSel;
const vendoPonto = () => !!pontoSel && !onibusSel && !rotaDest;
const PT_DIAS = ["dias úteis","sábados","domingos e feriados"];
/* o cadastro da cidade vem todo em maiúsculas */
function nomeBonito(s){
  s = String(s||"").trim().replace(/\s*\((chegada|sa[ií]da)\)$/i, "");
  if (s !== s.toUpperCase()) return s;
  return s.toLowerCase().replace(/[^\s\/(.-]+/g, (p, i)=>
    /^(i{2,3}|iv|vi{1,3}|uefs|cis|br)$/.test(p) ? p.toUpperCase() : i && /^(d[aeo]s?|e|via)$/.test(p) ? p : p[0].toUpperCase()+p.slice(1));
}
/* nome oficial da linha, da lista da cidade que já vem em /api/estado: quem é novo na cidade procura pelo nome, não pelo número */
const nomeLinha = l => nomeBonito(String(((est.linhas||[]).find(x=>mesmaLinha(x.sigla, l))||{}).nome||"").replace(/\s*\/\s*/g, " / ").replace(/\s+-\s*/g, " - ").trim());
/* duas linhas de texto: o nome da linha e, menor, para onde este ônibus vai (o nome é o mesmo nos dois sentidos) */
function nomeEDestino(l, destino){
  const n = nomeLinha(l), d = destino ? nomeBonito(destino) : "";
  if (!n || !d || d === n) return {a: n || d || "Linha "+l, b: ""};
  return {a:n, b:"Para "+d};
}
const linhaComNome = (l, cls="") => `<span class="ln-n"><span class="pt-l${cls}">${esc(l)}</span><span class="c">${esc(nomeLinha(l)||"Linha "+l)}</span></span>`;
const ptMin = m => m < 1 ? '<span class="mi">agora</span>' : m < 60 ? `<span class="mi">${Math.round(m)} <small>min</small></span>`
  : `<span class="mi">${fmtHora(agoraSrv()+m*60)}</span>`;
const ptTexto = m => m < 1 ? "agora" : m < 60 ? "em "+Math.round(m)+" min" : "às "+fmtHora(agoraSrv()+m*60);
const ptHora = m => String(Math.floor(m/60)%24).padStart(2,"0")+":"+String(m%60).padStart(2,"0");

/* a gaveta de fundo de Agora: a viagem e o que passa perto. Volta quando as outras fecham */
function voltarPontos(){
  const el = painelPontos();
  if (rotaDest && !marcandoDestino && !marcandoRota) return abrirRota();
  if (marcandoDestino || marcandoRota || pontosVisiveis() || onibusSel) return;
  const min = pontosMin && EH_CELULAR();
  abrirPainel(el);
  if (min) el.classList.add("min", "oculto");
  renderPontos();
  desenharPontos();
  if (pontoSel && !min) enquadrarPonto();
}
async function carregarPontos(){
  const seq = ++pontosSeq, sel = pontoSel;
  const q = "pessoa="+encodeURIComponent(pontosPessoa);
  try {
    const d = await api(sel
      ? `/api/ponto?${q}&cods=${sel.cods.join(",")}&lat=${sel.lat}&lon=${sel.lon}&nome=${encodeURIComponent(sel.nome)}`
      : `/api/pontos?${q}` + (pontosCentro ? `&lat=${pontosCentro[0]}&lon=${pontosCentro[1]}` : ""));
    if (seq !== pontosSeq) return;            // chegou depois de uma escolha mais nova
    if (sel) pontoD = d; else pontosD = d;
    pontosErro = false;
  } catch(e){
    if (seq !== pontosSeq) return;
    pontosErro = true;
  }
  renderPontos();
  desenharPontos();
}
function atualizarPontos(){
  if (document.hidden || document.body.dataset.tab !== "mapa" || !pontosVisiveis()) return;
  // com viagem aberta a lista fica embaixo: basta 1 vez por minuto; a bordo e na pergunta ela nem aparece
  const v = pontoSel ? null : viagemAberta();
  if (v && ["bordo","pergunta","outro"].includes(v.estado)) return;
  if ((v || painelMinimizado(painelPontos())) && ++pontosVez % 3) return;
  carregarPontos();
}
function abrirPonto(p){
  if (rotaDest) sairDaRota(true);
  if (onibusSel) limparSelecao();
  pontoSel = {cods:p.cods, nome:p.nome, lat:p.lat, lon:p.lon, tempo_min:p.pe ? p.pe.min : p.tempo_min};
  pontoD = null;
  pontosMin = false;
  const el = painelPontos();
  if (painelMinimizado(el)) restaurarPainel(el); else abrirPainel(el);
  el.scrollTop = 0;
  renderPontos();
  if (mapaD) desenharMapa();
  carregarPontos().then(enquadrarPonto);
}
function fecharPonto(){
  pontoSel = pontoD = null;
  painelPontos().scrollTop = 0;
  viagemVista = "";
  renderPontos();
  desenharPontos();
  carregarPontos();
  if (mapaD) desenharMapa();
  enquadrarViagem();
}
function pontosNaArea(){
  const c = mapa.getCenter();
  // o centro que se vê fica acima da gaveta
  const h = EH_CELULAR() ? (innerHeight - painelPontos().getBoundingClientRect().top)/2 : 0;
  const v = h ? mapa.containerPointToLatLng(mapa.latLngToContainerPoint(c).subtract([0, h])) : c;
  pontosCentro = [+v.lat.toFixed(5), +v.lng.toFixed(5)];
  painelPontos().scrollTop = 0;
  carregarPontos();
}
function pontosPertoDeMim(){ pontosCentro = null; painelPontos().scrollTop = 0; carregarPontos(); }
function trocarPessoaPontos(id){ pontosPessoa = id; pontosCentro = null; carregarPontos(); }
/* botão do mapa: volta para a pessoa e para o que passa perto dela */
function ondeEstou(){
  if (rotaDest) sairDaRota(true);
  pontoSel = pontoD = null;
  pontosPessoa = "";
  if (onibusSel) limparSelecao(); else voltarPontos();
  mapaMexido = false;
  pontosPertoDeMim();
  if (mapaD) desenharMapa();
  const l = ((mapaD||{}).lugares||[]).find(p=>p.id===euId()) || ((mapaD||{}).lugares||[]).find(p=>p.nome===(pontosD||{}).pessoa) || ((mapaD||{}).lugares||[])[0];
  const bus = l && Object.values(onibusComGente(mapaD)).find(b=>b.gente.some(g=>g.id===l.id)), onde = bus || l;
  const pos = onde ? [onde.lat,onde.lon] : (pontosD||{}).pos;
  if (pos) mapa.fitBounds(L.latLngBounds([pos]), {...margensMapa(painelPontos()), maxZoom:16});
}

function enquadrarPonto(){
  if (!vendoPonto() || !pontoD || !pontoD.ok) return;
  const pts = [[pontoSel.lat, pontoSel.lon], ...(pontoD.trecho||[])];
  if (pontoD.pe) pts.push(pontoD.pos);
  mapa.fitBounds(L.latLngBounds(pts), {...margensMapa(painelPontos()), maxZoom:16});
}
function desenharPontos(){
  if (!pontosLayer) return;
  pontosLayer.clearLayers();
  desenharParadas(); desenharPessoas();
  if (!pontosVisiveis() || onibusSel || !pontoSel) return;
  if (pontoD && pontoD.ok){
    linhaRota(pontoD.trecho, "r-bus", pontosLayer); refazerMarcas();
    linhaRota(pontoD.pe && pontoD.pe.caminho, "r-pe", pontosLayer);
  }
  marcaPonto(pontoSel, "", pontosLayer);
}
/* cls "mini": discreto; com `linhas`: um ponto perto, com o número das linhas que passam ali */
function marcaPonto(p, cls, camada, linhas, qt=0){
  return L.marker([p.lat,p.lon], {bubblingMouseEvents:false, title:nomeBonito(p.nome), zIndexOffset: cls==="mini" || linhas ? -500 : 400,
    icon:icone(htmlMarcaPonto(cls || (linhas ? "" : "eu"), linhas, pontoEscolhido(), qt))}).addTo(camada);
}
/* no mapa, só os pontos onde pegar o que está na lista, com o número das linhas. Os demais são
   pontinhos discretos e só aparecem bem de perto. Com ônibus, viagem, ponto ou rota abertos, somem. */
const Z_PONTINHOS = 16;
function pontosDaLista(){
  if (!pontosD || !pontosD.ok) return [];
  const usados = {};
  pontosD.por_linha.forEach(g=>{ (usados[g.ponto] = usados[g.ponto] || new Set()).add(g.linha); });
  return Object.entries(usados).map(([i, ls])=>({...pontosD.pontos[i], linhas:[...ls]}));
}
function desenharParadas(){
  if (!paradasLayer) return;
  paradasLayer.clearLayers();
  if (onibusSel || rotaDest || marcandoDestino || marcandoRota || vendoPonto()) return;
  const z = mapa.getZoom(), vis = mapa.getBounds().pad(.05), postos = [];
  const cabe = (p, dx, dy)=>{
    if (!vis.contains([p.lat,p.lon])) return false;
    const q = mapa.latLngToContainerPoint([p.lat,p.lon]);
    if (postos.some(o=>Math.abs(o.x-q.x) < dx && Math.abs(o.y-q.y) < dy)) return false;
    return postos.push(q);
  };
  // as paradas dos dois lados da rua (`par`) dividem um ícone; o toque abre o par e cada uma tem o seu card
  const toque = p => p.membros ? abrirPar(p) : abrirPonto(p);
  if (z >= 12 && !viagemAberta()) porPar(pontosDaLista()).forEach(p=>{
    if (cabe(p, 84, 42)) marcaPonto(p, "", paradasLayer, p.linhas.slice(0,3).map(esc).join(" · ")+(p.linhas.length > 3 ? " +" : ""), (p.membros||[]).length)
      .on("click", ()=>toque(p));
  });
  if (z >= Z_PONTINHOS) porPar(areaD).forEach(p=>{
    if (cabe(p, 22, 22)) marcaPonto(p, "mini", paradasLayer, "", (p.membros||[]).length).on("click", ()=>toque(p));
  });
}
/* Junta só no desenho as paradas do mesmo `par`: o ícone fica no meio delas, com as linhas das duas.
   As do par aberto aparecem cada uma no seu lugar, afastadas na tela se uma cobrir a outra. */
function porPar(lista){
  const grupos = [], por = {};
  lista.forEach(p=>{
    if (p.par && p.par === parAberto) return grupos.push({...p, ...afastado(p, lista)});
    if (p.par && por[p.par]) return por[p.par].membros.push(p);
    const g = {...p, membros:[p]};
    grupos.push(g);
    if (p.par) por[p.par] = g;
  });
  return grupos.map(g=>{
    if (!g.membros) return g;
    if (g.membros.length < 2) return g.membros[0];
    const ms = g.membros, media = k => ms.reduce((a,m)=>a+m[k], 0)/ms.length;
    return {...g, lat:media("lat"), lon:media("lon"), linhas:[...new Set(ms.flatMap(m=>m.linhas||[]))]};
  });
}
function afastado(p, lista){
  const ms = lista.filter(m=>m.par === p.par), MIN = 40;
  if (ms.length < 2) return {};
  const pt = m => mapa.latLngToContainerPoint([m.lat, m.lon]);
  const c = ms.map(pt).reduce((a,q)=>a.add(q), L.point(0,0)).divideBy(ms.length);
  let q = pt(p).subtract(c);
  if (q.distanceTo(L.point(0,0)) >= MIN/2) return {};
  const i = ms.indexOf(p), ang = q.x || q.y ? Math.atan2(q.y, q.x) : Math.PI * 2 * i / ms.length;
  q = c.add(L.point(Math.cos(ang), Math.sin(ang)).multiplyBy(MIN/2 + 4));
  const ll = mapa.containerPointToLatLng(q);
  return {lat:ll.lat, lon:ll.lng};
}
function abrirPar(g){
  parAberto = g.par;
  if (mapa.getZoom() < Z_PONTINHOS + 1) mapa.setView([g.lat, g.lon], Z_PONTINHOS + 1);
  desenharParadas();
}
async function carregarArea(){
  if (!mapa || mapa.getZoom() < Z_PONTINHOS || document.hidden || rotaDest || document.body.dataset.tab !== "mapa") return;
  const c = mapa.getCenter(), raio = Math.min(6000, Math.round(c.distanceTo(mapa.getBounds().getNorthEast())*1.2));
  // a área já carregada ainda cobre a tela
  if (areaChave && raio <= areaChave.raio && c.distanceTo(areaChave.c) < areaChave.raio*.15 && raio > areaChave.raio*.4) return;
  try {
    const d = await api(`/api/paradas_area?lat=${c.lat.toFixed(4)}&lon=${c.lng.toFixed(4)}&raio=${raio}`);
    if (d.ok){ areaD = d.pontos; areaChave = {c, raio}; desenharParadas(); }
  } catch(e){}
}
/* ao abrir, mostra a pessoa e os pontos dela em vez da cidade inteira */
function enquadrarPerto(){
  if (mapaMexido || onibusSel || rotaDest || viagemAberta() || !pontosD || !pontosD.ok || !pontosD.pos) return;
  const pts = [pontosD.pos, ...(pontosDaLista().length ? pontosDaLista() : pontosD.pontos).slice(0,3).map(p=>[p.lat,p.lon])];
  mapa.fitBounds(L.latLngBounds(pts), {...margensMapa(painelPontos()), maxZoom:16});
}
/* a parte do mapa que sobra entre o topo, os botões e a gaveta. No computador nada cobre o mapa */
function margensMapa(painel){
  if (!EH_CELULAR()) return {paddingTopLeft:[50, 130], paddingBottomRight:[80, 50]};
  const alto = painel.style.display === "block" ? Math.min(innerHeight*.6, innerHeight - painel.getBoundingClientRect().top) : 0;
  const topo = getComputedStyle(document.getElementById("busca-pill")).display === "none" ? 84 : 120;
  return {paddingTopLeft:[36, topo], paddingBottomRight:[64, alto + 34]};
}
const pePerto = p => p.pe ? (p.pe.no_ponto ? "você está aqui" : Math.max(1, Math.round(p.pe.min))+" min a pé")
  : "a "+fmtDist(pontosD.pos ? distM(pontosD.pos,[p.lat,p.lon]) : p.alvo_m);
/* "Av. Tal, 939-961 - Bairro" vira "Av. Tal" ou "Av. Tal, 939" */
const ruaComNumero = s => nomeBonito(s).replace(/\s+-\s+[^-]*$/, "").replace(/(\d)-\d+$/, "$1");
const ruaDoPonto = s => ruaComNumero(s).replace(/,\s*\d.*$/, "") || nomeBonito(s);
function ptIdade(d){
  if (d.pos == null) return "Sem a sua posição";
  return d.idade_s != null && d.idade_s >= 90 ? "Sua posição é de "+fmtIdade(d.idade_s)+" atrás" : "Sua posição é de agora";
}
function renderPontos(){
  const v = est.status ? viagemAberta() : null, vendo = !!pontoSel;
  const zero = !!est.status && !(est.pessoas||[]).length;
  painelPontos().classList.toggle("com-viagem", !!v && !vendo);
  painelPontos().classList.toggle("certo", !vendo && noPontoCerto(v));
  // na pergunta, a bordo e no primeiro uso, só uma coisa importa: a busca sai da frente
  document.body.classList.toggle("focado", !rotaDest && !onibusSel && !vendo && (zero || (!!v && (v.estado==="bordo" || v.estado==="pergunta"))));
  document.body.classList.toggle("na-rota", !!rotaDest || !!onibusSel || vendo);
  porHtml(document.getElementById("pt-conteudo"), vendo ? htmlPonto() : !est.status ? `<h1 class="tt">Agora</h1>${ESQUELETO}` : zero ? htmlComeco() : (mapaD ? htmlNoOnibus()+htmlVoltar()+htmlFoi() : "") + (v ? "" : htmlSugestao()) + htmlAgora(v));
}
/* o começo ficou para depois (ver "primeiro uso", no fim) */
const htmlComeco = () => `<h1 class="tt">Vamos deixar pronto</h1><p class="meta sub">Diga onde você mora e para onde vai, e o app avisa a hora de sair.</p>
  <div class="corpo"><button class="bt larga" style="margin-top:14px" type="button" onclick="iniAbrir('tudo')">Continuar</button></div>`;
const semDono = () => mapaD && !euId() && (est.pessoas||[]).length > 1 ? '<p class="hint">Não sei quem é você no app, por isso as viagens aparecem sem botões. No Home Assistant, ligue o seu usuário à sua pessoa.</p>' : "";
function htmlAgora(v){
  const outras = viagens().filter(x=>!v || x.id!==v.id), compactas = outras.map(linhaViagem).join("");
  if (!v) return (semDados() ? caixaErro() : "") + (compactas ? `<div class="sec" style="margin-top:0">Acompanhando</div>${compactas}<div style="height:18px"></div>` : "") + semDono() + htmlPontos("");
  const so = ["bordo","pergunta","outro"].includes(v.estado);
  return htmlViagem(v) + `<div class="corpo">${compactas ? `<div class="sec">Outros trajetos agora</div>${compactas}` : ""}${so ? "" : htmlPontos(v.b ? v.b.linha : "", true)}</div>`;
}
/* o próximo trajeto de hoje, para quem abre fora de hora */
function proximoTrajeto(){
  if (!(est.trajetos||[]).length) return `<button type="button" class="li" onclick="criarTrajeto()">${ic("traj")}<span class="c"><b>Criar o primeiro trajeto</b>
    <span class="meta">O app avisa a hora de sair</span></span><span class="ir">${ic("ir")}</span></button>`;
  const t = trajetosLive.filter(t=>(t.horarios||[]).length && t.alvo_min > 0 && !t.chegou).sort((a,b)=>a.alvo_min-b.alvo_min)[0];
  if (!t) return "";
  const c = (est.trajetos||[]).find(x=>String(x.id)===String(t.id))||{};
  const zona = (((est.ha||{}).zonas||[]).find(z=>z.entity_id===c.zona_saida)||{}).nome;
  return `<button type="button" class="li" onclick="editarTrajeto('${esc(t.id)}')">${ic("traj")}<span class="c"><b>Próximo trajeto às ${fmtHora(mapaD.agora+t.alvo_min*60)}</b>
    <span class="meta">${(est.pessoas||[]).length>1 ? esc(t.pessoa)+", para " : "Para "}${esc(nomeBonito((t.destino||{}).nome)||"o destino")}${zona ? ", quando sair de "+esc(zona) : ""}</span></span><span class="ir">${ic("ir")}</span></button>`;
}
/* fora: linha que já está no cartão da viagem. junto: a lista vem embaixo dela */
function htmlPontos(fora, junto){
  const d = pontosD, tit = (t, sub="") => junto ? `<div class="sec">${t}</div>` : `<h1 class="tt">${t}</h1>${sub ? `<p class="meta sub">${sub}</p>` : ""}`;
  const deQuem = d && d.pessoa && (est.pessoas||[]).length > 1 && d.pessoa !== ((mapaD||{}).eu||{}).nome ? esc(d.pessoa) : "você";   // outra pessoa escolhida, ou quem abriu não tem posição
  const aqui = (junto ? "Também perto de " : "Ônibus perto de ")+deQuem;
  if (!d) return tit(aqui) + (pontosErro ? '<p class="hint">Não deu para carregar. Tento de novo em instantes.</p>' : ESQUELETO);
  const area = '<button class="bt sec sm" type="button" onclick="pontosNaArea()">Buscar nesta área do mapa</button>';
  if (!d.ok) return tit(aqui) + `<div class="corpo"><p class="hint">${d.sem_posicao ? "Sem a sua posição no Home Assistant." : "Não deu para carregar agora."}</p>
    <div class="row">${area}</div>${junto ? "" : proximoTrajeto()}</div>`;
  const linhas = d.por_linha.filter(g=>g.linha !== fora);
  if (junto && !linhas.length && !pontosTodos) return "";
  const lin = linhas.slice(0, pontosTodos ? 99 : junto ? 3 : 4).map(ptLinha).join("")
    || `<div class="vazio">${d.pontos.length ? "Nada vindo nos pontos perto daqui." : "Nenhum ponto a menos de 3 km daqui."}</div>`;
  // cada parada é uma linha da lista, mesmo os dois lados da rua (pedido do dono)
  const outros = d.pontos.map(p=>({...p, rua:ruaDoPonto(p.nome)}));
  // a mesma rua duas vezes: aí o número ajuda
  const vezes = {};
  outros.forEach(p=>{ vezes[p.rua] = (vezes[p.rua]||0)+1; });
  outros.forEach(p=>{ if (vezes[p.rua] > 1) p.rua = ruaComNumero(p.nome); });
  pontosOutros = outros;
  const mais = outros.length ? `<button type="button" class="li" aria-expanded="${pontosTodos}" onclick="pontosTodos=!pontosTodos; renderPontos()">
      ${ic("marker")}<span class="c"><b>${pontosTodos ? "Mostrar menos" : "Ver os pontos perto"}</b></span><span class="ir">${ic("ir")}</span></button>` : "";
  const todos = pontosTodos ? outros.map((p,i)=>`<button type="button" class="li" onclick="abrirPonto(pontosOutros[${i}])">
      <span class="c"><b>${esc(p.rua)}</b></span><span class="fim meta">${pePerto(p)}</span></button>`).join("") : "";
  const pes = (est.pessoas||[]).filter(p=>p.ativo!==false);
  const quem = !junto && pes.length > 1 && !d.centro ? `<div class="chips" style="margin-top:10px">${pes.map((p,i)=>
    `<button type="button" class="chip${p.nome===d.pessoa?" on":""}" onclick="trocarPessoaPontos(est.pessoas.filter(p=>p.ativo!==false)[${i}].id)">${esc(p.nome)}</button>`).join("")}</div>` : "";
  return tit(d.centro ? "Ônibus nesta área" : aqui) + `<div class="corpo">
    ${quem}${d.aviso ? caixa("ale", esc(d.aviso), "am") : ""}<div style="margin-top:4px">${lin}${junto ? "" : proximoTrajeto()}${mais}${todos}</div>
    ${pontosTodos || d.centro ? `<div class="row">${area}${d.centro ? '<button class="bt sm" type="button" onclick="pontosPertoDeMim()">Perto de mim</button>' : ""}</div>` : ""}
    ${d.idade_s == null || d.idade_s >= 300 ? `<p class="hint">${ptIdade(d)}.</p>` : ""}</div>`;
}
const vivoTxt = t => `<i class="dot"></i>${t}`;
function ptLinha(g){
  const p = pontosD.pontos[g.ponto], o = g.vindo[0], seg = g.vindo[1], nd = nomeEDestino(g.linha, g.destino);
  const hora = o ? ptMin(o.eta_min) : `<span class="mi">~${ptHora(g.depois.min)}</span>`;
  const pe = p.pe && !p.pe.no_ponto ? p.pe.min : 0;
  const sub = !o ? pontinhos(g.depois)
    : o.eta_min < pe ? '<span class="medio">só correndo</span>' : seg ? (o.ao_vivo ? vivoTxt("") : "")+"depois "+ptTexto(seg.eta_min) : o.ao_vivo ? vivoTxt("ao vivo") : o.hora_saida ? "sai às "+o.hora_saida : "a caminho";
  return `<button type="button" class="li" onclick="abrirPonto(pontosD.pontos[${g.ponto}])"><span class="pt-l">${esc(g.linha)}</span>
    <span class="c"><b class="nl">${esc(nd.a)}</b>${nd.b ? `<span class="meta uma">${esc(nd.b)}</span>` : ""}<span class="meta uma">${pePerto(p)}, ${esc(ruaDoPonto(p.nome))}</span></span>
    <span class="fim">${hora}<span class="meta">${sub}</span>${o && !o.id ? pontinhos(o.chance) : ""}</span></button>`;
}
/* Quanto dá para confiar que o ônibus existe, em 5 pontinhos (`chance.pontinhos`). Só para o que não tem
   veículo: aí a hora é do quadro da cidade, e vale o que o app viu em dias parecidos. Vazios: nada para contar. */
const diasTxt = h => h.dias === 1 ? ["dia útil","sábado","domingo ou feriado"][h.tipo] : PT_DIAS[h.tipo];
function pontinhos(h){
  const n = h ? h.pontinhos : 0;
  return `<span class="bola n${n}" role="img" aria-label="${n ? `Confiança ${n} de 5` : "Sem dados para dizer a confiança"}">${[1,2,3,4,5].map(i=>`<i class="${i<=n?"on":""}"></i>`).join("")}</span>`;
}
const confiancaLonga = h => `${pontinhos(h)}<span>${h ? `Passou perto desta hora em ${h.vezes} de ${h.dias} ${diasTxt(h)}.` : "A hora é só do quadro da cidade. O app ainda não viu esta linha passar aqui em dias como hoje."}</span>`;
/* uma linha igual para cada ônibus do ponto: destino, se dá tempo e quantos minutos faltam */
function ptOnibus(o){
  const t = o.tempo||{}, extra = [], nd = nomeEDestino(o.linha, o.destino);
  const da = {da:`<span class="bom">Dá tempo</span>, saia em até ${t.sair_min} min`, saia:'<span class="medio">Saia agora</span>', nao_da:'<span class="ruim">Não dá tempo</span> a pé'}[t.como];
  if (da) extra.push(da);
  if (o.termina) extra.push("Termina aqui");
  if (o.no_terminal) extra.push("Parado no terminal, sem hora de sair");
  else if (o.hora_saida) extra.push(`Terminal às ${esc(o.hora_saida)}`);
  if (o.sem_sinal_s) extra.push(`Sem sinal há ${fmtIdade(o.sem_sinal_s)}`);
  if (!extra.length && o.ao_vivo && o.dist_m != null) extra.push("A "+fmtDist(o.dist_m));
  const fonte = o.sem_sinal_s ? "estimado" : o.ao_vivo && !o.saida ? vivoTxt("ao vivo") : o.id ? "a caminho" : "previsto";
  if (!o.id && nd.b) nd.b = "";          // sem veículo, a confiança vale mais que o destino repetido
  const conf = o.id ? "" : pontinhos(o.chance);
  const dentro = `<span class="pt-l${o===pontoD.destaque ? " a" : ""}">${esc(o.linha)}</span><span class="c"><b class="nl">${esc(nd.a)}${o.acessivel ? ACESSIVEL : ""}</b>${nd.b ? `<span class="meta uma">${esc(nd.b)}</span>` : ""}
    <span class="meta">${extra.slice(0,2).join(". ")}</span></span><span class="fim">${o.no_terminal || o.eta_min == null ? '<span class="meta">sem hora</span>' : ptMin(o.eta_min)+`<span class="meta">${fonte}</span>${conf}`}</span>`;
  const i = [pontoD.destaque, ...pontoD.vindo].indexOf(o);
  return `<button type="button" class="li" onclick="${o.ao_vivo ? `selecionarOnibus('${esc(o.id)}')` : `abrirPrevisto([pontoD.destaque, ...pontoD.vindo][${i}])`}">${dentro}</button>`;
}
function ptDepois(h){
  return `<div class="li"><span class="pt-l">${esc(h.linha)}</span><span class="c"><b class="nl">${esc(nomeLinha(h.linha)||"Linha "+h.linha)}</b>
    <span class="meta">Passou em ${h.vezes} de ${h.dias} ${diasTxt(h)}${h.ate - h.de >= 4 ? `, das ${ptHora(h.de)} às ${ptHora(h.ate)}` : ""}</span></span>
    <span class="fim"><span class="mi">${ptHora(h.min)}</span>${pontinhos(h)}</span></div>`;
}
function htmlPonto(){
  const d = pontoD, pe = d && d.ok && d.pe;
  const sub = pontosErro ? "Não deu para carregar. Tento de novo em instantes." : !d ? "Vendo o que vem…" : !d.ok ? "Não deu para carregar agora"
    : pe ? (pe.no_ponto ? "Você está neste ponto" : `${Math.max(1,Math.round(pe.min))} min a pé, ${fmtDist(pe.dist_m)}`)
    : d.pos ? "Longe de você" : "Sem a sua posição";
  // o nome bonito tira "(SAIDA)" e "(CHEGADA)"; com as duas paradas no mapa, diz qual é esta
  const lado = /\(chegada\)\s*$/i.test(pontoSel.nome) ? "Lado da chegada · " : /\(sa[ií]da\)\s*$/i.test(pontoSel.nome) ? "Lado da saída · " : "";
  const topo = `<div class="lh" style="align-items:flex-start"><button class="btn-x v" type="button" title="Voltar" onclick="fecharPonto()">${ic("vo")}</button>
    <div class="c"><div class="st">${esc(ruaComNumero(pontoSel.nome))}</div><div class="meta">${lado}${sub}</div></div></div>`;
  if (!d) return topo + (pontosErro ? "" : ESQUELETO);
  if (!d.ok) return topo;
  const linhas = d.acompanhadas.join(", "), vindo = [...(d.destaque ? [d.destaque] : []), ...d.vindo];
  const depois = d.depois.length ? d.depois.map(ptDepois).join("")
    : `<p class="hint">${linhas ? `O app ainda não viu a ${esc(linhas)} passar aqui nas próximas 4 horas, em dias como hoje.`
        : "O app só aprende os horários das linhas que você acompanha, e nenhuma passa aqui."}</p>`;
  return topo + `<div class="corpo">
    ${d.aviso ? caixa("ale", esc(d.aviso), "am") : ""}
    <div style="margin-top:12px">${vindo.length ? vindo.map(ptOnibus).join("") : '<p class="hint">Nenhum ônibus vindo agora.</p>'}</div>
    ${(d.talvez||[]).length ? `<div class="sec">Talvez, sem GPS no mapa</div>${d.talvez.map(x=>`<div class="li"><span class="pt-l">${esc(x.linha)}</span><span class="c"><b class="nl">${esc(nomeLinha(x.linha)||"Linha "+x.linha)}</b><span class="meta">${jaPegou(x)}</span></span><span class="fim"><span class="mi">~${ptHora(x.min)}</span></span></div>`).join("")}` : ""}
    <div class="sec">Mais tarde, pelo que o app já viu</div>${depois}
    ${(d.linhas||[]).length ? `<div class="sec">Todas as linhas deste ponto</div><div>${d.linhas.map(l=>linhaComNome(l)).join("")}</div>` : ""}
    ${pe && d.idade_s >= 90 ? `<p class="hint">${ptIdade(d)}.</p>` : ""}</div>`;
}


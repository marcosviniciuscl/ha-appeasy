/* ------------------------------------------------ laços */
/* -------- select próprio: o nativo falha no WebView e no tema escuro, e não tem busca --------
   Todo <select> da tela, mesmo os que aparecem depois (rede, simulação, memória), ganha um botão no
   jeito dos campos. O nativo continua por baixo: escolher muda o valor dele e dispara "change", então
   quem lê a tela não muda. `data-t` e `data-sub` numa <option> dão o texto em duas linhas. */
const CSEL_BUSCA = 8;           // a partir disso, a lista tem busca
const cselFolha = () => matchMedia("(max-width: 699px)").matches;
let cselAberto = null;          // {sel, btn, foco, itens}
function cselTitulo(sel){
  const l = sel.id && document.querySelector(`label[for="${CSS.escape(sel.id)}"]`);
  return (l && l.textContent.trim()) || sel.getAttribute("aria-label") || "Escolha";
}
function cselTexto(o){ return {t:o.dataset.t || o.textContent, sub:o.dataset.sub || ""}; }
function cselPainel(){
  let pn = document.getElementById("csel-pn");
  if (pn) return pn;
  pn = document.createElement("div");
  pn.id = "csel-pn"; pn.className = "csel-pn"; pn.hidden = true;
  pn.setAttribute("role", "dialog"); pn.setAttribute("aria-modal", "true");
  pn.innerHTML = `<div class="cab"><b id="csel-tit"></b><button type="button" class="btn-x" aria-label="Fechar">${ic("close")}</button></div>
    <div class="bsc" hidden>${ic("search")}<input type="search" id="csel-q" placeholder="Buscar" aria-label="Buscar na lista" autocomplete="off" enterkeyhint="search"></div>
    <div class="csel-ops" role="listbox" aria-labelledby="csel-tit"></div>`;
  const fundo = document.createElement("div");
  fundo.id = "csel-fundo"; fundo.className = "csel-fundo"; fundo.hidden = true;
  document.body.append(fundo, pn);
  fundo.addEventListener("click", ()=>cselFechar());
  pn.querySelector(".btn-x").addEventListener("click", ()=>cselFechar(true));
  pn.querySelector("#csel-q").addEventListener("input", ()=>cselLista());
  pn.addEventListener("keydown", cselTeclas);
  pn.querySelector(".csel-ops").addEventListener("click", e=>{
    const op = e.target.closest(".op"); if (op) cselEscolher(+op.dataset.i);
  });
  return pn;
}
function cselLista(){
  const pn = cselPainel(), {sel} = cselAberto, q = _semAcento(pn.querySelector("#csel-q").value.trim());
  const itens = Array.from(sel.options).map((o,i)=>({i, o, ...cselTexto(o)}))
    .filter(x=>!x.o.disabled && !x.o.hidden && (!q || q.split(/\s+/).every(p=>_semAcento(x.t+" "+x.sub).includes(p))));
  cselAberto.itens = itens;
  cselAberto.foco = Math.max(0, itens.findIndex(x=>x.i===sel.selectedIndex));
  const ops = pn.querySelector(".csel-ops");
  ops.innerHTML = itens.length ? itens.map((x,k)=>`<div class="op" role="option" id="csel-op-${k}" data-i="${x.i}" aria-selected="${x.i===sel.selectedIndex}">
      <span class="t"><b>${esc(x.t)}</b>${x.sub ? `<span class="sub">${esc(x.sub)}</span>` : ""}</span>${ic("check")}</div>`).join("")
    : `<div class="vazio-op">Nada com “${esc(pn.querySelector("#csel-q").value.trim())}”.</div>`;
}
function cselMarcarFoco(rolar){
  const ops = cselPainel().querySelectorAll(".csel-ops .op");
  ops.forEach((o,k)=>o.classList.toggle("foco", k===cselAberto.foco && cselAberto.teclou));
  const o = ops[cselAberto.foco];
  if (o && rolar) o.scrollIntoView({block:"nearest"});
}
function cselAbrir(sel, btn){
  if (cselAberto) cselFechar();
  const pn = cselPainel(), fundo = document.getElementById("csel-fundo"), folha = cselFolha(), longa = sel.options.length >= CSEL_BUSCA;
  cselAberto = {sel, btn, foco:0, itens:[], teclou:false};
  pn.querySelector("#csel-tit").textContent = cselTitulo(sel);
  pn.querySelector(".cab").hidden = !folha;
  pn.querySelector(".bsc").hidden = !longa;
  pn.querySelector("#csel-q").value = "";
  pn.className = "csel-pn" + (folha ? " folha" : "");
  pn.style.cssText = "";
  fundo.hidden = !folha;
  pn.hidden = false;
  cselLista();
  btn.setAttribute("aria-expanded", "true");
  if (folha){
    pn.style.height = pn.getBoundingClientRect().height + "px";    // a folha não encolhe enquanto se busca
    pn.classList.add("on"); fundo.classList.add("on");
  } else {
    const r = btn.getBoundingClientRect(), largura = Math.max(r.width, Math.min(360, innerWidth - 16));
    const embaixo = innerHeight - r.bottom - 12, emcima = r.top - 12, abaixo = embaixo >= 240 || embaixo >= emcima;
    pn.style.width = largura + "px";
    pn.style.left = Math.max(8, Math.min(r.left, innerWidth - largura - 8)) + "px";
    pn.style.maxHeight = Math.min(440, Math.max(160, abaixo ? embaixo : emcima)) + "px";
    if (abaixo) pn.style.top = (r.bottom + 4) + "px"; else pn.style.bottom = (innerHeight - r.top + 4) + "px";
  }
  const at = pn.querySelector('.op[aria-selected="true"]');
  if (at) at.scrollIntoView({block:"center"});
  // no celular o teclado só abre se a pessoa tocar na busca; no computador o foco já vai para ela
  if (!folha) (longa ? pn.querySelector("#csel-q") : pn.querySelector(".csel-ops")).focus({preventScroll:true});
}
function cselFechar(voltarFoco){
  if (!cselAberto) return;
  const pn = cselPainel(), fundo = document.getElementById("csel-fundo"), {btn} = cselAberto;
  btn.setAttribute("aria-expanded", "false");
  cselAberto = null;
  if (pn.classList.contains("folha")){
    pn.classList.remove("on"); fundo.classList.remove("on");
    setTimeout(()=>{ if (!cselAberto){ pn.hidden = true; fundo.hidden = true; } }, 220);
  } else pn.hidden = fundo.hidden = true;
  if (voltarFoco) btn.focus({preventScroll:true});
}
function cselEscolher(i){
  const {sel} = cselAberto;
  const mudou = sel.selectedIndex !== i;
  sel.selectedIndex = i;
  cselFechar(true);
  if (mudou) sel.dispatchEvent(new Event("change", {bubbles:true}));
  cselRotulo(sel);
}
function cselTeclas(e){
  if (!cselAberto) return;
  const n = cselAberto.itens.length;
  if (e.key === "Escape"){ e.preventDefault(); return cselFechar(true); }
  if (e.key === "Tab"){ return cselFechar(); }
  if (e.key === "ArrowDown" || e.key === "ArrowUp"){
    e.preventDefault();
    if (!n) return;
    cselAberto.teclou = true;
    cselAberto.foco = (cselAberto.foco + (e.key === "ArrowDown" ? 1 : n - 1)) % n;
    return cselMarcarFoco(true);
  }
  if (e.key === "Enter" && n){
    e.preventDefault();
    return cselEscolher(cselAberto.itens[Math.min(cselAberto.foco, n - 1)].i);
  }
}
function cselRotulo(sel){
  const btn = sel._cselBtn; if (!btn) return;
  const o = sel.options[sel.selectedIndex];
  btn.querySelector(".cv").textContent = o ? o.textContent : "";
  btn.disabled = sel.disabled;
}
function aprimorarSelect(sel){
  if (!sel || sel.dataset.csel || sel.multiple) return;
  sel.dataset.csel = "1";
  const wrap = document.createElement("div");
  wrap.className = "csel";
  sel.parentNode.insertBefore(wrap, sel);
  wrap.appendChild(sel);
  sel.tabIndex = -1;
  const btn = document.createElement("button");
  btn.type = "button"; btn.className = "csel-btn";
  btn.setAttribute("aria-haspopup", "listbox"); btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-label", cselTitulo(sel));
  btn.innerHTML = `<span class="cv"></span>${ic("ir")}`;
  wrap.appendChild(btn);
  sel._cselBtn = btn;
  if (sel.id) document.querySelectorAll(`label[for="${CSS.escape(sel.id)}"]`).forEach(l=>l.addEventListener("click", e=>{ e.preventDefault(); btn.focus(); }));
  btn.addEventListener("click", e=>{ e.stopPropagation(); cselAberto && cselAberto.sel === sel ? cselFechar() : cselAbrir(sel, btn); });
  btn.addEventListener("keydown", e=>{ if (["ArrowDown","ArrowUp"].includes(e.key)){ e.preventDefault(); cselAbrir(sel, btn); } });
  sel.addEventListener("change", ()=>cselRotulo(sel));
  new MutationObserver(()=>cselRotulo(sel)).observe(sel, {childList:true, subtree:true, attributes:true, attributeFilter:["selected","disabled"]});
  const proto = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  Object.defineProperty(sel, "value", {configurable:true, get(){ return proto.get.call(sel); }, set(v){ proto.set.call(sel, v); cselRotulo(sel); }});
  const pi = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "selectedIndex");
  Object.defineProperty(sel, "selectedIndex", {configurable:true, get(){ return pi.get.call(sel); }, set(v){ pi.set.call(sel, v); cselRotulo(sel); }});
  cselRotulo(sel);
}
// os selects que as telas desenham depois também ganham o botão
new MutationObserver(ms=>{
  for (const m of ms) for (const n of m.addedNodes){
    if (n.nodeType !== 1) continue;
    if (n.tagName === "SELECT") aprimorarSelect(n);
    else if (n.querySelector) n.querySelectorAll("select").forEach(aprimorarSelect);
  }
  if (cselAberto && !document.body.contains(cselAberto.sel)) cselFechar();
}).observe(document.body, {childList:true, subtree:true});
addEventListener("resize", ()=>{ if (cselAberto && !cselFolha()) cselFechar(); });
addEventListener("scroll", e=>{ if (cselAberto && !cselFolha() && !cselPainel().contains(e.target)) cselFechar(); }, true);
document.addEventListener("click", e=>{ if (cselAberto && !cselFolha() && !cselPainel().contains(e.target)) cselFechar(); });

/* -------- lista própria para os campos de busca (o datalist nativo quase
   não abre no celular): mostra as opções e filtra conforme você digita -------- */
function _semAcento(s){
  try { return String(s||"").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); }
  catch(_) { return String(s||"").toLowerCase(); }
}
function aprimorarDatalist(inp){
  const dl = inp && inp.getAttribute && document.getElementById(inp.getAttribute("list") || "");
  if (!inp || !dl || inp.dataset.dl) return;
  inp.dataset.dl = "1";
  inp.removeAttribute("list");   // evita a lista nativa (duplicada) por cima da nossa
  const list = document.createElement("div");
  list.className = "csel-list";
  document.body.appendChild(list);
  let atual = [], selecionando = false, abertoEm = 0;
  const opcoes = ()=> Array.from(dl.options).map(o=>({
    v: o.value, t: (o.textContent || "").trim() || o.value }));
  const fechar = ()=>{ list.classList.remove("on"); };
  const render = (filtro)=>{
    const f = _semAcento(filtro);
    atual = opcoes().filter(o=> !f || _semAcento(o.t).includes(f) || _semAcento(o.v).includes(f));
    list.innerHTML = atual.length
      ? atual.slice(0, 100).map((o,i)=>{
          const sub = _semAcento(o.t).includes(_semAcento(o.v)) ? "" :
            `<div class="sub">${esc(o.v)}</div>`;
          return `<div class="op" data-i="${i}"><div>${esc(o.t)}</div>${sub}</div>`;
        }).join("")
      : '<div class="op vazio-op">sem opções</div>';
  };
  const abrir = ()=>{
    render(inp.value);
    list.classList.add("on");
    abertoEm = Date.now();
    const r = inp.getBoundingClientRect();
    const vh = (window.visualViewport && window.visualViewport.height) || window.innerHeight;
    const largura = Math.min(Math.max(r.width || 220, 220), window.innerWidth - 16);
    list.style.width = largura + "px";
    list.style.left = Math.max(8, Math.min(r.left, window.innerWidth - largura - 8)) + "px";
    const abaixo = vh - r.bottom - 12;
    const acima = r.top - 12;
    const altura = Math.max(140, Math.min(vh * 0.5, Math.max(abaixo, acima)));
    list.style.maxHeight = altura + "px";
    list.style.top = (abaixo >= 160 || abaixo >= acima)
      ? (r.bottom + 4) + "px"
      : Math.max(8, r.top - Math.min(altura, acima) - 4) + "px";
  };
  inp.addEventListener("focus", abrir);
  inp.addEventListener("click", abrir);
  inp.addEventListener("input", ()=>{ if (!selecionando) { list.classList.contains("on") ? render(inp.value) : abrir(); } });
  inp.addEventListener("blur", ()=> setTimeout(fechar, 160));
  // preventDefault mantém o foco no campo (senão o blur fecha a lista antes do toque)
  list.addEventListener("mousedown", e=> e.preventDefault());
  list.addEventListener("click", e=>{
    const op = e.target.closest(".op");
    if (!op || op.classList.contains("vazio-op")) return;
    const o = atual[+op.dataset.i];
    if (!o) return;
    selecionando = true;
    inp.value = o.v;
    inp.dispatchEvent(new Event("input", {bubbles:true}));
    inp.dispatchEvent(new Event("change", {bubbles:true}));
    selecionando = false;
    fechar();
    // no campo de linhas do trajeto, escolher a opção já adiciona a linha
    if (inp.id === "tr-linha") adicionarLinhaTrajeto();
    if (inp.id === "ln-nova") acompanharLinha();
  });
  document.addEventListener("click", e=>{ if (e.target!==inp && !list.contains(e.target)) fechar(); });
  // o teclado/orientação muda o viewport: reposiciona a lista em vez de fechá-la
  window.addEventListener("resize", ()=>{ if (list.classList.contains("on")) abrir(); });
  // fecha ao rolar, mas ignora o rolamento inicial que o teclado provoca ao focar
  window.addEventListener("scroll", e=>{
    if (e.target !== list && Date.now() - abertoEm > 800) fechar();
  }, true);
  // o teclado muda o viewport: reposiciona a lista
  if (window.visualViewport) window.visualViewport.addEventListener("resize",
    ()=>{ if (list.classList.contains("on")) abrir(); });
  new MutationObserver(()=>{ if (list.classList.contains("on")) render(inp.value); })
    .observe(dl, {childList:true, subtree:true});
}

setInterval(()=>carregarMapa(), SIM ? 3000 : 12000);
if (SIM){ simVez(); setInterval(simVez, 1000); }
setInterval(atualizarPontos, SIM ? 6000 : 20000);
setInterval(atualizarRota, 30000);
setInterval(carregarEstado, 60000);
carregarRotinas();
setInterval(()=>{ if (!document.hidden) carregarRotinas(); }, 300000);
setInterval(aquiVez, 10000);
// o celular congela a página em segundo plano: ao voltar, atualiza na hora
document.addEventListener("visibilitychange", ()=>{
  aquiVez(); if (!document.hidden) menuHA.repete();
  if (!document.hidden && est){ carregarMapa(); carregarEstado(); atualizarPontos(); atualizarRota(); }
});


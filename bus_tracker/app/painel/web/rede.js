/* Tela "Rede neural" (Mais). A primeira parte é a conta, sem tela: tests/rede_conta.js confere com
   modelos.prever. A segunda desenha. Tudo roda no aparelho, com o que /api/rede mandou. */
const RedeConta = (()=>{
  const ENT = 14, DIST_COMP = 12000;                  // ENT = len(modelos.ENTRADAS)
  const soma = v => v.reduce((a, b)=>a+b, 0), media = v => v.length ? soma(v)/v.length : null, lim = (v, a, b)=>Math.max(a, Math.min(b, v));
  /* as informações que a pessoa entende; cada uma junta uma ou mais entradas. A de linha pega o resto */
  const GRUPOS = [["hora", [0,1]], ["dia", [2,3]], ["dist", [4]], ["conta", [5]], ["lugar", [6,7]], ["vel", [8]], ["ritmo", [9]], ["frente", [10]],
                  ["chuva", [11,13]], ["medido", [12]], ["linha", null]];
  const indices = n => GRUPOS.map(([, i])=>i || [...Array(n-ENT)].map((_, q)=>ENT+q));
  /* {hora, dia, dist, …} de uma comparação gravada, e o caminho de volta */
  function deX(x, k){
    let h = Math.atan2(x[0], x[1])*12/Math.PI; if (h < 0) h += 24;
    return {hora:h, dia:x[2] ? 1 : x[3] ? 2 : 0, dist:x[4]*1000, conta:x[5], lugar:x[6], vel:x[8]*30, ritmo:x[9], frente:x[10],
            chuva:Math.expm1(x[11]), molhada:Math.expm1(x[13]), medido:x[12] ? 1 : 0, linha:k};
  }
  /* m = {chaves, clima}: linha que a rede não conhece fica com zero em todas */
  function paraX(p, m, comp={}){
    const c = m.clima ? 1 : 0;
    return [Math.sin(Math.PI*p.hora/12), Math.cos(Math.PI*p.hora/12), +(p.dia===1), +(p.dia===2), Math.min(p.dist, 8000)/1000, p.conta, p.lugar,
      p.lugar+p.dist/(comp[p.linha]||DIST_COMP), Math.min(p.vel, 80)/30, p.ritmo, p.frente, c*Math.log1p(p.chuva), p.medido, c*Math.log1p(p.molhada),
      ...m.chaves.map(k=>+(k===p.linha))];
  }
  const normal = (x, m)=>x.map((v, i)=>(v-m.media[i])/m.desvio[i]);
  /* uma rede: soma dos pesos vezes o que chega, mais o viés; tanh nas camadas do meio */
  function frente(rede, z){
    const at = [z], so = [z];
    rede.forEach(([w, b], c)=>{ const a = at[c], s = w.map((li, j)=>{ let t = b[j]; for (let i=0; i<li.length; i++) t += li[i]*a[i]; return t; });
      so.push(s); at.push(c < rede.length-1 ? s.map(Math.tanh) : s); });
    return {at, so, y:at[at.length-1][0]};
  }
  const saidas = (m, z)=>m.redes.map(r=>frente(r, z).y);
  const fatorDe = (m, z)=>Math.exp(lim(media(saidas(m, z)), -m.corte, m.corte));
  /* Shapley exato: todos os conjuntos de informações, com as que faltam no valor médio (z = 0).
     Em ordem de Gray só uma informação entra ou sai por vez, então a 1ª camada é atualizada, não refeita */
  function pesos(m, z){
    const g = indices(z.length), n = g.length, tot = 1 << n, y = new Float64Array(tot), bits = new Uint8Array(tot), fat = [1];
    for (let i=1; i<=n; i++) fat[i] = fat[i-1]*i;
    for (let q=1; q<tot; q++) bits[q] = bits[q >> 1]+(q & 1);
    for (const [[w1, b1], [w2, b2], [w3, b3]] of m.redes){
      const parte = g.map(idx=>w1.map(li=>soma(idx.map(i=>li[i]*z[i])))), s = b1.slice(), a = new Float64Array(s.length);
      let mask = 0;
      for (let q=0; q<tot; q++){
        if (q){ const bit = 31-Math.clz32(q & -q), sg = mask >> bit & 1 ? -1 : 1; mask ^= 1 << bit; const v = parte[bit]; for (let j=0; j<s.length; j++) s[j] += sg*v[j]; }
        for (let j=0; j<s.length; j++) a[j] = Math.tanh(s[j]);
        let o = b3[0];
        for (let k=0; k<w2.length; k++){ let t = b2[k]; const li = w2[k]; for (let j=0; j<a.length; j++) t += li[j]*a[j]; o += w3[0][k]*Math.tanh(t); }
        y[mask] += o/m.redes.length;
      }
    }
    const phi = g.map((_, i)=>{ let t = 0; for (let q=0; q<tot; q++) if (!(q >> i & 1)) t += fat[bits[q]]*fat[n-bits[q]-1]/fat[n]*(y[q | 1 << i]-y[q]); return t; });
    return {phi, medio:y[0], y:y[tot-1]};
  }
  /* o sinal de cada ligação é peso × valor que chega; as entradas da mesma informação somam */
  function sinais(rede, z){
    const f = frente(rede, z), g = indices(z.length);
    return {f, s:[rede[0][0].map(li=>g.map(i=>soma(i.map(q=>li[q]*z[q])))), ...[1, 2].map(c=>rede[c][0].map(li=>li.map((w, i)=>w*f.at[c][i])))],
            ent:g.map(i=>Math.max(0, ...i.map(q=>Math.abs(z[q]))))};
  }
  return {ENT, GRUPOS, soma, media, lim, deX, paraX, normal, frente, saidas, fatorDe, pesos, sinais, DIST_COMP};
})();
if (typeof module !== "undefined") module.exports = RedeConta;

const RedeTela = (()=>{
  const {ENT, GRUPOS, soma, media, lim, deX, paraX, normal, frente, saidas, fatorDe, pesos, sinais, DIST_COMP} = RedeConta;
  const $ = (s, r=document)=>r.querySelector(s), $$ = (s, r=document)=>[...r.querySelectorAll(s)];
  const n1 = (v, c=1)=>v==null ? "–" : (+v).toFixed(c).replace("-", "−").replace(".", ",");
  const sinal = (v, c=0)=>{ const r = n1(Math.abs(v), c); return (/[1-9]/.test(r) ? v > 0 ? "+" : "−" : "")+r; }, mil = v=>v.toLocaleString("pt-BR");
  const dia = ts=>new Date(ts*1000).toLocaleDateString("pt-BR", {day:"2-digit", month:"2-digit"}), dd = s=>s.slice(8)+"/"+s.slice(5, 7);
  const hm = h=>{ const m = Math.round(h*60); return String(Math.floor(m/60)%24).padStart(2, "0")+":"+String(m%60).padStart(2, "0"); };
  const maisTempo = v=>Math.abs(v) < .005 ? "no ritmo normal" : `${n1(100*Math.abs(Math.exp(v)-1), 0)}% ${v > 0 ? "mais lento" : "mais rápido"}`;
  const maius = s=>s ? s[0].toUpperCase()+s.slice(1) : "";
  const COR = {base:"var(--md-base)", arvore:"var(--md-arvore)", rede:"var(--md-rede)"}, NOME = {base:"Conta atual", arvore:"Árvores", rede:"Rede neural"};
  const MAIS = "var(--rn-mais)", MENOS = "var(--rn-menos)", corSinal = v=>v < 0 ? MENOS : MAIS;
  let R = null, N = null, M = null, T = null, G = [], falhou = false, relogio = null, espera = null, vez = 0, lg = 0, quadroRaf = 0;
  const S = {aba:"prev", nota:null, p:null, orig:null, abre:"ritmo", rede:0, sel:null, mapa:1, quadro:null, linha:"", fonte:"rede", dim:"dist", regra:null, ponto:null};
  const vivo = ()=>!!(T && T.treinando && T.treino);

  /* ---------------------------------------------------------- as informações */
  const SN = [{v:0, t:"Não"}, {v:1, t:"Sim"}];
  function montarGrupos(){
    const def = {hora:{t:"Hora", passo:.25, f:hm}, dia:{t:"Dia", op:[{v:0, t:"Dia útil"}, {v:1, t:"Sábado"}, {v:2, t:"Domingo ou feriado"}]},
      dist:{t:"Distância", passo:100, f:v=>n1(v/1000)+" km"}, conta:{t:"Conta atual", passo:.02, f:v=>n1(18*Math.exp(-v), 0)+" km/h até o ponto"},
      lugar:{t:"Lugar na linha", passo:.02, f:v=>n1(100*v, 0)+"% do caminho"}, vel:{t:"Velocidade agora", passo:1, f:v=>n1(v, 0)+" km/h"},
      ritmo:{t:"Ritmo do ônibus", passo:.02, f:maisTempo}, frente:{t:"Ônibus da frente", passo:.02, f:maisTempo},
      chuva:{t:"Chuva", passo:.1, f:v=>v < .05 ? "sem chuva" : n1(v)+" mm por hora"}, medido:{t:"Trecho já medido", op:SN},
      linha:{t:"Linha e sentido", op:R.chaves.map((k, i)=>({v:k, t:R.nomes[i]}))}};
    G = GRUPOS.map(([id])=>{ const [min, max] = N.faixas[id]||[]; return {id, min, max, ...def[id]}; });
  }
  const conhece = k=>R.chaves.indexOf(k) < R.conhece;
  const modelo = ()=>({redes:R.redes, chaves:R.chaves.slice(0, R.conhece), media:R.media, desvio:R.desvio, clima:R.clima, corte:R.corte});
  /* a régua do meio do treino não diz se a chuva entrou: coluna zerada tem média 0 e desvio 1 */
  const comRegua = q=>({...q, clima:!(q.media[11]===0 && q.desvio[11]===1), corte:R.corte});
  const zDe = (p, m)=>normal(paraX(p, m, N.vistos.comp), m);
  const baseDe = p=>p.dist/5*Math.exp(p.conta), fator = p=>{ const m = modelo(); return fatorDe(m, zDe(p, m)); };
  const txtDe = (g, p)=>{ const v = p[g.id]; if (g.op) return (g.op.find(o=>o.v===v)||{t:"itinerário antigo"}).t;
    return g.id==="chuva" && p.molhada >= .05 ? (p.chuva < .05 ? "parou, pista molhada" : g.f(v)+", pista molhada") : g.f(v); };
  const nomeK = k=>R.nomes[R.chaves.indexOf(k)] || k;
  const nomeNota = n=>`${dia(n.ts)} ${fmtHora(n.ts)}, ${nomeK(n.k)}, ${n1(n.m/1000)} km`;
  function escolher(n){ S.nota = n; S.p = deX(n.x, n.k); S.p.dist = n.m; S.p.conta = Math.log(n.b/(n.m/5)); S.orig = {...S.p}; }
  const mudou = g=>S.p[g.id] !== S.orig[g.id];
  const casos = g=>g.id==="linha" ? R.chaves.map(k=>N.vistos.linha[k]||0) : N.vistos[g.id];

  /* ---------------------------------------------------------------- desenhos */
  const dica = ()=>$("#nn-dica");
  function mostra(e, t){ const d = dica(); d.textContent = t; d.style.opacity = 1; const r = d.getBoundingClientRect();
    d.style.left = lim(e.clientX+14, 8, innerWidth-r.width-8)+"px"; d.style.top = Math.max(8, e.clientY-r.height-14)+"px"; }
  const some = ()=>{ const d = dica(); if (d) d.style.opacity = 0; };
  const marcas = (a, b, n=4)=>{ const bruto = (b-a)/n; if (!(bruto > 0)) return [a]; const p = 10**Math.floor(Math.log10(bruto)), q = [1, 2, 2.5, 5, 10].map(x=>x*p).find(x=>x >= bruto-1e-12), v = [];
    for (let t = Math.ceil(a/q-1e-9)*q; t <= b+1e-9; t += q) v.push(+t.toFixed(6)); return v; };
  const quadroSvg = (el, W, H)=>{ el.setAttribute("viewBox", `0 0 ${W} ${H}`); el.style.height = H+"px"; };
  /* linhas com cruz: xs são os rótulos, series {nome, cor, v} */
  function linhas(el, xs, series, fmt, op={}){
    const W = el.clientWidth, H = 180, L = 38, Rr = 12, T0 = 10, Bb = 24, vs = series.flatMap(s=>s.v.filter(v=>v!=null)), piso = op.piso||0, topo = Math.max(piso+.01, Math.max(...vs)*(op.piso ? 1.02 : 1.1));
    const px = i=>L+(xs.length < 2 ? .5 : i/(xs.length-1))*(W-L-Rr), py = v=>T0+(1-(v-piso)/(topo-piso))*(H-T0-Bb), cada = Math.ceil(xs.length/(W/62));
    const so = (s, i)=>s.v[i]!=null && s.v[i-1]==null && s.v[i+1]==null;
    quadroSvg(el, W, H);
    el.innerHTML = marcas(piso, topo, 3).map(v=>`<line x1="${L}" x2="${W-Rr}" y1="${py(v)}" y2="${py(v)}" stroke="var(--linha)"/><text x="${L-7}" y="${py(v)+4}" text-anchor="end">${fmt(v, 1)}</text>`).join("")
      + xs.map((x, i)=>i%cada ? "" : `<text x="${px(i)}" y="${H-5}" text-anchor="middle">${x}</text>`).join("")
      + (op.marca!=null ? `<line x1="${px(op.marca)}" x2="${px(op.marca)}" y1="${T0}" y2="${H-Bb}" stroke="var(--txt)" stroke-dasharray="3 3"/>` : "")
      + series.map(s=>`<path d="${s.v.map((v, i)=>v==null ? "" : (i && s.v[i-1]!=null ? "L" : "M")+px(i).toFixed(1)+" "+py(v).toFixed(1)).join("")}" fill="none" stroke="${s.cor}" stroke-width="2" stroke-linejoin="round"/>`
        + (s.nome ? s.v.map((v, i)=>i===op.marca && v!=null || so(s, i) ? `<circle cx="${px(i)}" cy="${py(v)}" r="5" fill="${s.cor}" stroke="var(--card)" stroke-width="2"/>` : "").join("") : "")).join("") + `<g class="cz"></g>`;
    el.dataset.vivo = 1;
    const onde = e=>lim(Math.round((e.clientX-el.getBoundingClientRect().left-L)/(W-L-Rr)*(xs.length-1)), 0, xs.length-1);
    el.onpointermove = e=>{ const i = onde(e); $(".cz", el).innerHTML = `<line x1="${px(i)}" x2="${px(i)}" y1="${T0}" y2="${H-Bb}" stroke="var(--txt2)"/>`;
      mostra(e, (op.x||"")+xs[i]+"\n"+series.filter(s=>s.nome && s.v[i]!=null).map(s=>`${fmt(s.v[i])}  ${s.nome}`).join("\n")); };
    el.onpointerleave = ()=>{ some(); const c = $(".cz", el); if (c) c.innerHTML = ""; };
    el.onclick = op.toque ? e=>op.toque(onde(e)) : null;
  }
  function barras(el, xs, series, fmt){
    const W = el.clientWidth, H = 176, L = 34, T0 = 10, Bb = 24, topo = Math.max(...series.flatMap(s=>s.v.map(v=>v||0)), .01)*1.08, g = (W-L)/xs.length, larg = Math.max(2, Math.min(22, (g-6)/series.length-2)), py = v=>T0+(1-v/topo)*(H-T0-Bb), cada = Math.ceil(xs.length/((W-L)/44));
    quadroSvg(el, W, H);
    el.innerHTML = marcas(0, topo, 3).map(v=>`<line x1="${L}" x2="${W}" y1="${py(v)}" y2="${py(v)}" stroke="var(--linha)"/><text x="${L-7}" y="${py(v)+4}" text-anchor="end">${n1(v, topo < 3 || v%1 ? 1 : 0)}</text>`).join("")
      + xs.map((x, i)=>{ const cx = L+g*(i+.5), x0 = cx-(series.length*(larg+2)-2)/2;
        return series.map((s, k)=>{ const v = s.v[i]; if (v==null) return ""; const y = py(v), r = Math.max(0, Math.min(4, larg/2, H-Bb-y)), a = x0+k*(larg+2);
          return `<path fill="${s.cor}" d="M${a} ${H-Bb}V${y+r}q0 ${-r} ${r} ${-r}h${larg-2*r}q${r} 0 ${r} ${r}V${H-Bb}z"/>`; }).join("")
          + (i%cada ? "" : `<text x="${cx}" y="${H-6}" text-anchor="middle">${esc(x)}</text>`)
          + `<rect x="${L+g*i}" y="0" width="${g}" height="${H}" fill="transparent" data-d="${esc(x)}\n${series.map(s=>s.v[i]==null ? "" : fmt(s.v[i])+"  "+s.nome).join("\n")}"/>`; }).join("");
  }
  const leg = (...q)=>`<div class="nn-leg">${q.map(([c, t])=>`<span><i style="--c:${c}"></i>${t}</span>`).join("")}</div>`, legM = (...q)=>leg(...q.map(n=>[COR[n], NOME[n]]));
  /* poucas opções curtas: botões lado a lado; muitas: lista */
  const escolha = (nome, itens, at, rotulo)=>itens.length > 4
    ? `<select data-s="${nome}" aria-label="${rotulo}">${itens.map(([v, t])=>`<option value="${esc(v)}"${String(at)===String(v) ? " selected" : ""}>${esc(t)}</option>`).join("")}</select>`
    : `<div class="nn-seg" role="group" aria-label="${rotulo}">${itens.map(([v, t])=>`<button type="button" data-a="${nome}" data-v="${esc(v)}" aria-pressed="${String(at)===String(v)}">${esc(t)}</button>`).join("")}</div>`;
  const barraH = (nome, frac, cor, txt, grade="")=>`<div class="nn-ba"${grade ? ` style="grid-template-columns:${grade}"` : ""}><span>${nome}</span><i><u style="width:${lim(100*frac, 0, 100)}%;--c:${cor}"></u></i><b>${txt}</b></div>`;
  const aviso = t=>`<div class="nn-av">${t}</div>`;

  /* ------------------------------------------------------------- 1. previsão */
  function abaPrev(cx){
    if (!S.nota){ cx.innerHTML = `<div class="card"><h2>Nenhuma previsão gravada ainda</h2><p class="m">O app anota sozinho o que prevê para cada ônibus na rua e quanto ele levou de verdade. A primeira aparece aqui em alguns minutos.</p></div>`; return; }
    const lista = N.recentes.includes(S.nota) ? N.recentes : [S.nota, ...N.recentes], t = R.treinada;
    cx.innerHTML = `<div class="nn-gr d"><div class="nn-col">
      <div class="card"><select id="nn-qual" aria-label="Previsão mostrada">${lista.map((n, i)=>`<option value="${i}" data-t="${esc(nomeK(n.k))}" data-sub="${esc(`${dia(n.ts)} ${fmtHora(n.ts)} · ${n1(n.m/1000)} km`)}"${n===S.nota ? " selected" : ""}>${esc(nomeNota(n))}</option>`).join("")}</select><div id="nn-hero"></div></div>
      <div class="card" id="nn-junta"></div></div>
      <div class="card"><h2>${t ? "O que ela levou em conta" : "O que ela vai levar em conta"}</h2><p class="m">${t ? "Abra uma informação e arraste para ver a resposta mudar." : `As ${G.length} informações de cada previsão. Abra uma para ver o que o app já gravou dela.`}</p>
      ${t ? leg([MAIS, "Demora mais"], [MENOS, "Demora menos"]) : ""}<div>${G.map(g=>`<div class="nn-ft" data-g="${g.id}"><button type="button" data-a="abre" data-v="${g.id}" aria-expanded="${S.abre===g.id}"><span class="n"><b>${g.t}</b><span class="val"></span></span><span class="nn-dv"></span><span class="v"></span><span class="s"></span></button>${S.abre===g.id ? `<div class="nn-dn"></div>` : ""}</div>`).join("")}</div>
      ${t ? `<button type="button" class="bt sec larga" style="margin-top:12px" data-a="volta" id="nn-volta">Voltar ao que aconteceu</button>` : ""}</div></div>`;
    $("#nn-qual").onchange = e=>{ escolher(lista[+e.target.value]); desenha(); };
    const g = G.find(g=>g.id===S.abre), dn = $(".nn-dn", cx);
    if (dn) abrirInfo(g, dn, t);
    atualiza();
  }
  function abrirInfo(g, dn, t){
    const fora = t && g.id==="chuva" && !R.clima, mexe = t && !fora;
    const op = !mexe ? "" : !g.op ? `<input type="range" id="nn-fx" aria-label="${g.t}" min="${g.min}" max="${g.max}" step="${g.passo}">`
      : g.op.length > 4 ? `<select id="nn-op" aria-label="${g.t}">${g.op.map(o=>`<option value="${esc(o.v)}">${esc(o.t)}</option>`).join("")}</select>`
      : `<div class="nn-chips">${g.op.map((o, i)=>`<button type="button" data-op="${i}">${esc(o.t)}</button>`).join("")}</div>`;
    dn.innerHTML = `<svg id="nn-curva"></svg>${op}<div id="nn-avn"></div>${fora ? aviso("Fora da conta por enquanto. A chuva só entra depois que o app provar, com dias de chuva separados, que ela diminui o erro. Mexer aqui não mudaria a resposta.") : ""}`;
    if (!mexe) return;
    const muda = v=>{ S.p[g.id] = v; if (g.id==="chuva") S.p.molhada = v;
      if (["linha", "lugar", "dist"].includes(g.id)) S.p.lugar = Math.max(0, Math.min(S.p.lugar, 1-S.p.dist/(N.vistos.comp[S.p.linha]||DIST_COMP)));
      cancelAnimationFrame(quadroRaf); quadroRaf = requestAnimationFrame(()=>$("#nn-curva") && atualiza()); };
    if ($("#nn-op")) $("#nn-op").onchange = e=>muda(e.target.value);
    $$("[data-op]", dn).forEach(b=>b.onclick = ()=>muda(g.op[+b.dataset.op].v));
    if (g.op) return;
    $("#nn-fx").oninput = e=>muda(+e.target.value);
    const sv = $("#nn-curva"), por = e=>{ const r = sv.getBoundingClientRect(), v = g.min+lim((e.clientX-r.left-38)/(r.width-50), 0, 1)*(g.max-g.min); muda(+(Math.round(v/g.passo)*g.passo).toFixed(3)); };
    sv.onpointerdown = e=>{ por(e); sv.onpointermove = por; }; sv.onpointerup = sv.onpointerleave = sv.onpointercancel = ()=>sv.onpointermove = null; sv.style.cursor = "ew-resize";
  }
  function atualiza(){
    const p = S.p, n = S.nota, base = baseDe(p), mexeu = G.some(mudou), min = v=>n1(v/60)+" min", ba = (nome, s, cor, max)=>barraH(nome, s/max, cor, min(s));
    let phi = null;
    if (R.treinada){
      const m = modelo(), z = zDe(p, m), ys = saidas(m, z), y = media(ys), C = R.corte, f = Math.exp(lim(y, -C, C)), r = base*f, max = Math.max(base, r, mexeu ? 0 : n.r);
      phi = pesos(m, z).phi;
      $("#nn-hero").innerHTML = `<div class="nn-num"><b>${min(r)}</b><span><b>${n1(base/60)}</b> da conta atual × <b>${n1(f, 2)}</b> da rede</span></div>
        <div style="margin-top:14px">${ba("Conta atual", base, COR.base, max)}${ba("Rede neural", r, COR.rede, max)}${mexeu ? `<p class="m">Você mudou ${G.filter(mudou).map(g=>g.t.toLowerCase()).join(", ")}. É uma simulação e nada fica gravado.</p>` : ba("De verdade", n.r, "var(--txt)", max)}</div>
        ${!mexeu && (n.n==null || Math.abs(n.n-r) >= 6) ? `<p class="m">Conta refeita com a rede de agora. ${n.n==null ? "Quando o ônibus passou, ela ainda não existia" : `A daquele dia tinha dito ${min(n.n)}`}.</p>` : ""}
        ${conhece(p.linha) ? "" : aviso("Este itinerário apareceu depois do último treino. A rede responde sem saber qual é.")}
        ${Math.abs(y) > C ? aviso(`A rede pediu ×${n1(Math.exp(y), 2)}. O app corta em ×${n1(Math.exp(Math.sign(y)*C), 2)}.`) : ""}`;
      const px = v=>6+88*(lim(v, -C, C)+C)/(2*C), ve = 'vector-effect="non-scaling-stroke"';
      $("#nn-junta").innerHTML = `<h2>As três redes concordam?</h2><p class="m">Cada uma começou de um sorteio diferente. Vale a média. Quanto mais longe uma da outra, menos certeza.</p>
        <svg viewBox="0 0 100 26" style="margin-top:10px;height:74px" preserveAspectRatio="none" aria-hidden="true"><line x1="6" x2="94" y1="13" y2="13" stroke="var(--card3)" stroke-width="4" ${ve}/><line x1="${px(0)}" x2="${px(0)}" y1="6" y2="20" stroke="var(--txt2)" ${ve}/>
        <line x1="${px(Math.min(...ys))}" x2="${px(Math.max(...ys))}" y1="13" y2="13" stroke="${COR.rede}" stroke-width="4" ${ve}/>${ys.map(v=>`<path d="M${px(v)} 13h0" stroke="${COR.rede}" stroke-width="13" stroke-linecap="round" ${ve}/>`).join("")}<line x1="${px(y)}" x2="${px(y)}" y1="3" y2="23" stroke="var(--txt)" stroke-width="2" ${ve}/></svg>
        <div class="nn-esc"><span>×${n1(Math.exp(-C), 2)}</span><span>×1</span><span>×${n1(Math.exp(C), 2)}</span></div>
        <div class="nn-kpi" style="margin-top:12px">${ys.map((v, i)=>`<div><b>×${n1(Math.exp(v), 2)}</b><span>Rede ${i+1}</span></div>`).join("")}</div>`;
      $("#nn-volta").hidden = !mexeu;
    } else {
      const max = Math.max(base, n.r), b0 = N.blocos[0];
      $("#nn-hero").innerHTML = `<div class="nn-num"><b>${min(base)}</b><span>pela conta atual, sem correção</span></div><div style="margin-top:14px">${ba("Conta atual", base, COR.base, max)}${ba("De verdade", n.r, "var(--txt)", max)}</div>`;
      $("#nn-junta").innerHTML = `<h2>A rede ainda não responde</h2><p class="m">O app já anota o que previu e quanto o ônibus levou. A diferença${b0 ? `, hoje de ${n1(b0.modelos.base.media)} min em média,` : ""} é o que ela vai aprender a corrigir.</p><button type="button" class="bt sec larga" style="margin-top:12px" data-a="aba" data-v="treino">Ver o que falta para o primeiro treino</button>`;
    }
    const mx = phi ? Math.max(.12, ...phi.map(Math.abs)) : 1;
    G.forEach((g, i)=>{ const el = $(`#nn [data-g=${g.id}]`), fora = R.treinada && g.id==="chuva" && !R.clima;
      $(".val", el).innerHTML = `<span class="${mudou(g) ? "mu" : ""}">${esc(txtDe(g, p))}</span>`;
      if (phi && !fora){ const f = phi[i], w = 50*Math.abs(f)/mx; $(".nn-dv", el).innerHTML = `<i style="width:${w}%;left:${f < 0 ? 50-w : 50}%;background:${corSinal(f)};border-radius:${f < 0 ? "4px 0 0 4px" : "0 4px 4px 0"}"></i>`; $(".v", el).textContent = sinal(100*(Math.exp(f)-1))+"%"; }
      else { $(".nn-dv", el).style.visibility = "hidden"; $(".v", el).textContent = fora ? "fora" : ""; } });
    const g = G.find(g=>g.id===S.abre); if (g && $("#nn-curva")) curva(g);
  }
  function curva(g){
    const t = R.treinada && !(g.id==="chuva" && !R.clima), el = $("#nn-curva"), W = el.clientWidth, H = t ? 178 : 120, L = 38, Rr = 12, chao = H-22, den = casos(g), md = Math.max(...den, 1), ns = N.vistos.n;
    quadroSvg(el, W, H);
    const hD = t ? 26 : 84, larg = (W-L-Rr)/den.length, at = S.p[g.id], xv = v=>L+(v-g.min)/(g.max-g.min)*(W-L-Rr);
    const quem = i=>g.op ? g.op[i].t : `${g.f(g.min+(g.max-g.min)*i/den.length)} a ${g.f(g.min+(g.max-g.min)*(i+1)/den.length)}`;
    let h = den.map((v, i)=>`<rect x="${L+i*larg+1}" width="${Math.max(1, larg-2)}" y="${chao-hD*v/md}" height="${hD*v/md}" rx="1.5" fill="color-mix(in srgb,var(--txt2) 45%,transparent)"/>`).join("");
    if (!t) h += den.map((v, i)=>`<rect x="${L+i*larg}" width="${larg}" y="0" height="${chao}" fill="transparent" data-d="${mil(v)} comparações\n${esc(quem(i))}"/>`).join("");
    h += g.op ? g.op.length > 3 ? "" : g.op.map((o, i)=>`<text x="${L+(i+.5)*larg}" y="${H-5}" text-anchor="middle">${W < 330 && o.t.length > 9 ? "Dom. ou fer." : esc(o.t)}</text>`).join("")
      : [g.min, g.max].map((v, i)=>`<text x="${i ? W-Rr : L}" y="${H-5}" text-anchor="${i ? "end" : "start"}">${g.f(v)}</text>`).join("");
    let av = "";
    if (t){
      const vs = g.op ? g.op.map(o=>o.v) : [...Array(61)].map((_, i)=>g.min+(g.max-g.min)*i/60), com = v=>({...S.p, [g.id]:v, ...(g.id==="chuva" ? {molhada:v} : {})});
      const ys = vs.map(v=>baseDe(com(v))*fator(com(v))/60), bs = vs.map(v=>baseDe(com(v))/60), a0 = Math.min(...ys, ...bs), b0 = Math.max(...ys, ...bs), fo = Math.max((b0-a0)*.15, b0*.04), a = Math.max(0, a0-fo), b = b0+fo, py = v=>12+(1-(v-a)/(b-a))*(chao-hD-20);
      h += marcas(a, b, 3).map(v=>`<line x1="${L}" x2="${W-Rr}" y1="${py(v)}" y2="${py(v)}" stroke="var(--linha)"/><text x="${L-7}" y="${py(v)+4}" text-anchor="end">${n1(v, b-a < 3 ? 1 : 0)}</text>`).join("");
      if (g.op) h += vs.map((v, i)=>{ const x = L+(i+.5)*larg, on = v===at; return `<line x1="${x-larg*.3}" x2="${x+larg*.3}" y1="${py(bs[i])}" y2="${py(bs[i])}" stroke="${COR.base}" stroke-width="2"/><circle cx="${x}" cy="${py(ys[i])}" r="${on ? 7 : 5}" fill="${COR.rede}" stroke="${on ? "var(--txt)" : "var(--card2)"}" stroke-width="2"/><rect x="${L+i*larg}" width="${larg}" y="0" height="${H}" fill="transparent" data-d="${n1(ys[i])} min\n${esc(g.op[i].t)}"/>`; }).join("");
      else { const li = (v, c)=>`<path d="${v.map((y, i)=>(i ? "L" : "M")+xv(vs[i]).toFixed(1)+" "+py(y).toFixed(1)).join("")}" fill="none" stroke="${c}" stroke-width="2"/>`, x = xv(lim(at, g.min, g.max)), y = lim(baseDe(S.p)*fator(S.p)/60, a, b);
        h += li(bs, COR.base)+li(ys, COR.rede)+`<line x1="${x}" x2="${x}" y1="6" y2="${chao}" stroke="var(--txt)"/><circle cx="${x}" cy="${py(y)}" r="7" fill="${COR.rede}" stroke="var(--txt)" stroke-width="2"/>`;
        const fx = $("#nn-fx"); if (fx && +fx.value!==at) fx.value = at; }
      if ($("#nn-op")) $("#nn-op").value = at;
      $$("#nn [data-op]").forEach(b=>b.setAttribute("aria-pressed", g.op[+b.dataset.op].v===at));
      const i = g.op ? g.op.findIndex(o=>o.v===at) : lim(Math.floor((at-g.min)/(g.max-g.min)*den.length), 0, den.length-1), viu = g.op ? den[i]||0 : soma(den.slice(Math.max(0, i-1), i+2));
      av = viu < 15 ? aviso(`O app viu ${viu ? "só "+viu : "zero"} de ${mil(ns)} casos assim. Aqui a resposta é um chute.`) : "";
    }
    el.innerHTML = h;
    $("#nn-avn").innerHTML = (t ? `<p class="m">Tempo previsto, em minutos. Cinza é a conta atual, laranja é a rede. As colunas são quantos casos o app já viu.</p>` : `<p class="m">Quantas das ${mil(ns)} comparações caem em cada valor.</p>`)+av;
  }

  /* ----------------------------------------------------------- 2. por dentro */
  const neu = (c, i)=>c===0 ? G[i].t : c===3 ? "Saída" : `Neurônio ${i+1} da ${c}ª camada`;
  function desenho(el, sg, op={}){
    const W = el.clientWidth, C = [G.length, ...R.camadas.slice(1)], passo = op.passo||18, T0 = 22, H = T0+C[1]*passo+4, L = op.semNome ? 8 : Math.min(150, W*.34), larg = W-L-34, PX = [L, L+larg*.4, L+larg*.76, L+larg], PY = (c, i)=>T0+(H-T0-4)*(i+.5)/C[c], sel = op.sel;
    quadroSvg(el, W, H);
    const li = []; let no = "";
    for (let c=1; c<4; c++){
      const vis = (j, i)=>!sel || (sel[0]===c && sel[1]===j) || (sel[0]===c-1 && sel[1]===i), mx = sg ? Math.max(...sg.s[c-1].flatMap((l, j)=>l.filter((_, i)=>vis(j, i))).map(Math.abs), 1e-6) : 1;
      for (let j=0; j<C[c]; j++) for (let i=0; i<C[c-1]; i++){
        const v = sg ? sg.s[c-1][j][i] : 0, ver = vis(j, i), f = ver ? Math.abs(v)/mx : 0, o = sg ? ver ? (sel ? .2+.8*f : Math.min(.95, .03+1.1*f)) : .025 : ver ? (sel ? .7 : .22) : .04;
        const x1 = PX[c-1], y1 = PY(c-1, i), x2 = PX[c], y2 = PY(c, j), m = (x1+x2)/2;
        li.push([f, `<path d="M${x1.toFixed(1)} ${y1.toFixed(1)}C${m.toFixed(1)} ${y1.toFixed(1)} ${m.toFixed(1)} ${y2.toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}" stroke="${sg ? corSinal(v) : "var(--txt2)"}" stroke-width="${sg ? (.4+3.6*f).toFixed(2) : .7}" opacity="${o.toFixed(3)}"${sg ? "" : ' stroke-dasharray="2 4"'}/>`]); } }
    li.sort((a, b)=>a[0]-b[0]);
    C.forEach((n, c)=>{ for (let i=0; i<n; i++){ const x = PX[c], y = PY(c, i), v = sg ? c ? sg.f.at[c][i] : sg.ent[i] : 0, on = sel && sel[0]===c && sel[1]===i, r = c===3 ? 11 : c===0 ? 5 : passo < 16 ? 5 : 6.5;
      const cor = !sg ? "var(--card)" : c===0 ? `color-mix(in srgb,var(--txt2) ${Math.min(100, 45*v)}%,var(--card))` : `color-mix(in srgb,${corSinal(v)} ${Math.min(100, 100*Math.abs(v)/(c===3 ? .4 : 1))}%,var(--card))`;
      no += `<g class="nn-no${on ? " on" : ""}${op.toque ? " tq" : ""}"${op.toque ? ` data-c="${c}" data-i="${i}" tabindex="0" role="button" aria-label="${neu(c, i)}"` : ""}><rect x="${c ? x-20 : 0}" y="${y-(c===3 ? 22 : (H-T0)/C[c]/2)}" width="${c ? 40 : x+14}" height="${c===3 ? 44 : (H-T0)/C[c]}" fill="transparent"/><circle cx="${x}" cy="${y}" r="${r}" style="fill:${cor}"/>${c===0 ? `<text x="${x-11}" y="${y+4}" text-anchor="end">${G[i].t}</text>` : ""}</g>`; } });
    el.innerHTML = C.map((n, c)=>`<text x="${PX[c]}" y="11" text-anchor="middle">${n}</text>`).join("")+`<g fill="none">${li.map(x=>x[1]).join("")}</g><g>${no}</g>`;
    if (op.toque) $$(".nn-no", el).forEach(n=>{ n.onclick = ()=>op.toque([+n.dataset.c, +n.dataset.i]); n.onkeydown = e=>{ if (e.key==="Enter" || e.key===" "){ e.preventDefault(); n.onclick(); } }; });
  }
  const listaSinal = (v, q=6)=>{ const o = v.slice().sort((a, b)=>Math.abs(b[1])-Math.abs(a[1])).slice(0, q), mx = Math.max(...o.map(x=>Math.abs(x[1])), 1e-9);
    return o.map(([t, s])=>`<div class="nn-ba" style="grid-template-columns:minmax(0,1.2fr) minmax(0,1fr) 50px"><span>${esc(t)}</span><span class="nn-dv"><i style="width:${50*Math.abs(s)/mx}%;left:${s < 0 ? 50-50*Math.abs(s)/mx : 50}%;background:${corSinal(s)};border-radius:3px"></i></span><b>${sinal(s, 2)}</b></div>`).join(""); };
  function abaDentro(cx){
    const t = R.treinada && !!S.p, C = R.camadas, nP = soma(C.slice(1).map((n, c)=>(C[c]+1)*n)), m = R.treinada && modelo(), sg = t ? sinais(R.redes[S.rede], zDe(S.p, m)) : null;
    cx.innerHTML = `<div class="nn-gr l"><div class="card"><h2>${R.treinada ? "Por onde o sinal passa" : "O formato que ela vai ter"}</h2><p class="m">${t ? `${esc(nomeNota(S.nota))}${G.some(mudou) ? ", com as suas mudanças" : ""}. Toque num neurônio.` : R.treinada ? "Sem nenhuma previsão gravada para passar por ela." : `Ainda não aprendeu nada. São ${mil(nP)} números para ajustar em cada uma das 3 redes, e as cores só aparecem depois do primeiro treino.`}</p>
        ${t ? `<div style="margin-top:12px">${escolha("rede", R.redes.map((_, i)=>[i, `Rede ${i+1}`]), S.rede, "Qual das redes")}</div>${leg([MAIS, "Sinal positivo"], [MENOS, "Sinal negativo"])}` : ""}<svg id="nn-net" style="margin-top:10px" role="group" aria-label="Rede com ${G.length} informações, ${C[1]} e ${C[2]} neurônios e 1 saída"></svg></div>
      <div class="card" id="nn-neu"></div></div>
      <div class="card" style="margin-top:12px"><h2>Todos os pesos</h2>${R.treinada ? `<p class="m">O que a rede ${S.rede+1} guardou, igual para qualquer previsão. Cada quadrado é um peso. Mais forte, pesa mais.</p><div style="margin:12px 0;max-width:520px">${escolha("mapa", [[1, `Entradas e ${C[1]}`], [2, `${C[1]} e ${C[2]}`], [3, `${C[2]} e saída`]], S.mapa, "Entre quais camadas")}</div><svg id="nn-calor"></svg><p class="m" id="nn-pinfo" style="margin-top:8px">Toque num quadrado para ver o número.</p>` : `<p class="m">Aqui entra o mapa com os ${mil(nP)} números de cada rede, depois do primeiro treino.</p>`}</div>`;
    const toque = s=>{ S.sel = S.sel && S.sel[0]===s[0] && S.sel[1]===s[1] ? null : s; desenho($("#nn-net"), sg, {sel:S.sel, toque}); neuronio(sg);
      const a = $(`#nn-net .nn-no[data-c="${s[0]}"][data-i="${s[1]}"]`); if (a) a.focus({preventScroll:true}); };
    desenho($("#nn-net"), sg, {sel:S.sel, toque}); neuronio(sg); if (R.treinada) calor();
  }
  function neuronio(sg){
    const el = $("#nn-neu"), [c, i] = S.sel||[3, 0], t = neu(c, i), C = R.camadas, agora = S.p && c===0 ? esc(txtDe(G[i], S.p)) : "";
    if (!sg){ el.innerHTML = `<h2>${S.sel ? t : "Como ler"}</h2><p class="m">${!S.sel ? `À esquerda entram as ${G.length} informações. Cada neurônio do meio mistura todas elas. À direita sai um número só: por quanto multiplicar a conta atual.` : c===0 ? `Vai entrar nos ${C[1]} neurônios da 1ª camada.${agora ? ` Agora vale ${agora}.` : ""}` : c===3 ? "Vai dizer por quanto multiplicar a conta atual." : `Vai receber ${c===1 ? `as ${G.length} informações` : `os ${C[1]} neurônios da 1ª camada`}. Ainda sem peso.`}</p>`; return; }
    if (c===0){ el.innerHTML = `<h2>${t}</h2><p class="m">Agora: <b>${agora}</b>. Neurônios que mais recebem esse sinal:</p><div style="margin-top:8px">${listaSinal(sg.s[0].map((l, j)=>[`Neurônio ${j+1}`, l[i]]))}</div>`; return; }
    const so = sg.f.so[c][i], v = sg.f.at[c][i], vies = R.redes[S.rede][c-1][1][i], ent = sg.s[c-1][i].map((x, k)=>[c===1 ? G[k].t : `Neurônio ${k+1}`, x]);
    let h = `<h2>${t}</h2>`;
    if (c===3) h += `<div class="nn-num" style="margin-top:10px"><b>×${n1(Math.exp(lim(v, -R.corte, R.corte)), 2)}</b><span>pela rede ${S.rede+1}</span></div><p class="m">A soma deu ${sinal(v, 3)}. A correção é a exponencial dela.</p>`;
    else {
      const m = modelo(), b = new Array(20).fill(0), W = 200, px = x=>(x+3)/6*W;
      N.amostras.forEach(([k, x])=>{ const q = frente(R.redes[S.rede], normal(paraX(deX(x, k), m, N.vistos.comp), m)).at[c][i]; b[Math.min(19, Math.floor((q+1)*10))]++; });
      const mx = Math.max(...b, 1);
      h += `<p class="m">Soma <b>${sinal(so, 2)}</b>, responde <b>${sinal(v, 2)}</b>. Vai de −1 a +1.</p><div class="nn-mini"><div><svg viewBox="0 0 ${W} 100" role="img" aria-label="Curva tanh"><line x1="0" x2="${W}" y1="50" y2="50" stroke="var(--linha)"/><path d="${[...Array(41)].map((_, k)=>{ const x = -3+k*.15; return (k ? "L" : "M")+px(x).toFixed(1)+" "+(50-42*Math.tanh(x)).toFixed(1); }).join("")}" fill="none" stroke="var(--txt2)" stroke-width="2"/><circle cx="${px(lim(so, -3, 3))}" cy="${50-42*v}" r="8" fill="${corSinal(v)}" stroke="var(--card)" stroke-width="2"/></svg><p class="m">A curva que ele usa (tanh)</p></div>
        <div><svg viewBox="0 0 ${W} 100" role="img" aria-label="Respostas nas últimas previsões">${b.map((x, k)=>`<rect x="${k*10+1}" width="8" y="${96-90*x/mx}" height="${90*x/mx}" rx="2" fill="var(--card3)"/>`).join("")}<line x1="${(v+1)/2*W}" x2="${(v+1)/2*W}" y1="2" y2="96" stroke="var(--txt)" stroke-width="2"/></svg><p class="m">O que respondeu nas últimas ${N.amostras.length}</p></div></div>`; }
    const resto = ent.map(x=>x[1]).sort((a, b)=>Math.abs(b)-Math.abs(a)).slice(6);
    el.innerHTML = h+`<p class="m" style="margin-top:12px"><b>De onde vem a soma</b></p><div style="margin-top:4px">${listaSinal(ent)}<div class="nn-ba" style="grid-template-columns:minmax(0,1fr) auto"><span>${resto.length ? `Os outros ${resto.length} e o viés` : "Viés"}</span><b>${sinal(vies+soma(resto), 2)}</b></div></div>`;
  }
  function calor(){
    const el = $("#nn-calor"), w = R.redes[S.rede][S.mapa-1][0], lin = w[0].length, col = w.length, W = el.clientWidth, nomes = S.mapa===1 ? [...R.entradas.map(maius), ...R.nomes.slice(0, R.conhece)] : [...Array(lin)].map((_, i)=>`Neurônio ${i+1}`);
    const L = Math.min(190, W*.38), a = 19, cw = Math.min(col===1 ? 160 : 60, (W-L)/col), H = lin*a+20, mx = Math.max(...w.flat().map(Math.abs), 1e-9), max = Math.floor(L/6.6);
    quadroSvg(el, W, H);
    el.innerHTML = nomes.map((t, i)=>`<text x="${L-8}" y="${i*a+14}" text-anchor="end">${esc(t.length > max ? t.slice(0, max-1)+"…" : t)}</text>`).join("")
      + w.map((l, j)=>l.map((v, i)=>`<rect data-j="${j}" data-i="${i}" x="${(L+j*cw+.75).toFixed(1)}" y="${i*a+.75}" width="${(cw-1.5).toFixed(1)}" height="${a-1.5}" rx="2" fill="color-mix(in srgb,${corSinal(v)} ${(100*Math.abs(v)/mx).toFixed(0)}%,var(--card2))"/>`).join("")).join("")
      + (col > 1 ? w.map((_, j)=>j%(cw < 14 ? 4 : cw < 20 ? 2 : 1) ? "" : `<text x="${L+(j+.5)*cw}" y="${H-4}" text-anchor="middle">${j+1}</text>`).join("") : "");
    const diz = r=>{ const j = +r.dataset.j, i = +r.dataset.i; return `${sinal(w[j][i], 3)}  de ${nomes[i]} para ${S.mapa===3 ? "a saída" : "o neurônio "+(j+1)}`; };
    el.dataset.vivo = 1;
    el.onpointermove = e=>{ const r = e.target.closest("rect"); if (r) mostra(e, diz(r)); else some(); };
    el.onclick = e=>{ const r = e.target.closest("rect"); if (!r) return; $$("rect[stroke]", el).forEach(x=>x.removeAttribute("stroke")); r.setAttribute("stroke", "var(--txt)"); r.setAttribute("stroke-width", 2); $("#nn-pinfo").textContent = "Peso "+diz(r)+"."; };
  }

  /* --------------------------------------------------------------- 3. treino */
  const para = ()=>{ clearInterval(relogio); relogio = null; };
  function faixa(a, b, c, datas){
    const cor = i=>i < a ? COR.base : i < a+b ? "var(--acento)" : COR.rede, nome = i=>i < a ? "Ensina" : i < a+b ? "Diz quando parar" : "Mede o erro";
    return `<div class="nn-dd">${[...Array(a+b+c)].map((_, i)=>`<i style="--c:${cor(i)}" data-d="${datas ? dd(datas[i]) : "Dia "+(i+1)}\n${nome(i)}"></i>`).join("")}</div>${leg([COR.base, `${a} ${a > 1 ? "ensinam" : "ensina"}`], ["var(--acento)", `${b} ${b > 1 ? "dizem" : "diz"} quando parar`], [COR.rede, `${c} ${c > 1 ? "medem" : "mede"} o erro`])}`; }
  const tempo = s=>s==null ? "" : s < 90 ? n1(s)+" s" : n1(s/60)+" min";
  function etapas(){
    const el = $("#nn-etapas"), t = T && T.treino; if (!el) return;
    const ps = t ? t.passos : R.etapas.map(nome=>({nome, estado:"espera", detalhe:"", feito:0}));
    el.innerHTML = ps.map(p=>`<div class="nn-ps ${p.estado}"><i></i><span>${esc(p.nome)}${p.detalhe ? `<span class="m">${esc(p.detalhe)}</span>` : ""}</span><em>${p.estado==="agora" ? Math.round(100*p.feito)+"%" : tempo(p.s)}</em></div>`).join("")
      + (t && t.erro ? aviso(`Falhou: ${esc(t.erro)}. A previsão continua como estava, e o app tenta de novo na próxima madrugada.`) : "");
  }
  function abaTreino(cx){
    const r = M && M.treino, t = T && T.treino, ao = vivo(), numpy = M && M.numpy && M.numpy.erro;
    if (!r && !ao){
      const falta = M ? M.falta : [];
      cx.innerHTML = `${numpy ? `<div class="card" style="margin-bottom:12px"><h2>Não dá para treinar neste aparelho</h2><p class="m">O numpy, que faz as contas do treino, não carregou: ${esc(numpy)}. A hora continua vindo da conta atual.</p></div>` : ""}
        <div class="nn-gr d"><div class="nn-col"><div class="card"><h2>${falta.every(f=>f.tem >= f.alvo) ? "Já há dados para o primeiro treino" : "O que falta para o primeiro treino"}</h2><p class="m">Ele começa sozinho assim que as três barras enchem, a qualquer hora. Os seguintes rodam entre 1h e 5h.</p><div style="margin-top:12px">${falta.map(f=>barraH(maius(f.nome), f.tem/f.alvo, f.tem >= f.alvo ? "var(--ok)" : "var(--acento)", `${mil(f.tem)} de ${mil(f.alvo)}`, "100px minmax(0,1fr) 104px")).join("")}</div></div>
        <div class="card"><h2>Como os 3 dias serão usados</h2><p class="m">Com só 3 dias, um único dia ensina. O primeiro resultado vale pouco e melhora a cada madrugada.</p>${faixa(1, 1, 1)}</div></div>
        <div class="card"><h2>As etapas</h2><p class="m">${t ? `Último treino, em ${dia(t.ini)} às ${fmtHora(t.ini)}.` : "Aparecem aqui ao vivo quando o treino começar."}</p><div style="margin-top:8px" id="nn-etapas"></div></div></div>`;
      etapas(); return;
    }
    const e = r && r.ensaio, F = R.filme, curvaR = r ? r.curva : [];
    cx.innerHTML = `<div class="nn-gr l"><div class="card"><h2>${ao ? "Treinando agora" : "Aprendendo, época por época"}</h2><p class="m" id="nn-ep" style="min-height:58px"></p><svg id="nn-cu" style="margin-top:10px"></svg>${leg([COR.base, "Nos dias que ensinam"], [COR.rede, "Nos dias que ela não viu"])}
        ${ao || !F ? "" : `<div class="nn-filme"><button type="button" class="bt sm" id="nn-toca">Ver o filme</button><input type="range" id="nn-fq" aria-label="Momento do treino" min="0" max="${F.quadros.length-1}"></div>`}<svg id="nn-fnet" style="margin-top:6px"></svg></div>
      <div class="nn-col"><div class="card"><h2>${ao ? "Etapas" : t ? `Treino de ${dia(t.ini)}, ${fmtHora(t.ini)}` : "Etapas"}</h2><div id="nn-etapas" style="margin-top:8px"></div></div>
        ${r ? `<div class="card"><h2>Que dias ela usou</h2>${ao ? '<p class="m">No treino anterior, que segue respondendo.</p>' : ""}${faixa(r.dias-2*e.dias-(e.aberto ? 1 : 0), e.dias, e.dias, r.datas)}<p class="m">${e.aberto ? `O dia ${dd(e.aberto)} tinha acabado de começar: não mede o erro, só entra na versão final. ` : ""}Depois de medir, ela é refeita com os ${r.dias} dias: ${mil(r.amostras)} comparações de ${mil(r.viagens)} viagens.</p></div>` : ""}</div></div>
      ${r ? `<div class="nn-gr d" style="margin-top:12px"><div class="card"><h2>Erro a cada treino</h2><p class="m">Em minutos, nos dias separados.</p><svg id="nn-ct" style="margin-top:8px"></svg>${legM("base", "arvore", "rede")}</div>
        <div class="card"><h2>O que mais faz falta</h2><p class="m">Quantos minutos o erro sobe ao embaralhar cada informação. O número é o da rede.</p>${legM("arvore", "rede")}<div>${pesa(r.pesa)}</div></div></div>` : ""}`;
    if (r) linhas($("#nn-ct"), M.treinos.map(x=>dia(x.ts)), ["base", "arvore", "rede"].map(k=>({nome:NOME[k], cor:COR[k], v:M.treinos.map(x=>x[k])})), (v, x)=>n1(v, x ? 1 : 2)+(x ? "" : " min"));
    etapas();
    if (ao) return aoVivo();
    if (!F || !S.p){ const s = R.treinada && S.p ? sinais(R.redes[0], zDe(S.p, modelo())) : null; $("#nn-ep").textContent = `Parou na época ${r.epoca}. ${F ? "" : "Este treino é de uma versão antiga e não guardou o filme. O próximo guarda."}`; grafEpocas(curvaR, curvaR.length, r.epoca-1); if (s) desenho($("#nn-fnet"), s, {passo:12}); return; }
    quadro(S.quadro==null ? F.quadros.length-1 : Math.min(S.quadro, F.quadros.length-1));
    const toca = $("#nn-toca"), parar = ()=>{ para(); if ($("#nn-toca")) $("#nn-toca").textContent = "Ver o filme"; };
    $("#nn-fq").oninput = e=>{ parar(); quadro(+e.target.value); };
    toca.onclick = ()=>{ if (relogio) return parar(); let q = S.quadro >= F.quadros.length-1 ? 0 : S.quadro; quadro(q); toca.textContent = "Pausar";
      relogio = setInterval(()=>{ if (!toca.isConnected) return para(); quadro(++q); if (q >= F.quadros.length-1) parar(); }, 550); };
  }
  const pesa = l=>{ const mx = Math.max(...l.flatMap(q=>[q.arvore, q.rede]), .01);
    return l.map(x=>`<div class="nn-ba" style="grid-template-columns:118px minmax(0,1fr) 44px" data-d="${n1(x.arvore, 2)} min  Árvores\n${n1(x.rede, 2)} min  Rede neural"><span>${esc(maius(x.nome))}</span><span style="display:grid;gap:2px">${["arvore", "rede"].map(k=>`<u style="border-radius:0 3px 3px 0;height:6px;--c:${COR[k]};width:${lim(100*x[k]/mx, 1, 100)}%"></u>`).join("")}</span><b>${n1(Math.max(0, x.rede), 2)}</b></div>`).join(""); };
  /* a mesma previsão da aba Previsão, passando pelos pesos do meio do treino */
  const sinaisCom = (regua, w)=>{ const m = comRegua(regua); return sinais(w, zDe(S.orig, m)); };
  function aoVivo(){
    const t = T.treino, c = t.curva, ep = c.length;
    etapas();
    $("#nn-ep").innerHTML = ep ? `Época <b>${ep}</b> de até ${R.epocas}, na 1ª das 3 redes. Erra ±${n1(100*c[ep-1][1])}% nos dias que não viu.` : "A rede vem depois das árvores. Ela começa com pesos sorteados.";
    grafEpocas(c, ep, null);
    const el = $("#nn-fnet"), q = t.w ? String(t.w[0]) : "";
    if (el.dataset.q === q) return;
    el.dataset.q = q; desenho(el, t.w && t.regua && S.orig ? sinaisCom(t.regua, t.w[1]) : null, {passo:12});
  }
  function grafEpocas(c, ate, marca){
    const el = $("#nn-cu"); if (!c.length){ el.innerHTML = ""; el.style.height = "0"; return; }
    const piso = Math.max(0, Math.floor(100*Math.min(...c.flat())-1)/100), F = R.filme, toque = !vivo() && F && S.p ? i=>{ para(); $("#nn-toca").textContent = "Ver o filme"; let m = 0; F.quadros.forEach((f, k)=>{ if (Math.abs(f[0]-i-1) < Math.abs(F.quadros[m][0]-i-1)) m = k; }); quadro(m); } : null;
    linhas(el, c.map((_, i)=>i+1), [{nome:"Nos dias que ensinam", cor:COR.base, v:c.map(x=>x[0])}, {nome:"Nos dias que ela não viu", cor:COR.rede, v:c.map(x=>x[1])}], (v, e)=>`±${n1(100*v, e ? 0 : 1)}%`, {marca, piso, x:"Época ", toque});
  }
  function quadro(q){
    const F = R.filme, [ep, w] = F.quadros[q], c = M.treino.curva, sg = sinaisCom(F, w); S.quadro = q; $("#nn-fq").value = q;
    $("#nn-ep").innerHTML = (ep ? `Época <b>${ep}</b>: erra ±${n1(100*c[ep-1][1])}% nos dias que não viu${ep===M.treino.epoca ? `, o melhor ponto.${c.length > ep ? " Depois disso ela só decorou" : ""}` : ""}.`.replace("..", ".") : "<b>Antes do treino</b>: pesos sorteados.")+` A previsão aberta seria ×${n1(Math.exp(lim(sg.f.y, -R.corte, R.corte)), 2)}.`;
    grafEpocas(c, c.length, ep ? ep-1 : null); desenho($("#nn-fnet"), sg, {passo:12});
  }

  /* -------------------------------------------------------------- 4. acertos */
  function abaAcertos(cx){
    const B = N.blocos.find(b=>b.id===S.linha) || N.blocos[0];
    if (!B){ cx.innerHTML = `<div class="card"><h2>Nada para comparar ainda</h2><p class="m">Aparece quando o primeiro ônibus passar no ponto para o qual o app fez uma previsão.</p></div>`; return; }
    const tem = Object.keys(B.modelos), f = tem.includes(S.fonte) ? S.fonte : "base", e = B.modelos[f], eb = B.modelos.base, qs = f==="base" ? ["base"] : ["base", f];
    const cmp = (b, u)=>f==="base" ? "" : `<span>conta atual: ${b}${u}</span>`;
    cx.innerHTML = `<div class="nn-gr d" style="margin-bottom:12px"><div>${escolha("linha", N.blocos.map(b=>[b.id, b.nome]), B.id, "Linha")}</div>${tem.length > 1 ? `<div>${escolha("fonte", [["rede", "Rede"], ["arvore", "Árvores"], ["base", "Conta atual"]], f, "De quem é a previsão")}</div>` : ""}</div>
      <div class="card"><div class="nn-kpi"><div><b>${n1(e.media, 2)}</b><span>min de erro médio</span>${cmp(n1(eb.media, 2), " min")}</div><div><b>${n1(100*e.ate1, 0)}%</b><span>erram menos de 1 min</span>${cmp(n1(100*eb.ate1, 0), "%")}</div><div><b>${n1(e.p90)}</b><span>min no máximo, em 9 de cada 10</span>${cmp(n1(eb.p90), " min")}</div></div>
        <p class="m" style="margin-top:12px">${R.treinada && tem.length < 2 ? "A rede acabou de ser treinada e ainda não previu nenhuma viagem que já terminou. Por enquanto, só a conta atual. " : ""}${mil(B.n)} previsões dos últimos ${N.janela_dias} dias, todas anotadas antes de o ônibus passar.</p></div>
      <div class="nn-gr d" style="margin-top:12px"><div class="card"><h2>Previsto e real</h2><p class="m" id="nn-dt"></p><div style="position:relative;margin-top:10px"><canvas id="nn-disp" data-vivo="1" role="img" aria-label="Previsto e real, em minutos"></canvas></div><div id="nn-pt"></div></div>
        <div class="nn-col"><div class="card"><h2>De que lado erra</h2><p class="m">À esquerda, o ônibus demorou mais que o previsto.</p><svg id="nn-hi" style="margin-top:8px"></svg>${f==="base" ? "" : legM(f, "base")}</div>
        <div class="card"><h2>Onde erra mais</h2><div style="margin:10px 0">${escolha("dim", [["dist", "Distância"], ["hora", "Hora"], ["dia", "Dia"]], S.dim, "Separar por")}</div><svg id="nn-di"></svg>${legM(...qs)}<details><summary>Ver em tabela</summary><div id="nn-tb"></div></details></div></div></div>
      ${regras()}`;
    lado($("#nn-hi"), f, e.lado, eb.lado, B.n);
    const l = B[S.dim], rot = x=>S.dim==="dist" ? n1(x.nome/1000, x.nome%1000 ? 1 : 0)+" km" : S.dim==="hora" ? x.nome+"h" : dd(x.nome);
    barras($("#nn-di"), l.map(rot), qs.map(q=>({nome:NOME[q], cor:COR[q], v:l.map(x=>x[q])})), v=>n1(v, 2)+" min");
    $("#nn-tb").innerHTML = `<table class="nn-tb"><tr><th></th><th>Previsões</th>${qs.map(q=>`<th>${NOME[q]}</th>`).join("")}</tr>${(S.dim==="dia" ? l.slice().reverse() : l).map(x=>`<tr><td>${rot(x)}</td><td>${mil(x.n)}</td>${qs.map(q=>`<td>${n1(x[q], 2)} min</td>`).join("")}</tr>`).join("")}</table>`;
    const pts = N.pontos.filter(p=>!B.id || p.k.split("|")[0]===B.id);
    $("#nn-dt").textContent = `${pts.length < B.n ? `Uma amostra de ${mil(pts.length)} das ${mil(B.n)} previsões` : `Cada ponto é uma das ${mil(B.n)} previsões`}. Na diagonal, acertou. Acima dela, o ônibus demorou mais.`;
    dispersao(pts, {base:"b", arvore:"a", rede:"n"}[f], f); sorteio();
  }
  function lado(el, f, a, b, n){
    const F = 5, nb = a.length, u = 2*F/nb, W = el.clientWidth, H = 170, L = 34; a = a.map(v=>100*v/n); b = b.map(v=>100*v/n);
    const mx = Math.max(...a, ...b, 1), g = (W-L-8)/nb, py = v=>8+(1-v/mx)*(H-32), rot = i=>{ const q = -F+i*u; return i===0 ? "demorou 4,5 min a mais ou pior" : i===nb-1 ? "chegou 4,5 min antes ou mais" : q < 0 ? `demorou ${n1(-q-u)} a ${n1(-q)} min mais` : `chegou ${n1(q)} a ${n1(q+u)} min antes`; };
    quadroSvg(el, W, H);
    el.innerHTML = marcas(0, mx, 3).map(v=>`<line x1="${L}" x2="${W-8}" y1="${py(v)}" y2="${py(v)}" stroke="var(--linha)"/><text x="${L-6}" y="${py(v)+4}" text-anchor="end">${v}%</text>`).join("")+a.map((v, i)=>`<rect x="${L+i*g+1}" width="${g-2}" y="${py(v)}" height="${H-24-py(v)}" rx="2" fill="${COR[f]}"/>`).join("")
      + (f==="base" ? "" : `<path d="${b.map((v, i)=>`${i ? "L" : "M"}${L+i*g} ${py(v)}H${L+(i+1)*g}`).join("")}" fill="none" stroke="${COR.base}" stroke-width="2"/>`)+[-4, -2, 0, 2, 4].map(v=>`<text x="${L+(v+F)/(2*F)*(W-L-8)}" y="${H-5}" text-anchor="middle">${v ? Math.abs(v)+" min" : "certo"}</text>`).join("")
      + a.map((v, i)=>`<rect x="${L+i*g}" width="${g}" y="0" height="${H}" fill="transparent" data-d="${rot(i)}\n${n1(v)}%  ${NOME[f]}${f==="base" ? "" : `\n${n1(b[i])}%  Conta atual`}"/>`).join("");
  }
  function dispersao(ns, c, f){
    const cv = $("#nn-disp"), W = cv.clientWidth, H = Math.min(W, 400), k = devicePixelRatio||1, L = 32, Bb = 34, x2 = cv.getContext("2d");
    const cor = v=>{ const s = document.createElement("i"); s.style.color = v; cv.parentNode.append(s); const r = getComputedStyle(s).color; s.remove(); return r; };
    const mx = Math.min(40, Math.max(...ns.map(n=>Math.max(n.r, n[c])), 60)/60*1.04), px = v=>L+v/mx*(W-L-10), py = v=>10+(1-v/mx)*(H-10-Bb), pts = ns.map(n=>[px(n[c]/60), py(n.r/60), n]).filter(p=>p[1] >= 0 && p[0] <= W);
    const corF = cor(COR[f]), corT = cor("var(--txt)"), corT2 = cor("var(--txt2)"), corL = cor("var(--linha)");
    cv.width = W*k; cv.height = H*k; cv.style.height = H+"px";
    const pinta = ()=>{ const q = x2; q.setTransform(k, 0, 0, k, 0, 0); q.clearRect(0, 0, W, H); q.font = "12px sans-serif"; q.fillStyle = corT2; q.strokeStyle = corL; q.lineWidth = 1;
      marcas(0, mx, 4).forEach(v=>{ q.beginPath(); q.moveTo(L, py(v)); q.lineTo(W-10, py(v)); q.moveTo(px(v), 10); q.lineTo(px(v), H-Bb); q.stroke(); q.textAlign = "right"; q.fillText(n1(v, v%1 ? 1 : 0), L-6, py(v)+4); q.textAlign = "center"; q.fillText(n1(v, v%1 ? 1 : 0), px(v), H-Bb+15); });
      q.textAlign = "right"; q.fillText("previsto, min", W-10, H-3); q.textAlign = "left"; q.fillText("real, min", L+5, 20);
      q.fillStyle = corF; q.globalAlpha = ns.length > 2000 ? .32 : .5; pts.forEach(([x, y])=>{ q.beginPath(); q.arc(x, y, 2.6, 0, 7); q.fill(); }); q.globalAlpha = 1;
      q.strokeStyle = corT; q.lineWidth = 1.5; q.beginPath(); q.moveTo(px(0), py(0)); q.lineTo(px(mx), py(mx)); q.stroke();
      const s = S.ponto && pts.find(p=>p[2]===S.ponto); if (s){ q.beginPath(); q.arc(s[0], s[1], 7, 0, 7); q.fillStyle = corF; q.fill(); q.lineWidth = 2.5; q.stroke(); } };
    const perto = e=>{ const r = cv.getBoundingClientRect(), x = e.clientX-r.left, y = e.clientY-r.top; let m = null, d = 500; pts.forEach(p=>{ const q = (p[0]-x)**2+(p[1]-y)**2; if (q < d){ d = q; m = p; } }); return m && m[2]; };
    const cartao = ()=>{ const n = S.ponto, el = $("#nn-pt"); if (!n || !ns.includes(n)){ el.innerHTML = `<p class="m" style="margin-top:8px">Toque num ponto para ver a viagem.</p>`; return; }
      const l = [["base", n.b], ["arvore", n.a], ["rede", n.n]].filter(x=>x[1]!=null), mxl = Math.max(...l.map(x=>x[1]));
      el.innerHTML = `<div class="nn-dn" style="margin:12px 0 0"><b>${esc(nomeK(n.k))}</b><p class="m">${dia(n.ts)} às ${fmtHora(n.ts)}, ${n1(n.m/1000)} km adiante. Levou <b>${n1(n.r/60)} min</b>.</p><div style="margin-top:6px">${l.map(([q, v])=>barraH(NOME[q], v/mxl, COR[q], n1(v/60)+" min")).join("")}</div><button type="button" class="bt sec larga" style="margin-top:12px" data-a="abrirnota">Abrir esta previsão</button></div>`; };
    cv.onpointermove = e=>{ const n = perto(e); if (n) mostra(e, `${n1(n[c]/60)} min previsto\n${n1(n.r/60)} min de verdade\n${nomeK(n.k)}, ${dia(n.ts)}`); else some(); };
    cv.onpointerleave = some; cv.onclick = e=>{ const n = perto(e); if (n){ S.ponto = n; pinta(); cartao(); } };
    pinta(); cartao();
  }
  async function abrirPonto(){
    const n = S.ponto; let a = N.recentes.find(x=>x.ts===n.ts && x.v===n.v && x.m===n.m);
    if (!a){ const r = await api(`/api/rede/nota?ts=${n.ts}&v=${encodeURIComponent(n.v)}&m=${n.m}`).catch(()=>null); a = r && r.ok && r.x && r.x.length===ENT ? r : null; }
    if (!a){ $("#nn-pt").insertAdjacentHTML("beforeend", aviso("Não consegui abrir. Esta previsão não está mais guardada inteira.")); return; }
    escolher(a); S.aba = "prev"; desenha(); aoTopo();
  }
  /* os totais vêm de modelos._criterios: a tela só escreve */
  const REGRA = {dias:["Dias em teste", c=>`${c.tem} de ${c.alvo}`], viagens:["Viagens em teste", c=>`${c.tem} de ${c.alvo}`], melhora:["Erra pelo menos 5% menos", c=>c.tem==null ? "–" : `${n1(100*Math.abs(c.tem), 0)}% ${c.tem < 0 ? "mais" : "menos"}`],
    certeza:["O ganho não é sorte", c=>c.tem ? `${n1(c.tem[0], 2)} a ${n1(c.tem[1], 2)} min` : "–"], piores:["Não piora os erros grandes", c=>c.tem==null ? "–" : `${n1(c.tem)} contra ${n1(c.alvo)} min`], maioria:["Melhor na maioria dos dias", c=>c.tem==null ? "–" : `${c.tem} de ${c.alvo}`]};
  const linhaRegra = ()=>M && (M.linhas.find(l=>l.linha===S.regra) || M.linhas.find(l=>l.uso==="rede") || M.linhas[0]);
  function regras(){
    const l = R.treinada && linhaRegra();
    if (!l) return `<div class="card" style="margin-top:12px"><h2>Quando ela entra em uso</h2><p class="m">Só depois de treinada, com 5 dias e 100 viagens em teste e 6 regras cumpridas, linha por linha.</p></div>`;
    const r = l.placar.rede, ok = r.criterios.filter(c=>c.ok).length;
    const diz = l.uso==="rede" ? "<b>Em uso.</b> É ela que corrige a hora desta linha." : r.aprovado && l.uso==="arvore" ? "<b>Passou, mas não está em uso.</b> As árvores já corrigem esta linha, e para tomar o lugar ela precisa errar 3% menos que elas."
      : r.aprovado ? "<b>Passou.</b> Entra em uso na próxima conferência." : `<b>Ainda não.</b> Cumpriu ${ok} de ${r.criterios.length} regras${l.uso==="arvore" ? ". Por enquanto, as árvores corrigem esta linha" : ""}.`;
    return `<div class="card" style="margin-top:12px"><h2>Ela pode entrar em uso?</h2><p class="m">Cada linha decide sozinha. Se a rede deixar de errar menos, a linha volta para a conta atual.</p><div style="margin:12px 0;max-width:340px">${escolha("regra", M.linhas.map(x=>[x.linha, x.linha]), l.linha, "Linha")}</div><p class="m" style="margin-bottom:8px">${diz}</p>
      <div class="nn-gr d"><div>${r.criterios.map(c=>`<div class="nn-ps ${c.ok ? "feito" : "falta"}"><i></i><span>${REGRA[c.nome][0]}</span><em>${REGRA[c.nome][1](c)}</em></div>`).join("")}</div><div>${r.sorteio ? `<p class="m" style="margin:0">Ganho médio em 400 sorteios das viagens. A regra pede que 97,5% deles fiquem acima de zero.</p><svg id="nn-so" style="margin-top:8px"></svg>` : '<p class="m" style="margin:0">O gráfico dos sorteios aparece com as primeiras viagens em teste.</p>'}</div></div></div>`;
  }
  function sorteio(){
    const el = $("#nn-so"); if (!el) return;
    const r = linhaRegra().placar.rede, {de, ate, n} = r.sorteio, fo = (ate-de)*.06||.1, a = de-fo, b = ate+fo, W = el.clientWidth, H = 140, px = x=>(x-a)/(b-a)*W, u = (ate-de)/n.length, mx = Math.max(...n), g = px(u)-px(0), [i0, i1] = r.ganho_min, z = px(0) > W*.7;
    quadroSvg(el, W, H);
    el.innerHTML = n.map((v, i)=>`<rect x="${px(de+i*u)+.75}" width="${Math.max(1, g-1.5)}" y="${H-24-92*v/mx}" height="${92*v/mx}" rx="1.5" fill="${COR.rede}" data-d="${v} de ${soma(n)} sorteios\nganho de ${n1(de+i*u, 2)} a ${n1(de+(i+1)*u, 2)} min"/>`).join("")+`<line x1="${px(0)}" x2="${px(0)}" y1="4" y2="${H-24}" stroke="var(--txt)" stroke-width="1.5"/><line x1="0" x2="${W}" y1="${H-24}" y2="${H-24}" stroke="var(--linha)"/><line x1="${px(i0)}" x2="${px(i1)}" y1="${H-20}" y2="${H-20}" stroke="var(--txt)" stroke-width="3"/><text x="${px(0)+(z ? -5 : 5)}" y="12" text-anchor="${z ? "end" : "start"}">sem ganho</text><text x="${lim(px((i0+i1)/2), 95, W-95)}" y="${H-3}" text-anchor="middle" class="f">95% entre ${n1(i0, 2)} e ${n1(i1, 2)} min</text>`;
  }

  /* ---------------------------------------------------------------- a tela */
  const ABAS = {prev:["Previsão", abaPrev], dentro:["Por dentro", abaDentro], treino:["Treino", abaTreino], acertos:["Acertos", abaAcertos]};
  const rolo = ()=>EH_CELULAR() ? document.scrollingElement : $("#s-rede"), aoTopo = ()=>{ rolo().scrollTop = 0; };
  function subtitulo(){
    if (vivo()) return R.treinada ? "Treinando agora. A anterior segue respondendo" : "Primeiro treino acontecendo agora";
    if (!R.treinada){ const f = M && (M.falta.find(x=>x.tem < x.alvo)); return M && M.numpy.erro ? "Sem numpy, não dá para treinar" : M && M.erro ? "O último treino falhou" : f ? `Juntando dados, ${mil(f.tem)} de ${mil(f.alvo)} ${f.nome}` : "Esperando o primeiro treino"; }
    const em = u=>M.linhas.filter(l=>l.uso===u).map(l=>l.linha), r = M ? em("rede") : [], a = M ? em("arvore") : [], lista = l=>l.length > 3 ? apNum(l.length, "linha", "linhas") : l.join(", ").replace(/, ([^,]*)$/, " e $1");
    return r.length ? `Em uso ${r.length > 3 ? "em" : r.length > 1 ? "nas" : "na"} ${lista(r)}` : `Em teste, ainda sem corrigir a hora${a.length ? `. As árvores corrigem ${lista(a)}` : ""}`;
  }
  function desenha(){
    para(); some();
    const cx = $("#nn-corpo"); if (!cx.clientWidth) return;
    if (!R || !N){ $("#nn-sub").textContent = ""; $("#nn-abas").innerHTML = ""; cx.innerHTML = `<div class="card"><p class="m">${falhou ? "Não consegui ler a rede agora. Saia e abra de novo." : "Lendo…"}</p></div>`; return; }
    $("#nn-sub").textContent = subtitulo();
    $("#nn-abas").innerHTML = Object.entries(ABAS).map(([k, [t]])=>`<button type="button" role="tab" data-a="aba" data-v="${k}" aria-selected="${S.aba===k}">${t}</button>`).join("");
    ABAS[S.aba][1](cx);
  }
  function refaz(foco){ const y = rolo().scrollTop; desenha(); rolo().scrollTop = y; const f = foco && $(foco); if (f) f.focus({preventScroll:true}); }
  function ligar(){
    const cx = $("#nn"); cx.dataset.ligado = 1;
    document.body.insertAdjacentHTML("beforeend", '<div id="nn-dica" role="status"></div>');
    cx.addEventListener("click", e=>{ const b = e.target.closest("[data-a]"); if (!b) return; const {a, v} = b.dataset;
      if (a==="aba"){ S.aba = v; desenha(); aoTopo(); return; }
      if (a==="abrirnota") return abrirPonto();
      if (a==="abre") S.abre = S.abre===v ? null : v;
      else if (a==="volta") S.p = {...S.orig};
      else if (a==="rede" || a==="mapa") S[a] = +v;
      else S[a] = v;                                  // linha, fonte, dim, regra
      refaz(`#nn [data-a="${a}"][data-v="${v}"]`); });
    cx.addEventListener("change", e=>{ const s = e.target.dataset.s; if (s){ S[s] = e.target.value; refaz(`#nn [data-s="${s}"]`); } });
    cx.addEventListener("pointermove", e=>{ const t = e.target.closest("[data-d]"); if (t) mostra(e, t.dataset.d); else if (!e.target.closest("[data-vivo]")) some(); });
    cx.addEventListener("pointerleave", some); document.addEventListener("scroll", some, true);
    new ResizeObserver(()=>{ const w = $("#nn-corpo").clientWidth; if (w && w!==lg){ lg = w; clearTimeout(S.rz); S.rz = setTimeout(()=>refaz(), 120); } }).observe($("#nn-corpo"));
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", ()=>S.aba==="acertos" && refaz());      // o canvas não segue as cores sozinho
  }
  /* rápido enquanto treina, devagar no resto do tempo */
  function olhar(){
    clearTimeout(espera);
    const minha = ++vez, ve = async ()=>{
      if (minha!==vez || document.body.dataset.tab!=="rede") return para();
      if (!document.hidden){
        const era = vivo(), fim = T && T.treino && T.treino.fim, d = await api("/api/treino", null, true).catch(()=>null);
        if (minha!==vez) return;
        if (d){ T = d;
          if (!vivo() && (era || (d.treino && d.treino.fim!==fim))) return ler();      // acabou: tudo mudou
          if (vivo() && !era) refaz(); else if (vivo() && S.aba==="treino") aoVivo(); }
      }
      espera = setTimeout(ve, vivo() ? 700 : 5000); };
    espera = setTimeout(ve, vivo() ? 300 : 5000);
  }
  async function ler(){
    const l = u=>api(u, null, true).then(d=>d && (d.ok || u==="/api/treino") ? d : null).catch(()=>null), [r, n, m, t] = await Promise.all(["/api/rede", "/api/rede/notas", "/api/modelos", "/api/treino"].map(l));
    falhou = !(r && n);
    if (!falhou){
      n.pontos = n.pontos.map(([ts, v, k, m, b, r, a, n0])=>({ts, v, k:n.chaves[k], m, b, r, a, n:n0}));
      n.recentes = n.recentes.filter(x=>x.x && x.x.length===ENT);
      R = r; N = n; M = m||M; T = t||T; montarGrupos();
      S.ponto = null; S.rede = Math.min(S.rede, Math.max(0, R.redes.length-1)); S.quadro = null;
      const q = S.nota && N.recentes.find(x=>x.ts===S.nota.ts && x.v===S.nota.v && x.m===S.nota.m);
      if (!S.nota || (q && !G.some(mudou))) { const a = q||N.recentes[0]; if (a) escolher(a); }
      else if (q) S.nota = q;
    }
    refaz(); olhar();
  }
  function abrir(){ if (!$("#nn").dataset.ligado) ligar(); refaz(); ler(); }
  return {abrir};
})();

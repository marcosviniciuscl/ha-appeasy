/* Roda o menuHA de web/index.html contra uma imitação do painel do HA (ha-panel-app.ts). */
const fs = require("fs"), assert = require("assert");
const html = fs.readFileSync(__dirname+"/../web/index.html", "utf8");
const fonte = html.slice(html.indexOf("const menuHA = {"), html.indexOf('window.addEventListener("message", e=>menuHA'));

function abre({estreito=false, guardado={}, dentro=true, responde=true, semMemoria=false}={}){
  const ha = {kiosk:false, gaveta:0, assinado:false}, uso = {}, botao = {hidden:true, setAttribute(k,v){ this[k]=v; }, querySelector:()=>({setAttribute(k,v){ uso[k]=v; }})};
  const janela = {}, pai = {postMessage(m, origem){
    assert.equal(origem, "https://ha.exemplo");
    const t = m.type.replace("home-assistant/", "");
    if (t === "toggle-menu") ha.gaveta++;
    if (t === "unsubscribe-properties") ha.kiosk = ha.assinado = false;
    if (t === "subscribe-properties"){ ha.assinado = true; if (m.kioskMode) ha.kiosk = true;
      if (responde) fila.push({source:pai, data:{type:"home-assistant/properties", narrow:estreito}}); }
  }}, fila = [];
  janela.parent = dentro ? pai : janela;
  const falha = () => { throw new Error("sem memória"); };
  const mem = semMemoria ? {getItem:falha, setItem:falha} : {getItem:k=>guardado[k] ?? null, setItem:(k,v)=>{ guardado[k] = v; }};
  const m = new Function("window","location","localStorage","document","renderMais", fonte+";return menuHA")(
    janela, {origin:"https://ha.exemplo"}, mem, {getElementById:()=>botao, body:{dataset:{aba:"agora"}}}, ()=>{});
  const entrega = () => { while (fila.length) m.ouve(fila.shift()); };
  m.comeca(); entrega();
  return {m, ha, botao, uso, guardado, toca(){ m.toca(); entrega(); }, muda(v){ m.muda(v); entrega(); }};
}

let a = abre();   // computador: esconde, mostra, e lembra ao reabrir
assert(!a.botao.hidden && !a.ha.kiosk && a.uso.href === "#ic-recolhe");
a.toca(); assert(a.ha.kiosk && a.uso.href === "#ic-menu" && /^Mostrar/.test(a.botao.title));
assert(abre({guardado:a.guardado}).ha.kiosk);
a.toca(); assert(!a.ha.kiosk && a.ha.assinado && !a.ha.gaveta);
assert(!abre({guardado:a.guardado}).ha.kiosk);

a = abre({estreito:true});   // celular: o segundo toque abre a gaveta e a barra continua escondida
a.toca(); assert(a.ha.kiosk);
a.toca(); assert(a.ha.kiosk && a.ha.gaveta === 1);
a.muda(false); assert(!a.ha.kiosk);

assert(abre({dentro:false}).botao.hidden);     // fora do HA
assert(abre({responde:false}).botao.hidden);   // HA que não conhece a mensagem
a = abre({semMemoria:true}); a.toca(); assert(a.ha.kiosk);

a = abre({responde:false});   // mensagem de outra janela, ou sem formato, não conta
for (const e of [{source:{}, data:{type:"home-assistant/properties"}}, {data:null}, {data:"x"}]) a.m.ouve(e);
assert(a.botao.hidden);
console.log("ok");

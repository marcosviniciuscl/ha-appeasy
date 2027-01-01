/* Roda a escolha da viagem de web/js/viagem.js: a de outra pessoa nunca abre sozinha. */
const fs = require("fs"), assert = require("assert");
const js = fs.readFileSync(__dirname+"/../app/painel/web/js/viagem.js", "utf8");
const pega = (de, ate) => { const i = js.indexOf(de), f = js.indexOf(ate, i); assert(i > 0 && f > i, de); return js.slice(i, f); };
const fonte = pega("const euId = ", "function abrirViagem") + pega("const quemE = ", "/* a viagem de outra pessoa");

function tela(eu, donos, toque=null){
  const t = donos.map(d=>({id:"t"+d, pessoa:d, pessoa_id:d, horarios:["07:00"], agora:true}));
  const r = donos.map(d=>({trajeto_id:"t"+d, pessoa_id:d, a_bordo:true, bus_id:"b"+d}));
  return new Function("mapaD","trajetosLive","rastreiosLive","viagemSel","PONTO_M",
    fonte+";const v = viagemAberta(); return {aberta:v && v.id, quem:v && quemE(v), ordem:viagens().map(x=>x.id)};")(
    {eu:eu && {id:eu, nome:eu}}, t, r, toque, 60);
}
assert.deepEqual(tela("ana", ["bia"]), {aberta:null, quem:null, ordem:["tbia"]});
assert.deepEqual(tela("ana", ["bia"], "tbia"), {aberta:"tbia", quem:"bia", ordem:["tbia"]});
assert.deepEqual(tela("bia", ["bia"]), {aberta:"tbia", quem:"", ordem:["tbia"]});
assert.deepEqual(tela("ana", ["bia","ana"]), {aberta:"tana", quem:"", ordem:["tana","tbia"]});
assert.deepEqual(tela(null, ["bia"]), {aberta:null, quem:null, ordem:["tbia"]});          // usuário desconhecido: tudo pelo nome
assert.equal(tela(null, ["bia"], "tbia").quem, "bia");

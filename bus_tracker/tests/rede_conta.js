/* Recebe {rede: resposta de /api/rede, k, x} e refaz a conta com web/rede.js. */
const C = require("../app/painel/web/rede.js");
const {rede, k, x} = JSON.parse(require("fs").readFileSync(0, "utf8"));
if (rede.entradas.length !== C.ENT) throw new Error("web/rede.js não conhece as entradas de modelos.ENTRADAS");
const m = {...rede, chaves:rede.chaves.slice(0, rede.conhece)}, p = C.deX(x, k), volta = C.paraX(p, {chaves:[], clima:true}, {[k]:12000});
const z = C.normal(C.paraX(p, m, {[k]:12000}), m), s = C.pesos(m, z), g = C.sinais(m.redes[0], z);
if (Math.abs(g.s[2][0].reduce((a, b)=>a+b, 0)+m.redes[0][2][1][0]-g.f.y) > 1e-9) throw new Error("os sinais não somam a saída");
console.log(JSON.stringify({fator:C.fatorDe(m, z), ...s, volta}));

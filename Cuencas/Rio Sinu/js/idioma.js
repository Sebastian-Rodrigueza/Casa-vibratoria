// Boton ES / EN para los visores del rio Sinu.
// Traduce los textos visibles con el diccionario de js/idioma-en.js, tambien los que las paginas
// agregan despues (fichas, graficas, avisos), y los devuelve al espanol sin recargar.
// La eleccion se guarda en el navegador y vale para todas las paginas del Sinu.
(() => {
    "use strict";
    const CLAVE = "sinergia-idioma";
    const DIC = window.SINU_EN || {};
    const NUM = /(?<![A-Za-z])\d+(?:[.,]\d+)*/g;
    const SALTAR = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEXTAREA"]);
    const ATRIBUTOS = ["title", "placeholder", "aria-label", "alt"];
    const MESES = { ene: "Jan", feb: "Feb", mar: "Mar", abr: "Apr", may: "May", jun: "Jun", jul: "Jul", ago: "Aug",
        sep: "Sep", sept: "Sep", oct: "Oct", nov: "Nov", dic: "Dec",
        enero: "January", febrero: "February", marzo: "March", abril: "April", mayo: "May", junio: "June", julio: "July",
        agosto: "August", septiembre: "September", octubre: "October", noviembre: "November", diciembre: "December",
        lunes: "Monday", martes: "Tuesday", "miércoles": "Wednesday", jueves: "Thursday", viernes: "Friday", "sábado": "Saturday", domingo: "Sunday" };

    let idioma = "es";
    try { if (localStorage.getItem(CLAVE) === "en") idioma = "en"; } catch (e) { /* sin almacenamiento */ }

    // ---------- diccionario: claves exactas y patrones con {} ----------
    const exactos = new Map(), patrones = [];
    const escapar = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    for (const [k, v] of Object.entries(DIC)) {
        if (!k.includes("{}")) { exactos.set(k, v); continue; }
        const tipos = [];
        const re = k.split(/(#|\{\})/).map((p) => {
            if (p === "#") { tipos.push("n"); return "(\\d+(?:[.,]\\d+)*)"; }
            if (p === "{}") { tipos.push("t"); return "(.*?)"; }
            return escapar(p);
        }).join("");
        patrones.push({ re: new RegExp("^" + re + "$", "s"), v, tipos });
    }

    // numeros: 14.069 -> 14,069 y 1,6 -> 1.6 (formato es-CO a ingles)
    function numero(s) {
        if (/^\d{1,3}(\.\d{3})+(,\d+)?$/.test(s)) return s.replace(/[.,]/g, (c) => (c === "." ? "," : "."));
        if (/^\d+,\d+$/.test(s)) return s.replace(",", ".");
        return s;
    }
    function llenar(v, valores) {
        let i = 0;
        return v.replace(/\{(\d)\}|#|\{\}/g, (m, n) => {
            const x = n !== undefined ? valores[+n] : valores[i++];
            return x === undefined ? "" : x;
        });
    }
    // cifras con unidades o fechas cortas: solo cambia el formato de los numeros y los meses
    const UNIDADES = /^(?:[\s%×°·:;()\/\-–—−+~≈<>=|.,]|km²|km|m²|m³\/s|m|ha|mm\/h|mm|GWh|MB|px|h|s|a\.\s?m\.|p\.\s?m\.|de)*$/;
    function cifras(t) {
        if (!/\d/.test(t)) return null;
        const sinNum = t.replace(NUM, "");
        const meses = sinNum.replace(/[a-záéíóú]+\.?/gi, (w) => (MESES[w.replace(".", "").toLowerCase()] !== undefined ? "" : w));
        if (!UNIDADES.test(meses)) return null;
        let r = t.replace(NUM, numero)
            .replace(/[a-záéíóú]+\.?/gi, (w) => MESES[w.replace(".", "").toLowerCase()] || w)
            .replace(/\bde\b\s*/g, "")
            .replace(/a\.\s?m\./g, "AM").replace(/p\.\s?m\./g, "PM");
        return r === t ? null : r;
    }

    const memo = new Map();
    function traducir(t) {
        if (memo.has(t)) return memo.get(t);
        const r = buscar(t);
        if (memo.size > 5000) memo.clear();
        memo.set(t, r);
        return r;
    }
    function buscar(t) {
        if (exactos.has(t)) return exactos.get(t);
        const nums = t.match(NUM);
        if (nums) {
            const g = t.replace(NUM, "#");
            if (exactos.has(g)) return llenar(exactos.get(g), nums.map(numero));
        }
        for (const p of patrones) {
            const m = p.re.exec(t);
            if (!m) continue;
            const valores = p.tipos.map((tipo, i) => {
                const x = m[i + 1];
                if (tipo === "n") return numero(x);
                const lim = x.trim();
                if (!lim) return x;
                const tr = traducir(lim);
                return tr === null ? x : x.replace(lim, tr);
            });
            return llenar(p.v, valores);
        }
        // partes separadas por " · "
        if (t.includes(" · ")) {
            const partes = t.split(" · ");
            let cambio = false;
            const out = partes.map((p) => {
                const lim = p.trim();
                const tr = lim ? traducir(lim) : null;
                if (tr === null) return p;
                cambio = true;
                return p.replace(lim, tr);
            });
            if (cambio) return out.join(" · ");
        }
        return cifras(t);
    }

    // ---------- aplicar al DOM ----------
    const originalTexto = new Map();   // nodo de texto -> texto en espanol
    const escritoTexto = new WeakMap();   // nodo -> lo que escribimos (para no reaccionar a nuestros cambios)
    const originalAtr = new Map();     // elemento -> { atributo: espanol }
    const escritoAtr = new WeakMap();
    let tituloOriginal = null;

    function saltar(el) {
        for (let e = el; e && e !== document.body; e = e.parentElement) {
            if (SALTAR.has(e.tagName) || e.getAttribute("translate") === "no" || e.classList.contains("notranslate")) return true;
        }
        return false;
    }
    function textoNodo(n) {
        const s = n.data;
        const lim = s.replace(/\s+/g, " ").trim();
        if (!lim || !/[A-Za-zÁÉÍÓÚáéíóúñÑ\d]/.test(lim)) return;
        const tr = traducir(lim);
        if (tr === null || tr === lim) return;
        const ini = s.match(/^\s*/)[0], fin = s.match(/\s*$/)[0];
        originalTexto.set(n, s);
        const nuevo = ini + tr + fin;
        escritoTexto.set(n, nuevo);
        n.data = nuevo;
    }
    function atributos(el) {
        for (const a of ATRIBUTOS) {
            const v = el.getAttribute(a);
            if (!v) continue;
            const ya = escritoAtr.get(el);
            if (ya && ya[a] === v) continue;
            const tr = traducir(v.replace(/\s+/g, " ").trim());
            if (tr === null) continue;
            const o = originalAtr.get(el) || {};
            o[a] = v;
            originalAtr.set(el, o);
            const e = escritoAtr.get(el) || {};
            e[a] = tr;
            escritoAtr.set(el, e);
            el.setAttribute(a, tr);
        }
    }
    function recorrer(raiz) {
        if (raiz.nodeType === 3) {
            if (!saltar(raiz.parentElement)) textoNodo(raiz);
            return;
        }
        if (raiz.nodeType !== 1 || saltar(raiz)) return;
        atributos(raiz);
        const w = document.createTreeWalker(raiz, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
            acceptNode: (n) => (n.nodeType === 1 && (SALTAR.has(n.tagName) || n.getAttribute("translate") === "no")
                ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT)
        });
        for (let n = w.nextNode(); n; n = w.nextNode()) {
            if (n.nodeType === 3) textoNodo(n); else atributos(n);
        }
    }
    function aIngles() {
        document.documentElement.lang = "en";
        if (tituloOriginal === null) tituloOriginal = document.title;
        const t = traducir(tituloOriginal);
        if (t) document.title = t;
        recorrer(document.body);
    }
    function aEspanol() {
        document.documentElement.lang = "es";
        if (tituloOriginal !== null) document.title = tituloOriginal;
        for (const [n, s] of originalTexto) if (n.isConnected && n.data === escritoTexto.get(n)) n.data = s;
        for (const [el, o] of originalAtr) {
            const e = escritoAtr.get(el) || {};
            for (const a in o) if (el.getAttribute(a) === e[a]) el.setAttribute(a, o[a]);
        }
        originalTexto.clear();
        originalAtr.clear();
    }

    new MutationObserver((registros) => {
        if (idioma !== "en") return;
        for (const r of registros) {
            if (r.type === "characterData") {
                const n = r.target;
                if (n.data === escritoTexto.get(n)) continue;
                if (!saltar(n.parentElement)) textoNodo(n);
            } else if (r.type === "attributes") {
                if (!saltar(r.target)) atributos(r.target);
            } else {
                r.addedNodes.forEach(recorrer);
            }
        }
    }).observe(document.documentElement, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATRIBUTOS });

    // ---------- el boton ----------
    const css = document.createElement("style");
    css.textContent = `
    .sw-idioma { display: inline-flex; align-items: center; gap: 2px; padding: 3px; border-radius: 999px; flex: none;
        background: #fff; border: 1px solid rgba(0,0,0,.14); box-shadow: 0 1px 3px rgba(0,0,0,.08); font: 700 12px/1 "Inter", system-ui, sans-serif; }
    .sw-idioma.sw-idioma button { all: unset; cursor: pointer; padding: 6px 9px; border-radius: 999px; color: #5f6368; letter-spacing: .3px; }
    .sw-idioma.sw-idioma button:hover { color: #111; }
    .sw-idioma.sw-idioma button[aria-pressed="true"] { background: #111; color: #fff; }
    .sw-idioma.flotante { position: fixed; right: 14px; bottom: 14px; z-index: 9999; }`;
    document.head.appendChild(css);

    function ponerIdioma(l) {
        if (l === idioma) return;
        idioma = l;
        try { localStorage.setItem(CLAVE, l); } catch (e) { /* sin almacenamiento */ }
        document.querySelectorAll(".sw-idioma button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.l === l)));
        if (l === "en") aIngles(); else aEspanol();
    }
    function crearBoton() {
        const caja = document.createElement("div");
        caja.className = "sw-idioma";
        caja.setAttribute("translate", "no");
        caja.setAttribute("role", "group");
        caja.setAttribute("aria-label", "Idioma / Language");
        caja.innerHTML = `<button type="button" data-l="es" title="Español">ES</button><button type="button" data-l="en" title="English">EN</button>`;
        caja.querySelectorAll("button").forEach((b) => {
            b.setAttribute("aria-pressed", String(b.dataset.l === idioma));
            b.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); ponerIdioma(b.dataset.l); });
        });
        const lugar = document.querySelector("[data-idioma]");
        if (lugar) lugar.replaceWith(caja);
        else { caja.classList.add("flotante"); document.body.appendChild(caja); }
    }

    function iniciar() {
        crearBoton();
        if (idioma === "en") aIngles();
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar);
    else iniciar();

    window.SinuIdioma = { poner: ponerIdioma, traducir: (t) => (idioma === "en" ? traducir(t) || t : t), actual: () => idioma };
})();

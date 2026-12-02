// Foto de referencia segun el tipo de bus de la flota de TransMilenio (no es el bus exacto:
// ni TransMilenio ni la flota publican fotos de cada vehiculo). Fotos libres de Wikimedia Commons.
// Uso: <script src=".../fotos_buses/fotos_buses.js"></script> y luego FotoBus.html(tipo, combustible)
(() => {
    "use strict";
    const BASE = (document.currentScript && document.currentScript.src || "").replace(/[^/]*$/, "");
    const FOTOS = {
        troncal_biarticulado: { t: "Troncal biarticulado", autor: "EEIM", lic: "CC BY-SA 3.0", anio: 2019,
            url: "https://commons.wikimedia.org/wiki/File:Tm_artb_Bog_agt_2019.jpg" },
        troncal_articulado: { t: "Troncal articulado", autor: "EEIM", lic: "CC BY-SA 3.0", anio: 2019,
            url: "https://commons.wikimedia.org/wiki/File:Tmart_13_Bog_agt_2019.jpg" },
        padron_dual: { t: "Padrón dual (troncal y calle)", autor: "EEIM", lic: "CC BY-SA 3.0", anio: 2019,
            url: "https://commons.wikimedia.org/wiki/File:Bus_Sitp_Rojo_Bog_mrz_2019.jpg" },
        zonal_grande: { t: "Zonal (bus grande)", autor: "EEIM", lic: "CC BY-SA 3.0", anio: 2017,
            url: "https://commons.wikimedia.org/wiki/File:Bus_sitp_azul_Av_Byc%C3%A1_Bt%C3%A1.jpg" },
        zonal_mediano: { t: "Zonal (busetón)", autor: "EEIM", lic: "CC BY-SA 3.0", anio: 2017,
            url: "https://commons.wikimedia.org/wiki/File:Paradero_Av_1_mayo_Bog.jpg" },
        zonal_electrico: { t: "Zonal eléctrico", autor: "BYD Colombia", lic: "CC BY-SA 2.5", anio: 2021,
            url: "https://commons.wikimedia.org/wiki/File:Autobuses_el%C3%A9ctricos_BYD_en_Bogot%C3%A1.jpg" },
        alimentador: { t: "Alimentador", autor: "Camiloskyyy", lic: "CC0", anio: 2025,
            url: "https://commons.wikimedia.org/wiki/File:Portal_80,_Engativa.jpg" }
    };

    // tipo de la flota ("BIARTICULADO", "BUS (80)", "ALIMENTADOR (50)", "PADRON DUAL"...) -> clave de foto
    function clave(tipo, combustible) {
        const t = String(tipo || "").toUpperCase(), el = /EL[EÉ]CTRIC/i.test(combustible || "") && !/HIBRID/i.test(combustible || "");
        if (t.includes("BIARTICULADO")) return "troncal_biarticulado";
        if (t.includes("ARTICULADO")) return "troncal_articulado";
        if (t.includes("PADRON") || t.includes("PADRÓN")) return "padron_dual";
        if (t.includes("ALIMENTADOR")) return "alimentador";
        if (t.includes("BUS")) return el ? "zonal_electrico" : (/\((40|50)\)/.test(t) ? "zonal_mediano" : "zonal_grande");
        return null;
    }

    const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    let estilo = false;
    function ponerEstilo() {
        if (estilo) return;
        estilo = true;
        const st = document.createElement("style");
        st.textContent = `
        .foto-bus { display: block; flex: none; width: 100%; box-sizing: border-box; margin: 0 0 12px; border-radius: 12px; overflow: hidden;
            background: #eef0f3; border: 1px solid rgba(0,0,0,.08); }
        .foto-bus .marco { position: relative; width: 100%; height: 0; padding-top: 56.25%; }
        .foto-bus img { position: absolute; inset: 0; width: 100% !important; height: 100% !important; max-width: none; max-height: none;
            object-fit: cover; object-position: center; display: block; margin: 0; }
        .foto-bus .tipo { position: absolute; left: 8px; top: 8px; padding: 3px 9px; border-radius: 999px; font: 600 11.5px/1.3 system-ui, sans-serif;
            background: rgba(0,0,0,.66); color: #fff; }
        .foto-bus figcaption { padding: 6px 10px 7px; font: 11px/1.35 system-ui, sans-serif; color: #5f6368; }
        .foto-bus figcaption b { color: #26292d; font-weight: 600; }
        .foto-bus figcaption a { color: inherit; }`;
        document.head.appendChild(st);
    }

    function html(tipo, combustible) {
        const k = clave(tipo, combustible);
        if (!k) return "";
        ponerEstilo();
        const f = FOTOS[k];
        return `<figure class="foto-bus">
            <div class="marco"><img src="${BASE}${k}.jpg" alt="${esc(f.t)} de TransMilenio (foto de referencia)" loading="lazy">
                <span class="tipo">${esc(f.t)}</span></div>
            <figcaption><b>Foto de referencia</b> · <a href="${f.url}" target="_blank" rel="noopener">${esc(f.autor)}, ${f.anio}, ${esc(f.lic)}, Wikimedia Commons</a></figcaption>
        </figure>`;
    }

    window.FotoBus = { html, clave, fotos: FOTOS };
})();

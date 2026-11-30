"use strict";

/* =====================================================================
   Funciones puras (sin DOM): se exportan para poder probarlas con Node
   ===================================================================== */
const FRANJAS = { manana: [0, 15 * 60], tarde: [15 * 60, 24 * 60] };   // mañana: hasta las 14:59; tarde: desde las 15:00

function normalizar(s) {
  return (s == null ? "" : String(s)).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
}
function minutos(hora) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hora || "");
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}
function iso(d) {
  return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
}
function desdeISO(s) {
  const [y, m, d] = s.split("-").map(Number);
  return new Date(y, m - 1, d);
}
function sumarDias(s, n) {
  const d = desdeISO(s);
  d.setDate(d.getDate() + n);
  return iso(d);
}
function rangoPreset(preset, hoy) {
  const dow = desdeISO(hoy).getDay(); // 0 = domingo
  switch (preset) {
    case "hoy": return [hoy, hoy];
    case "manana": { const m = sumarDias(hoy, 1); return [m, m]; }
    case "finde": {
      if (dow === 6) return [hoy, sumarDias(hoy, 1)];
      if (dow === 0) return [hoy, hoy];
      const sab = sumarDias(hoy, 6 - dow);
      return [sab, sumarDias(sab, 1)];
    }
    case "7dias": return [hoy, sumarDias(hoy, 6)];
    default: return ["", ""];
  }
}
function distanciaKm(lat1, lon1, lat2, lon2) {
  const R = 6371, rad = (x) => (x * Math.PI) / 180;
  const a = Math.sin(rad(lat2 - lat1) / 2) ** 2 +
    Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}
function tokensArbitro(q) {
  return normalizar(q).replace(/,/g, " ").split(/\s+/).filter(Boolean);
}
function arbitroCoincide(nombre, tokens) {
  const n = normalizar(nombre).replace(/,/g, " ");
  return tokens.length > 0 && tokens.every((t) => n.includes(t));
}
const PARTICULAS = new Set(["de", "del", "la", "las", "los", "el", "y", "i", "da", "do", "dos", "van", "von", "der"]);
function bonito(nombre) {
  // "MARTIN ORTEGA, ALVARO" -> "Martin Ortega, Alvaro" (solo para mostrar; la FEB los publica en mayúsculas)
  return String(nombre == null ? "" : nombre).toLowerCase().split(" ").map((w, i) =>
    i > 0 && PARTICULAS.has(w) ? w : w.replace(/(^|[-'’])(\p{L})/gu, (m, a, b) => a + b.toUpperCase())).join(" ");
}
function filtrosPorDefecto() {
  return { desde: "", hasta: "", franjas: [], horaDesde: "", horaHasta: "", provincia: "", municipio: "",
           comps: [], generos: [], q: "", arbitro: "", cerca: false, radio: 20 };
}
function filtrar(partidos, f, pos) {
  const tokens = normalizar(f.q).split(/\s+/).filter(Boolean);
  const mun = normalizar(f.municipio);
  const tokensArb = tokensArbitro(f.arbitro);
  const hd = minutos(f.horaDesde), hh = minutos(f.horaHasta);
  const out = [];
  for (const p of partidos) {
    if (f.desde && p.fecha < f.desde) continue;
    if (f.hasta && p.fecha > f.hasta) continue;
    const m = minutos(p.hora);
    if (f.franjas.length && (m === null || !f.franjas.some((k) => m >= FRANJAS[k][0] && m < FRANJAS[k][1]))) continue;
    if (hd !== null && (m === null || m < hd)) continue;
    if (hh !== null && (m === null || m > hh)) continue;
    const s = p.sede;
    if (f.provincia && (!s || s.provincia !== f.provincia)) continue;
    if (mun && (!s || !normalizar(s.municipio).includes(mun))) continue;
    if (f.comps.length && !f.comps.includes(p.competicion.id)) continue;
    if (f.generos.length && !f.generos.includes(p.competicion.genero)) continue;
    if (tokens.length) {
      const texto = normalizar([p.local.nombre, p.visitante.nombre, s && s.pista, s && s.municipio,
                                p.competicion.nombre, p.grupo].join(" "));
      if (!tokens.every((t) => texto.includes(t))) continue;
    }
    if (tokensArb.length) {
      // todas las palabras deben estar en el MISMO árbitro (así "garcia lopez" no mezcla a dos personas distintas)
      const coincide = (p.arbitros || []).some((a) => arbitroCoincide(a, tokensArb));
      if (!coincide) continue;
    }
    let dist = null;
    if (f.cerca && pos) {
      if (!s || s.lat == null || s.lon == null) continue;
      dist = distanciaKm(pos.lat, pos.lon, s.lat, s.lon);
      if (dist > f.radio) continue;
    }
    out.push(dist === null ? p : Object.assign({}, p, { _dist: dist }));
  }
  const porFecha = (a, b) => (a.fecha + (a.hora || "")).localeCompare(b.fecha + (b.hora || "")) || a.id.localeCompare(b.id);
  out.sort(f.cerca && pos ? (a, b) => a._dist - b._dist || porFecha(a, b) : porFecha);
  return out;
}
function agruparPorDia(lista) {
  const grupos = [];
  for (const p of lista) {
    const ultimo = grupos[grupos.length - 1];
    if (ultimo && ultimo[0] === p.fecha) ultimo[1].push(p); else grupos.push([p.fecha, [p]]);
  }
  return grupos;
}
function agruparPorUbicacion(lista) {
  // Un grupo por punto del mapa (coordenadas), con todos los partidos que se juegan ahí.
  const puntos = new Map();
  let sinUbicacion = 0;
  for (const p of lista) {
    const s = p.sede;
    if (!s || s.lat == null || s.lon == null) { sinUbicacion++; continue; }
    const k = Number(s.lat).toFixed(5) + "," + Number(s.lon).toFixed(5);
    let g = puntos.get(k);
    if (!g) {
      g = { lat: s.lat, lon: s.lon, municipio: s.municipio, partidos: [], pistas: new Set(), aprox: true };
      puntos.set(k, g);
    }
    g.partidos.push(p);
    g.pistas.add(s.pista);
    if (s.precision !== "municipio") g.aprox = false;     // el punto es aproximado solo si todas sus sedes lo son
  }
  return { grupos: [...puntos.values()], sinUbicacion };
}
function contarFiltros(f) {
  return (f.desde || f.hasta ? 1 : 0) + (f.franjas.length || f.horaDesde || f.horaHasta ? 1 : 0) +
    (f.provincia ? 1 : 0) + (f.municipio ? 1 : 0) + (f.comps.length ? 1 : 0) + (f.generos.length ? 1 : 0) +
    (f.q ? 1 : 0) + (f.arbitro ? 1 : 0) + (f.cerca ? 1 : 0);
}

if (typeof module !== "undefined") {
  module.exports = { agruparPorUbicacion, normalizar, bonito, tokensArbitro, arbitroCoincide, minutos, rangoPreset, distanciaKm, filtrar, agruparPorDia, contarFiltros,
                     filtrosPorDefecto, sumarDias, FRANJAS };
}

/* =====================================================================
   Interfaz
   ===================================================================== */
if (typeof document !== "undefined") {
  (function () {
    const $ = (id) => document.getElementById(id);
    const POR_PAGINA = 120;
    const estado = { partidos: [], meta: null, f: filtrosPorDefecto(), pos: null, limite: POR_PAGINA, vista: "lista", tokenMapa: 0 };
    const mapaState = { cargando: null, map: null, cluster: null, extra: null };
    if (window.FEB_TEST) window.__feb = { estado, mapaState };

    const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const hoyISO = () => window.FEB_HOY || iso(new Date());
    const ahoraMin = () => { const d = new Date(); return d.getHours() * 60 + d.getMinutes(); };
    const fmtDia = (s) => { const t = new Intl.DateTimeFormat("es-ES", { weekday: "long", day: "numeric", month: "long" }).format(desdeISO(s)); return t.charAt(0).toUpperCase() + t.slice(1); };
    const fmtFechaCorta = (s) => (s ? s.split("-").reverse().slice(0, 2).join("/") : "");

    /* ---------- tarjetas ---------- */
    function enlaceMapa(s) {
      if (!s) return "";
      const q = s.lat != null ? `${s.lat},${s.lon}` : encodeURIComponent(`${s.pista} ${s.municipio}`);
      const url = s.lat != null ? `https://www.google.com/maps?q=${q}` : `https://www.google.com/maps/search/?api=1&query=${q}`;
      return `<a href="${url}" target="_blank" rel="noopener">Ver en el mapa</a>`;
    }
    function forma(ultimos) {
      if (!ultimos || !ultimos.length) return '<span class="nota">Sin partidos jugados</span>';
      return '<span class="forma">' + ultimos.map((u) =>
        `<span class="${u.gano ? "g" : "p"}" title="${esc(`${u.cond === "L" ? "vs" : "en"} ${u.rival}: ${u.pf}-${u.pc}`)}">${u.gano ? "V" : "D"}</span>`
      ).join("") + "</span>";
    }
    function filaTabla(e) {
      const v = (x) => (x == null ? "–" : x);
      return `<tr><td>${esc(e.nombre)}</td><td>${v(e.pos)}º</td><td>${v(e.pj)}</td><td>${v(e.pg)}</td><td>${v(e.pp)}</td><td>${v(e.pf)}</td><td>${v(e.pc)}</td></tr>`;
    }
    function detalle(p) {
      const s = p.sede;
      const enf = (p.enfrentamientos || []).map((x) =>
        `<li>${esc(fmtFechaCorta(x.fecha))}: ${esc(x.local)} ${x.puntos_local}–${x.puntos_visitante} ${esc(x.visitante)}</li>`).join("");
      const arb = (p.arbitros || []).map((a) => `<li>${esc(bonito(a))}</li>`).join("");
      const cambios = (p.cambios_recientes || []).map((c) =>
        `<li>${esc(c.campo)}: ${esc(c.anterior)} → ${esc(c.nuevo)}</li>`).join("");
      return `<div class="detalle">
        <h3>Clasificación${p.equipos_en_grupo ? ` (${p.equipos_en_grupo} equipos)` : ""}</h3>
        <table><tr><th></th><th>Pos</th><th>PJ</th><th>PG</th><th>PP</th><th>PF</th><th>PC</th></tr>${filaTabla(p.local)}${filaTabla(p.visitante)}</table>
        <h3>Últimos resultados</h3>
        <div class="lineaforma"><span>${esc(p.local.nombre)}</span>${forma(p.local.ultimos)}</div>
        <div class="lineaforma"><span>${esc(p.visitante.nombre)}</span>${forma(p.visitante.ultimos)}</div>
        ${enf ? `<h3>Enfrentamientos esta temporada</h3><ul>${enf}</ul>` : ""}
        <h3>Árbitros designados</h3>${arb ? `<ul>${arb}</ul>` : '<p class="nota">Aún sin designar o sin publicar.</p>'}
        ${cambios ? `<h3>Cambios recientes</h3><ul>${cambios}</ul>` : ""}
        ${s && s.habitual ? '<p class="nota">Sede estimada: es la pista habitual del equipo local. Se confirmará cuando la FEB publique la ficha del partido.</p>' : ""}
        <div class="acciones">${enlaceMapa(s)}<a href="${esc(p.url)}" target="_blank" rel="noopener">Ficha en la FEB</a></div>
      </div>`;
    }
    function tarjeta(p, hoy, f) {
      const s = p.sede, c = p.competicion;
      const pasado = p.fecha === hoy && p.hora && minutos(p.hora) + 120 < ahoraMin();
      const cambio = (p.cambios_recientes || []).some((x) => x.campo === "fecha" || x.campo === "hora" || x.campo === "pista");
      const tokensArb = tokensArbitro(f.arbitro);
      const lineaArb = p.arbitros && p.arbitros.length
        ? `<div class="arb">Árbitros: ${p.arbitros.map((a) => arbitroCoincide(a, tokensArb)
            ? `<strong>${esc(bonito(a))}</strong>` : esc(bonito(a))).join(" · ")}</div>` : "";
      const grupo = (p.fase === "regular" ? "" : ` · ${esc(p.grupo)}`) +
        (p.fase === "regular" && p.grupo && !/único/i.test(p.grupo) ? ` · ${esc(p.grupo.replace(/^liga regular\s*/i, ""))}` : "");
      return `<article class="card${pasado ? " pasado" : ""}"><details><summary>
        <div class="hora">${esc(p.hora || "–")}</div>
        <div class="cuerpo">
          <div class="equipos">${esc(p.local.nombre)}<i class="pos">${p.local.pos ? p.local.pos + "º" : ""}</i>
            <span class="vs">vs</span>${esc(p.visitante.nombre)}<i class="pos">${p.visitante.pos ? p.visitante.pos + "º" : ""}</i></div>
          <div class="meta">${esc(c.nombre)}${grupo}${p.jornada ? ` · J${p.jornada}` : ""}</div>
          ${lineaArb}
          <div class="sede">${s ? `📍 ${esc(s.pista)} · ${esc(s.municipio)}` : "Sede por confirmar"}${p._dist != null ? `<span class="dist">${s && s.precision === "municipio" ? "~" + Math.round(p._dist) : p._dist.toFixed(1)} km</span>` : ""}
            ${cambio ? '<span class="etiqueta aviso">Cambio reciente</span>' : ""}${s && s.habitual ? '<span class="etiqueta info">Sede estimada</span>' : ""}</div>
        </div>
      </summary>${detalle(p)}</details></article>`;
    }

    /* ---------- mapa ---------- */
    const fmtDiaCorto = (s) => new Intl.DateTimeFormat("es-ES", { weekday: "short", day: "numeric", month: "short" }).format(desdeISO(s));

    function cargarLeaflet() {
      if (window.L && window.L.markerClusterGroup) return Promise.resolve();
      if (mapaState.cargando) return mapaState.cargando;
      const css = (href) => { const l = document.createElement("link"); l.rel = "stylesheet"; l.href = href; document.head.appendChild(l); };
      const js = (src) => new Promise((ok, ko) => {
        const e = document.createElement("script"); e.src = src; e.onload = ok; e.onerror = () => ko(new Error("No se pudo cargar " + src));
        document.head.appendChild(e);
      });
      css("vendor/leaflet/leaflet.css"); css("vendor/leaflet/MarkerCluster.css");
      mapaState.cargando = js("vendor/leaflet/leaflet.js").then(() => js("vendor/leaflet/leaflet.markercluster.js"))
        .catch((e) => { mapaState.cargando = null; throw e; });
      return mapaState.cargando;
    }
    function crearMapa() {
      const m = L.map("mapa", { zoomControl: true }).setView([40.2, -3.7], 6);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',
      }).addTo(m);
      mapaState.map = m;
      mapaState.cluster = L.markerClusterGroup({
        showCoverageOnHover: false, maxClusterRadius: 45,
        // el número del grupo es la suma de PARTIDOS, no de pabellones
        iconCreateFunction: (c) => L.divIcon({
          html: `<div>${c.getAllChildMarkers().reduce((a, mk) => a + mk.options.numPartidos, 0)}</div>`,
          className: "cluster-pin", iconSize: [40, 40] }),
      });
      m.addLayer(mapaState.cluster);
      mapaState.extra = L.layerGroup().addTo(m);
    }
    function contenidoPopup(g) {
      const unaPista = g.pistas.size === 1;
      const cab = unaPista ? `${esc([...g.pistas][0])} · ${esc(g.municipio)}` : esc(g.municipio);
      const lineas = g.partidos.map((p) =>
        `<li><strong>${esc(fmtDiaCorto(p.fecha))} · ${esc(p.hora || "–")}</strong><br>${esc(p.local.nombre)} vs ${esc(p.visitante.nombre)}<br>` +
        `<small>${esc(p.competicion.nombre)}${unaPista ? "" : " · " + esc(p.sede.pista)}</small> · ` +
        `<a href="${esc(p.url)}" target="_blank" rel="noopener">Ficha</a></li>`).join("");
      return `<div class="popup"><h3>${cab}</h3>${g.aprox ? '<p class="nota">Ubicación aproximada (centro del municipio)</p>' : ""}<ul>${lineas}</ul></div>`;
    }
    function marcador(g) {
      const n = g.partidos.length;
      const mk = L.marker([g.lat, g.lon], {
        icon: L.divIcon({ className: "pin " + (g.aprox ? "aprox" : "exacto"), html: `<div>${n}</div>`, iconSize: [30, 30] }),
        numPartidos: n, title: `${g.municipio}: ${n} ${n === 1 ? "partido" : "partidos"}`,
      });
      mk.bindPopup(contenidoPopup(g), { maxWidth: 300, maxHeight: 280 });
      return mk;
    }
    function pintarMapa(lista) {
      const { grupos, sinUbicacion } = agruparPorUbicacion(lista);
      mapaState.cluster.clearLayers();
      mapaState.extra.clearLayers();
      mapaState.cluster.addLayers(grupos.map(marcador));
      let limites = null;
      if (estado.f.cerca && estado.pos) {
        const centro = [estado.pos.lat, estado.pos.lon];
        L.circleMarker(centro, { radius: 7, color: "#e8d8c9", weight: 3, fillColor: "#4b607f", fillOpacity: 1 })
          .bindTooltip("Tu ubicación").addTo(mapaState.extra);
        const circulo = L.circle(centro, { radius: estado.f.radio * 1000, color: "#4b607f", weight: 2, dashArray: "6 6", fillColor: "#4b607f", fillOpacity: 0.08 }).addTo(mapaState.extra);
        limites = circulo.getBounds();
      } else if (grupos.length) {
        limites = L.latLngBounds(grupos.map((g) => [g.lat, g.lon]));
      }
      if (limites) mapaState.map.fitBounds(limites, { padding: [30, 30], maxZoom: 15 });
      const enMapa = lista.length - sinUbicacion;
      $("mapaInfo").textContent = !lista.length ? "No hay partidos con estos filtros."
        : `${enMapa} ${enMapa === 1 ? "partido" : "partidos"} en ${grupos.length} ${grupos.length === 1 ? "ubicación" : "ubicaciones"}` +
          (sinUbicacion ? ` · ${sinUbicacion} sin ubicación en el mapa (sede por confirmar)` : "");
    }
    async function renderMapa(lista) {
      const token = ++estado.tokenMapa;
      $("lista").hidden = true; $("btnMas").hidden = true; $("mapaWrap").hidden = false;
      try { await cargarLeaflet(); }
      catch (e) {
        $("mapaInfo").textContent = "No se ha podido cargar el mapa. Comprueba tu conexión e inténtalo de nuevo.";
        if (window.console) console.error(e);
        return;
      }
      if (token !== estado.tokenMapa || estado.vista !== "mapa") return;   // llegó otra petición más reciente
      if (!mapaState.map) crearMapa();
      mapaState.map.invalidateSize();
      pintarMapa(lista);
    }
    function cambiarVista(vista) {
      estado.vista = vista;
      pulsar($("btnVistaLista"), vista === "lista"); pulsar($("btnVistaMapa"), vista === "mapa");
      if (vista === "lista") { estado.tokenMapa++; $("mapaWrap").hidden = true; $("lista").hidden = false; }
      render();
    }

    /* ---------- render ---------- */
    function render() {
      const f = estado.f, hoy = hoyISO();
      const lista = filtrar(estado.partidos, f, estado.pos);
      let txt = lista.length === 1 ? "1 partido" : `${lista.length} partidos`;
      if (!lista.length) {
        txt = "No hay partidos con estos filtros. Prueba a ampliar las fechas, la hora o la zona.";
      } else if (f.arbitro) {
        txt += " · solo cuentan los partidos con árbitros ya designados";
      }
      $("estado").textContent = txt;
      const n = contarFiltros(f);
      $("nFiltros").hidden = n === 0;
      $("nFiltros").textContent = n;
      if (estado.vista === "mapa") { renderMapa(lista); return; }
      const visibles = lista.slice(0, estado.limite);
      $("lista").innerHTML = agruparPorDia(visibles).map(([dia, ps]) =>
        `<h2 class="dia">${esc(fmtDia(dia))}</h2>` + ps.map((p) => tarjeta(p, hoy, f)).join("")).join("");
      $("btnMas").hidden = lista.length <= estado.limite;
    }
    function refrescar() { estado.limite = POR_PAGINA; render(); }

    /* ---------- controles ---------- */
    function pulsar(btn, on) { btn.setAttribute("aria-pressed", on ? "true" : "false"); }
    function alternar(arr, v) { const i = arr.indexOf(v); if (i >= 0) arr.splice(i, 1); else arr.push(v); }
    function marcarPreset(nombre) {
      document.querySelectorAll("#chipsDia [data-preset]").forEach((b) => pulsar(b, b.dataset.preset === nombre));
    }
    function pintarMunicipios() {
      const prov = estado.f.provincia;
      const lista = (estado.meta.municipios || []).filter((m) => !prov || m.provincia === prov);
      $("listaMunicipios").innerHTML = lista.map((m) => `<option value="${esc(m.nombre)}">${esc(m.provincia)} (${m.partidos})</option>`).join("");
    }
    function reset() {
      estado.f = filtrosPorDefecto();
      ["desde", "hasta", "horaDesde", "horaHasta", "municipio", "q", "arbitro"].forEach((id) => { $(id).value = ""; });
      $("provincia").value = ""; $("radio").value = "20";
      document.querySelectorAll("#filtros .chip").forEach((b) => pulsar(b, b.dataset.preset === "todo"));
      $("msgCerca").hidden = true;
      pintarMunicipios();
      refrescar();
    }
    function cerca() {
      const btn = $("btnCerca"), msg = $("msgCerca");
      if (estado.f.cerca) { estado.f.cerca = false; pulsar(btn, false); msg.hidden = true; return refrescar(); }
      if (!navigator.geolocation) { msg.hidden = false; msg.textContent = "Tu navegador no permite obtener la ubicación."; return; }
      msg.hidden = false; msg.textContent = "Obteniendo tu ubicación…";
      navigator.geolocation.getCurrentPosition((r) => {
        estado.pos = { lat: r.coords.latitude, lon: r.coords.longitude };
        estado.f.cerca = true; pulsar(btn, true);
        msg.textContent = "En la Comunidad de Madrid la distancia es al pabellón; en el resto de España es hasta el centro del municipio y es aproximada (~). Tu posición no sale de tu dispositivo.";
        refrescar();
      }, () => { msg.textContent = "No se pudo obtener tu ubicación. Revisa los permisos del navegador."; },
      { timeout: 10000, maximumAge: 300000 });
    }

    function enlazar() {
      const f = () => estado.f;
      $("chipsDia").addEventListener("click", (e) => {
        const b = e.target.closest("[data-preset]"); if (!b) return;
        const [d, h] = rangoPreset(b.dataset.preset, hoyISO());
        f().desde = d; f().hasta = h; $("desde").value = d; $("hasta").value = h;
        marcarPreset(b.dataset.preset); refrescar();
      });
      ["desde", "hasta"].forEach((id) => $(id).addEventListener("input", () => {
        f()[id] = $(id).value; marcarPreset(""); refrescar();
      }));
      $("chipsHora").addEventListener("click", (e) => {
        const b = e.target.closest("[data-franja]"); if (!b) return;
        alternar(f().franjas, b.dataset.franja); pulsar(b, f().franjas.includes(b.dataset.franja)); refrescar();
      });
      ["horaDesde", "horaHasta"].forEach((id) => $(id).addEventListener("input", () => { f()[id] = $(id).value; refrescar(); }));
      $("provincia").addEventListener("change", () => { f().provincia = $("provincia").value; pintarMunicipios(); refrescar(); });
      $("municipio").addEventListener("input", () => { f().municipio = $("municipio").value; refrescar(); });
      $("q").addEventListener("input", () => { f().q = $("q").value; refrescar(); });
      $("arbitro").addEventListener("input", () => { f().arbitro = $("arbitro").value; refrescar(); });
      $("radio").addEventListener("change", () => { f().radio = Number($("radio").value); refrescar(); });
      $("btnCerca").addEventListener("click", cerca);
      $("chipsGenero").addEventListener("click", (e) => {
        const b = e.target.closest("[data-genero]"); if (!b) return;
        alternar(f().generos, b.dataset.genero); pulsar(b, f().generos.includes(b.dataset.genero)); refrescar();
      });
      $("chipsComp").addEventListener("click", (e) => {
        const b = e.target.closest("[data-comp]"); if (!b) return;
        const id = Number(b.dataset.comp);
        alternar(f().comps, id); pulsar(b, f().comps.includes(id)); refrescar();
      });
      $("btnReset").addEventListener("click", reset);
      $("btnVistaLista").addEventListener("click", () => cambiarVista("lista"));
      $("btnVistaMapa").addEventListener("click", () => cambiarVista("mapa"));
      $("btnMas").addEventListener("click", () => { estado.limite += POR_PAGINA; render(); });
    }

    function preparar(partidos, meta) {
      estado.partidos = partidos; estado.meta = meta;
      const usadas = new Set(partidos.map((p) => p.competicion.id));
      $("chipsComp").innerHTML = (meta.competiciones || []).filter((c) => usadas.has(c.id)).map((c) =>
        `<button type="button" class="chip" data-comp="${c.id}" aria-pressed="false">${esc(c.nombre)}</button>`).join("");
      $("provincia").innerHTML = '<option value="">Todas</option>' +
        (meta.provincias || []).map((p) => `<option value="${esc(p)}">${esc(p)}</option>`).join("");
      pintarMunicipios();
      const arbitros = [...new Set(partidos.flatMap((p) => p.arbitros || []))].sort((a, b) => a.localeCompare(b, "es"));
      $("listaArbitros").innerHTML = arbitros.map((a) => `<option value="${esc(a)}"></option>`).join("");
      const act = meta.datos_actualizados || meta.generado;
      $("actualizado").textContent = act
        ? `Datos actualizados el ${new Date(act).toLocaleString("es-ES", { dateStyle: "long", timeStyle: "short" })}`
        : "";
      enlazar();
      if (window.matchMedia && window.matchMedia("(min-width: 700px)").matches) $("filtros").open = true;
      render();
    }

    function limpiarControles() {
      // El navegador puede restaurar valores al recargar; el estado de la página siempre arranca sin filtros.
      ["desde", "hasta", "horaDesde", "horaHasta", "municipio", "q", "arbitro"].forEach((id) => { $(id).value = ""; });
      $("provincia").value = ""; $("radio").value = "20";
    }
    function mostrarError(titulo, e) {
      let detalle = e && e.message ? e.message : String(e);
      if (location.protocol === "file:") detalle += " · Abre la web desde un servidor local, no con doble clic en index.html";
      $("actualizado").textContent = "";
      $("estado").textContent = `${titulo} (${detalle}).`;
      if (window.console) console.error(e);
    }
    async function iniciar() {
      limpiarControles();
      let partidos, meta;
      try {
        const [rp, rm] = await Promise.all([fetch("data/partidos.json"), fetch("data/meta.json")]);
        if (!rp.ok) throw new Error(`data/partidos.json: HTTP ${rp.status}`);
        if (!rm.ok) throw new Error(`data/meta.json: HTTP ${rm.status}`);
        partidos = await rp.json(); meta = await rm.json();
      } catch (e) { return mostrarError("No se han podido cargar los datos", e); }
      try { preparar(partidos, meta); }
      catch (e) { mostrarError("Los datos se han cargado, pero la página ha fallado al mostrarlos", e); }
    }
    document.addEventListener("DOMContentLoaded", iniciar);
    if ("serviceWorker" in navigator && location.protocol !== "file:") {
      window.addEventListener("load", () => navigator.serviceWorker.register("sw.js").catch(() => {}));
    }
  })();
}

"""
Genera datos/red_troncal.js para la vista "Carga entre estaciones" de Demanda.html.

1) Lee del GTFS estatico de TransMilenio las rutas troncales (agencia 1), sus viajes de un dia
   habil y el orden de paradas de cada viaje (stop_times).
2) Cruza cada parada (vagon) del GTFS con la estacion troncal mas cercana de la capa oficial de
   TransMilenio (numero_estacion = el codigo que traen los archivos de entradas y salidas).
   Si la distancia es dudosa, compara tambien el nombre.
3) Arma los tramos fisicos entre estaciones vecinas (un expreso que salta estaciones se reparte
   en los tramos que recorre) y cuenta cuantos buses pasan por cada tramo en cada hora.

Uso (desde la raiz del repo):  py "Geodata Colombia/Bogota/datos/generar_red_troncal.py"
Conviene correrlo cuando TransMilenio cambie rutas o abra estaciones.
"""
import csv
import io
import json
import math
import os
import sys
import unicodedata
from collections import defaultdict
from datetime import date

import requests

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.abspath(os.path.join(AQUI, "..", "..", ".."))
sys.path.insert(0, os.path.join(RAIZ, "api"))
import index as api  # noqa: E402  (usa _ZipRemoto y _gtfs_mas_reciente de la API)

ESTACIONES_TM = ("https://gis.transmilenio.gov.co/arcgis/rest/services/Troncal/consulta_estaciones_troncales/"
                 "MapServer/0/query")
DIST_SEGURA = 250    # m: a esta distancia o menos la parada es de esa estacion
DIST_MAXIMA = 600    # m: mas lejos solo si el nombre coincide


def metros(a, b):
    lat = math.radians((a[1] + b[1]) / 2)
    return math.hypot((a[0] - b[0]) * 111320 * math.cos(lat), (a[1] - b[1]) * 110540)


def palabras(texto):
    t = unicodedata.normalize("NFD", texto or "").encode("ascii", "ignore").decode().lower()
    return {p for p in "".join(c if c.isalnum() else " " for c in t).split() if len(p) > 2}


def estaciones_tm():
    r = requests.get(ESTACIONES_TM, params={"where": "1=1", "outFields": "numero_estacion,nombre_estacion",
                                            "outSR": 4326, "f": "geojson"}, timeout=60)
    est = {}
    for f in r.json()["features"]:
        try:
            num = int(f["properties"]["numero_estacion"])
        except (TypeError, ValueError):
            continue
        lon, lat = f["geometry"]["coordinates"][:2]
        est[num] = {"nombre": f["properties"]["nombre_estacion"].strip(), "c": (lon, lat)}
    return est


def proyectar(p, a, b):
    """Punto del segmento a-b mas cercano a p: (distancia en metros, t entre 0 y 1)."""
    k = math.cos(math.radians(p[1]))
    ax, ay, bx, by, px, py = a[0] * k, a[1], b[0] * k, b[1], p[0] * k, p[1]
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1e-18)))
    return math.hypot(ax + t * dx - px, ay + t * dy - py) * 110540, t


def cortar(puntos, pa, pb):
    """Pedazo del trazado entre el punto mas cercano a pa y, despues de ese, el mas cercano a pb."""
    def cerca(p, desde):
        mejor = None
        for i in range(desde, len(puntos) - 1):
            d, t = proyectar(p, puntos[i], puntos[i + 1])
            if mejor is None or d < mejor[0]:
                mejor = (d, i, t)
        return mejor
    ca = cerca(pa, 0)
    if not ca or ca[0] > 300:
        return None
    cb = cerca(pb, ca[1])
    if not cb or cb[0] > 300:
        return None
    en = lambda i, t: (puntos[i][0] + t * (puntos[i + 1][0] - puntos[i][0]), puntos[i][1] + t * (puntos[i + 1][1] - puntos[i][1]))
    linea = [en(ca[1], ca[2])] + puntos[ca[1] + 1:cb[1] + 1] + [en(cb[1], cb[2])]
    # sin puntos a menos de 8 m del anterior
    limpia = [linea[0]]
    for q in linea[1:]:
        if metros(q, limpia[-1]) >= 8:
            limpia.append(q)
    if len(limpia) < 2:
        return None
    return [[round(x, 5), round(y, 5)] for x, y in limpia]


def trazados_tramos(z, fisicos, ejemplo, est):
    """Trazado por la via de cada tramo, cortado del shape de un viaje que lo recorre."""
    necesarias = {ejemplo[tr] for tr in fisicos if tr in ejemplo}
    print(f"Leyendo shapes ({len(necesarias)} trazados)…")
    puntos, cab = defaultdict(list), None
    for linea in z.lineas("shapes.txt"):
        fila = linea.decode("utf-8-sig", "replace").rstrip("\r").split(",")
        if cab is None:
            cab = {k: i for i, k in enumerate(fila)}
            continue
        sid = fila[cab["shape_id"]]
        if sid in necesarias:
            puntos[sid].append((int(fila[cab["shape_pt_sequence"]]),
                                float(fila[cab["shape_pt_lon"]]), float(fila[cab["shape_pt_lat"]])))
    for sid in puntos:
        puntos[sid] = [(x, y) for _, x, y in sorted(puntos[sid])]
    salida, rectos = {}, 0
    for a, b in fisicos:
        sid = ejemplo.get((a, b))
        linea = cortar(puntos.get(sid, []), est[a]["c"], est[b]["c"]) if sid else None
        largo = sum(metros(p, q) for p, q in zip(linea, linea[1:])) if linea else 0
        # un trazado mucho mas largo que la linea recta es un corte equivocado (vuelta del shape)
        if linea and largo <= 2.5 * metros(est[a]["c"], est[b]["c"]) + 500:
            salida[(a, b)] = linea
        else:
            rectos += 1
    print(f"Trazados por la via: {len(salida)}; en linea recta (sin trazado): {rectos}")
    return salida


def main():
    est = estaciones_tm()
    print(f"{len(est)} estaciones en la capa de TransMilenio")

    archivo = api._gtfs_mas_reciente()
    print("GTFS:", archivo)
    z = api._ZipRemoto(f"{api.GTFS_ALMACEN}/{archivo}")
    tabla = lambda n: csv.DictReader(io.StringIO(z.leer(n)))

    rutas = {r["route_id"]: r.get("route_short_name", "") for r in tabla("routes.txt") if r.get("agency_id") == "1"}
    # servicios de un dia habil: el martes siguiente a la fecha del GTFS
    habiles = set()
    for c in tabla("calendar.txt"):
        if c.get("tuesday") == "1" and c["start_date"] <= archivo[5:13] <= c["end_date"]:
            habiles.add(c["service_id"])
    viajes, forma = {}, {}
    for v in tabla("trips.txt"):
        if v["route_id"] in rutas and v["service_id"] in habiles:
            viajes[v["trip_id"]] = v["route_id"]
            forma[v["trip_id"]] = v.get("shape_id") or ""
    print(f"{len(rutas)} rutas troncales, {len(viajes)} viajes de dia habil")

    # parada GTFS -> estacion
    parada_est, sin_estacion = {}, 0
    for p in tabla("stops.txt"):
        if not p.get("stop_lat"):
            continue
        c = (float(p["stop_lon"]), float(p["stop_lat"]))
        cerca = sorted((metros(c, e["c"]), n) for n, e in est.items())[:3]
        d, n = cerca[0]
        if d > DIST_SEGURA:
            pp = palabras(p["stop_name"])
            por_nombre = [(dd, nn) for dd, nn in cerca if dd <= DIST_MAXIMA and pp & palabras(est[nn]["nombre"])]
            if not por_nombre:
                sin_estacion += 1
                continue
            d, n = por_nombre[0]
        parada_est[p["stop_id"]] = n

    # recorrido de cada viaje: [(estacion, segundos)]
    print("Leyendo stop_times (archivo grande, en flujo)…")
    recorrido = defaultdict(list)
    cab = None
    for linea in z.lineas("stop_times.txt"):
        fila = linea.decode("utf-8-sig", "replace").rstrip("\r").split(",")
        if cab is None:
            cab = {k: i for i, k in enumerate(fila)}
            continue
        t = fila[cab["trip_id"]]
        if t not in viajes:
            continue
        s = parada_est.get(fila[cab["stop_id"]])
        hora = fila[cab["departure_time"]] or fila[cab["arrival_time"]]
        if s is None or not hora:
            continue
        recorrido[t].append((int(fila[cab["stop_sequence"]]), s, api._segundos(hora)))
    print(f"{len(recorrido)} viajes con recorrido")

    # saltos entre estaciones consecutivas de cada viaje
    saltos = defaultdict(lambda: [0] * 24)   # (a, b) -> buses por hora
    ejemplo = {}                              # (a, b) -> shape de un viaje que hace ese salto
    for t, filas in recorrido.items():
        filas.sort()
        seq = []
        for _, s, seg in filas:
            if not seq or seq[-1][0] != s:
                seq.append((s, seg))
        for (a, sa), (b, _) in zip(seq, seq[1:]):
            saltos[(a, b)][(sa // 3600) % 24] += 1
            if forma.get(t):
                ejemplo.setdefault((a, b), forma[t])

    # tramos fisicos: un salto a->b (expreso) se quita si hay otro camino de varias estaciones
    # entre a y b que no sea mucho mas largo; se revisan del mas largo al mas corto
    dist = lambda a, b: metros(est[a]["c"], est[b]["c"])
    fisicos = set(saltos)
    vecinos = defaultdict(set)
    for a, b in fisicos:
        vecinos[a].add(b)

    def camino(a, b, sin_directo=False, tope=None):
        import heapq
        mejor, previo, cola = {a: 0}, {}, [(0, a)]
        while cola:
            d, n = heapq.heappop(cola)
            if n == b:
                break
            if d > mejor[n] or (tope and d > tope):
                continue
            for m in vecinos[n]:
                if sin_directo and n == a and m == b:
                    continue
                nd = d + dist(n, m)
                if nd < mejor.get(m, 1e18):
                    mejor[m], previo[m] = nd, n
                    heapq.heappush(cola, (nd, m))
        if b not in previo or (tope and mejor[b] > tope):
            return None
        ruta = [b]
        while ruta[-1] != a:
            ruta.append(previo[ruta[-1]])
        return list(zip(ruta[::-1], ruta[::-1][1:]))

    for a, b in sorted(fisicos, key=lambda t: -dist(*t)):
        if camino(a, b, sin_directo=True, tope=1.5 * dist(a, b) + 600):
            fisicos.discard((a, b))
            vecinos[a].discard(b)

    buses = defaultdict(lambda: [0] * 24)
    for (a, b), por_hora in saltos.items():
        tramos = [(a, b)] if (a, b) in fisicos else (camino(a, b) or [(a, b)])
        for tr in tramos:
            fisicos.add(tr)
            for h in range(24):
                buses[tr][h] += por_hora[h]

    trazados = trazados_tramos(z, fisicos, ejemplo, est)
    usadas = {s for tr in fisicos for s in tr}
    salida = {
        "generado": date.today().isoformat(),
        "gtfs": archivo,
        "estaciones": {n: [est[n]["nombre"], round(est[n]["c"][0], 6), round(est[n]["c"][1], 6)] for n in sorted(usadas)},
        "tramos": [[a, b, round(dist(a, b)), buses[(a, b)]] + ([trazados[(a, b)]] if (a, b) in trazados else [])
                   for a, b in sorted(fisicos)],
    }
    destino = os.path.join(AQUI, "red_troncal.js")
    with open(destino, "w", encoding="utf-8") as f:
        f.write("// Generado por generar_red_troncal.py: estaciones troncales y tramos fisicos entre estaciones\n"
                "// vecinas, con los buses programados por hora (dia habil).\n"
                "// tramos: [desde, hasta, metros, buses x 24 h, trazado por la via [[lon, lat], ...] (si se encontro)]\n")
        f.write("const RED_TRONCAL = " + json.dumps(salida, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"Paradas sin estacion: {sin_estacion}. {len(usadas)} estaciones y {len(fisicos)} tramos -> {destino}")


if __name__ == "__main__":
    main()

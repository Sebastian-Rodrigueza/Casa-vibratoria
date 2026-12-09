"""
Importar ensayos desde la PC del laboratorio a Supabase (corre en TU PC)
------------------------------------------------------------------------
La PC del laboratorio sigue corriendo api_sensores_LAB.py como siempre
(http://157.253.210.156:5000). Este script le pide los .lvm por esa API,
los reduce a ~200 muestras por segundo y los guarda en la tabla
lecturas_labview de Supabase con el prefijo "tapia_". Despues se ven en
CasaTapia.html y modelo3d.html desde cualquier lugar.

Requisitos: estar en la red de la universidad (o VPN) y tener
DATABASE_URL en .env.local (el mismo que usa la API local).

USO (desde la raiz del repo)
   py backend/importar_desde_lab.py --listar
        Lista los .lvm que hay en la PC del laboratorio.
   py backend/importar_desde_lab.py --probar "archivo.lvm"
        Lo descarga y muestra canales, frecuencia y tamano. NO guarda nada.
   py backend/importar_desde_lab.py --archivo "archivo.lvm"
        Lo importa a Supabase (si ya estaba, lo reemplaza).
   py backend/importar_desde_lab.py --vigilar
        Revisa cada 30 s y, cuando un ensayo nuevo deja de crecer, lo importa.
        La primera vez marca los que ya existen como vistos (con --todos los importa).
"""

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import subir_ensayos_lab as lab  # noqa: E402  (lector, reduccion y prefijo compartidos)

# ------------- CONFIGURACION -------------
# la IP de la PC del laboratorio puede cambiar (antes era 157.253.210.156):
# si deja de responder, revisar con ipconfig alla, o definir LAB_URL
URL_LAB = os.environ.get("LAB_URL", "http://157.253.206.167:5000")
PATRON = "Mesa_Soil"          # texto que debe contener el nombre; los de la casa de tapia son "Mesa_Soil"
INTERVALO = 30                # segundos entre revisiones en --vigilar
# ------------------------------------------

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
REGISTRO = os.path.join(AQUI, "importados_lab.json")
log = lab.log


def cargar_env_local():
    ruta = os.path.join(RAIZ, ".env.local")
    if not os.path.exists(ruta):
        return
    for linea in open(ruta, encoding="utf-8-sig"):
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


def pedir(ruta, timeout=30):
    with urllib.request.urlopen(URL_LAB + ruta, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def listar():
    try:
        lista = pedir("/api/sensores/archivos", timeout=10)["archivos"]
    except OSError as e:
        sys.exit(f"La PC del laboratorio no responde en {URL_LAB} ({e}).\n"
                 "Revisa que api_sensores_LAB.py este corriendo alla y que estes en la red de la universidad.")
    return [a for a in lista if PATRON.lower() in a["nombre"].lower()]


def descargar(nombre):
    log(f"Descargando {nombre} del laboratorio...")
    q = urllib.parse.urlencode({"archivo": nombre, "limite": 0})
    data = pedir("/api/sensores/completo?" + q, timeout=300)
    if "error" in data:
        raise RuntimeError(data["error"])
    columnas = data["columnas"]
    if not columnas or columnas[0] != "X_Value":
        raise RuntimeError("la primera columna no es X_Value")
    filas = data["filas"]

    def num(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    # el lector de alla deja como texto los encabezados de cada segmento: se saltan
    def fuente():
        return lab.continuo((num(f[0]) if f else None, [num(v) for v in f[1:]]) for f in filas)

    return columnas, fuente, len(filas)


MAX_FILAS_TRAMO = 60000  # para que el tramo guardado se pueda cargar entero en la pagina


def importar_tramo(nombre, x0, x1, margen=2.0):
    """
    Guarda solo el tramo [x0 - margen, x1 + margen] (segundos del X_Value del
    .lvm) como "tapia_<nombre>_t<x0>-<x1>.lvm". Si el tramo es largo, se baja
    la frecuencia para no pasar de MAX_FILAS_TRAMO filas.
    """
    columnas, fuente, _ = descargar(nombre)
    a, b = x0 - margen, x1 + margen

    def tramo():
        return (p for p in fuente() if a <= p[0] <= b)

    fs = lab.frecuencia(tramo) or lab.HZ_OBJETIVO
    hz = min(lab.HZ_OBJETIVO, fs, MAX_FILAS_TRAMO / max(1.0, b - a))
    cols, filas, fs, paso = lab.preparar_fuente(columnas, tramo, hz)
    base = nombre[:-4] if nombre.lower().endswith(".lvm") else nombre
    destino = lab.nombre_en_base(f"{base}_t{x0:.0f}-{x1:.0f}.lvm")
    log(f"Tramo {x0:.1f}-{x1:.1f} s de {nombre}: {len(filas)} filas a ~{fs / paso:.0f} Hz -> {destino}")
    guardar(destino, cols, filas)
    return destino, len(filas), fs / paso


def preparar(nombre):
    columnas, fuente, n_crudas = descargar(nombre)
    cols, filas, fs, paso = lab.preparar_fuente(columnas, fuente)
    return cols, filas, fs, paso, n_crudas


def guardar(archivo, cols, filas):
    import psycopg2
    import psycopg2.extras
    cargar_env_local()
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Falta DATABASE_URL (en .env.local).")
    idx = cols.index("X_Value")
    registros = [(archivo, f[idx], json.dumps(dict(zip(cols, f)), allow_nan=False)) for f in filas]
    conn = psycopg2.connect(url)
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM lecturas_labview WHERE archivo = %s", (archivo,))
        psycopg2.extras.execute_values(
            cur, "INSERT INTO lecturas_labview (archivo, x_value, datos) VALUES %s", registros, page_size=1000)
        conn.commit()  # todo o nada: si algo falla no queda el ensayo a medias
        cur.close()
    finally:
        conn.close()


def importar(nombre):
    cols, filas, fs, paso, n = preparar(nombre)
    archivo = lab.nombre_en_base(nombre)
    log(f"{n} filas leidas a {fs or 0:.0f} Hz -> {len(filas)} filas ({len(cols) - 1} canales). Guardando como {archivo}...")
    guardar(archivo, cols, filas)
    log(f"Listo: {archivo}")
    return archivo, len(filas)


def probar(nombre):
    cols, filas, fs, paso, n = preparar(nombre)
    tam = len(json.dumps({"c": cols, "f": filas}, allow_nan=False))
    dur = (filas[-1][0] - filas[0][0]) if len(filas) > 1 else 0
    print(f"Archivo:            {nombre}")
    print(f"Nombre en la base:  {lab.nombre_en_base(nombre)}")
    print(f"Filas en el .lvm:   {n}")
    print(f"Frecuencia leida:   {fs:.1f} Hz" if fs else "Frecuencia leida:   (no se pudo calcular)")
    print(f"Se promedia cada:   {paso} filas  -> ~{(fs / paso if fs else 0):.0f} Hz")
    print(f"Duracion:           {dur:.1f} s")
    print(f"Filas a guardar:    {len(filas)}")
    print(f"Canales ({len(cols) - 1}):       {', '.join(cols[1:])}")
    print(f"Tamano aprox.:      {tam / 1e6:.1f} MB")


def cargar_registro():
    if os.path.exists(REGISTRO):
        with open(REGISTRO, encoding="utf-8") as f:
            return json.load(f)
    return None


def guardar_registro(reg):
    with open(REGISTRO + ".tmp", "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=1, ensure_ascii=False)
    os.replace(REGISTRO + ".tmp", REGISTRO)


def vigilar(todos):
    reg = cargar_registro()
    if reg is None:
        reg = {}
        if not todos:
            for a in listar():
                reg[a["nombre"]] = {"modificado": a["modificado"], "tamano": a["tamano_bytes"], "estado": "existente"}
            log(f"Primera vez: {len(reg)} ensayos existentes marcados como vistos (no se importan)")
        guardar_registro(reg)
    log(f"Vigilando {URL_LAB} cada {INTERVALO} s. Ctrl+C para salir.")
    vistos = {}  # nombre -> (modificado, tamano) de la revision anterior
    while True:
        try:
            lista = pedir("/api/sensores/archivos", timeout=10)["archivos"]
        except OSError as e:
            log(f"El laboratorio no responde ({e}); se reintenta.")
            time.sleep(INTERVALO)
            continue
        for a in lista:
            nombre = a["nombre"]
            if PATRON.lower() not in nombre.lower():
                continue
            h = (a["modificado"], a["tamano_bytes"])
            previo = reg.get(nombre)
            if previo and (previo["modificado"], previo["tamano"]) == h:
                continue
            # se espera una revision completa sin cambios: el ensayo termino
            if vistos.get(nombre) != h:
                vistos[nombre] = h
                continue
            try:
                archivo, n = importar(nombre)
                reg[nombre] = {"modificado": h[0], "tamano": h[1], "estado": "importado",
                               "como": archivo, "filas": n, "fecha": datetime.now().isoformat(timespec="seconds")}
            except Exception as e:
                log(f"ERROR con {nombre}: {e}")
                reg[nombre] = {"modificado": h[0], "tamano": h[1], "estado": "error", "error": str(e)[:300]}
            guardar_registro(reg)
        time.sleep(INTERVALO)


def main():
    ap = argparse.ArgumentParser(description="Importa ensayos de la PC del laboratorio a Supabase")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--probar", metavar="LVM")
    ap.add_argument("--archivo", metavar="LVM")
    ap.add_argument("--vigilar", action="store_true")
    ap.add_argument("--todos", action="store_true", help="con --vigilar, importar tambien los que ya existen")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if a.listar:
        for x in listar():
            print(f"{x['modificado'][:19]}  {x['tamano_bytes'] / 1e6:8.1f} MB  {x['nombre']}")
    elif a.probar:
        probar(a.probar)
    elif a.archivo:
        importar(a.archivo)
    elif a.vigilar:
        try:
            vigilar(a.todos)
        except KeyboardInterrupt:
            log("Detenido.")
    else:
        ap.print_help()


if __name__ == "__main__":
    main()

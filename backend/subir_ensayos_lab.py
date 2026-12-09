"""
Subida de ensayos LabVIEW a la nube (PC del laboratorio)
--------------------------------------------------------
Vigila la carpeta donde LabVIEW guarda los .lvm. Cuando un archivo deja
de cambiar (el ensayo termino), lo lee, lo reduce a HZ_OBJETIVO
muestras por segundo y lo manda a la API del sitio
(/api/labview/subir), que lo guarda en Supabase. Despues se ve en
CasaTapia.html y modelo3d.html, desde cualquier lugar.

Solo usa librerias que ya vienen con Python (no hay que instalar nada).

ANTES DE USARLO
1. Copiar este archivo a la PC del laboratorio (por ejemplo a D:\\instru).
2. Crear al lado un archivo de texto clave_subida.txt con la clave de
   subida (la misma que LAB_SUBIDA_CLAVE en Vercel). Ese archivo NO se
   comparte ni se sube a GitHub.
3. Revisar la CONFIGURACION de abajo (carpeta, patron de nombres, prefijo).

COMO SE USA (PowerShell en esa carpeta)
   py subir_ensayos_lab.py --probar archivo.lvm
        Lee el archivo y muestra columnas, frecuencia y tamano, SIN enviar nada.
   py subir_ensayos_lab.py --archivo archivo.lvm
        Sube ese archivo ahora (si ya estaba subido, lo reemplaza).
   py subir_ensayos_lab.py
        Se queda vigilando la carpeta y sube cada ensayo nuevo al terminar.
        La primera vez marca los .lvm que ya existen como "vistos" para no
        subir los viejos; con --todos tambien sube los que ya estaban.
"""

import argparse
import glob
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

# ------------- CONFIGURACION -------------
CARPETA_DATOS = r"C:\Users\Instrumentacion\Documents\LabVIEW Data"
PATRON = "*.lvm"              # ej: "*tapia*.lvm" para subir solo los de la casa de tapia
PREFIJO = "tapia_"            # se antepone al nombre en la base (asi cada pagina lista los suyos)
URL_SUBIDA = "https://sinergialab.vercel.app/api/labview/subir"
HZ_OBJETIVO = 200             # muestras por segundo que se guardan en la nube
ESPERA_ESTABLE = 30           # segundos sin cambios para dar el ensayo por terminado
INTERVALO = 10                # cada cuanto se revisa la carpeta (segundos)
FILAS_POR_ENVIO = 3000        # filas por peticion (la API acepta hasta 5000)
# ------------------------------------------

AQUI = os.path.dirname(os.path.abspath(__file__))
REGISTRO = os.path.join(AQUI, "subidos_lab.json")
ARCHIVO_CLAVE = os.path.join(AQUI, "clave_subida.txt")


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def leer_clave():
    clave = os.environ.get("LAB_SUBIDA_CLAVE", "").strip()
    if not clave and os.path.exists(ARCHIVO_CLAVE):
        with open(ARCHIVO_CLAVE, encoding="utf-8-sig") as f:
            clave = f.read().strip()
    if not clave:
        sys.exit(f"Falta la clave: crea {ARCHIVO_CLAVE} con la clave de subida.")
    return clave


# ---------------- lectura del .lvm ----------------

def a_numero(texto):
    try:
        v = float(texto.strip().replace(",", "."))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def columnas_lvm(ruta):
    """Nombres de la primera fila de encabezados (la que empieza por X_Value)."""
    with open(ruta, "r", encoding="latin-1") as f:
        for linea in f:
            if linea.startswith("X_Value"):
                return linea.rstrip("\r\n").split("\t")
    return None


def continuo(pares):
    """
    Recibe (x, valores) y devuelve lo mismo con el tiempo continuo: si un
    segmento nuevo del .lvm vuelve a empezar en 0, se le suma un desfase.
    Las filas sin tiempo valido (encabezados de segmento) se saltan.
    """
    x_prev = None
    dt = None
    desfase = 0.0
    for x, vals in pares:
        if x is None:
            continue
        x += desfase
        if x_prev is not None:
            if x <= x_prev:
                paso = dt if dt else 0.001
                desfase += x_prev - x + paso
                x = x_prev + paso
            elif dt is None:
                dt = x - x_prev
        x_prev = x
        yield x, vals


def filas_lvm(ruta):
    """
    Recorre las filas de datos del .lvm y devuelve (x, valores) por fila.
    Salta los encabezados de cada segmento (un .lvm puede tener varios);
    las columnas de texto (Comment) y los valores raros quedan en None.
    """
    def crudas():
        dentro = False
        with open(ruta, "r", encoding="latin-1") as f:
            for linea in f:
                if linea.startswith("X_Value"):
                    dentro = True
                    continue
                if not dentro:
                    continue
                partes = linea.rstrip("\r\n").split("\t")
                yield (a_numero(partes[0]) if partes else None), [a_numero(p) for p in partes[1:]]
    return continuo(crudas())


def frecuencia(fuente, muestras=2000):
    """fuente: funcion que devuelve un iterable nuevo de (x, valores)."""
    xs = []
    for x, _ in fuente():
        xs.append(x)
        if len(xs) >= muestras:
            break
    difs = [b - a for a, b in zip(xs, xs[1:]) if b > a]
    if not difs:
        return None
    return 1.0 / statistics.median(difs)


def compacto(v):
    return None if v is None else float(f"{v:.6g}")


def reducir(fuente, columnas, paso):
    """
    Promedia bloques de 'paso' filas (filtro simple contra el aliasing).
    Devuelve las columnas numericas que se envian y las filas reducidas.
    """
    nombres = columnas[1:]
    # se descartan las columnas de texto (Comment) y las repetidas
    usar = []
    vistos = {"X_Value"}
    for i, n in enumerate(nombres):
        n = n.strip()
        if not n or n.lower() == "comment" or n in vistos:
            continue
        vistos.add(n)
        usar.append((i, n))
    salida_cols = ["X_Value"] + [n for _, n in usar]

    filas = []
    suma = [0.0] * len(usar)
    cuenta = [0] * len(usar)
    x0 = None
    k = 0
    for x, vals in fuente():
        if k == 0:
            x0 = x
        for j, (i, _) in enumerate(usar):
            v = vals[i] if i < len(vals) else None
            if v is not None:
                suma[j] += v
                cuenta[j] += 1
        k += 1
        if k == paso:
            filas.append([compacto(x0)] + [compacto(s / c) if c else None for s, c in zip(suma, cuenta)])
            suma = [0.0] * len(usar)
            cuenta = [0] * len(usar)
            k = 0
    if k:
        filas.append([compacto(x0)] + [compacto(s / c) if c else None for s, c in zip(suma, cuenta)])
    return salida_cols, filas


def preparar_fuente(columnas, fuente, hz=None):
    """columnas: encabezado con X_Value primero; fuente: funcion -> iterable de (x, valores)."""
    hz = hz or HZ_OBJETIVO
    fs = frecuencia(fuente)
    paso = max(1, round(fs / hz)) if fs else 1
    cols, filas = reducir(fuente, columnas, paso)
    if not filas:
        raise ValueError("no tiene filas de datos")
    return cols, filas, fs, paso


def preparar(ruta):
    columnas = columnas_lvm(ruta)
    if not columnas:
        raise ValueError("no tiene la fila de encabezados X_Value")
    return preparar_fuente(columnas, lambda: filas_lvm(ruta))


def nombre_en_base(ruta):
    nombre = os.path.basename(ruta)
    return nombre if nombre.startswith(PREFIJO) else PREFIJO + nombre


# ---------------- envio ----------------

def enviar(cuerpo, clave, intentos=4):
    datos = json.dumps(cuerpo, allow_nan=False).encode("utf-8")
    pedido = urllib.request.Request(
        URL_SUBIDA, data=datos, method="POST",
        headers={"Content-Type": "application/json", "X-Clave-Lab": clave},
    )
    for intento in range(1, intentos + 1):
        try:
            with urllib.request.urlopen(pedido, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detalle = e.read().decode("utf-8", "replace")[:300]
            if e.code in (400, 401, 503):
                raise RuntimeError(f"la API rechazo la subida ({e.code}): {detalle}")
            error = f"HTTP {e.code}: {detalle}"
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            error = str(e)
        if intento < intentos:
            espera = 5 * intento
            log(f"  fallo ({error}); reintento en {espera} s")
            time.sleep(espera)
    raise RuntimeError(f"no se pudo enviar despues de {intentos} intentos: {error}")


def subir(ruta, clave):
    cols, filas, _, _ = preparar(ruta)
    archivo = nombre_en_base(ruta)
    partes = math.ceil(len(filas) / FILAS_POR_ENVIO)
    log(f"Subiendo {os.path.basename(ruta)} como {archivo}: {len(filas)} filas, "
        f"{len(cols) - 1} canales, {partes} partes")
    for p in range(partes):
        trozo = filas[p * FILAS_POR_ENVIO:(p + 1) * FILAS_POR_ENVIO]
        enviar({"archivo": archivo, "columnas": cols, "filas": trozo, "parte": p}, clave)
        log(f"  parte {p + 1}/{partes} ok")
    log(f"Listo: {archivo}")
    return len(filas)


def probar(ruta):
    cols, filas, fs, paso = preparar(ruta)
    tam = len(json.dumps({"columnas": cols, "filas": filas}, allow_nan=False))
    dur = (filas[-1][0] - filas[0][0]) if len(filas) > 1 else 0
    print(f"Archivo:            {os.path.basename(ruta)}")
    print(f"Nombre en la base:  {nombre_en_base(ruta)}")
    print(f"Frecuencia leida:   {fs:.1f} Hz" if fs else "Frecuencia leida:   (no se pudo calcular)")
    print(f"Se promedia cada:   {paso} filas  -> ~{(fs / paso if fs else 0):.0f} Hz")
    print(f"Duracion:           {dur:.1f} s")
    print(f"Filas a subir:      {len(filas)}")
    print(f"Canales ({len(cols) - 1}):       {', '.join(cols[1:])}")
    print(f"Tamano aprox.:      {tam / 1e6:.1f} MB de JSON")


# ---------------- vigilancia de la carpeta ----------------

def cargar_registro():
    if os.path.exists(REGISTRO):
        with open(REGISTRO, encoding="utf-8") as f:
            return json.load(f)
    return None


def guardar_registro(reg):
    tmp = REGISTRO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=1, ensure_ascii=False)
    os.replace(tmp, REGISTRO)


def huella(ruta):
    st = os.stat(ruta)
    return {"mtime": st.st_mtime, "tamano": st.st_size}


def vigilar(clave, incluir_existentes):
    reg = cargar_registro()
    if reg is None:
        reg = {}
        if not incluir_existentes:
            for ruta in glob.glob(os.path.join(CARPETA_DATOS, PATRON)):
                reg[os.path.basename(ruta)] = dict(huella(ruta), estado="existente")
            log(f"Primera vez: {len(reg)} archivos existentes marcados como vistos (no se suben)")
        guardar_registro(reg)
    log(f"Vigilando {CARPETA_DATOS} ({PATRON}) cada {INTERVALO} s. Ctrl+C para salir.")
    while True:
        for ruta in sorted(glob.glob(os.path.join(CARPETA_DATOS, PATRON)), key=os.path.getmtime):
            nombre = os.path.basename(ruta)
            try:
                h = huella(ruta)
            except OSError:
                continue
            previo = reg.get(nombre)
            if previo and previo["mtime"] == h["mtime"] and previo["tamano"] == h["tamano"]:
                continue
            if time.time() - h["mtime"] < ESPERA_ESTABLE:
                continue  # el ensayo sigue escribiendose
            try:
                n = subir(ruta, clave)
                reg[nombre] = dict(h, estado="subido", filas=n, fecha=datetime.now().isoformat(timespec="seconds"))
            except Exception as e:
                log(f"ERROR con {nombre}: {e}")
                # se guarda la huella para no reintentar en bucle; si el archivo
                # cambia o se corre con --archivo, se vuelve a intentar
                reg[nombre] = dict(h, estado="error", error=str(e)[:300])
            guardar_registro(reg)
        time.sleep(INTERVALO)


def resolver(nombre):
    if os.path.isfile(nombre):
        return nombre
    ruta = os.path.join(CARPETA_DATOS, os.path.basename(nombre))
    if os.path.isfile(ruta):
        return ruta
    sys.exit(f"No se encontro {nombre} (ni en {CARPETA_DATOS})")


def main():
    ap = argparse.ArgumentParser(description="Sube ensayos .lvm a la nube")
    ap.add_argument("--probar", metavar="LVM", help="leer y resumir un archivo sin enviar nada")
    ap.add_argument("--archivo", metavar="LVM", help="subir un archivo ahora")
    ap.add_argument("--todos", action="store_true", help="al vigilar por primera vez, subir tambien los existentes")
    a = ap.parse_args()

    if a.probar:
        probar(resolver(a.probar))
        return
    clave = leer_clave()
    if a.archivo:
        ruta = resolver(a.archivo)
        n = subir(ruta, clave)
        reg = cargar_registro() or {}
        reg[os.path.basename(ruta)] = dict(huella(ruta), estado="subido", filas=n, fecha=datetime.now().isoformat(timespec="seconds"))
        guardar_registro(reg)
        return
    try:
        vigilar(clave, a.todos)
    except KeyboardInterrupt:
        log("Detenido.")


if __name__ == "__main__":
    main()

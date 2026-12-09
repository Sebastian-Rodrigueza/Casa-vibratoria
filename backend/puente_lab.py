"""
Puente laboratorio -> Supabase (corre en un PC de la red de la universidad)
--------------------------------------------------------------------------
Hace dos cosas mientras este abierto:

1. EN VIVO: cada INTERVALO segundos le pide la ultima lectura a la PC del
   laboratorio (api_sensores_LAB.py, sin cambios) y la escribe en la tabla
   vivo_labview. Esa tabla solo guarda los ultimos MINUTOS_VIVO minutos:
   lo viejo se borra solo. CasaTapia.html (local o en Vercel) la lee con
   /api/labview/vivo.

2. GUARDAR: revisa la tabla pedidos_guardado. Cuando alguien usa el boton
   Guardar de la pagina, aqui se trae del .lvm ese tramo completo (~200 Hz)
   y se guarda en lecturas_labview como un ensayo mas.

Si este PC se apaga o se cierra la ventana, la pagina muestra que el
laboratorio no esta transmitiendo.

USO (desde la raiz del repo):
   py backend/puente_lab.py
Necesita DATABASE_URL en .env.local y estar en la red de la universidad.
La IP del laboratorio se cambia en importar_desde_lab.py o con LAB_URL.
"""

import json
import math
import os
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importar_desde_lab as imp  # noqa: E402
import subir_ensayos_lab as lab  # noqa: E402

INTERVALO = 0.5          # segundos entre preguntas al laboratorio
MINUTOS_VIVO = 10        # cuanto se conserva en vivo_labview
REVISAR_PEDIDOS = 2      # segundos entre revisiones de pedidos de guardado

log = lab.log

TABLAS = """
CREATE TABLE IF NOT EXISTS vivo_labview (
    id BIGSERIAL PRIMARY KEY,
    recibido TIMESTAMPTZ NOT NULL DEFAULT now(),
    archivo TEXT NOT NULL,
    x_value DOUBLE PRECISION NOT NULL,
    datos JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS vivo_labview_recibido ON vivo_labview (recibido);
CREATE TABLE IF NOT EXISTS pedidos_guardado (
    id BIGSERIAL PRIMARY KEY,
    creado TIMESTAMPTZ NOT NULL DEFAULT now(),
    archivo TEXT NOT NULL,
    x0 DOUBLE PRECISION NOT NULL,
    x1 DOUBLE PRECISION NOT NULL,
    estado TEXT NOT NULL DEFAULT 'pendiente',
    resultado JSONB,
    actualizado TIMESTAMPTZ
);
"""


def conectar():
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("Falta DATABASE_URL (en .env.local).")
    conn = psycopg2.connect(url)
    conn.autocommit = True
    return conn


def ultima_lectura():
    with urllib.request.urlopen(imp.URL_LAB + "/api/sensores", timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def limpiar(lectura):
    return {k: v for k, v in lectura.items()
            if k.strip().lower() != "comment"
            and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)}


# ---------------- guardar (en un hilo aparte para no frenar el vivo) ----------------

def atender_pedidos():
    conn = None
    while True:
        try:
            if conn is None or conn.closed:
                conn = conectar()
            with conn.cursor() as cur:
                # un pedido que quedo "procesando" por un cierre a medias se reintenta
                cur.execute("""UPDATE pedidos_guardado SET estado = 'pendiente'
                               WHERE estado = 'procesando' AND actualizado < now() - interval '15 minutes'""")
                cur.execute("""UPDATE pedidos_guardado SET estado = 'procesando', actualizado = now()
                               WHERE id = (SELECT id FROM pedidos_guardado WHERE estado = 'pendiente'
                                           ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
                               RETURNING id, archivo, x0, x1""")
                pedido = cur.fetchone()
            if not pedido:
                time.sleep(REVISAR_PEDIDOS)
                continue
            pid, archivo, x0, x1 = pedido
            log(f"Pedido {pid}: guardar {archivo} de {x0:.1f} a {x1:.1f} s")
            time.sleep(3)  # LabVIEW escribe por bloques: que el final quede en el archivo
            try:
                destino, filas, hz = imp.importar_tramo(archivo, x0, x1)
                estado, res = "listo", {"archivo": destino, "filas": filas, "hz": round(hz, 1)}
            except Exception as e:
                log(f"Pedido {pid}: ERROR {e}")
                estado, res = "error", {"error": str(e)[:300]}
            with conn.cursor() as cur:
                cur.execute("UPDATE pedidos_guardado SET estado = %s, resultado = %s, actualizado = now() WHERE id = %s",
                            (estado, json.dumps(res), pid))
            log(f"Pedido {pid}: {estado} {res}")
        except Exception as e:
            log(f"Pedidos: fallo {e}; reintento.")
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass
            conn = None
            time.sleep(5)


# ---------------- en vivo ----------------

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    imp.cargar_env_local()
    conn = conectar()
    with conn.cursor() as cur:
        cur.execute(TABLAS)
    log(f"Puente activo: {imp.URL_LAB} -> Supabase cada {INTERVALO} s (solo archivos con '{imp.PATRON}'). Ctrl+C para salir.")
    threading.Thread(target=atender_pedidos, daemon=True).start()

    ultimo = (None, None)
    limpieza = 0.0
    enviadas = 0
    aviso_otro = None
    while True:
        try:
            if conn is None or conn.closed:
                conn = conectar()
            d = ultima_lectura()
            nombre = d.get("archivo")
            lectura = d.get("ultima_lectura") or {}
            x = lectura.get("X_Value")
            if not nombre or not isinstance(x, (int, float)):
                raise ValueError("respuesta sin archivo o sin X_Value")
            if imp.PATRON.lower() not in nombre.lower():
                if aviso_otro != nombre:
                    log(f"El ensayo actual ({nombre}) no es de la casa de tapia: no se transmite.")
                    aviso_otro = nombre
            elif (nombre, x) != ultimo:
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO vivo_labview (archivo, x_value, datos) VALUES (%s, %s, %s)",
                                (nombre, x, json.dumps(limpiar(lectura))))
                if nombre != ultimo[0]:
                    log(f"Transmitiendo {nombre}")
                ultimo = (nombre, x)
                enviadas += 1
                if enviadas % 200 == 1:
                    log(f"{enviadas} lecturas transmitidas (t = {x:.1f} s)")
            if time.time() - limpieza > 60:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM vivo_labview WHERE recibido < now() - make_interval(mins => %s)",
                                (MINUTOS_VIVO,))
                limpieza = time.time()
        except KeyboardInterrupt:
            raise
        except Exception as e:
            log(f"Fallo: {e}; reintento.")
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass
            conn = None
            time.sleep(3)
            continue
        time.sleep(INTERVALO)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Detenido.")

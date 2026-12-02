"""Guarda ya procesados los ultimos dias de validaciones zonales del SITP.

Cada dia de TransMilenio es un zip de ~130 MB que tarda 10-30 s en bajar (y a veces el sitio
no le responde a Vercel). Este script lo baja desde este PC, lo procesa con el mismo codigo
de la API (api/index.py) y deja dos archivos comprimidos por dia en datos/sitp/:

    AAAA-MM-DD.calor.json.gz    mapa de calor (pasajes por paradero cada 15 min)
    AAAA-MM-DD.indice.json.gz   rutas, buses y paraderos del dia

mas datos/sitp/dias.json con la lista. Las paginas (DemandaSITP, Buses) leen estos archivos
primero y solo llaman a la API si el dia no esta. Borra los dias mas viejos que --dias.

    python precargar_sitp.py              -> ultimos 30 dias
    python precargar_sitp.py --dias 60
    python precargar_sitp.py 2026-11-24   -> solo esos dias (no borra nada)
"""
import gzip
import importlib.util
import json
import sys
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[2]
SALIDA = AQUI / "sitp"


def cargar_api():
    spec = importlib.util.spec_from_file_location("api_sitio", RAIZ / "api" / "index.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def guardar(ruta, datos):
    blob = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp = ruta.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(blob, 9))
    tmp.replace(ruta)


def main():
    args = sys.argv[1:]
    n_dias = 30
    if "--dias" in args:
        k = args.index("--dias")
        n_dias = int(args[k + 1])
        del args[k:k + 2]
    api = cargar_api()
    SALIDA.mkdir(exist_ok=True)

    if args:
        fechas, podar = args, False
    else:
        r = api.app.test_client().get("/api/transmilenio/fechas")
        fechas, podar = (r.get_json() or {}).get("fechas", [])[:n_dias], True
        if not fechas:
            sys.exit("No se pudo leer la lista de dias de TransMilenio")

    for f in fechas:
        destino = [SALIDA / f"{f}.{t}.json.gz" for t in ("calor", "indice")]
        if all(d.exists() for d in destino) and not args:
            continue
        for intento in range(3):
            try:
                t0 = time.time()
                todo = api._procesar_dia_zonal(f)
                for t in ("calor", "indice"):
                    guardar(SALIDA / f"{f}.{t}.json.gz", todo[t])
                print(f"{f}: listo en {time.time() - t0:.0f} s")
                break
            except Exception as e:
                print(f"{f}: fallo ({e!r}); reintento en 30 s" if intento < 2 else f"{f}: se salta ({e!r})")
                time.sleep(30 if intento < 2 else 0)
        time.sleep(3)   # no pedirle todo de golpe a TransMilenio

    if podar:
        quedan = set(fechas)
        for a in SALIDA.glob("*.json.gz"):
            if a.name.split(".")[0] not in quedan:
                a.unlink()
    dias = sorted({a.name.split(".")[0] for a in SALIDA.glob("*.calor.json.gz")
                   if (SALIDA / a.name.replace(".calor.", ".indice.")).exists()}, reverse=True)
    (SALIDA / "dias.json").write_text(json.dumps({"dias": dias, "generado": time.strftime("%Y-%m-%d %H:%M")}), encoding="utf-8")
    print(f"{len(dias)} dias guardados en {SALIDA}")


if __name__ == "__main__":
    main()

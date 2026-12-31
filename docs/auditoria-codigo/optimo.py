"""Elige, por hallazgo, las opciones con mejor equilibrio entre rendimiento, agentes y esfuerzo.

Uso: python docs/auditoria-codigo/optimo.py [opciones.csv]
En las columnas `_pct`, negativo es mejora. Una opcion sin medir nunca compite.
"""

import csv
import sys
from pathlib import Path

CAMBIOS = ["p95_pct", "memoria_pct", "agente_tokens_pct", "agente_tiempo_pct"]
NECESARIAS = [*CAMBIOS, "ruido_pct", "regresiones_extra", "esfuerzo_lineas", "riesgo_1a3"]
EJES = [*CAMBIOS, "esfuerzo_lineas", "riesgo_1a3"]
Fila = dict[str, str]


def valor(fila: Fila, columna: str) -> float:
    return float(fila[columna])


def motivo_de_descarte(fila: Fila) -> str:
    """Devuelve por que la opcion no pasa los filtros, o vacio si pasa."""
    ruido = valor(fila, "ruido_pct")
    p95, memoria, tokens, tiempo = (valor(fila, c) for c in CAMBIOS)
    if valor(fila, "regresiones_extra") > 0:
        return "agrega fallos"
    if p95 > ruido or memoria > ruido:
        return "empeora el rendimiento"
    gana_rendimiento = p95 <= -20 and -p95 > ruido
    gana_agentes = min(tokens, tiempo) <= -25 and max(tokens, tiempo) <= 0
    return "" if gana_rendimiento or gana_agentes else "no llega al minimo"


def domina(a: Fila, b: Fila) -> bool:
    pares = [(valor(a, e), valor(b, e)) for e in EJES]
    return all(x <= y for x, y in pares) and any(x < y for x, y in pares)


def retorno(fila: Fila) -> float:
    """Mejora de tiempo de agente (en %) por PR en 60 dias, por linea de esfuerzo."""
    ahorro = max(-valor(fila, "agente_tiempo_pct"), 0) * valor(fila, "prs_60d")
    return abs(ahorro) / max(valor(fila, "esfuerzo_lineas"), 1)


def main() -> None:
    ruta = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("opciones.csv")
    with open(ruta, newline="", encoding="utf-8") as archivo:
        filas = [f for f in csv.DictReader(archivo) if f["opcion"] != "dejar"]
    medidas = [f for f in filas if all(f[c] for c in NECESARIAS)]
    print(f"{len(medidas)} de {len(filas)} opciones medidas; las demas no compiten.")
    pasan = []
    for fila in medidas:
        if motivo := motivo_de_descarte(fila):
            print(f"descartada  {fila['id']} {fila['opcion']}: {motivo}")
        else:
            pasan.append(fila)
    for fila in sorted(pasan, key=retorno, reverse=True):
        rivales = [r for r in pasan if r["id"] == fila["id"]]
        if any(domina(r, fila) for r in rivales):
            print(f"dominada    {fila['id']} {fila['opcion']}")
            continue
        grupo = "quick win" if valor(fila, "esfuerzo_lineas") <= 400 else "big change"
        print(f"candidata   {fila['id']} {fila['opcion']}: {grupo}, retorno {retorno(fila):.2f}")


if __name__ == "__main__":
    main()

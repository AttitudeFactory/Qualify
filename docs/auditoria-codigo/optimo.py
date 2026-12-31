"""Elige, por hallazgo, las opciones con mejor equilibrio entre rendimiento, agentes y esfuerzo.

Uso: python docs/auditoria-codigo/optimo.py [opciones.csv]
En las columnas `_pct`, negativo es mejora. Una opcion sin medir nunca compite, pero una que
gana en rendimiento no necesita las columnas de agentes.
"""

import csv
import sys
from pathlib import Path

RENDIMIENTO = ["p95_pct", "memoria_pct"]
AGENTES = ["agente_tokens_pct", "agente_tiempo_pct"]
CAMBIOS = [*RENDIMIENTO, *AGENTES]
NECESARIAS = [*RENDIMIENTO, "ruido_pct", "regresiones_extra", "esfuerzo_lineas", "riesgo_1a3"]
EJES = [*CAMBIOS, "esfuerzo_lineas", "riesgo_1a3"]
Fila = dict[str, str]


def valor(fila: Fila, columna: str) -> float:
    return float(fila[columna])


def agentes_medidos(fila: Fila) -> bool:
    return all(fila[c] for c in AGENTES)


def motivo_de_descarte(fila: Fila) -> str:
    """Devuelve por que la opcion no pasa los filtros, o vacio si pasa."""
    ruido = valor(fila, "ruido_pct")
    p95, memoria = (valor(fila, c) for c in RENDIMIENTO)
    if valor(fila, "regresiones_extra") > 0:
        return "agrega fallos"
    if p95 > ruido or memoria > ruido:
        return "empeora el rendimiento"
    if p95 <= -20 and -p95 > ruido:
        return ""
    if not agentes_medidos(fila):
        return "no mejora el rendimiento y falta medir agentes"
    tokens, tiempo = (valor(fila, c) for c in AGENTES)
    gana_agentes = min(tokens, tiempo) <= -25 and max(tokens, tiempo) <= 0
    return "" if gana_agentes else "no llega al minimo"


def domina(a: Fila, b: Fila) -> bool:
    """Compara solo los ejes que ambas midieron; si a una le falta uno que la otra tiene, no."""
    if any(bool(a[e]) != bool(b[e]) for e in EJES):
        return False
    pares = [(valor(a, e), valor(b, e)) for e in EJES if a[e]]
    return all(x <= y for x, y in pares) and any(x < y for x, y in pares)


def retorno(fila: Fila) -> float:
    """Mayor de las dos mejoras (en %) por linea de esfuerzo y por riesgo.

    La de agentes se repite en cada PR del archivo, asi que se multiplica por los PR de 60 dias;
    la de rendimiento no. Por eso el numero solo ordena opciones del mismo tipo (ver `tipo`).
    """
    esfuerzo = max(valor(fila, "esfuerzo_lineas"), 1) * valor(fila, "riesgo_1a3")
    if tipo(fila) == "rendimiento":
        return -valor(fila, "p95_pct") / esfuerzo
    ahorro = -min(valor(fila, c) for c in AGENTES)
    return ahorro * float(fila["prs_60d"] or 1) / esfuerzo


def tipo(fila: Fila) -> str:
    p95 = valor(fila, "p95_pct")
    return "rendimiento" if p95 <= -20 and -p95 > valor(fila, "ruido_pct") else "agentes"


def main() -> None:
    ruta = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("opciones.csv")
    with open(ruta, newline="", encoding="utf-8") as archivo:
        filas = [f for f in csv.DictReader(archivo) if f["opcion"] != "dejar"]
    medidas = [f for f in filas if all(f[c] for c in NECESARIAS)]
    print(f"{len(medidas)} de {len(filas)} opciones medidas; las demas no compiten.")
    pasan = []
    for fila in medidas:
        if motivo := motivo_de_descarte(fila):
            print(f"no pasa     {fila['id']} {fila['opcion']}: {motivo}")
        else:
            pasan.append(fila)
    for fila in sorted(pasan, key=lambda f: (tipo(f), -retorno(f))):
        rivales = [r for r in pasan if r["id"] == fila["id"]]
        if any(domina(r, fila) for r in rivales):
            print(f"dominada    {fila['id']} {fila['opcion']}")
            continue
        grupo = "quick win" if valor(fila, "esfuerzo_lineas") <= 400 else "big change"
        print(
            f"candidata   {fila['id']} {fila['opcion']}: {grupo}, gana en {tipo(fila)}, "
            f"retorno {retorno(fila):.2f}"
        )


if __name__ == "__main__":
    main()

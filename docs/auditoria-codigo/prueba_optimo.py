"""Prueba de optimo.py con datos INVENTADOS: python docs/auditoria-codigo/prueba_optimo.py"""

from optimo import domina, motivo_de_descarte, tipo


def fila(p95: str, tokens: str = "", tiempo: str = "", **otros: str) -> dict[str, str]:
    base = {"memoria_pct": "0", "ruido_pct": "5", "regresiones_extra": "0", "prs_60d": "10"}
    base |= {"esfuerzo_lineas": "100", "riesgo_1a3": "1"}
    return base | {"p95_pct": p95, "agente_tokens_pct": tokens, "agente_tiempo_pct": tiempo} | otros


assert motivo_de_descarte(fila("-30")) == "", "solo rendimiento compite sin agentes"
assert tipo(fila("-30")) == "rendimiento"
assert (
    motivo_de_descarte(fila("-30", ruido_pct="40"))
    == "no mejora el rendimiento y falta medir agentes"
)
assert motivo_de_descarte(fila("0", "-30", "0")) == "" and tipo(fila("0", "-30", "0")) == "agentes"
assert motivo_de_descarte(fila("0", "-30", "4")) == "no llega al minimo", "minutos peores"
assert motivo_de_descarte(fila("0", "-24", "-10")) == "no llega al minimo"
assert motivo_de_descarte(fila("8", "-50", "-50")) == "empeora el rendimiento"
assert motivo_de_descarte(fila("-30", regresiones_extra="1")) == "agrega fallos"
assert domina(fila("-40"), fila("-30")) and not domina(fila("-40"), fila("-30", "-30", "-30"))
print("bien")

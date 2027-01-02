#!/bin/bash
# correr.sh <label> <users.json> <people> <seconds> <flow> <rep>: one measured run. The app must be up.
S=${MEDIR_DIR:?}; D=$(dirname "$0"); L=$S/r/$1-$5-$6; mkdir -p "$S/r"
A=$(cat "$MEDIR_EVENTOS" 2>/dev/null | wc -l)
timeout $(($4+45)) taskset -c 2,3 node "$D/simular.cjs" "$2" "$3" "$4" "$L.acciones.jsonl" "$5" || { echo "FALLO $L"; exit 1; }
tail -n +$((A+1)) "$MEDIR_EVENTOS" > "$L.eventos.jsonl"

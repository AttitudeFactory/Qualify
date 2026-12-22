source $(dirname $0)/env.sh; cd $W
export REFLEX_STATES_WORKDIR=$S/states GRANIAN_WORKERS=1
exec $PY -m reflex run --env prod --single-port --backend-port 8490 --frontend-port 8490

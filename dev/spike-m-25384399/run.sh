source $(dirname $0)/env.sh; cd $W
export PYTHONPATH=$PYTHONPATH:/Users/herwin/dev/Qualify/.venv/lib/python3.12/site-packages
exec uv run --no-project --offline --python 3.12 --with playwright python $S/run.py "$@"

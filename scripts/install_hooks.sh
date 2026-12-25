#!/bin/sh
# Install the pre-commit hook that blocks personal data and secrets.
set -e
cd "$(dirname "$0")/.."
cat > .git/hooks/pre-commit <<'HOOK'
#!/bin/sh
PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
exec "$PY" scripts/scan_private.py --staged
HOOK
chmod +x .git/hooks/pre-commit
echo "pre-commit hook installed"

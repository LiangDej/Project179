#!/usr/bin/env bash
# setup_cowork_venv.sh — run once in Cowork to create a Linux venv
# every run_*.sh then uses .venv-linux automatically
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "🔧 Creating .venv-linux for Cowork (Linux) environment..."
python3 -m venv "$ROOT/.venv-linux"

echo "📦 Installing packages from requirements.txt..."
"$ROOT/.venv-linux/bin/pip" install --upgrade pip -q
"$ROOT/.venv-linux/bin/pip" install -r "$ROOT/requirements.txt" -q

echo ""
echo "✅ .venv-linux ready!"
echo "   Every run_*.sh now uses .venv-linux automatically"
echo "   Try it: cd GarminRawData/tools && bash run_morning.sh"

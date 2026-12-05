#!/usr/bin/env bash
set -euo pipefail
sudo curl -fsSLo /usr/local/bin/kind https://kind.sigs.k8s.io/dl/v0.27.0/kind-linux-amd64
sudo chmod +x /usr/local/bin/kind
pip install -r requirements-dev.txt

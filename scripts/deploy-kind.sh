#!/usr/bin/env bash
# Cria o cluster kind, constrói a imagem e aplica os manifestos.
set -euo pipefail
cd "$(dirname "$0")/.."
CLUSTER=chat
METRICS=https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml

kind get clusters | grep -qx "$CLUSTER" ||
  kind create cluster --name "$CLUSTER" --config k8s/kind-cluster.yaml --image kindest/node:v1.32.2
kubectl config use-context "kind-$CLUSTER"

docker build -t chat:1.0 .
kind load docker-image chat:1.0 --name "$CLUSTER"

# metrics-server (necessário para o HPA); no kind os certificados do kubelet são autoassinados
kubectl apply -f "$METRICS"
kubectl -n kube-system get deploy metrics-server -o yaml | grep -q kubelet-insecure-tls ||
  kubectl -n kube-system patch deploy metrics-server --type=json \
    -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'

kubectl get deploy chat >/dev/null 2>&1 && UPDATE=1 || UPDATE=0
kubectl apply -f k8s/configmap.yaml -f k8s/redis.yaml -f k8s/chat.yaml -f k8s/hpa.yaml
# em uma atualização, reinicia para usar a imagem reconstruída com a mesma tag
[ "$UPDATE" = 0 ] || kubectl rollout restart deploy/chat
kubectl rollout status deploy/redis --timeout=180s
kubectl rollout status deploy/chat --timeout=180s
kubectl get pods,svc,hpa

echo
echo "Aplicação em http://127.0.0.1:8080 (pelo Service)"
echo "Um Pod em cada porta: ./scripts/two-ports.sh  ->  http://127.0.0.1:5001 e :5002, depois ./demo.sh"

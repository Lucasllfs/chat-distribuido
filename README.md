# Chat em tempo real distribuído

Projeto final de Sistemas Distribuídos: Flask, Redis, Docker e Kubernetes. Várias réplicas do Flask compartilham um único Redis; uma mensagem enviada a uma réplica chega, por SSE, aos clientes de todas.

```
Clientes (navegador / curl)
        |
   Service "chat"
     /        \
 Pod chat    Pod chat      (Deployment + HPA)
     \        /
   Service "redis"
        |
    Pod redis
```

## Versões

| Componente | Versão |
|---|---|
| Python | 3.13 |
| Flask | 3.1.3 |
| redis-py | 8.2.0 |
| gunicorn / gevent | 27.0.1 / 26.9.0 |
| Redis (imagem) | 7.4-alpine |
| Docker | 28.0.4 |
| kubectl | 1.35.0 no GitHub Actions; 1.32.2 no Codespaces |
| kind | 0.27.0 |
| Kubernetes (nó do kind) | 1.32.2 |
| metrics-server | 0.7.2 |

## Como executar

### Duas cópias locais (sem Docker)
Requer `redis-server` instalado.
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
./run-local.sh            # http://127.0.0.1:5001 e http://127.0.0.1:5002
./demo.sh                 # em outro terminal
```

### Duas cópias com Docker Compose
```bash
docker compose up --build
./demo.sh
```

### Kubernetes (kind)
Requer Docker, kind e kubectl. A porta 8080 deve estar livre.
```bash
./scripts/deploy-kind.sh
BASE_URL=http://127.0.0.1:8080 BASE_URL2=http://127.0.0.1:8080 ./demo.sh   # pelo Service
./scripts/two-ports.sh            # 5001 -> um Pod, 5002 -> outro Pod
./demo.sh                         # pelas portas 5001 e 5002
kubectl get pods,hpa
kind delete cluster --name chat   # para remover
```

**Por que kind:** roda o cluster dentro do Docker, sem máquina virtual nem custo, é descrito por um arquivo versionado e comporta várias réplicas em um único nó, o que basta para demonstrar estado compartilhado e Pub/Sub.

Há duas formas de chegar ao cluster, e as duas são demonstradas:

- **Pelo Service (porta 8080, NodePort):** é o acesso de verdade, com balanceamento entre os Pods. O balanceamento é por conexão, então duas janelas podem cair no mesmo Pod; o `demo.sh` reabre a segunda conexão SSE até ela cair em outro Pod.
- **Por Pod (portas 5001 e 5002):** `scripts/two-ports.sh` usa `kubectl port-forward` para ligar cada porta a um Pod fixo. Reproduz o exemplo do enunciado (duas cópias em portas distintas, em Pods diferentes) e garante que cada janela fala com uma réplica diferente.

O cabeçalho `X-Instance` mostra qual Pod respondeu.

### GitHub Actions (sem instalar nada)
`.github/workflows/ci.yml` roda a cada push: testes automatizados, demo com Docker Compose e, em um cluster kind, deploy, demo, teste de carga e conferência do HPA.

### GitHub Codespaces (cluster no navegador)
Em **Code → Codespaces → Create codespace on main**. Quando o ambiente estiver pronto:
```bash
./scripts/deploy-kind.sh
./scripts/two-ports.sh
./demo.sh
```
Pela aba **Ports**, abra a 5001 em uma janela e a 5002 em outra (um Pod em cada), ou a 8080 para passar pelo Service. Consome a cota de Codespaces da conta: pare o ambiente depois de usar.

## API

| Rota | Descrição |
|---|---|
| `POST /rooms` `{"name"}` | cria sala (201) |
| `GET /rooms` | lista salas |
| `POST /rooms/{id}/messages` `{"user","text"}` | envia (201; repetição idempotente 200; mesma chave com outro corpo 422) |
| `GET /rooms/{id}/messages?after_seq=N&limit=M` | histórico |
| `DELETE /rooms/{id}/messages/{msg_id}` `{"user"}` | exclui (tombstone; só o autor) |
| `POST /rooms/{id}/heartbeat` `{"user"}` | presença (204) |
| `GET /rooms/{id}/presence` | usuários online |
| `GET /rooms/{id}/events?after_seq=N` | stream SSE |
| `GET /healthz`, `GET /readyz` | liveness e readiness |

## Configuração (variáveis de ambiente)

| Variável | Padrão |
|---|---|
| `REDIS_URL` | `redis://localhost:6379/0` |
| `HISTORY_SIZE` | 100 |
| `IDEMPOTENCY_TTL` | 3600 s |
| `PRESENCE_TIMEOUT` | 30 s |
| `SWEEP_INTERVAL` | 2 s |
| `KEEPALIVE_INTERVAL` | 15 s |

## Decisões de projeto

**Estado.** Tudo fica no Redis: `rooms` (HASH), `room:{id}:seq`, `room:{id}:messages` (HASH seq → JSON), `room:{id}:presence` (ZSET), `room:{id}:idem:{chave}` e o canal `room:{id}:events`. Os Pods do Flask não guardam estado compartilhado.

**Atomicidade.** Envio e exclusão são scripts Lua: verificar idempotência, gerar a sequência, gravar, cortar o histórico e publicar acontecem sem intercalação. Preferimos Lua a `MULTI/EXEC` porque a mensagem depende da sequência gerada na própria operação. Limitação: o Lua não desfaz escritas se o script falhar no meio.

**Sem repetição automática no servidor.** O cliente Redis não reexecuta comandos após falha, pois isso poderia duplicar um envio. Quem repete com segurança é o cliente, com `Idempotency-Key` (escopo por sala).

**Exclusão.** Tombstone: a mensagem mantém a posição, é marcada como apagada e o texto é removido. A identidade é só um nome, sem autenticação, então a regra "só o autor exclui" não é uma proteção de segurança.

**SSE.** `message` leva `id:` igual à sequência. `delete` e `presence` não levam `id:`, para o `Last-Event-ID` nunca andar para trás. Em cada (re)conexão o servidor (1) assina o canal, (2) reenvia as mensagens posteriores ao último id e as exclusões das anteriores, (3) envia a lista de online e (4) segue ao vivo, descartando repetidas. Não há polling.

**Presença.** Heartbeat a cada 10 s grava no ZSET com o relógio do Redis. Cada réplica varre a cada 2 s; localizar, `ZREM` e publicar "offline" estão em um script atômico, então só uma réplica notifica e um heartbeat não se intromete no meio. O aviso chega entre 30 e cerca de 32 s após o último heartbeat.

**Servidor.** gunicorn com worker gevent, um por Pod; a escala vem das réplicas.

## Se o Redis cair

O Redis é um **ponto único de falha** (escolha assumida, sem Sentinel):

- as rotas de dados respondem 503 e os streams SSE são encerrados;
- `/readyz` falha e os Pods saem do Service; `/healthz` continua ok, então não são reiniciados. No cluster, enquanto isso, o Service fica sem destinos e o cliente vê erro de conexão;
- a interface tenta reconectar a cada 2 s;
- não há volume persistente: se o Pod do Redis for recriado, **salas e histórico são perdidos** e é preciso criar as salas de novo.

## Outras limitações

- Pub/Sub não guarda eventos. Se a assinatura de uma réplica cair, o stream é encerrado e o cliente recupera pelo histórico, limitado a `HISTORY_SIZE`.
- Em HTTP/1.1 o navegador limita cerca de 6 conexões por endereço: evite muitas abas na mesma porta.
- O HPA escala por CPU; conexões SSE ociosas quase não consomem CPU.

## Testes

```bash
python -m pytest -q
```
Precisam de um Redis local; usam o banco 15, **que é apagado**.

| Arquivo | Cobre |
|---|---|
| `tests/test_api.py` | API REST, histórico, idempotência, exclusão, presença |
| `tests/test_load.py` | envios e retentativas em paralelo |
| `tests/test_cluster.py` | carga contra a implantação no ar (`CHAT_URL=...`) |
| `tests/test_distributed.py` | duas réplicas gunicorn reais: entrega cruzada, replay, "offline" único, queda da assinatura, carga abaixo e acima do limite do histórico |

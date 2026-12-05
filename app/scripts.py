"""Scripts Lua. O Redis executa cada script inteiro sem intercalar outros comandos.

Chaves usadas:
  rooms                    HASH  id -> metadados (JSON)
  room:{id}:seq            contador de sequência
  room:{id}:messages       HASH  seq -> mensagem (JSON)
  room:{id}:idem:{chave}   resultado de um envio idempotente (com TTL)
  room:{id}:presence       ZSET  usuário -> horário do último heartbeat
  room:{id}:events         canal Pub/Sub
"""

# KEYS: rooms, seq, messages, idem (ou "")
# ARGV: room_id, user, text, created_at, history_size, canal, fingerprint, ttl
SEND_MESSAGE = """
if redis.call('HEXISTS', KEYS[1], ARGV[1]) == 0 then
  return {'no_room'}
end
if KEYS[4] ~= '' then
  local saved = redis.call('GET', KEYS[4])
  if saved then
    local entry = cjson.decode(saved)
    if entry.fingerprint ~= ARGV[7] then
      return {'conflict'}
    end
    -- se a mensagem ainda está no histórico, devolve o estado atual dela
    local current = redis.call('HGET', KEYS[3], entry.seq)
    return {'replayed', current or entry.message}
  end
end
local seq = redis.call('INCR', KEYS[2])
local message = cjson.encode({
  id = seq, seq = seq, room_id = ARGV[1], user = ARGV[2], text = ARGV[3],
  created_at = tonumber(ARGV[4]), deleted = false
})
redis.call('HSET', KEYS[3], seq, message)
-- as sequências são contíguas: remove o que saiu da janela
-- (o laço cobre também uma redução do HISTORY_SIZE)
local expired = seq - tonumber(ARGV[5])
while expired > 0 and redis.call('HDEL', KEYS[3], expired) == 1 do
  expired = expired - 1
end
if KEYS[4] ~= '' then
  redis.call('SET', KEYS[4],
    cjson.encode({fingerprint = ARGV[7], seq = seq, message = message}),
    'EX', ARGV[8])
end
redis.call('PUBLISH', ARGV[6], cjson.encode({type = 'message', data = cjson.decode(message)}))
return {'created', message}
"""

# KEYS: rooms, messages
# ARGV: room_id, msg_id, user, canal
DELETE_MESSAGE = """
if redis.call('HEXISTS', KEYS[1], ARGV[1]) == 0 then
  return {'no_room'}
end
local raw = redis.call('HGET', KEYS[2], ARGV[2])
if not raw then
  return {'no_message'}
end
local message = cjson.decode(raw)
if message.user ~= ARGV[3] then
  return {'forbidden'}
end
if message.deleted then
  return {'already_deleted', raw}
end
message.deleted = true
message.text = ''
local updated = cjson.encode(message)
redis.call('HSET', KEYS[2], ARGV[2], updated)
redis.call('PUBLISH', ARGV[4], cjson.encode({type = 'delete', data = message}))
return {'deleted', updated}
"""

# Os scripts de presença usam o relógio do Redis (TIME), assim diferenças
# de relógio entre os Pods não afetam a expiração.
_NOW = """
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
"""

# KEYS: rooms, presence
# ARGV: room_id, user, canal
HEARTBEAT = _NOW + """
if redis.call('HEXISTS', KEYS[1], ARGV[1]) == 0 then
  return 'no_room'
end
if redis.call('ZADD', KEYS[2], now, ARGV[2]) == 1 then
  redis.call('PUBLISH', ARGV[3],
    cjson.encode({type = 'presence', data = {user = ARGV[2], status = 'online'}}))
end
return 'ok'
"""

# KEYS: presence
# ARGV: timeout
ONLINE_USERS = _NOW + """
return redis.call('ZRANGEBYSCORE', KEYS[1], now - tonumber(ARGV[1]), '+inf')
"""

# Várias réplicas executam esta varredura ao mesmo tempo. Como o script é
# atômico, só uma delas encontra e remove cada usuário, e só ela publica.
# KEYS: presence
# ARGV: timeout, canal
EXPIRE_USERS = _NOW + """
local expired = redis.call('ZRANGEBYSCORE', KEYS[1], '-inf', '(' .. (now - tonumber(ARGV[1])))
for _, user in ipairs(expired) do
  if redis.call('ZREM', KEYS[1], user) == 1 then
    redis.call('PUBLISH', ARGV[2],
      cjson.encode({type = 'presence', data = {user = user, status = 'offline'}}))
  end
end
return expired
"""

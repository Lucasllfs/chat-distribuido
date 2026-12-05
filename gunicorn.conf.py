import os

bind = f"0.0.0.0:{os.getenv('PORT', '5000')}"
# gevent: cada stream SSE fica aberto sem ocupar uma thread do sistema
worker_class = "gevent"
workers = 1  # a escala é feita por réplicas (Pods)
worker_connections = 1000
graceful_timeout = 10
accesslog = "-"
wsgi_app = "app.main:create_app()"

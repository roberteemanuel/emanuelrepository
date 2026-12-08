# NexusDesk — Acesso Remoto Multiplataforma

Aplicação de acesso remoto estilo AnyDesk em **Python + PySide6 (Qt 6)**, com criptografia ponta a ponta (**AES-256-GCM**), captura de tela (`mss`), controle de mouse/teclado (`pynput`), transferência de arquivos e **Servidor Relay WebSocket (`wss://`)** para conectar PCs fora da sua rede local por ID de 9 dígitos.

## Como subir seu Servidor Relay gratuitamente (Render.com)

O servidor Relay já está pronto para nuvem (sem dependências externas, com `render.yaml` e `Dockerfile` inclusos):

1. Crie um repositório no seu **GitHub** e envie esta pasta `nexusdesk`.
2. Acesse **[render.com](https://render.com)** (plano Free, sem cartão de crédito), clique em **New + > Blueprint** (ou **Web Service**) e selecione seu repositório.
   - O Render detecta o `render.yaml` automaticamente e sobe `python -m nexusdesk.relay_server`.
3. Copie a URL gerada (ex.: `https://nexusdesk-relay.onrender.com`).
4. No **NexusDesk** (nos dois PCs), cole essa URL no campo **Servidor Relay (Internet)** e clique em **Aplicar Relay**.
   - Para alterar o funcionamento do Relay depois, basta editar `nexusdesk/relay_server.py` no seu GitHub que o Render atualiza automaticamente.

## Instalação do Cliente/Host (Windows, Linux, macOS)

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
python run.py
```

## Testes

```bash
python -m unittest discover -s tests
```

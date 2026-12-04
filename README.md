# Controle de Gastos Mensais — Bot Telegram (Python + MySQL)

Bot pessoal assíncrono em `python-telegram-bot` (v21+) conectado a uma camada de domínio desacoplada (`BudgetService`) e persistência MySQL (`DECIMAL(10,2)`).

---

## 1. Pré-requisitos e Ambiente Virtual

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

---

## 2. Criar o Banco de Dados no MySQL

1. Certifique-se de que o servidor MySQL 8.0+ está em execução.
2. Execute os scripts SQL na ordem abaixo (via MySQL Workbench, MySQL Shell ou CLI):

```sql
SOURCE sql/schema.sql;
SOURCE sql/seed.sql;
```

> Alternativamente, após configurar o `.env`, você pode inicializar tabelas e seeds automaticamente com:
> ```powershell
> python scripts/smoke_test.py --init-db
> ```

---

## 3. Configurar o `.env` (BotFather + `chat_id`)

Copie o arquivo de exemplo:

```powershell
Copy-Item .env.example .env
```

### Como obter o Token (`TELEGRAM_BOT_TOKEN`)
1. Abra o Telegram e converse com **@BotFather**.
2. Envie `/newbot`, escolha um nome e um username terminado em `bot`.
3. Copie o token gerado e cole em `TELEGRAM_BOT_TOKEN` no `.env`.

### Como descobrir seu `chat_id` (`ALLOWED_CHAT_IDS`)
1. No Telegram, envie `/start` para o **@userinfobot** (ou **@RawDataBot**) e copie o número do seu `Id`.
2. Ou envie uma mensagem para o seu próprio bot e acesse no navegador:
   `https://api.telegram.org/bot<SEU_TOKEN>/getUpdates`
   Procure por `"chat":{"id":123456789,...}`.
3. Adicione o(s) ID(s) separados por vírgula em `ALLOWED_CHAT_IDS` no `.env`:

```env
DB_HOST=localhost
DB_PORT=3306
DB_USER=root
DB_PASSWORD=sua_senha_mysql
DB_NAME=expense_control
DB_CHARSET=utf8mb4

APP_ENV=development
APP_TIMEZONE=America/Sao_Paulo

TELEGRAM_BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrSTUvwxYZ
ALLOWED_CHAT_IDS=123456789
```

> Apenas os `chat_id` listados em `ALLOWED_CHAT_IDS` recebem resposta; qualquer outro usuário é ignorado silenciosamente com registro em log.

---

## 4. Rodar os Testes Automatizados

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Para validar o fluxo completo contra o MySQL real:

```powershell
.\.venv\Scripts\python.exe scripts/smoke_test.py
```

---

## 5. Executar o Bot

```powershell
.\.venv\Scripts\python.exe -m src.main
```

### Principais Comandos no Telegram

- **Atalho por texto livre:** `gasolina 45,50` ou `merenda 18 lanche`
- `/gasto <topico> <valor> [observacao]` — Registra um gasto
- `/resumo [YYYY-MM]` — Resumo do mês atual ou informado
- `/topicos` — Lista tópicos ativos, planejado, gasto e saldo
- `/extrato [topico]` — Lista os últimos 15 lançamentos do mês atual (com ID)
- `/apagar <id>` — Exclui um lançamento específico pelo ID
- `/desfazer` — Estorna o último lançamento do mês atual
- `/comparar <mes1> <mes2>` — Compara planejado vs. gasto real entre dois meses
- `/salario <valor>` e `/limite <valor>` — Ajusta salário e limite mensal
- `/topico_novo`, `/topico_editar`, `/topico_renomear`, `/topico_desativar` — Gerencia tópicos
- `/editar` — Menu interativo com botões inline

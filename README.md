# API Posso Comer — interpretação de alimentos (GPT-4o-mini)

Serviço Flask **isolado** e exclusivo do módulo "Posso Comer?" do novo_cardapio.
Único lugar com a chave do modelo de visão (isola custo e permite trocar provedor
sem tocar no app). Plano completo: `/home/plena/novo_cardapio/docs/posso_comer.md`.

## Rodar

```bash
cd /home/plena/api_posso_comer
~/.venv/bin/python app.py        # porta 5010, bind 127.0.0.1 (só o app local chama)
```

**Modo FAKE:** sem `OPENAI_API_KEY` no `.env` (ou `FAKE=1`) o serviço responde
valores determinísticos e loga `[FAKE]` — permite desenvolver/testar sem custo.

## Endpoints

| Método | Rota | Body | Resposta |
|---|---|---|---|
| GET | `/health` | — | `{status, modo: fake\|real, modelo, chave_configurada}` |
| POST | `/interpretar` | `{texto}` **ou** `{imagem_base64, mime}` | `{nome_sugerido, descricao, modo}` |
| POST | `/estimar` | `{descricao, porcao_g?}` | `{kcal_100g, sodio_mg_100g, kcal_porcao, sodio_mg_porcao, porcao_g, estimado: true}` |

Erros: `400` payload inválido · `502` LLM indisponível/resposta inesperada.

## Testes (modo fake)

```bash
curl -s http://127.0.0.1:5010/health
curl -s -X POST http://127.0.0.1:5010/interpretar -H 'Content-Type: application/json' \
  -d '{"texto": "posso comer bolo de chocolate?"}'
curl -s -X POST http://127.0.0.1:5010/estimar -H 'Content-Type: application/json' \
  -d '{"descricao": "Bolo de chocolate com cobertura", "porcao_g": 100}'
```

## Config (`.env`)

- `OPENAI_API_KEY` — **pendente: Bruno colocar a chave** (sem ela = modo fake)
- `MODELO` (gpt-4o-mini), `FAKE` (0/1), `PORTA` (5010), `TIMEOUT_S` (30)

## Para ativar o modo real

1. Editar `.env`: `OPENAI_API_KEY=sk-...` e `FAKE=0`
2. Reiniciar: `kill <pid>` e rodar de novo (ou systemd/gunicorn depois)
3. Conferir `/health` → `"modo": "real"`

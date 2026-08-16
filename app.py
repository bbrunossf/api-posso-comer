"""
API Posso Comer — interpretação de alimentos (LLM com visão, GPT-4o-mini).

Serviço separado e EXCLUSIVO do módulo "Posso Comer?" do novo_cardapio
(plano: /home/plena/novo_cardapio/docs/posso_comer.md). Isola o custo do
modelo de visão e permite trocar provedor sem tocar no app.

Endpoints:
    GET  /health       — status (modo real/fake)
    POST /interpretar  — {texto?} | {imagem_base64, mime}
                         -> {nome_sugerido, descricao, modo}  (guia a busca no banco)
    POST /estimar      — {descricao, porcao_g?}
                         -> {kcal_100g, sodio_mg_100g, kcal_porcao, sodio_mg_porcao, estimado}

Config (.env):
    OPENAI_API_KEY=sk-...   (chave OpenAI; pendente: Bruno preencher)
    MODELO=gpt-4o-mini
    FAKE=1                  (sem chave -> respostas determinísticas fixas p/ testes)
    PORTA=5010
    TIMEOUT_S=30

Executar:  ~/.venv/bin/python app.py   (bind 127.0.0.1, só o app local chama)
"""
import base64
import json
import os

import httpx
from dotenv import load_dotenv
from flask import Flask, jsonify, request

load_dotenv()

app = Flask(__name__)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
MODELO = os.getenv("MODELO", "gpt-4o-mini")
FAKE = os.getenv("FAKE", "0") == "1" or not OPENAI_API_KEY
PORTA = int(os.getenv("PORTA", "5010"))
TIMEOUT_S = int(os.getenv("TIMEOUT_S", "30"))

MIMES = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGEM_B64 = 8 * 1024 * 1024  # ~6MB binário em base64

_PROMPT_INTERPRETAR = (
    "Você identifica alimentos citados pelo usuário (texto) ou mostrados na foto "
    "(imagem). Responda APENAS com um JSON válido, sem texto extra, no formato: "
    '{"nome_sugerido": string com o nome curto do alimento em pt-BR, '
    '"descricao": string com uma descrição objetiva do alimento (para foto, '
    "descreva o que aparece na imagem; para texto, repita o alimento identificado)}."
)

_PROMPT_ESTIMAR = (
    "Estime valores nutricionais de um alimento por 100 g. Responda APENAS com um "
    "JSON válido, sem texto extra, no formato: "
    '{"kcal_100g": numero, "sodio_mg_100g": numero}. Use referências típicas '
    "brasileiras (TACO) quando possível; arredonde para inteiros."
)


# ---------------------------------------------------------------- OpenAI
def _chamar_openai(messages):
    """Chama chat/completions da OpenAI com JSON mode. Retorna o conteúdo (dict)."""
    body = {
        "model": MODELO,
        "messages": messages,
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    resp = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
        json=body,
        timeout=TIMEOUT_S,
    )
    resp.raise_for_status()
    data = resp.json()
    return json.loads(data["choices"][0]["message"]["content"])


def _resposta_llm(prompt, user_content):
    """Monta mensagens e chama OpenAI; em FAKE devolve None (caller decide)."""
    if FAKE:
        print(f"[FAKE] {MODELO} — chamada simulada (sem OPENAI_API_KEY)", flush=True)
        return None
    return _chamar_openai([
        {"role": "system", "content": prompt},
        {"role": "user", "content": user_content},
    ])


def _json_valido(d, chaves):
    return isinstance(d, dict) and all(k in d for k in chaves)


# ---------------------------------------------------------------- endpoints
@app.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "modo": "fake" if FAKE else "real",
        "modelo": MODELO,
        "chave_configurada": bool(OPENAI_API_KEY),
    })


@app.post("/interpretar")
def interpretar():
    data = request.get_json(silent=True) or {}
    texto = (data.get("texto") or "").strip()
    imagem_b64 = data.get("imagem_base64") or ""
    mime = data.get("mime") or ""

    if texto and imagem_b64:
        return jsonify({"erro": "envie apenas texto OU imagem, não ambos"}), 400
    if not texto and not imagem_b64:
        return jsonify({"erro": "informe 'texto' ou 'imagem_base64'"}), 400

    if imagem_b64:
        if mime not in MIMES:
            return jsonify({"erro": f"mime inválido: {mime} (use jpeg/png/webp)"}), 400
        if len(imagem_b64) > MAX_IMAGEM_B64:
            return jsonify({"erro": "imagem muito grande (máx ~6MB)"}), 400
        try:
            base64.b64decode(imagem_b64, validate=True)
        except Exception:
            return jsonify({"erro": "imagem_base64 inválida"}), 400
        user_content = [
            {"type": "text", "text": "Identifique o alimento da foto."},
            {"type": "image_url",
             "image_url": {"url": f"data:{mime};base64,{imagem_b64}"}},
        ]
        modo = "imagem"
    else:
        user_content = [{"type": "text", "text": texto}]
        modo = "texto"

    try:
        d = _resposta_llm(_PROMPT_INTERPRETAR, user_content)
    except httpx.HTTPStatusError as e:
        return jsonify({"erro": f"LLM indisponível (HTTP {e.response.status_code})"}), 502
    except (httpx.HTTPError, json.JSONDecodeError, KeyError) as e:
        return jsonify({"erro": f"LLM indisponível: {e}"}), 502

    if d is None:  # modo FAKE — determinístico para testes
        if modo == "imagem":
            d = {"nome_sugerido": "Alimento da foto", "descricao": "Foto recebida (modo fake)"}
        else:
            nome = texto.lower().replace("posso comer", "").replace("quero comer", "")
            nome = " ".join(nome.replace("?", "").split()).strip() or texto
            d = {"nome_sugerido": nome.capitalize(), "descricao": texto}

    if not _json_valido(d, ("nome_sugerido", "descricao")):
        return jsonify({"erro": "resposta do LLM em formato inesperado"}), 502

    return jsonify({
        "nome_sugerido": str(d["nome_sugerido"]).strip() or "Alimento",
        "descricao": str(d["descricao"]).strip(),
        "modo": modo,
    })


@app.post("/estimar")
def estimar():
    data = request.get_json(silent=True) or {}
    descricao = (data.get("descricao") or "").strip()
    porcao_g = data.get("porcao_g")

    if not descricao:
        return jsonify({"erro": "informe 'descricao' do alimento"}), 400
    if porcao_g is not None:
        try:
            porcao_g = float(porcao_g)
        except (TypeError, ValueError):
            return jsonify({"erro": "'porcao_g' deve ser numérico"}), 400
        if porcao_g <= 0:
            return jsonify({"erro": "'porcao_g' deve ser > 0"}), 400

    user_content = [{"type": "text",
                     "text": f"Estime kcal e sódio por 100 g de: {descricao}"}]

    try:
        d = _resposta_llm(_PROMPT_ESTIMAR, user_content)
    except httpx.HTTPStatusError as e:
        return jsonify({"erro": f"LLM indisponível (HTTP {e.response.status_code})"}), 502
    except (httpx.HTTPError, json.JSONDecodeError, KeyError) as e:
        return jsonify({"erro": f"LLM indisponível: {e}"}), 502

    if d is None:  # modo FAKE
        d = {"kcal_100g": 400, "sodio_mg_100g": 200}

    if not _json_valido(d, ("kcal_100g", "sodio_mg_100g")):
        return jsonify({"erro": "resposta do LLM em formato inesperado"}), 502

    kcal_100g = max(0.0, float(d["kcal_100g"]))
    sodio_100g = max(0.0, float(d["sodio_mg_100g"]))
    porcao = porcao_g or 100.0

    return jsonify({
        "kcal_100g": round(kcal_100g, 1),
        "sodio_mg_100g": round(sodio_100g, 1),
        "kcal_porcao": round(kcal_100g * porcao / 100.0, 1),
        "sodio_mg_porcao": round(sodio_100g * porcao / 100.0, 1),
        "porcao_g": porcao,
        "estimado": True,
    })

@app.post("/embed")
def embed():
    """Embedding de um texto (text-embedding-3-small, 1536 dims) — para busca
    semântica do módulo Posso Comer? (vizinhos no banco vetorial de alimentos)."""
    data = request.get_json(silent=True) or {}
    texto = (data.get("texto") or "").strip()
    if not texto:
        return jsonify({"erro": "informe 'texto'"}), 400

    if FAKE:
        print("[FAKE] /embed — vetor de teste (zeros)", flush=True)
        return jsonify({"embedding": [0.0] * 1536, "dims": 1536, "fake": True})

    try:
        resp = httpx.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
            json={"model": "text-embedding-3-small", "input": texto},
            timeout=TIMEOUT_S,
        )
        resp.raise_for_status()
        emb = resp.json()["data"][0]["embedding"]
    except httpx.HTTPStatusError as e:
        return jsonify({"erro": f"embedding indisponível (HTTP {e.response.status_code})"}), 502
    except (httpx.HTTPError, KeyError, IndexError) as e:
        return jsonify({"erro": f"embedding indisponível: {e}"}), 502

    return jsonify({"embedding": emb, "dims": len(emb)})



if __name__ == "__main__":
    print(f"API Posso Comer — modo {'FAKE' if FAKE else 'REAL'} ({MODELO}) — porta {PORTA}")
    app.run(host="127.0.0.1", port=PORTA, debug=False)

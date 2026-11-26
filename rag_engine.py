from dotenv import load_dotenv
load_dotenv()
import os
import re
from pathlib import Path
from openai import OpenAI

client = OpenAI(
    api_key=os.getenv("LLM_API_KEY"),
    base_url="https://api.groq.com/openai/v1"
)
MODEL_NAME = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")

def charger_base_connaissances(dossier: str = "data") -> list[dict]:
    """Charge et découpe les fichiers métier (.csv, .md, .txt) en blocs."""
    chunks = []
    base_path = Path(dossier)
    if not base_path.exists():
        return chunks

    for fichier in base_path.glob("*.*"):
        if fichier.suffix.lower() in (".csv", ".md", ".txt"):
            contenu = fichier.read_text(encoding="utf-8", errors="replace")
            lignes = [l.strip() for l in contenu.splitlines() if l.strip()]
            for i in range(0, len(lignes), 6):
                bloc = "\n".join(lignes[i:i+6])
                chunks.append({"source": fichier.name, "texte": bloc})
    return chunks

def rechercher_contexte(requete: str, top_k: int = 3) -> str:
    """Retrouve les passages les plus pertinents par chevauchement lexical."""
    chunks = charger_base_connaissances()
    if not chunks:
        return ""

    mots_req = set(re.findall(r"\w{3,}", requete.lower()))
    scores = []
    for c in chunks:
        mots_bloc = set(re.findall(r"\w{3,}", c["texte"].lower()))
        score = len(mots_req & mots_bloc)
        scores.append((score, c))

    scores.sort(key=lambda x: x[0], reverse=True)
    meilleurs = [c for s, c in scores[:top_k] if s > 0]
    if not meilleurs:
        meilleurs = [c for _, c in scores[:2]]

    return "\n\n".join(f"[Source : {m['source']}]\n{m['texte']}" for m in meilleurs)

def generer_brouillon_rag(expediteur: str, sujet: str, corps: str, categorie: str) -> str:
    """Génère un brouillon de réponse basé uniquement sur les documents de ./data."""
    if categorie not in ("COTATION", "LITIGE"):
        return ""

    contexte = rechercher_contexte(f"{sujet} {corps}")
    if not contexte:
        return ""

    prompt = (
        "Tu es l'assistant exploitation d'une PME de transport et logistique.\n"
        "Rédige un brouillon de réponse courtois, concis et professionnel en français pour l'email ci-dessous.\n"
        "RÈGLES STRICTES :\n"
        "1. Base-toi UNIQUEMENT sur les extraits documentaires fournis ci-dessous.\n"
        "2. Si un tarif ou une information n'apparaît pas dans les extraits, indique '[À COMPLÉTER PAR L'EXPLOITATION]'. N'invente JAMAIS un prix.\n"
        "3. Termine le brouillon par une ligne indiquant les sources internes utilisées.\n\n"
        f"--- EXTRAITS DOCUMENTAIRES INTERNES ---\n{contexte}\n\n"
        f"--- EMAIL CLIENT ---\nDe : {expediteur}\nObjet : {sujet}\nMessage :\n{corps[:1500]}"
    )

    resp = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2
    )
    return resp.choices[0].message.content.strip()

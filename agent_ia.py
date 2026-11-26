import io
import os
from typing import Literal, Optional
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from pypdf import PdfReader
from openai import OpenAI

load_dotenv()

MAX_CHARS = 3000
SEUIL_CONFIANCE_MIN = 0.85

client = OpenAI(
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
)
MODELE = os.getenv("LLM_MODEL", "llama-3.3-70b-versatile")

class DecisionTri(BaseModel):
    categorie: Literal["COTATION", "LITIGE", "FACTURE", "SPAM", "A_VERIFIER"]
    destinataire: Literal["devis@", "litiges@", "compta@", "ARCHIVE", "humain@"]
    est_urgent: bool
    score_confiance: float = Field(ge=0.0, le=1.0)
    justification: str

def extraire_debut_pdf(contenu_pdf_bytes: bytes) -> tuple[bool, str]:
    try:
        reader = PdfReader(io.BytesIO(contenu_pdf_bytes))
        if len(reader.pages) == 0:
            return False, "PDF vide"
        texte_page_1 = (reader.pages[0].extract_text() or "").strip()
        if len(texte_page_1) == 0:
            return False, "PDF scanné en image (illisible sans OCR)"
        return True, texte_page_1[:1500]
    except Exception:
        return False, "PDF corrompu ou illisible"

def analyser_mail(
    expediteur: str,
    objet: str,
    corps: str,
    pdf_bytes: Optional[bytes] = None
) -> DecisionTri:

    texte_pdf = ""
    if pdf_bytes:
        est_lisible, resultat_pdf = extraire_debut_pdf(pdf_bytes)
        if not est_lisible:
            return DecisionTri(
                categorie="A_VERIFIER",
                destinataire="humain@",
                est_urgent=False,
                score_confiance=0.0,
                justification=f"Redirection manuelle : {resultat_pdf}."
            )
        texte_pdf = f"\n--- PIÈCE JOINTE (PAGE 1) ---\n{resultat_pdf}"

    contenu_complet = f"Expéditeur: {expediteur}\nObjet: {objet}\nCorps:\n{corps}{texte_pdf}"

    if len(contenu_complet) > MAX_CHARS:
        return DecisionTri(
            categorie="A_VERIFIER",
            destinataire="humain@",
            est_urgent=False,
            score_confiance=0.0,
            justification=f"Texte trop long ({len(contenu_complet)} caractères > {MAX_CHARS})."
        )

    prompt_tri = """
    Tu es l'assistant de tri des mails de TransLog (logistique/transport). Classe le mail :
    - COTATION -> devis@ (demande de prix, tarif transport)
    - LITIGE -> litiges@ (retard, colis abîmé, problème BL ou CMR ; est_urgent=True si client très mécontent)
    - FACTURE -> compta@
    - SPAM -> ARCHIVE
    Si le mail est ambigu ou incomplet, mets un score_confiance inférieur à 0.80.
    """

    completion = client.beta.chat.completions.parse(
        model=MODELE,
        messages=[
            {"role": "system", "content": prompt_tri},
            {"role": "user", "content": contenu_complet}
        ],
        response_format=DecisionTri,
        temperature=0.0
    )
    decision = completion.choices[0].message.parsed

    if decision.score_confiance < SEUIL_CONFIANCE_MIN:
        decision.categorie = "A_VERIFIER"
        decision.destinataire = "humain@"
        decision.justification = f"[Doute IA : {decision.score_confiance}] {decision.justification}"

    return decision


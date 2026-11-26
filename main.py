import base64
from typing import Optional
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from agent_ia import analyser_mail, DecisionTri

app = FastAPI(title="Synerbyte - Agent Tri Mails", version="1.0.0")

class MailEntrant(BaseModel):
    expediteur: str
    objet: str
    corps: str
    pdf_base64: Optional[str] = None

@app.get("/health")
def verifier_sante():
    return {"status": "ok"}

@app.post("/trier-mail", response_model=DecisionTri)
def endpoint_trier_mail(mail: MailEntrant):
    try:
        pdf_bytes = base64.b64decode(mail.pdf_base64) if mail.pdf_base64 else None
        return analyser_mail(
            expediteur=mail.expediteur,
            objet=mail.objet,
            corps=mail.corps,
            pdf_bytes=pdf_bytes
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur serveur : {str(e)}")

# --- TABLEAU DE BORD CLIENT (SHADOW MODE) ---
import csv
import html
from pathlib import Path
from collections import Counter
from fastapi.responses import HTMLResponse

@app.get("/dashboard", response_class=HTMLResponse, tags=["Supervision"])
def afficher_dashboard():
    log_path = Path("logs_tri.csv")
    lignes = []
    if log_path.exists():
        with open(log_path, mode="r", encoding="utf-8", errors="replace") as f:
            reader = list(csv.reader(f, delimiter=";"))
            if len(reader) > 1:
                lignes = [r for r in reader[1:] if len(r) >= 7]

    total = len(lignes)
    categories = Counter()
    a_verifier = 0
    scores = []

    for row in lignes:
        cat = row[3].strip()
        categories[cat] += 1
        if cat == "A_VERIFIER":
            a_verifier += 1
        try:
            scores.append(float(row[6]))
        except (IndexError, ValueError):
            pass

    confiance_moy = round((sum(scores) / len(scores)) * 100, 1) if scores else 0.0
    taux_auto = round(((total - a_verifier) / total) * 100, 1) if total else 0.0

    badges_html = "".join(
        f'<div class="card"><h3>{html.escape(cat)}</h3><p class="num">{count}</p></div>'
        for cat, count in categories.most_common()
    ) or '<div class="card"><h3>Aucune donnée</h3><p class="num">0</p></div>'

    rows_html = ""
    for row in reversed(lignes[-15:]):
        date_str = html.escape(row[0])
        exp_str = html.escape(row[1])
        sujet_str = html.escape(row[2])
        cat_str = html.escape(row[3])
        dest_str = html.escape(row[4])
        conf_str = html.escape(row[6])
        justif_str = html.escape(row[7]) if len(row) > 7 else ""
        tag_style = "background:#b45309;color:#fef3c7;" if cat_str == "A_VERIFIER" else "background:#0369a1;color:#e0f2fe;"
        rows_html += f"<tr><td>{date_str}</td><td>{exp_str}</td><td>{sujet_str}</td><td><span class='tag' style='{tag_style}'>{cat_str}</span></td><td>{dest_str}</td><td>{conf_str}</td><td>{justif_str}</td></tr>"

    return f"""
    <!DOCTYPE html>
    <html lang="fr">
    <head>
        <meta charset="UTF-8">
        <meta http-equiv="refresh" content="10">
        <title>Synerbyte — Supervision Triage IA</title>
        <style>
            body {{ font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 2rem; }}
            h1 {{ margin-bottom: 0.2rem; color: #38bdf8; }}
            .sub {{ color: #94a3b8; margin-bottom: 2rem; font-size: 0.95rem; }}
            .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 1rem; margin-bottom: 2rem; }}
            .card {{ background: #1e293b; padding: 1.2rem; border-radius: 10px; border: 1px solid #334155; }}
            .card h3 {{ margin: 0; font-size: 0.85rem; color: #94a3b8; text-transform: uppercase; }}
            .card .num {{ margin: 0.5rem 0 0; font-size: 1.8rem; font-weight: 700; color: #f8fafc; }}
            table {{ width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 10px; overflow: hidden; }}
            th, td {{ padding: 0.8rem 0.9rem; text-align: left; border-bottom: 1px solid #334155; font-size: 0.88rem; }}
            th {{ background: #020617; color: #38bdf8; font-weight: 600; }}
            .tag {{ padding: 0.2rem 0.6rem; border-radius: 999px; font-size: 0.78rem; font-weight: 600; white-space: nowrap; }}
        </style>
    </head>
    <body>
        <h1>Synerbyte — Agent de Triage Email (Shadow Mode)</h1>
        <p class="sub">Supervision temps réel (actualisation auto toutes les 10s)</p>
        <div class="grid">
            <div class="card"><h3>Total Analysés</h3><p class="num">{total}</p></div>
            <div class="card"><h3>Taux Automatisation</h3><p class="num">{taux_auto}%</p></div>
            <div class="card"><h3>Confiance Moyenne</h3><p class="num">{confiance_moy}%</p></div>
            {badges_html}
        </div>
        <table>
            <thead><tr><th>Horodatage</th><th>Expéditeur</th><th>Objet</th><th>Catégorie</th><th>Routage</th><th>Confiance</th><th>Justification IA</th></tr></thead>
            <tbody>{rows_html}</tbody>
        </table>
    </body>
    </html>
    """

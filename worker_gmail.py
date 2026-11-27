import os
import time
import csv
import imaplib
import smtplib
import email
from email.header import decode_header
from email.mime.text import MIMEText
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

from agent_ia import analyser_mail
from rag_engine import generer_brouillon_rag

load_dotenv()

GMAIL_USER = os.getenv("GMAIL_USER")
GMAIL_PASS = os.getenv("GMAIL_APP_PASSWORD")
EMAIL_VALIDATEUR = os.getenv("EMAIL_VALIDATEUR_HUMAIN", "").strip()

LOG_FILE = Path("logs_tri.csv")
TRAITES_FILE = Path("deja_traites.txt")

def charger_ids_traites() -> set:
    if not TRAITES_FILE.exists():
        return set()
    return set(TRAITES_FILE.read_text(encoding="utf-8").splitlines())

def sauvegarder_id_traite(uid: str):
    with open(TRAITES_FILE, "a", encoding="utf-8") as f:
        f.write(f"{uid}\n")

def decoder_texte(valeur) -> str:
    if not valeur:
        return ""
    morceaux = decode_header(valeur)
    resultat = []
    for contenu, encodage in morceaux:
        if isinstance(contenu, bytes):
            resultat.append(contenu.decode(encodage or "utf-8", errors="replace"))
        else:
            resultat.append(str(contenu))
    return "".join(resultat).strip()

def extraire_contenu_et_pdf(msg):
    corps = ""
    pdf_bytes = None
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            cdisp = str(part.get("Content-Disposition", ""))
            if ctype == "text/plain" and "attachment" not in cdisp and not corps:
                payload = part.get_payload(decode=True)
                if payload:
                    corps = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            elif ctype == "application/pdf" and pdf_bytes is None:
                pdf_bytes = part.get_payload(decode=True)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            corps = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    return corps[:2800], pdf_bytes

def enregistrer_log(expediteur: str, objet: str, decision):
    fichier_existe = LOG_FILE.exists() and LOG_FILE.stat().st_size > 0
    with open(LOG_FILE, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, delimiter=";")
        if not fichier_existe:
            writer.writerow(["Horodatage", "Expediteur", "Objet", "Categorie", "Destinataire", "Succes", "Confiance", "Justification"])
        writer.writerow([
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            expediteur.replace(";", ","),
            objet.replace(";", ","),
            decision.categorie,
            decision.destinataire,
            decision.est_urgent,
            decision.score_confiance,
            decision.justification.replace(";", ",")
        ])

def preparer_brouillon_et_notifier(mail_imap, expediteur: str, sujet: str, corps: str, categorie: str):
    if categorie not in ("COTATION", "LITIGE"):
        return

    brouillon_texte = generer_brouillon_rag(expediteur, sujet, corps, categorie)
    if not brouillon_texte:
        raise RuntimeError("Brouillon RAG vide : aucun brouillon créé")

    msg_draft = MIMEText(brouillon_texte, "plain", "utf-8")
    msg_draft["To"] = expediteur
    msg_draft["Subject"] = f"Re: {sujet}"
    raw_draft = msg_draft.as_bytes()

    statut, _ = mail_imap.append("[Gmail]/Brouillons", "\\Draft", imaplib.Time2Internaldate(time.time()), raw_draft)
    if statut != "OK":
        statut, _ = mail_imap.append("[Gmail]/Drafts", "\\Draft", imaplib.Time2Internaldate(time.time()), raw_draft)
    if statut != "OK":
        raise RuntimeError("Gmail a refusé la création du brouillon")

    if EMAIL_VALIDATEUR and GMAIL_USER and GMAIL_PASS:
        notif = MIMEText(
            f"Bonjour Youssef,\n\n"
            f"Un brouillon de réponse IA (RAG) a été préparé dans votre dossier Brouillons Gmail et attend votre validation avant envoi.\n\n"
            f"- Catégorie : {categorie}\n"
            f"- Destinataire client : {expediteur}\n"
            f"- Objet : Re: {sujet}\n\n"
            f"--- APERÇU DU BROUILLON GÉNÉRÉ ---\n"
            f"{brouillon_texte}\n"
            f"-----------------------------------\n\n"
            f"Action : Ouvrez votre dossier 'Brouillons' dans Gmail pour relire, ajuster si besoin et cliquer sur Envoyer.",
            "plain",
            "utf-8"
        )
        notif["From"] = GMAIL_USER
        notif["To"] = EMAIL_VALIDATEUR
        notif["Subject"] = f"[VALIDATION REQUISE - {categorie}] Brouillon prêt pour {expediteur}"

        # Le brouillon existe déjà : un échec de l'alerte ne doit pas le faire recréer.
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
                server.login(GMAIL_USER, GMAIL_PASS)
                server.send_message(notif)
            print(f"   [RAG] Brouillon créé dans Gmail + alerte envoyée à {EMAIL_VALIDATEUR}")
        except Exception as e:
            print(f"   [Alerte non envoyée] Brouillon créé dans Gmail, à valider manuellement : {e}")

def verifier_boite_gmail():
    ids_traites = charger_ids_traites()
    mail = imaplib.IMAP4_SSL("imap.gmail.com")
    mail.login(GMAIL_USER, GMAIL_PASS)
    mail.select("INBOX")

    date_aujourd_hui = datetime.now().strftime("%d-%b-%Y")
    _, messages = mail.uid("search", None, f'(UNSEEN SINCE "{date_aujourd_hui}")')
    uids = [u.decode() for u in messages[0].split() if u.decode() not in ids_traites]

    if not uids:
        mail.logout()
        return

    uids_a_traiter = uids[-5:]
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {len(uids_a_traiter)} nouveau(x) mail(s) du jour à analyser...")

    for uid in uids_a_traiter:
        # Un échec sur un mail ne bloque pas les suivants ; non marqué, il sera retenté.
        try:
            _, data = mail.uid("fetch", uid, "(BODY.PEEK[])")
            msg = email.message_from_bytes(data[0][1])

            expediteur = decoder_texte(msg.get("From"))
            objet = decoder_texte(msg.get("Subject"))
            if '[VALIDATION REQUISE' in objet:
                sauvegarder_id_traite(uid)
                continue
            corps, pdf_bytes = extraire_contenu_et_pdf(msg)

            print(f" -> Analyse de : '{objet}' ({expediteur})...")
            decision = analyser_mail(expediteur=expediteur, objet=objet, corps=corps, pdf_bytes=pdf_bytes)

            libelle = f"IA_{decision.categorie}"
            mail.create(libelle)
            statut, _ = mail.uid("copy", uid, libelle)
            if statut != "OK":
                raise RuntimeError(f"Gmail a refusé le libellé '{libelle}'")
            preparer_brouillon_et_notifier(mail, expediteur, objet, corps, decision.categorie)

            # Marqué uniquement après le libellé et, si requis, le brouillon.
            sauvegarder_id_traite(uid)
            enregistrer_log(expediteur, objet, decision)

            print(f"   [OK] {decision.categorie} -> {decision.destinataire} (Confiance: {decision.score_confiance}) | Libellé '{libelle}' appliqué.")
        except Exception as e:
            print(f"   [Erreur mail UID {uid}] {e}")

    mail.logout()

if __name__ == "__main__":
    print("Démarrage du worker Gmail Synerbyte (Mode Shadow + RAG Brouillons)...")
    while True:
        try:
            verifier_boite_gmail()
        except Exception as e:
            print(f"[Erreur IMAP] {e}")
        time.sleep(15)

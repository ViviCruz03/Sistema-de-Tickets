from fastapi import FastAPI, File, UploadFile, Form, HTTPException, Query, BackgroundTasks, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from datetime import datetime, timedelta
from typing import List, Optional
from enum import Enum
import uuid
import json
import os
import smtplib
import ssl
import re
import secrets
import hashlib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from pathlib import Path
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Sistema de Tickets - Mappit")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Directorios
UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)
DATA_FILE = Path("tickets_database.json")
AUTH_FILE = Path("auth_database.json")

# ==================== CONFIGURACIÓN SENDGRID ====================
SENDGRID_API_KEY = "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"

SMTP_CONFIG = {
    "host": "smtp.sendgrid.net",
    "port": 587,
    "username": "apikey",
    "password": SENDGRID_API_KEY,
    "from_email": "viviana.cruz@mappit.com.mx",
    "from_name": "Soporte Técnico - Mappit",
    "use_tls": True
}

# ==================== CONFIGURACIÓN DE ADMINISTRADORES  ====================
# MODIFICAR/ AGREGAR USUARIOS
DEFAULT_ADMINS = {
    "admin": {
        "password_hash": hashlib.sha256("admin123".encode()).hexdigest(),
        "name": "Administrador",
        "role": "admin"
    },
    "viviana": {
        "password_hash": hashlib.sha256("mappit2026".encode()).hexdigest(),
        "name": "Viviana Cruz",
        "role": "admin"
    }
}

# Tokens de sesión activos (en memoria)
active_tokens = {}

security = HTTPBearer()

def load_auth_data():
    """Carga datos de autenticación"""
    if AUTH_FILE.exists():
        with open(AUTH_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"admins": DEFAULT_ADMINS, "tokens": {}}

def save_auth_data(data):
    """Guarda datos de autenticación"""
    with open(AUTH_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def verify_admin_credentials(username: str, password: str) -> bool:
    """Verifica credenciales de administrador"""
    auth_data = load_auth_data()
    admins = auth_data.get("admins", DEFAULT_ADMINS)

    if username not in admins:
        return False

    password_hash = hashlib.sha256(password.encode()).hexdigest()
    return admins[username]["password_hash"] == password_hash

def create_session_token(username: str) -> str:
    """Crea un token de sesión seguro"""
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now() + timedelta(hours=8)

    active_tokens[token] = {
        "username": username,
        "created_at": datetime.now().isoformat(),
        "expires_at": expires_at.isoformat()
    }

    return token

def verify_token(token: str) -> bool:
    """Verifica si un token es válido"""
    if token not in active_tokens:
        return False

    token_data = active_tokens[token]
    expires_at = datetime.fromisoformat(token_data["expires_at"])

    if datetime.now() > expires_at:
        del active_tokens[token]
        return False

    return True

def get_current_admin(credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Dependencia para proteger endpoints"""
    token = credentials.credentials

    if not verify_token(token):
        raise HTTPException(
            status_code=401,
            detail="Token inválido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return active_tokens[token]["username"]

# ==================== BASE DE DATOS ====================

class TicketStatus(str, Enum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"

def load_tickets():
    if DATA_FILE.exists():
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []

def save_tickets(tickets):
    with open(DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(tickets, f, indent=2, ensure_ascii=False)

def get_ticket_by_id(ticket_id: str):
    tickets = load_tickets()
    for ticket in tickets:
        if ticket['id'] == ticket_id:
            return ticket
    return None

def update_ticket_status(ticket_id: str, new_status: str, resolution_notes: str = "", resolved_by: str = ""):
    tickets = load_tickets()
    for ticket in tickets:
        if ticket['id'] == ticket_id:
            ticket['status'] = new_status
            ticket['updated_at'] = datetime.now().isoformat()
            if new_status == "resolved":
                ticket['resolved_at'] = datetime.now().isoformat()
                ticket['resolution_notes'] = resolution_notes
                ticket['resolved_by'] = resolved_by
            save_tickets(tickets)
            return ticket
    return None

# ==================== EMAIL SERVICE ====================

def get_category_label(category: str) -> str:
    labels = {
        'desconexion': 'Desconexión',
        'problemas_acceso': 'Problemas de acceso',
        'informes': 'Informes',
        'notificaciones': 'Notificaciones',
        'geocercas': 'Geocercas',
        'otro': 'Otro'
    }
    return labels.get(category, 'Otro')

def get_priority_label(priority: str) -> str:
    labels = {'low': 'Baja', 'medium': 'Media', 'high': 'Alta', 'critical': 'Crítica'}
    return labels.get(priority, 'Media')

def send_confirmation_email(ticket: dict):
    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = f"🎫 Ticket Recibido - {ticket['id']}"
        msg['From'] = f"{SMTP_CONFIG['from_name']} <{SMTP_CONFIG['from_email']}>"
        msg['To'] = ticket['user_email']

        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; background: #f8fafc; padding: 20px;">
            <div style="max-width: 600px; margin: 0 auto; background: white; border-radius: 12px; padding: 40px;">
                <h1 style="color: #1e293b;">🎫 Ticket Recibido</h1>
                <p>Hola {ticket['user_name']},</p>
                <p>Hemos recibido tu solicitud. Tu número de seguimiento es:</p>
                <div style="background: #eff6ff; border: 2px solid #3b82f6; border-radius: 8px; padding: 20px; text-align: center; margin: 20px 0;">
                    <p style="font-size: 24px; font-weight: bold; color: #1e40af; margin: 0;">{ticket['id']}</p>
                </div>
                <p><strong>Empresa:</strong> {ticket['company_name']}</p>
                <p><strong>Categoría:</strong> {ticket['issue_category_label']}</p>
                <p><strong>Prioridad:</strong> {ticket['priority_label']}</p>
            </div>
        </body>
        </html>
        """

        msg.attach(MIMEText(html_body, 'html', 'utf-8'))

        with smtplib.SMTP(SMTP_CONFIG['host'], SMTP_CONFIG['port'], timeout=15) as server:
            server.starttls()
            server.login(SMTP_CONFIG['username'], SMTP_CONFIG['password'])
            server.send_message(msg)

        return True
    except Exception as e:
        logger.error(f"Error enviando email: {e}")
        return False

def send_response_email(ticket: dict, response_message: str, agent_name: str):
    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = f"🔄 Actualización - {ticket['id']}"
        msg['From'] = f"{SMTP_CONFIG['from_name']} <{SMTP_CONFIG['from_email']}>"
        msg['To'] = ticket['user_email']

        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; background: #f8fafc; padding: 20px;">
            <div style="max-width: 600px; margin: 0 auto; background: white; border-radius: 8px; padding: 30px;">
                <h2 style="color: #7c3aed;">🔄 Ticket en Proceso</h2>
                <p>Tu ticket <strong>{ticket['id']}</strong> está siendo atendido.</p>
                <div style="background: #f3e8ff; border-radius: 8px; padding: 20px; margin: 20px 0;">
                    <p><strong>Respuesta de {agent_name}:</strong></p>
                    <p>{response_message}</p>
                </div>
            </div>
        </body>
        </html>
        """

        msg.attach(MIMEText(html_body, 'html', 'utf-8'))

        with smtplib.SMTP(SMTP_CONFIG['host'], SMTP_CONFIG['port'], timeout=15) as server:
            server.starttls()
            server.login(SMTP_CONFIG['username'], SMTP_CONFIG['password'])
            server.send_message(msg)

        return True
    except Exception as e:
        logger.error(f"Error: {e}")
        return False

def send_resolution_email(ticket: dict, resolution_message: str, agent_name: str):
    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = f"✅ Ticket Resuelto - {ticket['id']}"
        msg['From'] = f"{SMTP_CONFIG['from_name']} <{SMTP_CONFIG['from_email']}>"
        msg['To'] = ticket['user_email']

        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; background: #f8fafc; padding: 20px;">
            <div style="max-width: 600px; margin: 0 auto; background: white; border-radius: 8px; padding: 30px;">
                <h2 style="color: #16a34a;">✅ Ticket Resuelto</h2>
                <p>Tu ticket <strong>{ticket['id']}</strong> ha sido resuelto.</p>
                <div style="background: #f0fdf4; border-radius: 8px; padding: 20px; margin: 20px 0;">
                    <p><strong>Solución:</strong></p>
                    <p>{resolution_message}</p>
                </div>
            </div>
        </body>
        </html>
        """

        msg.attach(MIMEText(html_body, 'html', 'utf-8'))

        with smtplib.SMTP(SMTP_CONFIG['host'], SMTP_CONFIG['port'], timeout=15) as server:
            server.starttls()
            server.login(SMTP_CONFIG['username'], SMTP_CONFIG['password'])
            server.send_message(msg)

        update_ticket_status(ticket['id'], "resolved", resolution_message, agent_name)
        return True
    except Exception as e:
        logger.error(f"Error: {e}")
        return False

# ==================== ENDPOINTS DE AUTENTICACIÓN ====================

@app.post("/api/auth/login")
async def login(username: str = Form(...), password: str = Form(...)):
    """Endpoint para iniciar sesión"""
    if not verify_admin_credentials(username, password):
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")

    token = create_session_token(username)
    auth_data = load_auth_data()
    admin_info = auth_data.get("admins", DEFAULT_ADMINS).get(username, {})

    logger.info(f"✅ Login exitoso: {username}")

    return {
        "success": True,
        "token": token,
        "username": username,
        "name": admin_info.get("name", username),
        "role": admin_info.get("role", "admin"),
        "expires_in": "8 horas"
    }

@app.post("/api/auth/logout")
async def logout(credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Cierra sesión"""
    token = credentials.credentials
    if token in active_tokens:
        del active_tokens[token]
    return {"success": True, "message": "Sesión cerrada"}

@app.get("/api/auth/verify")
async def verify_auth(current_admin: str = Depends(get_current_admin)):
    """Verifica token"""
    auth_data = load_auth_data()
    admin_info = auth_data.get("admins", DEFAULT_ADMINS).get(current_admin, {})

    return {
        "valid": True,
        "username": current_admin,
        "name": admin_info.get("name", current_admin),
        "role": admin_info.get("role", "admin")
    }

# ==================== ENDPOINTS PÚBLICOS ====================

@app.post("/api/tickets")
async def create_ticket(
    user_name: str = Form(...),
    user_email: str = Form(...),
    user_phone: str = Form(""),
    company_name: str = Form(...),
    issue_category: str = Form(...),
    priority: str = Form(...),
    description: str = Form(...),
    attachments: List[UploadFile] = File(default=[])
):
    try:
        if '@' not in user_email:
            raise HTTPException(status_code=400, detail="Email inválido")

        if user_phone:
            digits_only = re.sub(r'\D', '', user_phone)
            if len(digits_only) != 10:
                raise HTTPException(status_code=400, detail="Teléfono inválido")

        tracking_id = f"TKT-{datetime.now().year}-{uuid.uuid4().hex[:6].upper()}"

        saved_files = []
        for file in attachments:
            if file.filename:
                filename = f"{tracking_id}_{file.filename}"
                file_path = UPLOAD_DIR / filename
                content = await file.read()
                with open(file_path, "wb") as f:
                    f.write(content)
                saved_files.append({"filename": file.filename, "path": filename})

        ticket = {
            "id": tracking_id,
            "user_name": user_name,
            "user_email": user_email,
            "user_phone": user_phone,
            "company_name": company_name,
            "issue_category": issue_category,
            "issue_category_label": get_category_label(issue_category),
            "priority": priority,
            "priority_label": get_priority_label(priority),
            "description": description,
            "status": "open",
            "attachments": saved_files,
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "resolved_at": None,
            "resolution_notes": "",
            "resolved_by": ""
        }

        tickets = load_tickets()
        tickets.append(ticket)
        save_tickets(tickets)

        email_sent = send_confirmation_email(ticket)

        return JSONResponse(
            status_code=201,
            content={
                "success": True,
                "tracking_id": tracking_id,
                "message": "Ticket creado exitosamente",
                "email_sent": email_sent
            }
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ==================== ENDPOINTS PROTEGIDOS (ADMIN) ====================

@app.get("/api/admin/tickets")
async def get_all_tickets(
    status: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    current_admin: str = Depends(get_current_admin)
):
    """Obtiene todos los tickets - REQUIERE AUTENTICACIÓN"""
    logger.info(f"📋 Admin '{current_admin}' solicitó lista de tickets")

    tickets = load_tickets()
    tickets.sort(key=lambda x: x['created_at'], reverse=True)

    if status:
        tickets = [t for t in tickets if t['status'] == status]
    if priority:
        tickets = [t for t in tickets if t['priority'] == priority]
    if search:
        search_lower = search.lower()
        tickets = [t for t in tickets 
                   if search_lower in t['id'].lower() 
                   or search_lower in t['user_name'].lower()
                   or search_lower in t['company_name'].lower()]

    for ticket in tickets:
        created = datetime.fromisoformat(ticket['created_at'])
        elapsed = datetime.now() - created
        if elapsed.days > 0:
            ticket['time_elapsed'] = f"{elapsed.days}d {elapsed.seconds//3600}h"
        else:
            ticket['time_elapsed'] = f"{elapsed.seconds//3600}h {(elapsed.seconds//60)%60}m"

    return {
        "total": len(tickets),
        "open_count": len([t for t in tickets if t['status'] == 'open']),
        "in_progress_count": len([t for t in tickets if t['status'] == 'in_progress']),
        "resolved_count": len([t for t in tickets if t['status'] == 'resolved']),
        "tickets": tickets
    }

@app.get("/api/admin/tickets/{ticket_id}")
async def get_ticket_detail(ticket_id: str, current_admin: str = Depends(get_current_admin)):
    """Obtiene detalle de ticket - REQUIERE AUTENTICACIÓN"""
    ticket = get_ticket_by_id(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    return ticket

@app.patch("/api/admin/tickets/{ticket_id}/status")
async def update_status(
    ticket_id: str,
    status: str = Form(...),
    agent_name: str = Form(...),
    notes: str = Form(""),
    current_admin: str = Depends(get_current_admin)
):
    """Actualiza estado - REQUIERE AUTENTICACIÓN"""
    valid_statuses = ["open", "in_progress", "resolved"]
    if status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Status inválido")

    ticket = update_ticket_status(ticket_id, status, notes, agent_name)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")

    return {"success": True, "ticket": ticket, "message": f"Ticket marcado como {status}"}

@app.post("/api/admin/tickets/{ticket_id}/respond")
async def respond_to_ticket(
    ticket_id: str,
    agent_name: str = Form(...),
    response_message: str = Form(...),
    current_admin: str = Depends(get_current_admin)
):
    """Responde a ticket - REQUIERE AUTENTICACIÓN"""
    try:
        ticket = get_ticket_by_id(ticket_id)
        if not ticket:
            raise HTTPException(status_code=404, detail="Ticket no encontrado")

        if ticket['status'] == 'resolved':
            return {"success": False, "message": "Este ticket ya fue resuelto"}

        update_ticket_status(ticket_id, "in_progress", f"Respuesta: {response_message}", agent_name)
        email_sent = send_response_email(ticket, response_message, agent_name)

        if email_sent:
            return {"success": True, "message": "Respuesta enviada", "ticket_id": ticket_id, "new_status": "in_progress"}
        else:
            raise HTTPException(status_code=500, detail="Error enviando correo")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/admin/tickets/{ticket_id}/close")
async def close_ticket(
    ticket_id: str,
    agent_name: str = Form(...),
    resolution_notes: str = Form(...),
    current_admin: str = Depends(get_current_admin)
):
    """Cierra ticket - REQUIERE AUTENTICACIÓN"""
    try:
        ticket = get_ticket_by_id(ticket_id)
        if not ticket:
            raise HTTPException(status_code=404, detail="Ticket no encontrado")

        if ticket['status'] == 'resolved':
            return {"success": False, "message": "Este ticket ya está cerrado"}

        success = send_resolution_email(ticket, resolution_notes, agent_name)

        if success:
            return {"success": True, "message": "Ticket cerrado exitosamente", "ticket_id": ticket_id}
        else:
            raise HTTPException(status_code=500, detail="Error al cerrar ticket")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/admin/stats")
async def get_dashboard_stats(current_admin: str = Depends(get_current_admin)):
    """Estadísticas - REQUIERE AUTENTICACIÓN"""
    all_tickets = load_tickets()

    total_count = len(all_tickets)
    open_count = len([t for t in all_tickets if t.get('status') == 'open'])
    in_progress_count = len([t for t in all_tickets if t.get('status') == 'in_progress'])
    resolved_count = len([t for t in all_tickets if t.get('status') == 'resolved'])

    priority_stats = {
        'critical': len([t for t in all_tickets if t.get('priority') == 'critical' and t.get('status') != 'resolved']),
        'high': len([t for t in all_tickets if t.get('priority') == 'high' and t.get('status') != 'resolved']),
        'medium': len([t for t in all_tickets if t.get('priority') == 'medium' and t.get('status') != 'resolved']),
        'low': len([t for t in all_tickets if t.get('priority') == 'low' and t.get('status') != 'resolved']),
    }

    category_stats = {}
    for ticket in all_tickets:
        cat = ticket.get('issue_category_label', 'Otro')
        category_stats[cat] = category_stats.get(cat, 0) + 1

    resolution_times = []
    for t in all_tickets:
        if t.get('status') == 'resolved' and t.get('resolved_at'):
            try:
                created_dt = datetime.fromisoformat(t['created_at'])
                resolved_dt = datetime.fromisoformat(t['resolved_at'])
                hours = (resolved_dt - created_dt).total_seconds() / 3600
                resolution_times.append(hours)
            except:
                pass

    avg_time = sum(resolution_times) / len(resolution_times) if resolution_times else 0

    return {
        "total_tickets": total_count,
        "open": open_count,
        "in_progress": in_progress_count,
        "resolved": resolved_count,
        "by_priority": priority_stats,
        "by_category": category_stats,
        "avg_resolution_hours": round(avg_time, 1)
    }

# ==================== ARCHIVOS Y FRONTEND ====================

@app.get("/uploads/{filename}")
async def get_upload(filename: str):
    safe_filename = os.path.basename(filename)
    file_path = UPLOAD_DIR / safe_filename

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")

    return FileResponse(str(file_path))

@app.get("/")
async def serve_client():
    return FileResponse("frontend/index.html")

@app.get("/admin")
async def serve_admin():
    return FileResponse("frontend/admin.html")

if __name__ == "__main__":
    import uvicorn
    print("\n" + "="*70)
    print("🚀 SISTEMA DE TICKETS - MAPPIT (CON AUTENTICACIÓN)")
    print("="*70)
    print("URLs disponibles:")
    print(f"   • Cliente:  http://localhost:8000")
    print(f"   • Admin:    http://localhost:8000/admin")
    print(f"   • Login:    http://localhost:8000/api/auth/login")
    print("="*70)
    print("\n👤 Usuarios:")
    print("   • admin / admin123")
    print("   • viviana / mappit2026")
    print("="*70 + "\n")
    uvicorn.run(app, host="0.0.0.0", port=8000)

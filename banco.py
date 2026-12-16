from datetime import datetime, timezone
import streamlit as st
from supabase import create_client, Client

@st.cache_resource
def conectar_banco() -> Client | None:
    url = st.secrets.get("SUPABASE_URL", "")
    key = st.secrets.get("SUPABASE_KEY", "")
    if url.startswith("http") and len(key) > 20:
        try:
            return create_client(url, key)
        except Exception:
            return None
    return None

db = conectar_banco()

def salvar_conversa(usuario_id: str, conversa_id: str, mensagens: list):
    if not db or not mensagens:
        return
    try:
        primeira = next((m["content"] for m in mensagens if m["role"] == "user"), "Nova Conversa")
        titulo = (primeira[:26] + "...") if len(primeira) > 26 else primeira
        dados = {
            "usuario_id": usuario_id,
            "conversa_id": conversa_id,
            "titulo": titulo,
            "mensagens": mensagens,
            "atualizado_em": datetime.now(timezone.utc).isoformat()
        }
        db.table("conversas_liris").upsert(dados, on_conflict="usuario_id,conversa_id").execute()
    except Exception:
        pass

def listar_conversas(usuario_id: str) -> list:
    if not db:
        return []
    try:
        res = db.table("conversas_liris").select("conversa_id, titulo, mensagens").eq("usuario_id", usuario_id).order("atualizado_em", desc=True).limit(15).execute()
        return res.data or []
    except Exception:
        return []

def excluir_conversa(usuario_id: str, conversa_id: str):
    if not db:
        return
    try:
        db.table("conversas_liris").delete().eq("usuario_id", usuario_id).eq("conversa_id", conversa_id).execute()
    except Exception:
        pass

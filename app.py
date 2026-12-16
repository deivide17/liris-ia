import os, io, hashlib, re, uuid, base64, tempfile, subprocess, contextlib
from datetime import date
import streamlit as st
import streamlit.components.v1 as components
from streamlit_cookies_controller import CookieController
from PIL import Image
from pypdf import PdfReader
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_community.tools import DuckDuckGoSearchRun
from langchain_core.messages import HumanMessage, SystemMessage
import banco

arquivo_logo = next((f for f in ["logo_liris.png", "logo_iris.png", "logo_liris.webp"] if os.path.exists(f)), None)
icone_pagina = arquivo_logo if arquivo_logo else "✨"
st.set_page_config(page_title="Liris", page_icon=icone_pagina, layout="centered")

if arquivo_logo:
    st.logo(arquivo_logo, size="large")

st.markdown("""<style>
h1 { background: linear-gradient(90deg, #A855F7 0%, #38BDF8 100%); -webkit-background-clip: text; -webkit-text-fill-color: transparent; font-weight: 800; }
.stButton > button { border: 1px solid #4C1D95; background: linear-gradient(135deg, #1E1B4B 0%, #0F172A 100%); color: #E2E8F0; border-radius: 12px; }
.stButton > button:hover { border-color: #38BDF8; box-shadow: 0 0 12px rgba(139, 92, 246, 0.4); color: #FFF; }
</style>""", unsafe_allow_html=True)

LIMITE_GRATIS = 20
cookies = CookieController()

# Recupera o ID salvo no cookie (sem sobrescrever se o navegador ainda estiver carregando)
id_cookie = cookies.get("liris_usuario_id")
if id_cookie and isinstance(id_cookie, str):
    st.session_state.usuario_id = id_cookie
elif "usuario_id" not in st.session_state:
    novo_id = "user_" + str(uuid.uuid4())[:8]
    st.session_state.usuario_id = novo_id
    cookies.set("liris_usuario_id", novo_id)

if "conversa_id" not in st.session_state:
    st.session_state.conversa_id = str(uuid.uuid4())

hoje = str(date.today())
c_uso = cookies.get("liris_uso_diario")
msgs_cookie = int(c_uso.get("contagem", 0)) if isinstance(c_uso, dict) and c_uso.get("dia") == hoje else 0

with st.sidebar:
    st.header("✨ Liris")
    
    # Permite ao usuário definir um apelido fixo para nunca perder suas conversas ao fechar o navegador
    st.subheader("🔐 Histórico Privado")
    if st.session_state.get("conta_conectada"):
        st.success(f"Conectado como: **{st.session_state.apelido_ativo}**")
        if st.button("🚪 Sair da Conta", use_container_width=True):
            st.session_state.conta_conectada = False
            st.session_state.pop("apelido_ativo", None)
            st.session_state.usuario_id = "anon_" + str(uuid.uuid4())[:8]
            st.session_state.mensagens = []
            st.rerun()
    else:
        st.caption(
            "Crie ou digite um **apelido e senha** para salvar suas conversas na nuvem "
            "com criptografia e acessá-las de qualquer navegador sem que outros vejam."
        )
        with st.form("form_acesso", clear_on_submit=True):
            apelido_input = st.text_input("👤 Apelido:", placeholder="Ex: viajante_01")
            senha_input = st.text_input("🔑 Senha:", type="password", placeholder="Digite sua senha secreta")
            confirmar = st.form_submit_button("Confirmar Acesso", use_container_width=True)
            
            if confirmar:
                if apelido_input.strip() and senha_input.strip():
                    chave_unica = hashlib.sha256(f"{apelido_input.strip().lower()}:{senha_input.strip()}".encode()).hexdigest()[:24]
                    st.session_state.usuario_id = chave_unica
                    st.session_state.apelido_ativo = apelido_input.strip()
                    st.session_state.conta_conectada = True
                    cookies.set("liris_usuario_id", chave_unica)
                    st.session_state.pop("mensagens", None)
                    st.rerun()
                else:
                    st.warning("Preencha o apelido e a senha.")

    if st.button("➕ Nova Conversa", use_container_width=True):
        st.session_state.mensagens = []
        st.session_state.conversa_id = str(uuid.uuid4())
        st.rerun()

    salvas = banco.listar_conversas(st.session_state.usuario_id)
    if "mensagens" not in st.session_state:
        if salvas:
            st.session_state.conversa_id = salvas[0]["conversa_id"]
            st.session_state.mensagens = salvas[0]["mensagens"]
        else:
            st.session_state.mensagens = []

    if salvas:
        st.divider()
        st.subheader("🗂️ Suas Conversas")
        for conv in salvas:
            if st.button(f"💬 {conv['titulo']}", key=f"c_{conv['conversa_id']}", use_container_width=True):
                st.session_state.conversa_id = conv["conversa_id"]
                st.session_state.mensagens = conv["mensagens"]
                st.rerun()

    st.divider()
    modo_ia = st.radio("🎭 Modo:", ["Assistente Padrão", "Professor Didático", "Programador Direto"])
    usar_web = st.toggle("🌐 Pesquisa na Internet", value=True)
    anexo = st.file_uploader("📎 Analisar Imagem ou PDF:", type=["png", "jpg", "jpeg", "webp", "pdf", "txt"])

    if st.session_state.get("mensagens"):
        st.divider()
        txt_dl = "\n\n".join([f"{'Você' if m['role']=='user' else 'Liris'}: {m['content']}" for m in st.session_state.mensagens])
        st.download_button("📥 Baixar Conversa (.txt)", txt_dl, "conversa_liris.txt", use_container_width=True)

    st.divider()
    st.subheader("🔑 Chave de API (Opcional)")
    st.caption("Você tem **20 mensagens gratuitas por dia**. Cole sua chave gratuita do Gemini para uso ilimitado:")
    chave_usuario = st.text_input("Sua chave Gemini:", type="password")

api_key_ativa = chave_usuario.strip() if chave_usuario.strip() else st.secrets.get("GOOGLE_API_KEY", "")
if not api_key_ativa:
    st.error("⚠️ Chave de API não encontrada nos Secrets.")
    st.stop()
os.environ["GOOGLE_API_KEY"] = api_key_ativa


def extrair_texto(chunk) -> str:
    c = chunk.content if hasattr(chunk, "content") else chunk
    if isinstance(c, str): return c
    if isinstance(c, list): return "".join([i["text"] if isinstance(i, dict) and "text" in i else str(i) for i in c])
    return str(c)

def executar_py(codigo: str) -> tuple[bool, str]:
    if any(p in codigo for p in ["import os", "import sys", "subprocess", "open(", "eval(", "exec(", "requests"]):
        return False, "🚫 Módulo bloqueado por segurança."
    def _imp(name, *a, **kw):
        if name in {"math", "random", "datetime", "time", "json", "re", "string"}: return __import__(name, *a, **kw)
        raise ImportError(f"Módulo '{name}' bloqueado.")
    saida = io.StringIO()
    b_seg = {"__build_class__": __build_class__, "__name__": "__main__", "__import__": _imp, "print": print, "input": lambda p="": "1", "range": range, "len": len, "int": int, "str": str, "float": float, "list": list, "dict": dict, "sum": sum, "max": max, "min": min}
    try:
        with contextlib.redirect_stdout(saida): exec(codigo, {"__builtins__": b_seg})
        return True, saida.getvalue() or "(Executado sem saída de texto)"
    except Exception as e:
        return False, f"Erro: {e}"

def executar_cpp(codigo: str, lang: str) -> tuple[bool, str]:
    if any(p in codigo for p in ["system(", "fork(", "popen(", "fopen(", "fstream", "unistd.h"]):
        return False, "🚫 Função bloqueada por segurança."
    ext, comp = (".cpp", "g++") if lang == "C++" else (".c", "gcc")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = os.path.join(tmp, f"p{ext}"), os.path.join(tmp, "out")
            open(src, "w").write(codigo)
            c = subprocess.run([comp, src, "-o", exe], capture_output=True, text=True, timeout=5)
            if c.returncode != 0: return False, f"Erro de compilação:\n{c.stderr}"
            r = subprocess.run([exe], input="1\n1\n", capture_output=True, text=True, timeout=3)
            return True, r.stdout or "(Executado sem saída)"
    except Exception as e:
        return False, f"Erro: {e}"

def responder_stream(pergunta: str, hist: list):
    web = buscador_web.run(pergunta) if (usar_web and not anexo and any(w in pergunta.lower() for w in ["hoje", "atual", "notícia", "preço", "cotação", "2026"])) else ""
    doc_txt, img_b64 = "", None
    if anexo:
        ext = os.path.splitext(anexo.name)[1].lower()
        if ext == ".pdf": doc_txt = "".join([p.extract_text() or "" for p in PdfReader(anexo).pages[:20]])[:20000]
        elif ext == ".txt": doc_txt = anexo.getvalue().decode("utf-8", errors="ignore")[:20000]
        else:
            img = Image.open(anexo).convert("RGB")
            buf = io.BytesIO(); img.save(buf, format="JPEG", quality=80)
            img_b64 = base64.b64encode(buf.getvalue()).decode()

    sys_msg = f"Você é a Liris. Nunca mude seu nome. Ao criar HTML, coloque CSS e JS juntos em um único bloco ```html. Modo: {modo_ia}. Web: {web}. Arquivo: {doc_txt}. Histórico: {hist[-4:]}"
    user_msg = [{"type": "text", "text": pergunta}]
    if img_b64: user_msg.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}})

    for mod in ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-3-flash-preview"]:
        try:
            for ch in ChatGoogleGenerativeAI(model=mod, temperature=0.3).stream([SystemMessage(content=sys_msg), HumanMessage(content=user_msg)]):
                t = extrair_texto(ch)
                if t: yield t
            return
        except Exception: continue
    yield "⚠️ Servidores ocupados no momento. Tente novamente em instantes."

col_logo, col_titulo = st.columns([1.4, 5.6])
with col_logo:
    if arquivo_logo: st.image(arquivo_logo, width=100)
with col_titulo:
    st.title("Liris")
    st.caption(f"Modo ativo: **{modo_ia}** • Histórico salvo na nuvem e terminal de código.")

if "msgs_dia" not in st.session_state: st.session_state.msgs_dia = msgs_cookie
st.sidebar.caption(f"📊 Mensagens gratuitas hoje: **{st.session_state.msgs_dia}/{LIMITE_GRATIS}**")

aba_chat, aba_term = st.tabs(["💬 Conversar com a Liris", "💻 Terminal de Código"])

with aba_chat:
    if len(st.session_state.mensagens) == 0:
        with st.chat_message("assistant", avatar=icone_pagina):
            st.markdown("Olá! Eu sou a **Liris**. Posso tirar dúvidas, pesquisar novidades na internet, analisar imagens e PDFs ou criar códigos em Python, C, C++ e HTML. Suas conversas ficam salvas na barra lateral!")
        c1, c2, c3 = st.columns(3)
        with c1:
            if st.button("📰 Notícias de hoje", use_container_width=True):
                st.session_state.sugestao_pendente = "Quais são as principais notícias de tecnologia hoje?"
                st.rerun()
        with c2:
            if st.button("⚡ Código C++", use_container_width=True):
                st.session_state.sugestao_pendente = "Crie um código C++ simples que calcule o fatorial de 6."
                st.rerun()
        with c3:
            if st.button("🎨 Criar página HTML", use_container_width=True):
                st.session_state.sugestao_pendente = "Crie um código HTML completo e moderno de um cartão de perfil colorido."
                st.rerun()

    crase3 = "`" * 3
    for i, m in enumerate(st.session_state.mensagens):
        with st.chat_message(m["role"], avatar=icone_pagina if m["role"] == "assistant" else None):
            st.markdown(m["content"])
            if m["role"] == "assistant":
                for lang, fn in [("python", executar_py), ("cpp", lambda c: executar_cpp(c, "C++")), ("c", lambda c: executar_cpp(c, "C"))]:
                    match = re.findall(rf"{crase3}{lang}\s*\n(.*?){crase3}", m["content"], re.DOTALL | re.I)
                    if match:
                        with st.expander(f"▶️ Testar código {lang.upper()}"):
                            ed = st.text_area("Código:", match[0].strip(), height=140, key=f"{lang}_{i}")
                            if st.button(f"Rodar {lang.upper()}", key=f"b_{lang}_{i}"):
                                ok, out = fn(ed)
                                if ok: st.code(out)
                                else: st.error(out)
                html_m = re.findall(rf"{crase3}html\s*\n(.*?){crase3}", m["content"], re.DOTALL | re.I)
                if html_m:
                    with st.expander("🌐 Visualizar HTML", expanded=True):
                        components.html(html_m[0].strip(), height=340, scrolling=True)

    digitado = st.chat_input("Converse com a Liris...")
    prompt = st.session_state.pop("sugestao_pendente", None) or digitado

    if prompt:
        if not chave_usuario.strip() and st.session_state.msgs_dia >= LIMITE_GRATIS:
            st.warning("Limite diário de 20 mensagens atingido! Cole sua chave Gemini na barra lateral."); st.stop()
        if not chave_usuario.strip():
            st.session_state.msgs_dia += 1
            cookies.set("liris_uso_diario", {"dia": hoje, "contagem": st.session_state.msgs_dia})

        st.session_state.mensagens.append({"role": "user", "content": prompt})
        with st.chat_message("user"): st.markdown(prompt)
        with st.chat_message("assistant", avatar=icone_pagina):
            resp = st.write_stream(responder_stream(prompt, st.session_state.mensagens[:-1]))
        st.session_state.mensagens.append({"role": "assistant", "content": resp})
        banco.salvar_conversa(st.session_state.usuario_id, st.session_state.conversa_id, st.session_state.mensagens)
        st.rerun()

with aba_term:
    lang_t = st.radio("Linguagem:", ["Python", "C++", "C", "HTML"], horizontal=True)
    cod_t = st.text_area("Escreva seu código:", height=220)
    if st.button("▶️ Executar", type="primary"):
        if lang_t == "HTML": components.html(cod_t, height=320, scrolling=True)
        else:
            ok, res = executar_py(cod_t) if lang_t == "Python" else executar_cpp(cod_t, lang_t)
            if ok: st.code(res)
            else: st.error(res)

def responder_stream(pergunta: str, hist: list):
    web = buscador_web.run(pergunta) if (usar_web and not anexo and any(w in pergunta.lower() for w in ["hoje", "atual", "notícia", "preço", "cotação", "2026"])) else ""
    doc_txt, img_b64 = "", None
    if anexo:
        ext = os.path.splitext(anexo.name)[1].lower()
        if ext == ".pdf": doc_txt = "".join([p.extract_text() or "" for p in PdfReader(anexo).pages[:20]])[:20000]
        elif ext == ".txt": doc_txt = anexo.getvalue().decode("utf-8", errors="ignore")[:20000]
        else:
            img = Image.open(anexo).convert("RGB")
            buf = io.BytesIO(); img.save(buf, format="JPEG", quality=80)
            img_b64 = base64.b64encode(buf.getvalue()).decode()

    sys_msg = f"Você é a Liris. Nunca mude seu nome. Ao criar HTML, coloque CSS e JS juntos em um único bloco ```html. Modo: {modo_ia}. Web: {web}. Arquivo: {doc_txt}. Histórico: {hist[-4:]}"
    user_msg = [{"type": "text", "text": pergunta}]
    if img_b64: user_msg.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}})

    for mod in ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-3-flash-preview"]:
        try:
            for ch in ChatGoogleGenerativeAI(model=mod, temperature=0.3).stream([SystemMessage(content=sys_msg), HumanMessage(content=user_msg)]):
                t = extrair_texto(ch)
                if t: yield t
            return
        except Exception: continue
    yield "⚠️ Servidores ocupados no momento. Tente novamente em instantes."

col_logo, col_titulo = st.columns([1.4, 5.6])
with col_logo:
    if arquivo_logo: st.image(arquivo_logo, width=100)
with col_titulo:
    st.title("Liris")
    st.caption(f"Modo ativo: **{modo_ia}** • Histórico salvo na nuvem e terminal de código.")

if "msgs_dia" not in st.session_state: st.session_state.msgs_dia = msgs_cookie
st.sidebar.divider()
st.sidebar.caption(f"📊 Mensagens gratuitas hoje: **{st.session_state.msgs_dia}/{LIMITE_GRATIS}**")
st.sidebar.caption("✨ *Liris IA*")

aba_chat, aba_term = st.tabs(["💬 Conversar com a Liris", "💻 Terminal de Código"])

with aba_chat:
    if len(st.session_state.mensagens) == 0:
        with st.chat_message("assistant", avatar=icone_pagina):
            st.markdown("Olá! Eu sou a **Liris**. Posso tirar dúvidas, pesquisar novidades na internet, analisar imagens e PDFs ou criar códigos em Python, C, C++ e HTML. Suas conversas ficam salvas na barra lateral!")
        c1, c2, c3 = st.columns(3)
        with c1:
            if st.button("📰 Notícias de hoje", use_container_width=True):
                st.session_state.sugestao_pendente = "Quais são as principais notícias de tecnologia hoje?"
                st.rerun()
        with c2:
            if st.button("⚡ Código C++", use_container_width=True):
                st.session_state.sugestao_pendente = "Crie um código C++ simples que calcule o fatorial de 6."
                st.rerun()
        with c3:
            if st.button("🎨 Criar página HTML", use_container_width=True):
                st.session_state.sugestao_pendente = "Crie um código HTML completo e moderno de um cartão de perfil colorido."
                st.rerun()

    crase3 = "`" * 3
    for i, m in enumerate(st.session_state.mensagens):
        with st.chat_message(m["role"], avatar=icone_pagina if m["role"] == "assistant" else None):
            st.markdown(m["content"])
            if m["role"] == "assistant":
                for lang, fn in [("python", executar_py), ("cpp", lambda c: executar_cpp(c, "C++")), ("c", lambda c: executar_cpp(c, "C"))]:
                    match = re.findall(rf"{crase3}{lang}\s*\n(.*?){crase3}", m["content"], re.DOTALL | re.I)
                    if match:
                        with st.expander(f"▶️ Testar código {lang.upper()}"):
                            ed = st.text_area("Código:", match[0].strip(), height=140, key=f"{lang}_{i}")
                            if st.button(f"Rodar {lang.upper()}", key=f"b_{lang}_{i}"):
                                ok, out = fn(ed)
                                if ok: st.code(out)
                                else: st.error(out)
                html_m = re.findall(rf"{crase3}html\s*\n(.*?){crase3}", m["content"], re.DOTALL | re.I)
                if html_m:
                    with st.expander("🌐 Visualizar HTML", expanded=True):
                        components.html(html_m[0].strip(), height=340, scrolling=True)

    digitado = st.chat_input("Converse com a Liris...")
    prompt = st.session_state.pop("sugestao_pendente", None) or digitado

    if prompt:
        if not chave_usuario.strip() and st.session_state.msgs_dia >= LIMITE_GRATIS:
            st.warning("Limite diário de 20 mensagens atingido! Cole sua chave Gemini na barra lateral."); st.stop()
        if not chave_usuario.strip():
            st.session_state.msgs_dia += 1
            cookies.set("liris_uso_diario", {"dia": hoje, "contagem": st.session_state.msgs_dia})

        st.session_state.mensagens.append({"role": "user", "content": prompt})
        with st.chat_message("user"): st.markdown(prompt)
        with st.chat_message("assistant", avatar=icone_pagina):
            resp = st.write_stream(responder_stream(prompt, st.session_state.mensagens[:-1]))
        st.session_state.mensagens.append({"role": "assistant", "content": resp})
        if st.session_state.get("conta_conectada"):
            banco.salvar_conversa(st.session_state.usuario_id, st.session_state.conversa_id, st.session_state.mensagens)
        st.rerun()

with aba_term:
    lang_t = st.radio("Linguagem:", ["Python", "C++", "C", "HTML"], horizontal=True)
    cod_t = st.text_area("Escreva seu código:", height=220)
    if st.button("▶️ Executar", type="primary"):
        if lang_t == "HTML": components.html(cod_t, height=320, scrolling=True)
        else:
            ok, res = executar_py(cod_t) if lang_t == "Python" else executar_cpp(cod_t, lang_t)
            if ok: st.code(res)
            else: st.error(res)

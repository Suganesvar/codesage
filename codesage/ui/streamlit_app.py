"""
Streamlit UI for CodeSage. Run with: streamlit run ui/streamlit_app.py
"""
import os
import uuid

import requests
import streamlit as st

API_BASE = os.getenv("CODESAGE_API_BASE", "http://localhost:8000")

st.set_page_config(page_title="CodeSage", layout="wide")
st.title("🧭 CodeSage — Agentic Repository KT & Chat Assistant")

if "repo_id" not in st.session_state:
    st.session_state.repo_id = None
if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())[:8]
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

with st.sidebar:
    st.header("1. Ingest a repository")
    repo_url = st.text_input("GitHub repo URL", placeholder="https://github.com/owner/repo")
    if st.button("Ingest", type="primary") and repo_url:
        with st.spinner("Cloning, redacting, parsing, indexing..."):
            resp = requests.post(f"{API_BASE}/v1/ingest", json={"repo_url": repo_url})
        if resp.status_code == 200:
            data = resp.json()
            st.session_state.repo_id = data["repo_id"]
            st.success(f"Ingested. {data['file_count']} files parsed, {data['chunk_count']} chunks indexed.")
            secrets_found = data["redaction_summary"]["files_with_secrets_found"]
            if secrets_found:
                st.warning(f"⚠️ {secrets_found} file(s) contained secrets — all redacted before indexing.")
        else:
            st.error(f"Ingestion failed: {resp.text}")

    if st.session_state.repo_id:
        st.caption(f"Active repo_id: `{st.session_state.repo_id}`")

tab_kt, tab_chat, tab_changes = st.tabs(["📄 KT Document", "💬 Chat", "🔄 Change Detection"])

with tab_kt:
    if not st.session_state.repo_id:
        st.info("Ingest a repository first.")
    else:
        if st.button("Generate KT Document"):
            with st.spinner("Detecting gaps, generating sections, verifying claims..."):
                resp = requests.post(f"{API_BASE}/v1/generate-kt", json={"repo_id": st.session_state.repo_id})
            if resp.status_code == 200:
                data = resp.json()
                st.session_state.kt_document = data["kt_document"]
                st.session_state.gap_report = data["gap_report"]
                st.session_state.security_findings = data["security_findings"]
            else:
                st.error(resp.text)

        if "kt_document" in st.session_state:
            st.markdown(st.session_state.kt_document)

            st.divider()
            st.subheader("Publish to Confluence")
            col1, col2 = st.columns(2)
            space_key = col1.text_input("Space key", value="ENG")
            parent_page_id = col2.text_input("Parent page ID", value="12345")

            if st.button("Propose publish"):
                resp = requests.post(f"{API_BASE}/v1/publish/propose", json={
                    "repo_id": st.session_state.repo_id, "space_key": space_key, "parent_page_id": parent_page_id,
                })
                st.session_state.publish_proposal = resp.json()

            if "publish_proposal" in st.session_state:
                proposal = st.session_state.publish_proposal
                st.warning(f"⚠️ Ready to publish {proposal['page_count']} pages: {', '.join(proposal['page_titles'])}")
                if st.button("✅ Approve and publish"):
                    resp = requests.post(f"{API_BASE}/v1/publish/approve", json={
                        "space_key": proposal["space_key"], "parent_page_id": proposal["parent_page_id"],
                        "pages": proposal["pages"],
                    })
                    st.success(resp.json())

with tab_chat:
    if not st.session_state.repo_id:
        st.info("Ingest a repository first.")
    else:
        for turn in st.session_state.chat_history:
            with st.chat_message(turn["role"]):
                st.write(turn["content"])

        question = st.chat_input("Ask about this codebase (e.g. 'who calls X', 'how does auth work')")
        if question:
            st.session_state.chat_history.append({"role": "user", "content": question})
            with st.chat_message("user"):
                st.write(question)

            with st.chat_message("assistant"):
                with st.spinner("Classifying and answering..."):
                    resp = requests.post(f"{API_BASE}/v1/chat", json={
                        "repo_id": st.session_state.repo_id,
                        "session_id": st.session_state.session_id,
                        "question": question,
                    })
                if resp.status_code == 200:
                    data = resp.json()
                    st.write(data["answer"])
                    if data.get("confidence"):
                        badge = "🟢 traced" if data["confidence"] == "traced" else "🟡 best-effort"
                        st.caption(f"Category: {data['category']} | Confidence: {badge}")
                    else:
                        st.caption(f"Category: {data['category']}")
                    st.session_state.chat_history.append({"role": "assistant", "content": data["answer"]})
                else:
                    st.error(resp.text)

with tab_changes:
    if not st.session_state.repo_id:
        st.info("Ingest a repository first.")
    else:
        st.write("Re-check the repository for changes since it was last indexed (e.g. after a `git pull`).")
        if st.button("Check for changes"):
            with st.spinner("Diffing manifest, mapping impact..."):
                resp = requests.post(f"{API_BASE}/v1/refresh", json={"repo_id": st.session_state.repo_id})
            if resp.status_code == 200:
                data = resp.json()
                if not data["changed"]:
                    st.success("No changes detected since last index.")
                else:
                    st.warning(f"Changes detected. {data['stale_answers_flagged']} past chat answer(s) flagged as potentially outdated.")
                    st.json(data["diff"])
                    st.subheader("Impact")
                    st.json(data["impact"])
            else:
                st.error(resp.text)

        st.divider()
        st.subheader("Past Q&A (repo memory)")
        resp = requests.get(f"{API_BASE}/v1/history/{st.session_state.repo_id}")
        if resp.status_code == 200:
            for entry in resp.json():
                icon = "⚠️" if entry["is_stale"] else "✅"
                with st.expander(f"{icon} {entry['question'][:80]}"):
                    st.write(entry["answer"])
                    st.caption(f"Category: {entry['category']} | Cited: {entry['cited_files']}")
                    if entry["is_stale"]:
                        st.warning("This answer may be outdated — a cited file has changed since it was given.")

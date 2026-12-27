@echo off
setlocal
set "JARVIS_SKIP_RUNTIME_PANEL=1"
set "JARVIS_SKIP_MODEL_PICK=1"
set "OPENJARVIS_WEB_SEARCH_ENGINE=duckduckgo"
set "OPENJARVIS_DDGS_BACKEND=google"
set "OPENJARVIS_DDGS_REGION=id-id"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
"%~dp0..\..\.venv\Scripts\jarvis.exe" %*

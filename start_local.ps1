Set-Location $PSScriptRoot
$env:LOCAL_DEV_MODE = "1"
uv run streamlit run app.py --server.port 8503

"""Sonda temporária: Yahoo Finance e CVM respondem daqui? Qual o atraso da cotação?"""
import io
import sys
import time
import zipfile

import requests

YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{}.SA?range=1mo&interval=1d&events=div,splits"
VLMO = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/VLMO/DADOS/vlmo_cia_aberta_{}.zip"
ok = True
for t in ("PETR4", "VALE3"):
    try:
        r = requests.get(YAHOO.format(t), headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        idade = (time.time() - r.json()["chart"]["result"][0]["meta"]["regularMarketTime"]) / 60
        print(f"yahoo {t}: HTTP {r.status_code}, cotação de {idade:.1f} min atrás")
        ok &= r.status_code == 200
    except Exception as e:  # noqa: BLE001
        print(f"yahoo {t}: falhou ({type(e).__name__})")
        ok = False
for ano in (2025, 2026):
    try:
        r = requests.get(VLMO.format(ano), timeout=30)
        n = len(zipfile.ZipFile(io.BytesIO(r.content)).namelist())
        print(f"cvm {ano}: HTTP {r.status_code}, {n} arquivos")
    except Exception as e:  # noqa: BLE001
        print(f"cvm {ano}: falhou ({type(e).__name__})")
        ok = False
sys.exit(0 if ok else 1)

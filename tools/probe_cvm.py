"""Testa se a máquina atual alcança as fontes da CVM e da B3. Imprime só status e contagens."""
import base64
import json
from datetime import datetime, timedelta

import requests

RAD = "https://www.rad.cvm.gov.br/ENET/frmConsultaExternaCVM.aspx/ListarDocumentos"
B3 = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetInitialCompanies/"


def main() -> int:
    ok = True
    hoje = datetime.now()
    corpo = {"dataDe": (hoje - timedelta(days=1)).strftime("%d/%m/%Y"), "dataAte": hoje.strftime("%d/%m/%Y"),
             "empresa": "", "setorAtividade": "-1", "categoriaEmissor": "-1", "situacaoEmissor": "-1",
             "tipoParticipante": "1,2", "dataReferencia": "", "categoria": "IPE_-1_-1_-1", "periodo": "2",
             "horaIni": "", "horaFim": "", "palavraChave": "", "ultimaDtRef": "false", "tipoEmpresa": "0",
             "token": "", "versaoCaptcha": ""}
    try:
        r = requests.post(RAD, json=corpo, timeout=60)
        n = len([x for x in r.json()["d"]["dados"].split("&*") if x.strip()])
        print(f"CVM: HTTP {r.status_code}, {n} documentos")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"CVM: FALHOU ({type(e).__name__})")
    try:
        q = base64.b64encode(json.dumps({"language": "pt-br", "pageNumber": 1, "pageSize": 120, "company": "PETR"}).encode()).decode()
        r = requests.get(B3 + q, timeout=60)
        print(f"B3: HTTP {r.status_code}, {len(r.json()['results'])} resultados")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"B3: FALHOU ({type(e).__name__})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Negociações de controladores, conselho e diretoria (formulário VLMO, dados abertos da CVM)."""
import csv
import io
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

import requests

from .cvm import SourceError

VLMO_URL = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/VLMO/DADOS/vlmo_cia_aberta_{year}.zip"
GROUPS = ("Controladores", "Conselho", "Diretoria")
_GROUP_BY_ROLE = {"Controlador ou Vinculado": "Controladores",
                  "Conselho de Administração ou Vinculado": "Conselho",
                  "Diretor ou Vinculado": "Diretoria"}
_BUY, _SELL = "Compra à vista", "Venda à vista"


@dataclass(frozen=True)
class Totals:
    bought: int = 0
    bought_value: float = 0.0
    sold: int = 0
    sold_value: float = 0.0


@dataclass(frozen=True)
class Movements:
    first_month: str
    last_month: str
    totals: dict[str, Totals]
    last_trade_month: str | None
    other_in: int
    other_out: int
    form_url: str


@dataclass(frozen=True)
class _Form:
    cnpj: str
    month: str
    version: int
    url: str


def _months_back(month: str, n: int) -> str:
    total = int(month[:4]) * 12 + int(month[5:7]) - 1 - n
    return f"{total // 12}-{total % 12 + 1:02d}"


def _number(text: str) -> float:
    return float(text or 0)


class VlmoData:
    def __init__(self, forms: list[dict], rows: list[dict]):
        self._rows: dict[tuple[str, str, int], list[dict]] = defaultdict(list)
        for r in rows:
            self._rows[r["CNPJ_Companhia"], r["Data_Referencia"][:7], int(r["Versao"])].append(r)
        self._forms: dict[str, dict[str, _Form]] = defaultdict(dict)
        for f in forms:
            form = _Form(f["CNPJ_Companhia"], f["Data_Referencia"][:7], int(f["Versao"]), f["Link_Download"])
            if (form.cnpj, form.month, form.version) not in self._rows:
                continue
            by_month = self._forms[str(int(f["Codigo_CVM"]))]
            if form.month not in by_month or form.version > by_month[form.month].version:
                by_month[form.month] = form

    def movements(self, cvm_code: str, months: int = 12) -> Movements | None:
        try:
            return self._sum(cvm_code, months)
        except (KeyError, ValueError, TypeError) as e:
            raise SourceError(f"negociações da CVM em formato inesperado ({type(e).__name__})") from None

    def _sum(self, cvm_code: str, months: int) -> Movements | None:
        by_month = self._forms.get(cvm_code)
        if not by_month:
            return None
        last = max(by_month)
        first = _months_back(last, months - 1)
        acc = {g: [0, 0.0, 0, 0.0] for g in GROUPS}
        other_in = other_out = 0
        last_trade = None
        for month in sorted(m for m in by_month if m >= first):
            form = by_month[month]
            for r in self._rows[form.cnpj, form.month, form.version]:
                group = _GROUP_BY_ROLE.get(r["Tipo_Cargo"])
                if group is None or r["Tipo_Empresa"] != "Companhia" or r["Tipo_Ativo"] not in ("Ações", "Units"):
                    continue
                kind, qty = r["Tipo_Movimentacao"], int(_number(r["Quantidade"]))
                if kind in (_BUY, _SELL):
                    i = 0 if kind == _BUY else 2
                    acc[group][i] += qty
                    acc[group][i + 1] += _number(r["Volume"])
                    last_trade = month
                elif kind != "Saldo Inicial" and "empréstimo" not in kind:
                    if r["Tipo_Operacao"] == "Crédito":
                        other_in += qty
                    else:
                        other_out += qty
        return Movements(first_month=first, last_month=last, totals={g: Totals(*v) for g, v in acc.items()},
                         last_trade_month=last_trade, other_in=other_in, other_out=other_out,
                         form_url=by_month[last].url)


class VlmoClient:
    def __init__(self, session: requests.Session | None = None, timeout: float = 30):
        self._session = session or requests.Session()
        self._timeout = timeout

    def load(self, today: date) -> VlmoData:
        forms, rows, found = [], [], False
        try:
            # 3 anos: em janeiro, os 12 meses até novembro começam em dezembro de dois anos antes
            for year in (today.year, today.year - 1, today.year - 2):
                r = self._session.get(VLMO_URL.format(year=year), timeout=self._timeout)
                if r.status_code == 404:
                    continue
                r.raise_for_status()
                with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                    forms += self._read(z, f"vlmo_cia_aberta_{year}.csv")
                    rows += self._read(z, f"vlmo_cia_aberta_con_{year}.csv")
                found = True
            if found:
                return VlmoData(forms, rows)
        except (requests.RequestException, zipfile.BadZipFile, KeyError, ValueError, TypeError) as e:
            raise SourceError(f"falha ao ler as negociações da CVM ({type(e).__name__})") from None
        raise SourceError("arquivos de negociações da CVM não encontrados")

    @staticmethod
    def _read(z: zipfile.ZipFile, name: str) -> list[dict]:
        text = z.read(name).decode("latin-1")
        return list(csv.DictReader(io.StringIO(text), delimiter=";", quoting=csv.QUOTE_NONE))

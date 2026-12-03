"""Descarga las tasas del Poder Judicial de Neuquén y genera tasas.json para la calculadora de intereses.

Fuentes (Gabinete Técnico Contable):
  - https://cintereses.agjusneuquen.gob.ar/listadoTasasPcia.php  (promedios mensuales BPN)
  - https://cintereses.agjusneuquen.gob.ar/listadoTasasBCRA.php  (Art. 552 CCyC, acumulada al día 1)

Si algo no se puede leer o no pasa los controles, no cambia las tasas: deja en tasas.json la fecha,
la hora y el motivo del intento fallido para que la calculadora lo avise (sin mails de GitHub).
"""
import json
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

BASE = "https://cintereses.agjusneuquen.gob.ar/"
SERIES = {"Activa": "A", "Pasiva": "P", "Promedio": "M", "T.E.A.Prop": "E", "T.N.A.": "N"}
ART = timezone(timedelta(hours=-3))


class Filas(HTMLParser):
    def __init__(self):
        super().__init__()
        self.filas, self.fila, self.celda = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.fila = []
        elif tag in ("td", "th") and self.fila is not None:
            self.celda = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.celda is not None and self.fila is not None:
            self.fila.append(re.sub(r"\s+", " ", "".join(self.celda)).strip())
            self.celda = None
        elif tag == "tr" and self.fila is not None:
            self.filas.append(self.fila)
            self.fila = None

    def handle_data(self, data):
        if self.celda is not None:
            self.celda.append(data)


def bajar(pagina):
    req = urllib.request.Request(BASE + pagina, headers={"User-Agent": "Mozilla/5.0 (calculadora-intereses)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        crudo = r.read()
    for enc in ("utf-8", "latin-1"):
        try:
            return crudo.decode(enc)
        except UnicodeDecodeError:
            pass
    return crudo.decode("utf-8", "replace")


def filas(html):
    p = Filas()
    p.feed(html)
    return p.filas


def numero(s):
    """'2,00' -> 2.0 ; '1,044,928' -> 1044.928 ; '' o '0,00' -> None"""
    s = s.strip()
    if not s:
        return None
    if s.count(",") > 1:
        partes = s.split(",")
        s = "".join(partes[:-1]) + "." + partes[-1]
    else:
        s = s.replace(".", "").replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return None if v == 0 else v


def tasas_bpn():
    datos, anio = {}, None
    for f in filas(bajar("listadoTasasPcia.php")):
        if len(f) == 14 and re.fullmatch(r"\d{4}", f[0]):
            anio, serie, valores = f[0], f[1], f[2:]
        elif len(f) == 13 and anio and f[0] in SERIES:
            serie, valores = f[0], f[1:]
        else:
            continue
        if serie in SERIES:
            datos.setdefault(anio, {})[SERIES[serie]] = [numero(v) for v in valores]
    return datos


def tasas_bcra():
    datos = {}
    for f in filas(bajar("listadoTasasBCRA.php")):
        if len(f) == 13 and re.fullmatch(r"\d{4}", f[0]):
            datos[f[0]] = [numero(v) for v in f[1:]]
    return datos


def controlar(bpn, bcra):
    hoy = datetime.now(ART)
    anios = sorted(int(a) for a in bpn)
    assert anios and anios[0] <= 2000 and anios[-1] >= hoy.year - 1, f"años BPN inesperados: {anios[:1]}..{anios[-1:]}"
    for a in range(2000, hoy.year):
        assert "A" in bpn.get(str(a), {}), f"falta la tasa activa de {a}"
        assert sum(v is not None for v in bpn[str(a)]["A"]) == 12, f"tasa activa incompleta en {a}"
    total = sum(v is not None for o in bpn.values() for s in o.values() for v in s)
    assert total > 900, f"muy pocos valores BPN: {total}"
    for o in bpn.values():
        for s in o.values():
            assert all(v is None or 0 < v < 60 for v in s), "valor BPN fuera de rango"
    assert "2024" in bcra and sum(v is not None for v in bcra["2024"]) == 12, "tabla BCRA incompleta"
    serie = [v for a in sorted(bcra) for v in bcra[a] if v is not None]
    assert all(x < y for x, y in zip(serie, serie[1:])), "la tasa BCRA acumulada no es creciente"


def guardar(datos):
    with open("tasas.json", "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


def main():
    try:
        anterior = json.load(open("tasas.json", encoding="utf-8"))
    except (OSError, ValueError):
        anterior = {}
    ahora = datetime.now(ART).strftime("%d/%m/%Y %H:%M")
    try:
        bpn, bcra = tasas_bpn(), tasas_bcra()
        controlar(bpn, bcra)
    except Exception as e:
        if not anterior.get("bpn"):
            raise
        anterior["error"] = {"fecha": ahora, "motivo": str(e)[:200] or e.__class__.__name__}
        guardar(anterior)
        print(f"No se pudo consultar ({e}). Se mantienen las tasas del {anterior.get('consultado')}.")
        return
    cambio = anterior.get("bpn") != bpn or anterior.get("bcra") != bcra
    guardar({
        "consultado": ahora,
        "cambiado": ahora if cambio else anterior.get("cambiado", ahora),
        "fuente": BASE,
        "bpn": bpn,
        "bcra": bcra,
    })
    print(f"OK. Consultado {ahora}. {'Hubo cambios en las tasas.' if cambio else 'Sin cambios en las tasas.'}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # solo si no hay tasas anteriores para conservar
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)

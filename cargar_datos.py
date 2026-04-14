"""
Carga de datos hacia SQL Server (AnalisisOpinionesClientes) usando pandas.
Única fuente de entrada: archivos CSV (véase DOCUMENTACION.md).

Requisitos:
- Ejecutar ScriptDB.sql en el servidor (BD, tablas, datos iniciales D_Canal / D_Sentimiento).
- Poblar D_Fecha en el rango de tus datos, por ejemplo:
    EXEC sp_PoblarDimensionFecha @fecha_inicio='2020-01-01', @fecha_fin='2030-12-31';

Variables de entorno (o edita build_engine()):
    MSSQL_ODBC_CONNECT  cadena ODBC completa, por ejemplo:
    DRIVER={ODBC Driver 17 for SQL Server};SERVER=localhost;DATABASE=AnalisisOpinionesClientes;Trusted_Connection=yes;
"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime
from typing import Any, Optional
from urllib.parse import quote_plus

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine


# Columnas esperadas en el CSV -> nombres canónicos internos
COLUMN_ALIASES: dict[str, list[str]] = {
    "producto_origen_id": ["producto_origen_id", "id_producto", "sku", "product_id"],
    "nombre_producto": ["nombre_producto", "producto", "nombre", "product_name"],
    "categoria": ["categoria", "category"],
    "subcategoria": ["subcategoria", "subcategory"],
    "marca": ["marca", "brand"],
    "precio": ["precio", "price"],
    "fecha_opinion": ["fecha_opinion", "fecha", "date", "review_date"],
    "nombre_canal": ["nombre_canal", "canal", "channel"],
    "cliente_origen_id": ["cliente_origen_id", "id_cliente", "customer_id", "user_id"],
    "rango_edad": ["rango_edad", "edad_rango", "age_range"],
    "genero": ["genero", "gender"],
    "ubicacion": ["ubicacion", "location", "ciudad"],
    "tipo_cliente": ["tipo_cliente", "tipo", "customer_type"],
    "calificacion_numerica": ["calificacion_numerica", "rating", "stars", "puntuacion", "score"],
    "texto_opinion": ["texto_opinion", "texto", "review", "comment", "body"],
    "idioma": ["idioma", "language", "lang"],
    "palabras_clave": ["palabras_clave", "keywords", "tags"],
}


def build_engine() -> Engine:
    raw = os.environ.get("MSSQL_ODBC_CONNECT")
    if not raw:
        print(
            "Define la variable de entorno MSSQL_ODBC_CONNECT con la cadena ODBC completa.",
            file=sys.stderr,
        )
        sys.exit(1)
    odbc = quote_plus(raw)
    return create_engine(f"mssql+pyodbc:///?odbc_connect={odbc}", fast_executemany=True)


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    lower_map = {c.lower().strip(): c for c in out.columns}
    renames: dict[str, str] = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        for a in aliases:
            key = a.lower().strip()
            if key in lower_map:
                renames[lower_map[key]] = canonical
                break
    out = out.rename(columns=renames)
    return out


def load_from_csv(
    path: str,
    *,
    encoding: Optional[str] = None,
    sep: Optional[str] = None,
    **read_csv_kwargs: Any,
) -> pd.DataFrame:
    """Lee un CSV con pandas.read_csv. Puedes pasar encoding, sep u otros argumentos de read_csv."""
    kw: dict[str, Any] = dict(read_csv_kwargs)
    if encoding is not None:
        kw["encoding"] = encoding
    if sep is not None:
        kw["sep"] = sep
    return pd.read_csv(path, **kw)


def _fecha_id(d: date | datetime | pd.Timestamp) -> int:
    if isinstance(d, pd.Timestamp):
        d = d.date()
    elif isinstance(d, datetime):
        d = d.date()
    return int(d.strftime("%Y%m%d"))


def load_dimension_maps(engine: Engine) -> dict[str, dict[str, int]]:
    with engine.connect() as conn:
        canales = pd.read_sql(text("SELECT canal_id, nombre_canal FROM D_Canal"), conn)
        sent = pd.read_sql(
            text(
                "SELECT sentimiento_id, clasificacion, puntuacion "
                "FROM D_Sentimiento ORDER BY sentimiento_id"
            ),
            conn,
        )
    canal_map = {
        str(r["nombre_canal"]).strip(): int(r["canal_id"])
        for _, r in canales.iterrows()
    }
    # Una fila por puntuación 1..5 (según datos iniciales del script)
    score_to_sentimiento: dict[int, int] = {}
    for _, r in sent.iterrows():
        p = r["puntuacion"]
        if pd.notna(p):
            score_to_sentimiento[int(p)] = int(r["sentimiento_id"])
    return {"canal_por_nombre": canal_map, "sentimiento_por_puntuacion": score_to_sentimiento}


def ensure_productos(engine: Engine, df: pd.DataFrame) -> pd.Series:
    """Inserta productos nuevos por producto_origen_id; devuelve Serie index=origen -> producto_id."""
    needed = (
        df[
            [
                "producto_origen_id",
                "nombre_producto",
                "categoria",
                "subcategoria",
                "marca",
                "precio",
            ]
        ]
        .drop_duplicates(subset=["producto_origen_id"])
        .dropna(subset=["producto_origen_id", "nombre_producto"])
    )
    ids: dict[str, int] = {}
    with engine.begin() as conn:
        existing = pd.read_sql(
            text(
                "SELECT producto_id, producto_origen_id FROM D_Producto "
                "WHERE producto_origen_id IS NOT NULL"
            ),
            conn,
        )
        for _, row in existing.iterrows():
            ids[str(row["producto_origen_id"])] = int(row["producto_id"])

        ins = text(
            """
            INSERT INTO D_Producto (
                producto_origen_id, nombre_producto, categoria, subcategoria, marca, precio
            )
            OUTPUT INSERTED.producto_id, INSERTED.producto_origen_id
            VALUES (
                :producto_origen_id, :nombre_producto, :categoria, :subcategoria, :marca, :precio
            )
            """
        )
        for _, r in needed.iterrows():
            oid = str(r["producto_origen_id"])
            if oid in ids:
                continue
            res = conn.execute(
                ins,
                {
                    "producto_origen_id": oid,
                    "nombre_producto": str(r["nombre_producto"]),
                    "categoria": None if pd.isna(r.get("categoria")) else str(r["categoria"]),
                    "subcategoria": None
                    if pd.isna(r.get("subcategoria"))
                    else str(r["subcategoria"]),
                    "marca": None if pd.isna(r.get("marca")) else str(r["marca"]),
                    "precio": None if pd.isna(r.get("precio")) else float(r["precio"]),
                },
            )
            row_out = res.fetchone()
            if row_out:
                ids[str(row_out[1])] = int(row_out[0])

    return df["producto_origen_id"].astype(str).map(ids)


def ensure_clientes(engine: Engine, df: pd.DataFrame) -> pd.Series:
    """Inserta clientes por cliente_origen_id cuando aplica; devuelve cliente_id (puede ser NaN)."""
    if "cliente_origen_id" not in df.columns or df["cliente_origen_id"].isna().all():
        return pd.Series([pd.NA] * len(df), dtype="Int64")

    sub = df[
        [
            "cliente_origen_id",
            "rango_edad",
            "genero",
            "ubicacion",
            "tipo_cliente",
        ]
    ].copy()
    sub = sub.dropna(subset=["cliente_origen_id"])
    sub = sub.drop_duplicates(subset=["cliente_origen_id"])

    ids: dict[str, int] = {}
    with engine.begin() as conn:
        existing = pd.read_sql(
            text(
                "SELECT cliente_id, cliente_origen_id FROM D_Cliente "
                "WHERE cliente_origen_id IS NOT NULL"
            ),
            conn,
        )
        for _, row in existing.iterrows():
            ids[str(row["cliente_origen_id"])] = int(row["cliente_id"])

        ins = text(
            """
            INSERT INTO D_Cliente (
                cliente_origen_id, rango_edad, genero, ubicacion, tipo_cliente
            )
            OUTPUT INSERTED.cliente_id, INSERTED.cliente_origen_id
            VALUES (
                :cliente_origen_id, :rango_edad, :genero, :ubicacion, :tipo_cliente
            )
            """
        )
        for _, r in sub.iterrows():
            oid = str(r["cliente_origen_id"])
            if oid in ids:
                continue
            g = r.get("genero")
            if pd.notna(g) and str(g).strip():
                g_val = str(g).strip()[:1]
            else:
                g_val = None
            res = conn.execute(
                ins,
                {
                    "cliente_origen_id": oid,
                    "rango_edad": None
                    if pd.isna(r.get("rango_edad"))
                    else str(r["rango_edad"]),
                    "genero": g_val,
                    "ubicacion": None
                    if pd.isna(r.get("ubicacion"))
                    else str(r["ubicacion"]),
                    "tipo_cliente": None
                    if pd.isna(r.get("tipo_cliente"))
                    else str(r["tipo_cliente"]),
                },
            )
            row_out = res.fetchone()
            if row_out:
                ids[str(row_out[1])] = int(row_out[0])

    def map_cliente(x: Any) -> Optional[int]:
        if pd.isna(x):
            return None
        return ids.get(str(x))

    return df["cliente_origen_id"].map(map_cliente).astype("Int64")


def prepare_opiniones_df(
    df: pd.DataFrame,
    maps: dict[str, dict[str, int]],
    producto_id: pd.Series,
    cliente_id: pd.Series,
) -> pd.DataFrame:
    m_canal = maps["canal_por_nombre"]
    m_sent = maps["sentimiento_por_puntuacion"]

    fechas = pd.to_datetime(df["fecha_opinion"], errors="coerce")
    fecha_id = fechas.dt.date.map(_fecha_id)

    canal_raw = df["nombre_canal"].astype(str).str.strip()
    canal_id = canal_raw.map(lambda n: m_canal.get(n))
    if canal_id.isna().any():
        bad = canal_raw[canal_id.isna()].unique().tolist()
        raise ValueError(
            "nombre_canal no coincide con D_Canal. Valores no encontrados: "
            + ", ".join(str(x) for x in bad[:10])
            + (" ..." if len(bad) > 10 else "")
        )

    cal = pd.to_numeric(df["calificacion_numerica"], errors="coerce").round(0).astype("Int64")
    sentimiento_id = cal.map(lambda s: m_sent.get(int(s)) if pd.notna(s) else None)
    if sentimiento_id.isna().any():
        raise ValueError(
            "calificacion_numerica debe mapear a puntuacion 1-5 en D_Sentimiento. "
            "Revisa valores: "
            + str(df.loc[sentimiento_id.isna(), "calificacion_numerica"].unique().tolist())
        )

    out = pd.DataFrame(
        {
            "producto_id": producto_id.astype(int),
            "fecha_id": fecha_id.astype(int),
            "canal_id": canal_id.astype(int),
            "cliente_id": cliente_id,
            "sentimiento_id": sentimiento_id.astype(int),
            "calificacion_numerica": pd.to_numeric(df["calificacion_numerica"], errors="coerce"),
            "texto_opinion": df["texto_opinion"].apply(
                lambda x: None if pd.isna(x) else str(x)[:4000]
            ),
            "idioma": df["idioma"].apply(lambda x: None if pd.isna(x) else str(x)[:10]),
            "palabras_clave": df["palabras_clave"].apply(
                lambda x: None if pd.isna(x) else str(x)[:500]
            ),
        }
    )

    if out["fecha_id"].isna().any():
        raise ValueError("Hay fechas inválidas en fecha_opinion.")

    return out


def insert_opiniones(engine: Engine, opiniones: pd.DataFrame, chunksize: int = 200) -> int:
    # Sin method="multi": evita superar el límite de parámetros de SQL Server (~2100)
    # con muchas columnas por fila; fast_executemany en el engine acelera igualmente.
    opiniones.to_sql(
        "H_Opiniones",
        engine,
        if_exists="append",
        index=False,
        chunksize=chunksize,
    )
    return len(opiniones)


def _ensure_optional_columns(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    for c in ["categoria", "subcategoria", "marca", "precio"]:
        if c not in d.columns:
            d[c] = pd.NA
    for c in ["cliente_origen_id", "rango_edad", "genero", "ubicacion", "tipo_cliente"]:
        if c not in d.columns:
            d[c] = pd.NA
    for c in ["idioma", "palabras_clave"]:
        if c not in d.columns:
            d[c] = pd.NA
    return d


def run_pipeline(df: pd.DataFrame, engine: Optional[Engine] = None) -> int:
    engine = engine or build_engine()
    df = normalize_columns(df)
    df = _ensure_optional_columns(df)
    required = [
        "producto_origen_id",
        "nombre_producto",
        "fecha_opinion",
        "nombre_canal",
        "calificacion_numerica",
        "texto_opinion",
    ]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Faltan columnas (o alias): {missing}")

    maps = load_dimension_maps(engine)
    producto_id = ensure_productos(engine, df)
    cliente_id = ensure_clientes(engine, df)
    opiniones = prepare_opiniones_df(df, maps, producto_id, cliente_id)
    return insert_opiniones(engine, opiniones)


def main() -> None:
    import argparse

    p = argparse.ArgumentParser(
        description="Carga opiniones desde un archivo CSV hacia SQL Server (AnalisisOpinionesClientes)."
    )
    p.add_argument("csv", help="Ruta al archivo CSV")
    p.add_argument(
        "--encoding",
        default=None,
        help="Codificación del archivo (ej. utf-8, utf-8-sig para Excel, latin-1)",
    )
    p.add_argument(
        "--sep",
        default=None,
        help="Separador de columnas (por defecto pandas infiere la coma; usa ; para CSV europeos)",
    )
    args = p.parse_args()

    sep = args.sep
    if sep == "\\t" or sep == "tab":
        sep = "\t"

    df = load_from_csv(args.csv, encoding=args.encoding, sep=sep)
    n = run_pipeline(df)
    print(f"Insertadas {n} filas en H_Opiniones.")


if __name__ == "__main__":
    main()
